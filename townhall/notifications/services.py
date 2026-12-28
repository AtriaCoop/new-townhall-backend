import typing
import logging

from django.conf import settings
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

from .models import Notification
from .types import CreateNotificationData
from .daos import NotificationDao


logger = logging.getLogger(__name__)


class NotificationServices:
    @staticmethod
    def get_notifications(user_id: int, limit: int = 30) -> typing.List[Notification]:
        return NotificationDao.get_notifications(user_id, limit)

    @staticmethod
    def get_unread_count(user_id: int) -> int:
        return NotificationDao.get_unread_count(user_id)

    @staticmethod
    def mark_all_read(user_id: int) -> int:
        return NotificationDao.mark_all_read(user_id)

    @staticmethod
    def mark_read(notification_id: int, user_id: int) -> bool:
        return NotificationDao.mark_read(notification_id, user_id)

    @staticmethod
    def create_and_push(data: CreateNotificationData) -> typing.Optional[Notification]:
        """
        Create a notification in the database and push it
        to the recipient's WebSocket channel in real time.

        Returns None if the actor is the same as the recipient.
        """
        if data.actor_id is not None and data.actor_id == data.recipient_id:
            return None

        notification = NotificationDao.create_notification(data)

        actor_obj = None
        if notification.actor:
            actor_obj = {
                "id": notification.actor_id,
                "full_name": notification.actor.full_name or "",
                "profile_image": (
                    notification.actor.profile_image.url
                    if notification.actor.profile_image
                    else ""
                ),
            }

        payload = {
            "id": notification.id,
            "notification_type": notification.notification_type,
            "actor": actor_obj,
            "target_id": notification.target_id,
            "detail": notification.detail,
            "is_read": False,
            "created_at": str(notification.created_at),
        }

        channel_layer = get_channel_layer()
        if channel_layer:
            async_to_sync(channel_layer.group_send)(
                f"user_{data.recipient_id}",
                {
                    "type": "notification_push",
                    "notification": payload,
                },
            )

        return notification

    @staticmethod
    def create_chat_message_notifications(message) -> None:
        """Notify the author of the replied-to message."""
        reply_to = message.reply_to
        if reply_to is None:
            return
        if reply_to.chat_id != message.chat_id:
            logger.warning(
                "Skipping reply notification for message %s: reply target is in "
                "another chat",
                message.id,
            )
            return

        NotificationServices._notify_reply_author(
            chat=message.chat,
            sender=message.user,
            recipient=reply_to.user,
            content=message.content,
            has_image=bool(message.image_content),
        )

    @staticmethod
    def create_group_message_notifications(message) -> None:
        """Notify the author of the replied-to group message."""
        reply_to = message.reply_to
        if reply_to is None:
            return
        if reply_to.group_name != message.group_name:
            logger.warning(
                "Skipping reply notification for group message %s: reply target "
                "is in another group",
                message.id,
            )
            return

        from chats.models import Chat

        matching_chats = list(
            Chat.objects.filter(name=message.group_name, is_group=True)[:2]
        )
        if len(matching_chats) != 1:
            logger.warning(
                "Skipping group message notification for group %r: expected one "
                "matching group chat, found %s",
                message.group_name,
                len(matching_chats),
            )
            return

        NotificationServices._notify_reply_author(
            chat=matching_chats[0],
            sender=message.user,
            recipient=reply_to.user,
            content=message.content,
            has_image=bool(message.image),
        )

    @staticmethod
    def _notify_reply_author(
        chat, sender, recipient, content: str, has_image: bool
    ) -> None:
        if sender.id == recipient.id:
            return

        participant_ids = set(chat.participants.values_list("id", flat=True))
        if sender.id not in participant_ids:
            logger.warning(
                "Skipping chat message notification for nonparticipant user %s "
                "in chat %s",
                sender.id,
                chat.id,
            )
            return
        if recipient.id not in participant_ids:
            logger.warning(
                "Skipping reply notification for nonparticipant recipient %s "
                "in chat %s",
                recipient.id,
                chat.id,
            )
            return

        message_detail = content[:255] or ("Sent an image" if has_image else "")
        try:
            NotificationServices.create_and_push(
                CreateNotificationData(
                    recipient_id=recipient.id,
                    actor_id=sender.id,
                    notification_type="message",
                    target_id=chat.id,
                    detail=message_detail,
                )
            )
        except Exception:
            logger.exception(
                "Failed to create chat message notification for user %s",
                recipient.id,
            )

        if recipient.receive_emails:
            try:
                NotificationServices._send_chat_message_email(
                    recipient, sender, chat, message_detail
                )
            except Exception:
                logger.exception(
                    "Failed to send chat message email to user %s", recipient.id
                )

    @staticmethod
    def _send_chat_message_email(recipient, sender, chat, message_detail: str) -> None:
        if not settings.SENDGRID_API_KEY:
            logger.warning(
                "Skipping chat message email for user %s: SENDGRID_API_KEY is unset",
                recipient.id,
            )
            return

        sender_name = sender.full_name or sender.email
        email = Mail(
            from_email=settings.DEFAULT_FROM_EMAIL,
            to_emails=recipient.email,
            subject=f"New message from {sender_name}",
            plain_text_content=(
                f"{sender_name} sent you a message in {chat.name}:\n\n"
                f"{message_detail}\n\n"
                "Open Townhall to reply."
            ),
        )
        SendGridAPIClient(settings.SENDGRID_API_KEY).send(email)
