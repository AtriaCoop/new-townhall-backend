import re
from unittest.mock import patch

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from chats.models import Chat, GroupMessage, Message
from chats.urls import urlpatterns
from users.models import User


@patch("chats.views.get_channel_layer", return_value=None)
class TestChatAccess(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.alice, self.bob, self.outsider = [
            User.objects.create_user(
                email=f"{name}@example.com", password="pw", full_name=name
            )
            for name in ["alice", "bob", "outsider"]
        ]
        self.chat = Chat.objects.create(name="chat")
        self.chat.participants.add(self.alice, self.bob)
        self.message = Message.objects.create(
            user=self.alice, chat=self.chat, content="original"
        )
        self.group_message = GroupMessage.objects.create(
            user=self.alice, group_name="group", content="original"
        )
        self.message_url = f"/chats/messages/{self.message.id}/"
        self.group_message_url = f"/groups/messages/{self.group_message.id}/"

    def assert_status(self, expected, requests):
        for method, url, data in requests:
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url, data, format="json")
                self.assertEqual(response.status_code, expected)

    def assert_messages_unchanged(self):
        for message in [self.message, self.group_message]:
            message.refresh_from_db()
            self.assertEqual(message.content, "original")

    def test_every_endpoint_requires_login(self, _mock_layer):
        requests = [
            (method, "/" + re.sub(r"<[^>]+>", "1", str(route.pattern)), {})
            for route in urlpatterns
            for method in route.callback.actions
            if method != "head"
        ]
        self.assertGreater(len(requests), 0)

        self.assert_status(status.HTTP_401_UNAUTHORIZED, requests)

    def test_outsider_cannot_access_chat(self, _mock_layer):
        self.client.force_login(self.outsider)
        chat_url = f"/chats/{self.chat.id}/"
        chat_id = self.chat.id

        self.assert_status(
            status.HTTP_403_FORBIDDEN,
            [
                ("get", f"/chats/?user_id={self.alice.id}", None),
                ("get", chat_url, None),
                ("get", f"{chat_url}messages/", None),
                ("post", f"{chat_url}read/", {}),
                ("post", "/chats/send/", {"chat_id": chat_id, "content": "hi"}),
                ("post", "/chats/messages/", {"chat_id": chat_id, "content": "hi"}),
                (
                    "patch",
                    chat_url,
                    {"participant_ids": [self.outsider.id, self.bob.id]},
                ),
                ("delete", chat_url, None),
                ("patch", f"{self.message_url}status/", {"status": 3}),
                ("patch", f"{self.message_url}reaction/", {"reaction_type": "love"}),
                ("patch", self.message_url, {"content": "changed"}),
                ("delete", self.message_url, None),
                ("patch", self.group_message_url, {"content": "changed"}),
                ("delete", self.group_message_url, None),
            ],
        )

        self.assert_messages_unchanged()
        self.assertEqual(Message.objects.count(), 1)
        self.assertCountEqual(self.chat.participants.all(), [self.alice, self.bob])

    def test_cannot_create_chat_between_other_users(self, _mock_layer):
        self.client.force_login(self.outsider)
        data = {"name": "chat", "participants": [self.alice.id, self.bob.id]}

        self.assert_status(status.HTTP_403_FORBIDDEN, [("post", "/chats/", data)])

    def test_participant_cannot_change_other_users_messages(self, _mock_layer):
        self.client.force_login(self.bob)

        self.assert_status(
            status.HTTP_403_FORBIDDEN,
            [
                ("patch", self.message_url, {"content": "changed"}),
                ("delete", self.message_url, None),
                ("patch", self.group_message_url, {"content": "changed"}),
                ("delete", self.group_message_url, None),
            ],
        )
        self.assert_messages_unchanged()

    def test_participant_can_use_chat(self, _mock_layer):
        self.client.force_login(self.bob)
        chat_url = f"/chats/{self.chat.id}/"

        self.assert_status(
            status.HTTP_200_OK,
            [
                ("get", f"/chats/?user_id={self.bob.id}", None),
                ("get", chat_url, None),
                ("get", f"{chat_url}messages/", None),
                ("get", "/chats/unread-counts/", None),
                ("post", f"{chat_url}read/", {}),
                ("post", "/chats/send/", {"chat_id": self.chat.id, "content": "hi"}),
                ("patch", f"{self.message_url}status/", {"status": 2}),
                ("patch", f"{self.message_url}reaction/", {"reaction_type": "love"}),
                ("get", "/groups/group/messages/", None),
                ("delete", chat_url, None),
            ],
        )

    def test_author_can_change_own_messages(self, _mock_layer):
        self.client.force_login(self.alice)

        self.assert_status(
            status.HTTP_200_OK,
            [
                ("patch", self.message_url, {"content": "changed"}),
                ("patch", self.group_message_url, {"content": "changed"}),
                ("delete", self.message_url, None),
                ("delete", self.group_message_url, None),
            ],
        )

    def test_member_can_leave_group(self, _mock_layer):
        self.chat.participants.add(self.outsider)
        self.client.force_login(self.outsider)
        data = {"participant_ids": [self.alice.id, self.bob.id]}

        self.assert_status(
            status.HTTP_200_OK, [("patch", f"/chats/{self.chat.id}/", data)]
        )
        self.assertCountEqual(self.chat.participants.all(), [self.alice, self.bob])
