"""
Short-lived tickets that identify the user on a WebSocket connection.

In production the session cookie belongs to the frontend's domain, because API
requests go through its proxy. WebSockets connect to the backend directly, so
the browser doesn't send that cookie.
"""

from typing import Optional

from django.core import signing

TICKET_SALT = "chats.websocket"
TICKET_MAX_AGE_SECONDS = 60


def create_ticket(user_id: int) -> str:
    return signing.dumps(user_id, salt=TICKET_SALT)


def get_ticket_user_id(ticket: str) -> Optional[int]:
    try:
        return signing.loads(ticket, salt=TICKET_SALT, max_age=TICKET_MAX_AGE_SECONDS)
    except signing.BadSignature:
        return None
