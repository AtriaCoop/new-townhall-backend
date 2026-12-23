from django.urls import path
from .views import ChatViewSet, MessageViewSet

urlpatterns = [
    path(
        "chats/",
        ChatViewSet.as_view(
            {
                "get": "get_user_chats",
                "post": "create_chat_request",
            }
        ),
        name="chats",
    ),
    path(
        "chats/<int:id>/",
        ChatViewSet.as_view(
            {
                "get": "get_chat_request",
                "delete": "delete_chat_request",
                "patch": "update_chat_participants",
            }
        ),
        name="chats_id",
    ),
    path(
        "chats/<int:id>/messages/",
        ChatViewSet.as_view({"get": "get_chat_messages"}),
        name="chat_messages",
    ),
    path(
        "chats/send/",
        ChatViewSet.as_view({"post": "create_direct_message"}),
        name="create_direct_message",
    ),
    path(
        "chats/unread-counts/",
        ChatViewSet.as_view({"get": "get_unread_counts"}),
        name="unread_counts",
    ),
    path(
        "chats/ws-ticket/",
        ChatViewSet.as_view({"post": "create_ws_ticket"}),
        name="ws_ticket",
    ),
    path(
        "chats/<int:id>/read/",
        ChatViewSet.as_view({"post": "mark_chat_read"}),
        name="mark_chat_read",
    ),
    path(
        "groups/<str:group_name>/messages/",
        ChatViewSet.as_view({"get": "get_group_messages"}),
        name="group_messages",
    ),
    path(
        "groups/messages/",
        ChatViewSet.as_view({"post": "create_group_message"}),
        name="create_group_message",
    ),
    path(
        "groups/messages/<int:id>/",
        ChatViewSet.as_view(
            {
                "delete": "delete_group_message",
                "patch": "update_group_message",
            }
        ),
        name="group_message_detail",
    ),
    path(
        "chats/messages/",
        MessageViewSet.as_view(
            {
                "post": "create_message_request",
            }
        ),
        name="messages",
    ),
    path(
        "chats/messages/<int:id>/",
        MessageViewSet.as_view(
            {
                "delete": "delete_message_request",
                "patch": "update_message_request",
            }
        ),
        name="messages",
    ),
    path(
        "chats/messages/<int:id>/reaction/",
        MessageViewSet.as_view({"patch": "toggle_reaction_on_message"}),
        name="message_reaction",
    ),
    path(
        "chats/messages/<int:id>/status/",
        MessageViewSet.as_view({"patch": "update_status"}),
        name="message_status",
    ),
]
