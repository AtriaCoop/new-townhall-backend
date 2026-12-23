from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status
from users.models import Tag, User


class TagViewSetTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tag1 = Tag.objects.create(name="tag1")
        self.tag2 = Tag.objects.create(name="tag2")
        self.tag3 = Tag.objects.create(name="tag3")

    def test_get_all_tags(self):
        """Test retrieving all tags"""
        response = self.client.get("/tags/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 3)

    def test_get_all_tags_returns_correct_data(self):
        """Test that all tags are returned with correct data"""
        response = self.client.get("/tags/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        tag_names = [tag["name"] for tag in response.data]
        self.assertIn("tag1", tag_names)
        self.assertIn("tag2", tag_names)
        self.assertIn("tag3", tag_names)

    def test_get_all_tags_empty(self):
        """Test retrieving all tags when none exist"""
        Tag.objects.all().delete()
        response = self.client.get("/tags/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 0)

    def test_get_single_tag(self):
        """Test retrieving a single tag by ID"""
        response = self.client.get(f"/tags/{self.tag1.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "tag1")

    def assert_tags_are_read_only(self):
        detail_url = f"/tags/{self.tag1.id}/"
        data = {"name": "new_tag"}
        responses = {
            "POST": self.client.post("/tags/", data),
            "PUT": self.client.put(detail_url, data),
            "PATCH": self.client.patch(detail_url, data),
            "DELETE": self.client.delete(detail_url),
        }

        for method, response in responses.items():
            with self.subTest(method=method):
                self.assertEqual(
                    response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED
                )

        tag_names = set(Tag.objects.values_list("name", flat=True))
        self.assertEqual(tag_names, {"tag1", "tag2", "tag3"})

    def test_tags_are_read_only_when_logged_out(self):
        """Test that logged-out requests can't create, update, or delete tags"""
        self.assert_tags_are_read_only()

    def test_tags_are_read_only_when_logged_in(self):
        """Test that logged-in requests can't create, update, or delete tags"""
        user = User.objects.create_user(email="user@example.com", password="pw")
        self.client.force_authenticate(user=user)
        self.assert_tags_are_read_only()
