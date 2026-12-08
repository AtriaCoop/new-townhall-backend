from django.forms import ValidationError
from rest_framework import viewsets, status
from rest_framework.decorators import action, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from html import escape
from urllib.parse import urlencode

from users.models import User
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
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail
from django.conf import settings
import logging


logger = logging.getLogger(__name__)


class ChatViewSet(viewsets.ModelViewSet):

    queryset = Chat.objects.all()
    serializer_class = ChatSerializer

    # GET One Chat
    @action(detail=True, methods=["get"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def get_chat_request(self, request, id=None, pk=None):
        chat_id = id or pk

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
                {"message": str(e), "success": False},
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
    def delete_chat_request(self, request, id=None, pk=None):
        try:
            chat = Chat.objects.get(id=id or pk)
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
                {"message": "Chat not found", "success": False},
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
                {"message": str(e), "success": False},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # PATCH (Update) Chat
    @action(detail=True, methods=["patch"], url_path="chats")
    @permission_classes([IsAuthenticated])
    def update_chat_participants(self, request, id=None, pk=None):
        participant_ids = request.data.get("participant_ids", [])

        try:
            chat = ChatServices.update_chat_participants(
                chat_id=id or pk,
                new_participant_ids=participant_ids,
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
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # GET Message
    @action(detail=True, methods=["get"], url_path="messages")
    @permission_classes([IsAuthenticated])
    def get_chat_messages(self, request, id=None, pk=None):
        messages = Message.objects.filter(chat_id=id or pk).order_by("sent_at")
        serializer = MessageSerializer(messages, many=True)

        return Response({"messages": serializer.data})

    # POST Direct Message
    @action(detail=False, methods=["post"], url_path="direct-message")
    @permission_classes([IsAuthenticated])
    def create_direct_message(self, request):
        try:
            user = request.user
            chat_id = request.data.get("chat_id")
            content = request.data.get("content", "")
            image = request.FILES.get("image_content")

            # Validate the chat ID
            if not chat_id:
                return Response(
                    {"success": False, "error": "chat_id is required"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                chat = ChatServices.get_chat(chat_id)
            except (Chat.DoesNotExist, ValueError, TypeError):
                return Response(
                    {"success": False, "error": "Chat not found"},
                    status=status.HTTP_404_NOT_FOUND,
                )

            # Ensure the sender belongs to this chat
            if not chat.participants.filter(id=user.id).exists():
                return Response(
                    {
                        "success": False,
                        "error": "You are not a participant in this chat.",
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Create the message
            message = Message.objects.create(
                user=user,
                chat=chat,
                content=content,
                image_content=image,
            )

            # Unhide the chat for its participants
            chat.hidden_by.clear()

            # Broadcast the message to chat participants
            participant_ids = list(chat.participants.values_list("id", flat=True))
            channel_layer = get_channel_layer()

            if channel_layer:
                for pid in participant_ids:
                    try:
                        async_to_sync(channel_layer.group_send)(
                            f"user_{pid}",
                            {
                                "type": "user_message",
                                "chat_id": chat.id,
                                "message": content,
                                "sender": user.id,
                                "full_name": user.full_name,
                                "timestamp": message.sent_at.isoformat(),
                                "message_id": message.id,
                                "status": message.status,
                                "profile_image": (
                                    user.profile_image.url
                                    if user.profile_image
                                    else None
                                ),
                            },
                        )
                    except Exception as broadcast_error:
                        print(
                            f"Failed to broadcast message to user {pid}: "
                            f"{broadcast_error}"
                        )

            # Build the login URL after chat has been retrieved
            frontend_url = settings.FRONTEND_URL.rstrip("/")
            # next_url = (
            #     f"/DirectMessagesPage?chat_id={chat.id}"
            #     f"&recipient_id={recipient.id}"
            # )

            # login_url = (
            #     f"{frontend_url}/LandingPage?"
            #     + urlencode(
            #         {
            #             "mode": "login",
            #             "next": next_url,
            #         }
            #     )
            # )

            # Send a separate email to each eligible recipient
            for pid in participant_ids:
                if pid == user.id:
                    continue

                try:
                    recipient = User.objects.get(id=pid)

                    if not recipient.is_notification_enabled or not recipient.email:
                        continue
                    next_url = (
                        f"/DirectMessagesPage?chat_id={chat.id}"
                        f"&recipient_id={recipient.id}"
                    )

                    login_url = f"{frontend_url}/LandingPage?" + urlencode(
                        {
                            "mode": "login",
                            "next": next_url,
                        }
                    )

                    safe_name = escape(user.full_name or "Someone")
                    safe_recipient = escape(recipient.full_name or "")
                    safe_content = escape(message.content or "")
                    safe_url = escape(login_url, quote=True)

                    email = Mail(
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        to_emails=recipient.email,
                        subject=(f"New message from " f"{user.full_name or 'Someone'}"),
                        plain_text_content=(
                            f"Hi {recipient.full_name or ''},\n\n"
                            f"{user.full_name or 'Someone'} sent you "
                            f"a new message:\n\n"
                            f"{message.content or ''}\n\n"
                            f"Log in to Townhall to reply:\n"
                            f"{login_url}"
                        ),
                        html_content=(
                            f"<p>Hi {safe_recipient},</p>"
                            f"<p><strong>{safe_name}</strong> sent you "
                            f"a new message:</p>"
                            f"<blockquote>{safe_content}</blockquote>"
                            f'<p><a href="{safe_url}">'
                            f"Log in to Townhall and reply"
                            f"</a></p>"
                        ),
                    )

                    sg = SendGridAPIClient(settings.SENDGRID_API_KEY)
                    email_response = sg.send(email)

                    print(
                        f"DM notification email sent to {recipient.email}. "
                        f"SendGrid status: {email_response.status_code}"
                    )

                except Exception as email_error:
                    # Email failures should not prevent the message
                    # from being saved or returned.
                    print(
                        f"Failed to send notification to user {pid}: " f"{email_error}"
                    )

            return Response(
                {
                    "success": True,
                    "data": {
                        "id": message.id,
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
                },
                status=status.HTTP_201_CREATED,
            )

        except Exception as e:
            return Response(
                {"success": False, "error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # GET unread DM counts per chat for the current user
    @action(detail=False, methods=["get"], url_path="unread-counts")
    @permission_classes([IsAuthenticated])
    def get_unread_counts(self, request):
        user = request.user
        chats = Chat.objects.filter(participants=user).exclude(hidden_by=user)

        result = {}

        for chat in chats:
            read_status = ChatReadStatus.objects.filter(
                user=user,
                chat=chat,
            ).first()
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
    def mark_chat_read(self, request, id=None, pk=None):
        try:
            chat = Chat.objects.get(id=id or pk)

            ChatReadStatus.objects.update_or_create(
                user=request.user,
                chat=chat,
                defaults={"last_read_at": timezone.now()},
            )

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
                status=status.HTTP_404_NOT_FOUND,
            )

    # GET Group Message
    @action(
        detail=False,
        methods=["get"],
        url_path=r"group-messages/(?P<group_name>[^/.]+)",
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
                        "timestamp": m.sent_at,
                        "organization": m.user.primary_organization,
                        "profile_image": (
                            m.user.profile_image.url if m.user.profile_image else None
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
            user = request.user
            group_name = request.data.get("group_name")
            content = request.data.get("content", "")
            image = request.FILES.get("image")

            msg = GroupMessage.objects.create(
                user=user,
                group_name=group_name,
                content=content,
                image=image,
            )

            return Response(
                {
                    "success": True,
                    "data": {
                        "id": msg.id,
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
            return Response(
                {"success": False, "error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

    # DELETE Group Message
    @action(detail=True, methods=["delete"], url_path="group-messages")
    @permission_classes([IsAuthenticated])
    def delete_group_message(self, request, id=None, pk=None):
        try:
            msg = GroupMessage.objects.get(id=id or pk)
            msg.delete()

            return Response(
                {
                    "message": "Message Deleted Successfully",
                    "success": True,
                },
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
    def update_group_message(self, request, id=None, pk=None):
        try:
            msg = GroupMessage.objects.get(id=id or pk)
            content = request.data.get("content")

            if content is not None:
                msg.content = content
                msg.save()

            return Response(
                {
                    "message": "Message updated successfully",
                    "success": True,
                },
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
            sent_at=timezone.now(),
        )

        try:
            message = MessageServices.create_message(created_message_data)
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
    def delete_message_request(self, request, id=None, pk=None):
        message_id = id or pk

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
            return Response(
                {
                    "message": str(e),
                    "success": False,
                },
                status=status.HTTP_404_NOT_FOUND,
            )

    # PATCH (Update) message
    @action(detail=True, methods=["patch"], url_path="messages")
    @permission_classes([IsAuthenticated])
    def update_message_request(self, request, id=None, pk=None):
        message_id = id or pk
        serializer = OptionalMessageSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data

        update_message_data = UpdateMessageData(
            id=message_id,
            user_id=validated_data.get("user_id"),
            chat_id=validated_data.get("chat_id"),
            content=validated_data.get("content"),
            image_content=validated_data.get("image_content"),
            sent_at=validated_data.get("sent_at"),
        )

        try:
            MessageServices.update_message(
                message_id,
                update_message_data,
            )

            return Response(
                {
                    "message": "Message updated successfully",
                    "success": True,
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

    @action(detail=True, methods=["patch"])
    def update_status(self, request, id=None, pk=None):
        message_id = id or pk
        message = MessageServices.get_message(message_id)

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
    def toggle_reaction_on_message(self, request, id=None, pk=None):
        message_id = id or pk

        if error := PostViewSet._reaction_request_error(request):
            return error

        reaction_type = request.data["reaction_type"]

        try:
            reaction_created, message_text = (
                ReactionServices.toggle_reaction_on_message(
                    ToggleMessageReactionData(
                        user_id=request.user.id,
                        message_id=int(message_id),
                        reaction_type=reaction_type,
                    )
                )
            )
        except ValidationError as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        message = Message.objects.get(pk=message_id)

        if reaction_created:
            PostViewSet._notify_reaction(
                recipient_id=message.user_id,
                actor_id=request.user.id,
                target_id=message.id,
                reaction_type=reaction_type,
            )

        serializer = MessageSerializer(message)

        return Response(
            {
                "message": message_text,
                "reactions": serializer.data["reactions"],
            },
            status=status.HTTP_200_OK,
        )
