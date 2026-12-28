from typing import List, Optional
from dataclasses import dataclass
from datetime import datetime


@dataclass
class CreateChatData:
    participant_ids: List[int]
    name: str
    is_group: bool = False


@dataclass
class CreateMessageData:
    user_id: int
    chat_id: int
    content: str
    image_content: Optional[str] = None
    reply_to_message_id: Optional[int] = None
    sent_at: Optional[datetime] = None


@dataclass
class UpdateMessageData:
    id: int
    user_id: Optional[int] = None
    chat_id: Optional[int] = None
    content: Optional[str] = None
    image_content: Optional[str] = None
    sent_at: Optional[datetime] = None
    status: Optional[int] = None


@dataclass
class ToggleMessageReactionData:
    user_id: int
    message_id: int
    reaction_type: str
