from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from chats.models import Chat, GroupMessage, Message
from notifications.models import Notification
from notifications.services import NotificationServices
from users.models import User


class TestChatMessageNotifications(TestCase):
    def setUp(self):
        self.sender = User.objects.create_user(
            email="sender@example.com",
            password="password",
            full_name="Sender",
        )
        self.email_recipient = User.objects.create_user(
            email="recipient@example.com",
            password="password",
            full_name="Recipient",
            receive_emails=True,
        )
        self.opted_out_recipient = User.objects.create_user(
            email="opted-out@example.com",
            password="password",
            full_name="Opted Out",
            receive_emails=False,
        )
        self.chat = Chat.objects.create(name="Project chat", is_group=True)
        self.chat.participants.add(
            self.sender, self.email_recipient, self.opted_out_recipient
        )
        self.message = Message.objects.create(
            user=self.sender,
            chat=self.chat,
            content="Original message",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.email_recipient)

    @patch("notifications.services.SendGridAPIClient")
    @patch("notifications.services.get_channel_layer")
    @patch("notifications.services.async_to_sync", side_effect=lambda method: method)
    @override_settings(SENDGRID_API_KEY="test-key")
    def test_reply_notifies_only_original_author_and_respects_email_preference(
        self, _mock_async_to_sync, mock_get_channel_layer, mock_sendgrid
    ):
        reply = Message.objects.create(
            user=self.email_recipient,
            chat=self.chat,
            reply_to=self.message,
            content="This is a reply",
        )

        NotificationServices.create_chat_message_notifications(reply)

        notifications = Notification.objects.filter(notification_type="message")
        self.assertEqual(
            list(notifications.values_list("recipient_id", flat=True)),
            [self.sender.id],
        )
        self.assertEqual(notifications.get().target_id, self.chat.id)
        self.assertEqual(mock_get_channel_layer.return_value.group_send.call_count, 1)
        self.assertEqual(mock_sendgrid.call_count, 1)
        mock_sendgrid.return_value.send.assert_called_once()

    @patch("notifications.services.SendGridAPIClient")
    @patch("notifications.services.get_channel_layer")
    @override_settings(SENDGRID_API_KEY="test-key")
    def test_message_without_reply_does_not_notify(
        self, mock_get_channel_layer, mock_sendgrid
    ):
        NotificationServices.create_chat_message_notifications(self.message)

        self.assertFalse(
            Notification.objects.filter(notification_type="message").exists()
        )
        mock_get_channel_layer.assert_not_called()
        mock_sendgrid.assert_not_called()

    @patch("notifications.services.SendGridAPIClient")
    @patch("notifications.services.get_channel_layer")
    @override_settings(SENDGRID_API_KEY="test-key")
    def test_reply_to_own_message_does_not_notify_self(
        self, mock_get_channel_layer, mock_sendgrid
    ):
        reply = Message.objects.create(
            user=self.sender,
            chat=self.chat,
            reply_to=self.message,
            content="A self-reply",
        )

        NotificationServices.create_chat_message_notifications(reply)

        self.assertFalse(
            Notification.objects.filter(notification_type="message").exists()
        )
        mock_get_channel_layer.assert_not_called()
        mock_sendgrid.assert_not_called()

    @patch("chats.views._notify_chat_message_recipients")
    @patch("chats.views.get_channel_layer")
    @patch("chats.views.async_to_sync", side_effect=lambda method: method)
    def test_direct_message_endpoint_persists_reply_reference(
        self, _mock_async_to_sync, mock_get_channel_layer, mock_notify
    ):
        original = Message.objects.create(
            user=self.sender,
            chat=self.chat,
            content="Reply to this",
        )

        response = self.client.post(
            "/chats/send/",
            {
                "chat_id": self.chat.id,
                "content": "Direct route reply",
                "reply_to_message_id": original.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["data"]["reply_to_message_id"], original.id)
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args.args[0].reply_to_id, original.id)
        self.assertEqual(mock_get_channel_layer.return_value.group_send.call_count, 3)

    @patch("chats.views._notify_chat_message_recipients")
    def test_message_endpoint_persists_reply_reference(self, mock_notify):
        original = Message.objects.create(
            user=self.sender,
            chat=self.chat,
            content="Reply to this",
        )

        response = self.client.post(
            "/chats/messages/",
            {
                "chat_id": self.chat.id,
                "content": "Message endpoint reply",
                "reply_to_message_id": original.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["data"]["reply_to_message_id"], original.id)
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args.args[0].reply_to_id, original.id)

    def test_message_endpoint_rejects_reply_target_from_another_chat(self):
        other_chat = Chat.objects.create(name="Other chat")
        other_chat.participants.add(self.sender, self.email_recipient)
        original = Message.objects.create(
            user=self.sender,
            chat=other_chat,
            content="Not in this chat",
        )

        response = self.client.post(
            "/chats/messages/",
            {
                "chat_id": self.chat.id,
                "content": "Invalid reply",
                "reply_to_message_id": original.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            Message.objects.filter(content="Invalid reply", chat=self.chat).exists()
        )

    @patch("chats.views._notify_group_message_recipients")
    def test_group_message_endpoint_persists_reply_reference(self, mock_notify):
        original = GroupMessage.objects.create(
            user=self.sender,
            group_name=self.chat.name,
            content="Reply to this group message",
        )

        response = self.client.post(
            "/groups/messages/",
            {
                "group_name": self.chat.name,
                "content": "Group reply",
                "reply_to_group_message_id": original.id,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["data"]["reply_to_group_message_id"],
            original.id,
        )
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args.args[0].reply_to_id, original.id)

    @patch("notifications.services.SendGridAPIClient")
    @patch("notifications.services.get_channel_layer")
    @patch("notifications.services.async_to_sync", side_effect=lambda method: method)
    @override_settings(SENDGRID_API_KEY="test-key")
    def test_group_reply_notifies_only_original_author(
        self, _mock_async_to_sync, mock_get_channel_layer, mock_sendgrid
    ):
        original = GroupMessage.objects.create(
            user=self.sender,
            group_name=self.chat.name,
            content="Original group message",
        )
        reply = GroupMessage.objects.create(
            user=self.email_recipient,
            group_name=self.chat.name,
            reply_to=original,
            content="Reply in group",
        )

        NotificationServices.create_group_message_notifications(reply)

        notifications = Notification.objects.filter(notification_type="message")
        self.assertEqual(
            list(notifications.values_list("recipient_id", flat=True)),
            [self.sender.id],
        )
        self.assertEqual(mock_get_channel_layer.return_value.group_send.call_count, 1)
        self.assertEqual(mock_sendgrid.call_count, 1)

    def test_group_reply_skips_ambiguous_chat_name(self):
        Chat.objects.create(name=self.chat.name, is_group=True)
        original = GroupMessage.objects.create(
            user=self.sender,
            group_name=self.chat.name,
            content="Original group message",
        )
        reply = GroupMessage.objects.create(
            user=self.email_recipient,
            group_name=self.chat.name,
            reply_to=original,
            content="Reply in ambiguous group",
        )

        NotificationServices.create_group_message_notifications(reply)

        self.assertFalse(
            Notification.objects.filter(notification_type="message").exists()
        )

    def test_group_reply_from_nonparticipant_does_not_notify(self):
        nonparticipant = User.objects.create_user(
            email="nonparticipant@example.com",
            password="password",
        )
        original = GroupMessage.objects.create(
            user=self.sender,
            group_name=self.chat.name,
            content="Original group message",
        )
        reply = GroupMessage.objects.create(
            user=nonparticipant,
            group_name=self.chat.name,
            reply_to=original,
            content="Untrusted reply",
        )

        NotificationServices.create_group_message_notifications(reply)

        self.assertFalse(
            Notification.objects.filter(notification_type="message").exists()
        )
