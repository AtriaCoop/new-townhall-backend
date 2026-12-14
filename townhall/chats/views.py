from django.forms import ValidationError
from rest_framework import viewsets
from rest_framework.decorators import action, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from rest_framework.response import Response
from .serializers import (
    ChatSerializer,
    MessageSerializer,
    CreateChatSerializer,
    OptionalMessageSerializer,
    MessageStatusSerializer,
)
from posts.views import PostViewSet
from .services import ChatServices, MessageServices, ReactionServices
from .types import (
    CreateChatData,
    CreateMessageData,
    ToggleMessageReactionData,
    UpdateMessageData,
)
from django.utils import timezone
from .models import Chat, Message, GroupMessage, ChatReadStatus
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
import logging


logger = logging.getLogger(__name__)


def _notify_chat_message_recipients(message):
    from notifications.services import NotificationServices

    try:
        NotificationServices.create_chat_message_notifications(message)
    except Exception:
        logger.exception("Failed to notify recipients of message %s", message.id)


def _notify_group_message_recipients(message):
    from notifications.services import NotificationServices

    try:
        NotificationServices.create_group_message_notifications(message)
    except Exception:
        logger.exception("Failed to notify recipients of group message %s", message.id)


class ChatViewSet(viewsets.ModelViewSet):

    queryset = Chat.objects.all()
    serializer_class = ChatSerializer

    # GET One Chat
    @action(detail=True, methods=["get"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def get_chat_request(self, request, id):
        chat_id = id

        try:
            chat = ChatServices.get_chat(chat_id)
            response_serializer = ChatSerializer(chat)

            return Response(
                {
                    "message": "Chat Retrieved Successfully",
                    "success": True,
                    "data": response_serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {
                    "message": str(e),
                    "success": False,
                },
                status=status.HTTP_404_NOT_FOUND,
            )

    # GET all chats for a user
    @action(detail=False, methods=["get"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def get_user_chats(self, request):
        user_id = request.query_params.get("user_id")

        if not user_id:
            return Response(
                {"message": "Missing user_id"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            chats = (
                Chat.objects.filter(participants__id=user_id)
                .exclude(hidden_by__id=user_id)
                .distinct()
            )
            serializer = ChatSerializer(chats, many=True)
            return Response(
                {
                    "message": "Chats fetched successfully",
                    "success": True,
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"message": str(e), "success": False},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # DELETE (Hide) Chat — soft delete, preserves messages
    @action(detail=True, methods=["delete"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def delete_chat_request(self, request, id):
        try:
            chat = Chat.objects.get(id=id)
            chat.hidden_by.add(request.user)

            return Response(
                {
                    "message": "Chat hidden successfully",
                    "success": True,
                },
                status=status.HTTP_200_OK,
            )
        except Chat.DoesNotExist:
            return Response(
                {
                    "message": "Chat not found",
                    "success": False,
                },
                status=status.HTTP_404_NOT_FOUND,
            )

    # POST (Create) Chat
    @action(detail=False, methods=["post"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def create_chat_request(self, request):
        serializer = CreateChatSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {
                    "message": str(serializer.errors),
                    "success": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data
        create_chat_data = CreateChatData(
            name=validated_data["name"],
            participant_ids=validated_data["participants"],
            is_group=validated_data.get("is_group", False),
        )

        try:
            chat, created = ChatServices.get_or_create_chat(create_chat_data)
            if not created:
                # Unhide for all participants when a chat is reused
                chat.hidden_by.clear()
            response_serializer = ChatSerializer(chat)

            return Response(
                {
                    "message": (
                        "Chat Created Successfully"
                        if created
                        else "Chat Already Exists"
                    ),
                    "success": True,
                    "data": response_serializer.data,
                },
                status=(status.HTTP_201_CREATED if created else status.HTTP_200_OK),
            )
        except ValidationError as e:
            return Response(
                {
                    "message": str(e),
                    "success": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    # PATCH (Update) Chat
    @action(detail=True, methods=["patch"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def update_chat_participants(self, request, id):
        participant_ids = request.data.get("participant_ids", [])

        try:
            chat = ChatServices.update_chat_participants(
                chat_id=id, new_participant_ids=participant_ids
            )
            data = ChatSerializer(chat).data
            return Response(
                {
                    "message": "Chat participants updated successfully.",
                    "success": True,
                    "data": data,
                },
                status=status.HTTP_200_OK,
            )

        except ValidationError as e:
            return Response(
                {"message": str(e), "success": False},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except Exception as e:
            return Response(
                {"message": f"Unexpected error: {str(e)}", "success": False},
                status=500,
            )

    # GET Message
    @action(detail=True, methods=["get"], url_path="messages")
    @permission_classes([IsAuthenticated])
    def get_chat_messages(self, request, id):
        messages = Message.objects.filter(chat_id=id).order_by("sent_at")
        serializer = MessageSerializer(messages, many=True)
        return Response({"messages": serializer.data})

    # POST Message
    @action(detail=False, methods=["post"], url_path="direct-message")
    @permission_classes([IsAuthenticated])
    def create_direct_message(self, request):
        try:
            user = request.user
            chat_id = request.data.get("chat_id")
            content = request.data.get("content", "")
            image = request.FILES.get("image_content", None)
            reply_to_message_id = request.data.get("reply_to_message_id")

            if not chat_id:
                return Response(
                    {"success": False, "error": "chat_id is required"},
                    status=400,
                )

            reply_to = None
            if reply_to_message_id not in (None, ""):
                try:
                    reply_to = Message.objects.get(
                        id=reply_to_message_id,
                        chat_id=chat_id,
                    )
                except (Message.DoesNotExist, ValueError, TypeError):
                    return Response(
                        {
                            "success": False,
                            "error": (
                                "reply_to_message_id must reference a message "
                                "in this chat"
                            ),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            message = Message.objects.create(
                user=user,
                chat_id=chat_id,
                reply_to=reply_to,
                content=content,
                image_content=image,
            )

            # Unhide chat for all participants so the recipient sees it
            chat = Chat.objects.get(id=chat_id)
            chat.hidden_by.clear()
            _notify_chat_message_recipients(message)

            # Broadcast to all participants via channel layer (like bell notifications)
            channel_layer = get_channel_layer()
            if channel_layer:
                participant_ids = list(chat.participants.values_list("id", flat=True))
                for pid in participant_ids:
                    async_to_sync(channel_layer.group_send)(
                        f"user_{pid}",
                        {
                            "type": "user_message",
                            "chat_id": chat_id,
                            "message": content,
                            "sender": user.id,
                            "full_name": user.full_name,
                            "timestamp": message.sent_at.isoformat(),
                            "message_id": message.id,
                            "reply_to_message_id": message.reply_to_id,
                            "status": message.status,
                            "profile_image": (
                                user.profile_image.url if user.profile_image else None
                            ),
                        },
                    )

            return Response(
                {
                    "success": True,
                    "data": {
                        "id": message.id,
                        "reply_to_message_id": message.reply_to_id,
                        "sender": message.user.id,
                        "full_name": message.user.full_name,
                        "content": message.content,
                        "image": (
                            message.image_content.url if message.image_content else None
                        ),
                        "timestamp": message.sent_at,
                        "organization": message.user.primary_organization,
                        "profile_image": (
                            message.user.profile_image.url
                            if message.user.profile_image
                            else None
                        ),
                        "status": message.status,
                    },
                }
            )
        except Exception as e:
            return Response({"success": False, "error": str(e)}, status=400)

    # GET unread DM counts per chat for the current user
    @action(detail=False, methods=["get"], url_path="unread-counts")
    @permission_classes([IsAuthenticated])
    def get_unread_counts(self, request):
        user = request.user

        chats = Chat.objects.filter(participants=user).exclude(hidden_by=user)

        result = {}
        for chat in chats:
            read_status = ChatReadStatus.objects.filter(user=user, chat=chat).first()
            last_read = read_status.last_read_at if read_status else None

            msg_qs = Message.objects.filter(chat=chat).exclude(user=user)
            if last_read:
                msg_qs = msg_qs.filter(sent_at__gt=last_read)

            count = msg_qs.count()
            if count == 0:
                continue

            latest = msg_qs.order_by("-sent_at").first()
            result[chat.id] = {
                "count": count,
                "sender_id": latest.user.id,
                "sender_name": latest.user.full_name,
                "sender_image": (
                    latest.user.profile_image.url if latest.user.profile_image else None
                ),
                "last_message": latest.content,
                "timestamp": latest.sent_at.isoformat(),
            }

        return Response({"success": True, "data": result})

    # POST mark a chat as read
    @action(detail=True, methods=["post"], url_path="read")
    @permission_classes([IsAuthenticated])
    def mark_chat_read(self, request, id):
        try:
            chat = Chat.objects.get(id=id)

            # Keep the existing unread-count functionality
            ChatReadStatus.objects.update_or_create(
                user=request.user,
                chat=chat,
                defaults={"last_read_at": timezone.now()},
            )

            # Mark messages from the other participant as READ
            messages = Message.objects.filter(
                chat=chat,
                status=Message.Status.DELIVERED,
            ).exclude(user=request.user)

            message_ids = list(messages.values_list("id", flat=True))

            messages.update(status=Message.Status.READ)

            return Response(
                {
                    "success": True,
                    "message_ids": message_ids,
                }
            )

        except Chat.DoesNotExist:
            return Response(
                {"success": False, "error": "Chat not found"},
                status=404,
            )

    # GET Group Message
    @action(
        detail=False,
        methods=["get"],
        url_path="group-messages/(?P<group_name>[^/.]+)",
    )
    @permission_classes([IsAuthenticated])
    def get_group_messages(self, request, group_name=None):
        msgs = GroupMessage.objects.filter(group_name=group_name).order_by("sent_at")

        return Response(
            {
                "messages": [
                    {
                        "id": m.id,
                        "sender": m.user.id,
                        "full_name": m.user.full_name,
                        "content": m.content,
                        "reply_to_group_message_id": m.reply_to_id,
                        "timestamp": m.sent_at,
                        "organization": m.user.primary_organization,
                        "profile_image": (
                            (m.user.profile_image.url if m.user.profile_image else None)
                        ),
                        "image": m.image.url if m.image else None,
                    }
                    for m in msgs
                ]
            }
        )

    # POST Group Message
    @action(detail=False, methods=["post"], url_path="group-messages")
    @permission_classes([IsAuthenticated])
    def create_group_message(self, request):
        try:
            user = request.user  # You must be using authentication
            group_name = request.data.get("group_name")
            content = request.data.get("content", "")
            image = request.FILES.get("image", None)
            reply_to_group_message_id = request.data.get("reply_to_group_message_id")

            reply_to = None
            if reply_to_group_message_id not in (None, ""):
                try:
                    reply_to = GroupMessage.objects.get(
                        id=reply_to_group_message_id,
                        group_name=group_name,
                    )
                except (GroupMessage.DoesNotExist, ValueError, TypeError):
                    return Response(
                        {
                            "success": False,
                            "error": (
                                "reply_to_group_message_id must reference a message "
                                "in this group"
                            ),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            msg = GroupMessage.objects.create(
                user=user,
                group_name=group_name,
                reply_to=reply_to,
                content=content,
                image=image,
            )
            _notify_group_message_recipients(msg)

            return Response(
                {
                    "success": True,
                    "data": {
                        "id": msg.id,
                        "reply_to_group_message_id": msg.reply_to_id,
                        "sender": msg.user.id,
                        "full_name": msg.user.full_name,
                        "content": msg.content,
                        "image": msg.image.url if msg.image else None,
                        "timestamp": msg.sent_at,
                        "organization": msg.user.primary_organization,
                        "profile_image": (
                            msg.user.profile_image.url
                            if msg.user.profile_image
                            else None
                        ),
                    },
                }
            )
        except Exception as e:
            return Response({"success": False, "error": str(e)}, status=400)

    # DELETE Group Message
    @action(detail=True, methods=["delete"], url_path="group-messages")
    @permission_classes([IsAuthenticated])
    def delete_group_message(self, request, id):
        try:
            msg = GroupMessage.objects.get(id=id)
            msg.delete()
            return Response(
                {"message": "Message Deleted Successfully", "success": True},
                status=status.HTTP_200_OK,
            )
        except GroupMessage.DoesNotExist:
            return Response(
                {"message": "Message not found", "success": False},
                status=status.HTTP_404_NOT_FOUND,
            )

    # PATCH Group Message
    @action(detail=True, methods=["patch"], url_path="group-messages")
    @permission_classes([IsAuthenticated])
    def update_group_message(self, request, id):
        try:
            msg = GroupMessage.objects.get(id=id)
            content = request.data.get("content")
            if content is not None:
                msg.content = content
                msg.save()
            return Response(
                {"message": "Message updated successfully", "success": True},
                status=status.HTTP_200_OK,
            )
        except GroupMessage.DoesNotExist:
            return Response(
                {"message": "Message not found", "success": False},
                status=status.HTTP_404_NOT_FOUND,
            )


class MessageViewSet(viewsets.ModelViewSet):
    # POST (Create) message
    @action(detail=False, methods=["post"], url_path="messages")
    def create_message_request(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = MessageSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {
                    "message": str(serializer.errors),
                    "success": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data
        created_message_data = CreateMessageData(
            user_id=request.user.id,
            chat_id=validated_data["chat"].id,
            content=validated_data["content"],
            image_content=validated_data.get("image_content", None),
            reply_to_message_id=(
                validated_data.get("reply_to").id
                if validated_data.get("reply_to")
                else None
            ),
            sent_at=timezone.now(),
        )

        try:
            message = MessageServices.create_message(created_message_data)
            _notify_chat_message_recipients(message)
            response_serializer = MessageSerializer(message)

            return Response(
                {
                    "message": "Message sent successfully",
                    "success": True,
                    "data": response_serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {
                    "message": str(e),
                    "success": False,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    # DELETE message
    @action(detail=True, methods=["delete"], url_path="messages")
    @permission_classes([IsAuthenticated])
    def delete_message_request(self, request, id):
        message_id = id

        try:
            MessageServices.delete_message(message_id)

            return Response(
                {
                    "message": "Message Deleted Successfully",
                    "success": True,
                },
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            # If services method returns an error, return an error Response
            return Response(
                {
                    "message": str(e),
                    "success": False,
                },
                status=status.HTTP_404_NOT_FOUND,
            )

    # PATCH (uppdate) message
    @action(detail=True, methods=["patch"], url_path="messages")
    @permission_classes([IsAuthenticated])
    def update_message_request(self, request, id):
        message_id = id

        # Use a serializer to check if the data is valid
        serializer = OptionalMessageSerializer(data=request.data)

        # If the data is NOT valid return with message serializers errors
        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        # If here, the data was validated
        validated_data = serializer.validated_data

        # Convert the data to the UpdateMessageData type
        update_message_data = UpdateMessageData(
            id=id,
            user_id=validated_data.get("user_id"),
            chat_id=validated_data.get("chat_id"),
            content=validated_data.get("content"),
            image_content=validated_data.get("image_content"),
            sent_at=validated_data.get("sent_at"),
        )

        try:
            MessageServices.update_message(message_id, update_message_data)

            return Response(
                {
                    "message": "Message updated successfully",
                    "success": True,
                },
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            # Return an error if the services method returns an error
            return Response(
                {"message": str(e), "success": False},
                status=status.HTTP_404_NOT_FOUND,
            )

    @action(detail=True, methods=["patch"])
    def update_status(self, request, id):
        message = MessageServices.get_message(id)

        serializer = MessageStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        status = serializer.validated_data["status"]

        update_data = UpdateMessageData(
            id=message.id,
            status=status,
        )

        MessageServices.update_message(message.id, update_data)

        try:
            channel_layer = get_channel_layer()

            async_to_sync(channel_layer.group_send)(
                f"chat_{message.chat_id}",
                {
                    "type": "message_status",
                    "message_id": message.id,
                    "status": status,
                },
            )
        except Exception:
            logger.exception("Failed to broadcast message status update")

        return Response(
            {
                "success": True,
                "message": "Message status updated successfully",
            }
        )

    @action(detail=True, methods=["patch"], url_path="reaction")
    def toggle_reaction_on_message(self, request, id):
        if error := PostViewSet._reaction_request_error(request):
            return error

        reaction_type = request.data["reaction_type"]
        try:
            reaction_created, message_text = (
                ReactionServices.toggle_reaction_on_message(
                    ToggleMessageReactionData(
                        user_id=request.user.id,
                        message_id=int(id),
                        reaction_type=reaction_type,
                    )
                )
            )
        except ValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        message = Message.objects.get(pk=id)
        if reaction_created:
            PostViewSet._notify_reaction(
                recipient_id=message.user_id,
                actor_id=request.user.id,
                target_id=message.id,
                reaction_type=reaction_type,
            )

        serializer = MessageSerializer(message)
        return Response(
            {"message": message_text, "reactions": serializer.data["reactions"]},
            status=status.HTTP_200_OK,
        )
