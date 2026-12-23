import json
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from asgiref.sync import sync_to_async
from django.utils import timezone

from .ws_tickets import get_ticket_user_id


class TicketConsumer(AsyncWebsocketConsumer):
    """Only accepts users who have a valid ticket and are allowed to join."""

    async def connect(self):
        self.room_group_name = self.get_room_group_name()

        query = parse_qs(self.scope["query_string"].decode())
        self.ticket_user_id = get_ticket_user_id(query.get("ticket", [""])[0])

        if self.ticket_user_id is None or not await self.can_join():
            await self.close()
            return

        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    def get_room_group_name(self) -> str:
        raise NotImplementedError

    async def can_join(self) -> bool:
        raise NotImplementedError


class ChatConsumer(TicketConsumer):
    def get_room_group_name(self):
        self.chat_id = int(self.scope["url_route"]["kwargs"]["chat_id"])
        return f"chat_{self.chat_id}"

    async def can_join(self):
        from .services import ChatServices

        return await database_sync_to_async(ChatServices.is_chat_participant)(
            self.chat_id, self.ticket_user_id
        )

    # Receive message from WebSocket (broadcast only — saved via REST API)
    async def receive(self, text_data):
        from users.models import User

        data = json.loads(text_data)
        message = data["message"]
        sender = self.ticket_user_id
        message_id = data.get("id")
        status = data.get("status")

        user = await sync_to_async(User.objects.get)(id=sender)

        # Broadcast to chat group
        await self.channel_layer.group_send(
            self.room_group_name,
            {
                "type": "chat_message",
                "id": message_id,
                "message": message,
                "sender_id": sender,
                "full_name": user.full_name,
                "organization": user.primary_organization,
                "profile_image": (
                    user.profile_image.url if user.profile_image else None
                ),
                "timestamp": str(timezone.now()),
                "status": status,
            },
        )

        # User-level DM notifications are broadcast from the REST view
        # (create_direct_message) using the channel layer, same as bell
        # notifications. This keeps ChatConsumer focused on chat-room events.

    # Receive message from group
    async def chat_message(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "id": event.get("id"),
                    "message": event["message"],
                    "sender_id": event["sender_id"],
                    "full_name": event["full_name"],
                    "organization": event["organization"],
                    "profile_image": event["profile_image"],
                    "timestamp": event.get("timestamp", ""),
                    "status": event.get("status"),
                }
            )
        )

    async def message_status(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "message_status",
                    "message_id": event["message_id"],
                    "status": event["status"],
                }
            )
        )


class UserConsumer(TicketConsumer):
    def get_room_group_name(self):
        self.user_id = int(self.scope["url_route"]["kwargs"]["user_id"])
        return f"user_{self.user_id}"

    async def can_join(self):
        return self.user_id == self.ticket_user_id

    async def user_message(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "dm",
                    "chat_id": event["chat_id"],
                    "message": event["message"],
                    "sender": event["sender"],
                    "full_name": event.get("full_name", ""),
                    "profile_image": event.get("profile_image"),
                }
            )
        )

    async def notification_push(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "notification",
                    "notification": event["notification"],
                }
            )
        )


class GroupConsumer(TicketConsumer):
    def get_room_group_name(self):
        self.group_name = self.scope["url_route"]["kwargs"]["group_name"]
        return f"group_{self.group_name}"

    async def can_join(self):
        # Groups don't have a member list, so any logged-in user can join
        return True

    # Receive message from WebSocket (broadcast only — saved via REST API)
    async def receive(self, text_data):
        from users.models import User

        data = json.loads(text_data)
        message = data["message"]
        sender = self.ticket_user_id

        user = await sync_to_async(User.objects.get)(id=sender)

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                "type": "group_message",
                "message": message,
                "sender_id": sender,
                "full_name": user.full_name,
                "organization": user.primary_organization,
                "profile_image": (
                    user.profile_image.url if user.profile_image else None
                ),
                "timestamp": str(timezone.now()),
            },
        )

    async def group_message(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "message": event["message"],
                    "sender_id": event["sender_id"],
                    "full_name": event["full_name"],
                    "organization": event["organization"],
                    "profile_image": event["profile_image"],
                    "timestamp": event.get("timestamp", ""),
                }
            )
        )
