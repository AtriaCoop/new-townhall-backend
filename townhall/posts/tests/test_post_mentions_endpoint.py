from django.test import TestCase
from rest_framework.test import APIClient

from mentions.models import Mention
from posts.models import Post
from users.models import Tag, User


class PostMentionUpdateEndpointTests(TestCase):
    def setUp(self):
        self.author = User.objects.create(email="author@example.com")
        self.first_user = User.objects.create(
            email="first-mentioned@example.com", full_name="First User"
        )
        self.second_user = User.objects.create(
            email="second-mentioned@example.com", full_name="Second User"
        )
        self.third_user = User.objects.create(
            email="third-mentioned@example.com", full_name="Third User"
        )
        self.post = Post.objects.create(user=self.author, content="Original post")
        self.tag = Tag.objects.create(name="existing-tag")
        self.post.tags.add(self.tag)
        self.client = APIClient()
        self.client.force_authenticate(user=self.author)

    def test_patch_replaces_mentions_and_get_returns_current_mentions(self):
        Mention.objects.create(post=self.post, mentioned_user=self.first_user)
        self.post.has_mentions = True
        self.post.save(update_fields=["has_mentions"])

        response = self.client.patch(
            f"/post/{self.post.id}/",
            {"mentioned_user_ids": [self.second_user.id, self.third_user.id]},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.post.tags.filter(pk=self.tag.pk).exists())
        self.assertSetEqual(
            set(
                Mention.objects.filter(post=self.post).values_list(
                    "mentioned_user_id", flat=True
                )
            ),
            {self.second_user.id, self.third_user.id},
        )

        response = self.client.get(f"/post/{self.post.id}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {
                (mentioned_user["id"], mentioned_user["full_name"])
                for mentioned_user in response.data["post"]["mentioned_users"]
            },
            {
                (self.second_user.id, "Second User"),
                (self.third_user.id, "Third User"),
            },
        )

    def test_patch_with_empty_list_clears_mentions(self):
        Mention.objects.create(post=self.post, mentioned_user=self.first_user)
        self.post.has_mentions = True
        self.post.save(update_fields=["has_mentions"])

        response = self.client.patch(
            f"/post/{self.post.id}/", {"mentioned_user_ids": []}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Mention.objects.filter(post=self.post).exists())

    def test_patch_without_mentioned_user_ids_clears_existing_mentions(self):
        mention = Mention.objects.create(post=self.post, mentioned_user=self.first_user)
        self.post.has_mentions = True
        self.post.save(update_fields=["has_mentions"])

        response = self.client.patch(
            f"/post/{self.post.id}/", {"content": "Edited text"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Mention.objects.filter(post=self.post).exists())
        self.assertFalse(Mention.objects.filter(pk=mention.pk).exists())

    def test_patch_without_mentioned_user_ids_keeps_post_without_mentions(self):
        self.assertFalse(Mention.objects.filter(post=self.post).exists())

        response = self.client.patch(
            f"/post/{self.post.id}/", {"content": "Edited text"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Mention.objects.filter(post=self.post).exists())

    def test_non_owner_cannot_update_mentions(self):
        other_user = User.objects.create(email="other@example.com")
        self.client.force_authenticate(user=other_user)

        response = self.client.patch(
            f"/post/{self.post.id}/",
            {"mentioned_user_ids": [self.second_user.id]},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Mention.objects.filter(post=self.post).exists())
