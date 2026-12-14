import logging
import typing
from html import escape
from typing import Optional
from urllib.parse import urlencode

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.utils import timezone
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

from posts.services import ReactionServices as PostReactionServices
from users.models import User

from .daos import ChatDao, MessageDao, ReactionDao
from .models import Chat, Message
from .types import (
    CreateChatData,
    CreateMessageData,
    ToggleMessageReactionData,
    UpdateMessageData,
)


logger = logging.getLogger(__name__)


class DirectMessageChatNotFound(Exception):
    pass


class DirectMessageNotParticipant(Exception):
    pass


class ChatServices:
    @staticmethod
    def get_chat(id: int) -> Optional[Chat]:
        try:
            chat = ChatDao.get_chat(id=id)
            return chat
        except Chat.DoesNotExist:
            raise ValidationError(f"Chat with the given id: {id}, does not exist.")

    @staticmethod
    def get_chat_all() -> QuerySet[Chat]:
        chats = ChatDao.get_chat_all()
        if chats is None or not chats.exists():
            raise ValidationError("No chats were found.")
        return chats

    @staticmethod
    def delete_chat(id: int) -> None:
        try:
            ChatDao.delete_chat(id=id)
        except Chat.DoesNotExist:
            raise ValidationError(f"Chat with the given id: {id}, does not exist.")

    @staticmethod
    def get_or_create_chat(data: CreateChatData):
        try:
            participant_ids = sorted(data.participant_ids)

            # Find chats containing ALL specified participants
            possible_chats = Chat.objects.all()
            for pid in participant_ids:
                possible_chats = possible_chats.filter(participants__id=pid)

            # Verify exact participant match (no extra participants)
            for chat in possible_chats:
                existing_ids = sorted(chat.participants.values_list("id", flat=True))
                if existing_ids == participant_ids and chat.is_group == data.is_group:
                    return chat, False  # Found existing chat

            # Check if any participant has disabled DMs before creating
            participants = User.objects.filter(id__in=participant_ids)
            for participant in participants:
                if not participant.allow_dms:
                    raise ValidationError("This user does not accept direct messages.")

            # Create new chat if none found
            chat = ChatDao.create_chat(create_chat_data=data)
            return chat, True

        except ValidationError:
            raise

    @staticmethod
    def add_user(chat_id: int, user_id: int):
        try:
            ChatDao.add_user(chat_id=chat_id, user_id=user_id)
            return f"User {user_id} successfully added to chat {chat_id}."
        except ValidationError as e:
            raise ValidationError(f"Failed to add user: {e}")

    @staticmethod
    def update_chat_participants(chat_id: int, new_participant_ids: list[int]) -> Chat:
        try:
            ChatDao.get_chat(chat_id)
            if len(new_participant_ids) < 2:
                raise ValidationError("Chat must have at least two participants.")

            updated_chat = ChatDao.update_chat_participants(
                chat_id=chat_id, new_participant_ids=new_participant_ids
            )
            return updated_chat

        except Chat.DoesNotExist:
            raise ValidationError(f"Chat with id {chat_id} does not exist.")

        except Exception as e:
            raise ValidationError(f"Failed: {str(e)}")

    @staticmethod
    def remove_user(chat_id: int, user_id: int) -> str:
        try:
            ChatDao.remove_user(chat_id=chat_id, user_id=user_id)
            return f"User {user_id} successfully removed from chat {chat_id}."
        except ValidationError as e:
            raise ValidationError(f"Failed to remove user: {e}")


class MessageServices:
    @staticmethod
    def create_message(create_message_data: CreateMessageData) -> Optional[Message]:
        try:
            message = MessageDao.create_message(create_message_data=create_message_data)

            return message
        except ValidationError:
            raise

    @staticmethod
    def create_direct_message(
        user: User,
        chat_id: int,
        content: str,
        image_content=None,
    ) -> Message:
        try:
            chat = ChatDao.get_chat(id=chat_id)
        except (Chat.DoesNotExist, ValueError, TypeError):
            raise DirectMessageChatNotFound("Chat not found")

        if not chat.participants.filter(id=user.id).exists():
            raise DirectMessageNotParticipant("You are not a participant in this chat.")

        message = MessageDao.create_message(
            create_message_data=CreateMessageData(
                user_id=user.id,
                chat_id=chat.id,
                content=content,
                image_content=image_content,
                sent_at=timezone.now(),
            )
        )

        chat.hidden_by.clear()
        participant_ids = list(chat.participants.values_list("id", flat=True))

        channel_layer = get_channel_layer()
        if channel_layer:
            for participant_id in participant_ids:
                try:
                    async_to_sync(channel_layer.group_send)(
                        f"user_{participant_id}",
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
                                user.profile_image.url if user.profile_image else None
                            ),
                        },
                    )
                except Exception as broadcast_error:
                    logger.error(
                        "Failed to broadcast direct message to user %s: %s",
                        participant_id,
                        broadcast_error,
                    )

        frontend_url = settings.FRONTEND_URL.rstrip("/")
        for participant_id in participant_ids:
            if participant_id == user.id:
                continue

            try:
                recipient = User.objects.get(id=participant_id)
                if not recipient.is_notification_enabled or not recipient.email:
                    continue

                next_url = (
                    f"/DirectMessagesPage?chat_id={chat.id}"
                    f"&recipient_id={recipient.id}"
                )
                login_url = f"{frontend_url}/LandingPage?" + urlencode(
                    {"mode": "login", "next": next_url}
                )

                sender_name = user.full_name or "Someone"
                recipient_name = recipient.full_name or ""
                safe_name = escape(sender_name)
                safe_recipient = escape(recipient_name)
                safe_content = escape(message.content or "")
                safe_url = escape(login_url, quote=True)

                email = Mail(
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to_emails=recipient.email,
                    subject=f"New message from {sender_name}",
                    plain_text_content=(
                        f"Hi {recipient_name},\n\n"
                        f"{sender_name} sent you a new message:\n\n"
                        f"{message.content or ''}\n\n"
                        f"Log in to Townhall to reply:\n{login_url}"
                    ),
                    html_content=(
                        f"<p>Hi {safe_recipient},</p>"
                        f"<p><strong>{safe_name}</strong> sent you a new message:</p>"
                        f"<blockquote>{safe_content}</blockquote>"
                        f'<p><a href="{safe_url}">Log in to Townhall and reply</a></p>'
                    ),
                )

                sendgrid = SendGridAPIClient(settings.SENDGRID_API_KEY)
                email_response = sendgrid.send(email)
                logger.info(
                    "DM notification email sent to %s. SendGrid status: %s",
                    recipient.email,
                    email_response.status_code,
                )
            except Exception as email_error:
                logger.error(
                    "Failed to send notification to user %s: %s",
                    participant_id,
                    email_error,
                )

        return message

    @staticmethod
    def get_message(id: int) -> typing.Optional[Message]:
        try:
            message = MessageDao.get_message(id=id)
            return message
        except Message.DoesNotExist:
            raise ValidationError(f"Message with the given id: {id}, does not exist.")

    @staticmethod
    def delete_message(id: int) -> None:
        try:
            MessageDao.delete_message(id=id)
        except Message.DoesNotExist:
            raise ValidationError(f"Message with the given id: {id}, does not exist.")

    @staticmethod
    def update_message(id: int, update_message_data: UpdateMessageData) -> None:
        try:
            MessageDao.update_message(id=id, update_message_data=update_message_data)
        except Message.DoesNotExist:
            raise ValidationError(f"Message with the given id: {id}, does not exist.")


class ReactionServices:
    @staticmethod
    def toggle_reaction_on_message(
        reaction_data: ToggleMessageReactionData,
    ) -> typing.Tuple[bool, str]:
        MessageServices.get_message(id=reaction_data.message_id)
        PostReactionServices._validate_user_exists(reaction_data.user_id)
        PostReactionServices._validate_reaction_type(reaction_data.reaction_type)
        return PostReactionServices._toggle_reaction(
            reaction_data.reaction_type,
            lambda: ReactionDao.get_reaction(
                message_id=reaction_data.message_id,
                user_id=reaction_data.user_id,
                reaction_type=reaction_data.reaction_type,
            ),
            lambda: ReactionDao.create_reaction(reaction_data),
            ReactionDao.delete_reaction,
        )
