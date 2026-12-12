from .types import CreateMentionData

from .models import Mention
from django.db import transaction


class MentionDao:
    @staticmethod
    def create_mentions(data: CreateMentionData):
        mentions = [
            Mention(post_id=data.post_id, mentioned_user_id=user_id)
            for user_id in (data.mentioned_user_ids or [])
        ]

        Mention.objects.bulk_create(mentions, ignore_conflicts=True)

    @staticmethod
    @transaction.atomic
    def set_mentions(data: CreateMentionData):
        Mention.objects.filter(post_id=data.post_id).exclude(
            mentioned_user_id__in=data.mentioned_user_ids
        ).delete()

        mentions = [
            Mention(post_id=data.post_id, mentioned_user_id=user_id)
            for user_id in set(data.mentioned_user_ids)
        ]
        Mention.objects.bulk_create(mentions, ignore_conflicts=True)

    @staticmethod
    def delete_all_mentions(post_id: int):
        Mention.objects.filter(post_id=post_id).delete()
