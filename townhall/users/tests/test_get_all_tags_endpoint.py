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

    def login(self, is_staff=False):
        user = User.objects.create_user(
            email="user@example.com", password="pw", is_staff=is_staff
        )
        self.client.force_authenticate(user=user)

    def assert_cannot_change_tag(self):
        url = f"/tags/{self.tag1.id}/"
        responses = {
            "PUT": self.client.put(url, {"name": "renamed"}),
            "PATCH": self.client.patch(url, {"name": "renamed"}),
            "DELETE": self.client.delete(url),
        }

        for method, response in responses.items():
            with self.subTest(method=method):
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.assertTrue(Tag.objects.filter(id=self.tag1.id, name="tag1").exists())

    def test_logged_out_user_cannot_create_or_change_tags(self):
        response = self.client.post("/tags/", {"name": "new-tag"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Tag.objects.count(), 3)
        self.assert_cannot_change_tag()

    def test_logged_in_user_can_create_tag(self):
        """Test that the name is normalized, like tags on posts"""
        self.login()
        response = self.client.post("/tags/", {"name": " New-Tag "})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], "new-tag")
        self.assertTrue(Tag.objects.filter(name="new-tag").exists())

    def test_create_existing_tag_returns_it(self):
        self.login()
        for name in ["tag1", "TAG1"]:
            with self.subTest(name=name):
                response = self.client.post("/tags/", {"name": name})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data["id"], self.tag1.id)
        self.assertEqual(Tag.objects.count(), 3)

    def test_create_tag_with_invalid_name(self):
        self.login()
        for name in ["", "a", "C++", "x" * 51]:
            with self.subTest(name=name):
                response = self.client.post("/tags/", {"name": name})
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Tag.objects.count(), 3)

    def test_logged_in_user_cannot_change_tags(self):
        self.login()
        self.assert_cannot_change_tag()

    def test_staff_can_rename_tag(self):
        self.login(is_staff=True)
        url = f"/tags/{self.tag1.id}/"
        for method, name in [("put", "Renamed"), ("patch", "Renamed-Again")]:
            with self.subTest(method=method):
                response = getattr(self.client, method)(url, {"name": name})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.tag1.refresh_from_db()
                self.assertEqual(self.tag1.name, name.lower())

    def test_staff_cannot_rename_tag_to_existing_name(self):
        self.login(is_staff=True)
        response = self.client.patch(f"/tags/{self.tag1.id}/", {"name": "TAG2"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.tag1.refresh_from_db()
        self.assertEqual(self.tag1.name, "tag1")

    def test_staff_can_delete_tag(self):
        self.login(is_staff=True)
        response = self.client.delete(f"/tags/{self.tag1.id}/")
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Tag.objects.filter(id=self.tag1.id).exists())
