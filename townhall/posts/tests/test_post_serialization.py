from django.test import TestCase
from django.core.management import call_command

from posts.serializers import (
    PostSerializer,
)

from posts.models import Post
from mentions.models import Mention
from users.models import User


class TestPostSerialization(TestCase):
    def setUp(self):
        call_command("loaddata", "fixtures/user_fixture.json", verbosity=0)
        call_command("loaddata", "fixtures/post_fixture.json", verbosity=0)
        call_command("loaddata", "fixtures/comment_fixture.json", verbosity=0)

    def test_post_serializer_censors_content(self):
        post = Post.objects.create(content="you BITCH!", anonymous=False, user=None)

        serializer = PostSerializer(post, context={"request": None})
        data = serializer.data

        self.assertEqual(
            data["content"],
            "you *****!",
        )

    def test_post_serializer_censors_list(self):
        posts = [
            Post.objects.create(content="shit happens", anonymous=False, user=None)
        ]

        serializer = PostSerializer(posts, many=True, context={"request": None})
        data = serializer.data

        self.assertEqual(data[0]["content"], "**** happens")

    def test_post_serializer_includes_mentioned_users(self):
        post = Post.objects.create(content="Hello there", anonymous=False, user=None)
        mentioned_users = [
            User.objects.create(email="mentioned-one@example.com"),
            User.objects.create(email="mentioned-two@example.com"),
        ]
        for user in mentioned_users:
            Mention.objects.create(post=post, mentioned_user=user)

        serializer = PostSerializer(post, context={"request": None})

        self.assertEqual(
            serializer.data["mentioned_users"],
            [
                {
                    "id": user.id,
                    "full_name": user.full_name,
                }
                for user in mentioned_users
            ],
        )

    def test_post_serializer_returns_empty_list_without_mentions(self):
        post = Post.objects.create(content="No mentions", anonymous=False, user=None)

        serializer = PostSerializer(post, context={"request": None})

        self.assertEqual(serializer.data["mentioned_users"], [])
