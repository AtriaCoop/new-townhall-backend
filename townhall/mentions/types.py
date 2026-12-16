from dataclasses import dataclass
from typing import Optional


@dataclass
class CreateMentionData:
    post_id: int
    mentioned_user_ids: Optional[list[int]]
