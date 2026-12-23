from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from chats.models import Chat
from townhall.routing import websocket_urlpatterns
from users.models import User


@override_settings(
    CHANNEL_LAYERS={
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
    }
)
class TestWebsocketAccess(TestCase):
    def setUp(self):
        self.alice, self.bob, self.outsider = [
            User.objects.create_user(
                email=f"{name}@example.com", password="pw", full_name=name
            )
            for name in ["alice", "bob", "outsider"]
        ]
        self.chat = Chat.objects.create(name="chat")
        self.chat.participants.add(self.alice, self.bob)
        self.chat_url = f"/ws/chats/{self.chat.id}/"
        self.user_url = f"/ws/users/{self.alice.id}/"
        self.group_url = "/ws/groups/group/"

    def get_ticket(self, user):
        client = APIClient()
        client.force_login(user)
        return client.post("/chats/ws-ticket/").data["ticket"]

    def open_socket(self, url, ticket=None):
        if ticket is not None:
            url = f"{url}?ticket={ticket}"
        return WebsocketCommunicator(URLRouter(websocket_urlpatterns), url)

    def can_connect(self, url, ticket=None):
        async def connect():
            socket = self.open_socket(url, ticket)
            connected, _ = await socket.connect()
            await socket.disconnect()
            return connected

        return async_to_sync(connect)()

    def test_connection_requires_valid_ticket(self):
        for url in [self.chat_url, self.user_url, self.group_url]:
            for ticket in [None, "", "invalid"]:
                with self.subTest(url=url, ticket=ticket):
                    self.assertFalse(self.can_connect(url, ticket))

    def test_expired_ticket_is_rejected(self):
        ticket = self.get_ticket(self.alice)

        with patch("chats.ws_tickets.TICKET_MAX_AGE_SECONDS", -1):
            self.assertFalse(self.can_connect(self.user_url, ticket))

    def test_outsider_cannot_connect(self):
        ticket = self.get_ticket(self.outsider)

        for url in [self.chat_url, self.user_url, "/ws/chats/99999/"]:
            with self.subTest(url=url):
                self.assertFalse(self.can_connect(url, ticket))

    def test_allowed_users_can_connect(self):
        ticket = self.get_ticket(self.alice)

        for url in [self.chat_url, self.user_url, self.group_url]:
            with self.subTest(url=url):
                self.assertTrue(self.can_connect(url, ticket))

    def test_message_sender_is_the_connected_user(self):
        alice_ticket = self.get_ticket(self.alice)
        bob_ticket = self.get_ticket(self.bob)

        async def send_as_bob(url):
            alice_socket = self.open_socket(url, alice_ticket)
            bob_socket = self.open_socket(url, bob_ticket)
            await alice_socket.connect()
            await bob_socket.connect()
            await bob_socket.send_json_to({"message": "hi", "sender": self.alice.id})
            received = await alice_socket.receive_json_from()
            await alice_socket.disconnect()
            await bob_socket.disconnect()
            return received

        for url in [self.chat_url, self.group_url]:
            with self.subTest(url=url):
                received = async_to_sync(send_as_bob)(url)

                self.assertEqual(received["message"], "hi")
                self.assertEqual(received["sender_id"], self.bob.id)
                self.assertEqual(received["full_name"], "bob")
