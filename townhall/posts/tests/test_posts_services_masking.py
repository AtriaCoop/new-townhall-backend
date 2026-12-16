from django.test import SimpleTestCase
from unittest.mock import patch
from types import SimpleNamespace

from django.utils import timezone

from posts.services import PostServices
from posts.types import CreatePostData, UpdatePostData


class PostServicesMaskingTests(SimpleTestCase):
    @patch("posts.services.PostDao.get_all_posts")
    def test_get_all_posts(self, mock_get_all):
        mock_get_all.return_value = ([SimpleNamespace(content="shit happens")], 1)

        posts, total_pages = PostServices.get_all_posts()

        # Service returns RAW content now
        self.assertEqual(posts[0].content, "shit happens")
        self.assertEqual(total_pages, 1)

    @patch("posts.services.PostDao.get_post")
    def test_get_post(self, mock_get):
        mock_get.return_value = SimpleNamespace(content="you asshole")

        post = PostServices.get_post(1)

        # Service returns RAW content now
        self.assertEqual(post.content, "you asshole")

    @patch("posts.services.User.objects.get")
    @patch("posts.services.PostDao.create_post")
    def test_create_post(self, mock_create, mock_user_get):
        mock_create.return_value = SimpleNamespace(content="damn this bug")
        mock_user_get.return_value = SimpleNamespace(is_staff=False)

        post_data = CreatePostData(
            content="damn this bug", user_id=1, created_at=timezone.now(), pinned=False
        )

        post = PostServices.create_post(post_data)

        # Service now returns RAW content
        self.assertEqual(post.content, "damn this bug")

    @patch("posts.services.MentionServices.delete_all_mentions")
    @patch("posts.services.User.objects.get")
    @patch("posts.services.PostDao.update_post")
    @patch("posts.services.PostDao.get_has_mentions", return_value=False)
    def test_update_post(
        self, mock_get_has_mentions, mock_update, mock_user_get, mock_delete_mentions
    ):
        mock_update.return_value = SimpleNamespace(content="you BITCH!")
        mock_user_get.return_value = SimpleNamespace(is_staff=False)

        update_data = UpdatePostData(content="you BITCH!", user_id=1)

        post = PostServices.update_post(1, update_data)

        # Service returns RAW content now
        self.assertEqual(post.content, "you BITCH!")
