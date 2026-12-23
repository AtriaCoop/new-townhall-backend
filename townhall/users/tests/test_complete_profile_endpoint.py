import json

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from users.models import User


class TestCompleteProfileEndpoint(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(email="alice@example.com", password="pw")
        self.other_user = User.objects.create_user(
            email="bob@example.com", password="pw", full_name="Bob"
        )

    def complete_profile(self, user, prefix="user"):
        return self.client.post(
            f"/{prefix}/{user.id}/complete_profile/",
            {"full_name": "New Name", "title": "Volunteer"},
            format="multipart",
        )

    def assert_other_user_unchanged(self):
        self.other_user.refresh_from_db()
        self.assertEqual(self.other_user.full_name, "Bob")

    def test_sign_up_flow(self):
        """Sign up, log in, then complete the profile, like the frontend does"""
        credentials = {"email": "new@example.com", "password": "987password"}
        response = self.client.post("/users/user/", credentials, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        response = self.client.post(
            "/auth/login/", json.dumps(credentials), content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        new_user = User.objects.get(email="new@example.com")
        response = self.complete_profile(new_user)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        new_user.refresh_from_db()
        self.assertEqual(new_user.full_name, "New Name")
        # Still logged in as the same user
        self.assertEqual(self.client.session["_auth_user_id"], str(new_user.id))

    def test_logged_out_request_is_rejected(self):
        response = self.complete_profile(self.other_user)

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assert_other_user_unchanged()

    def test_other_users_profile_is_rejected(self):
        self.client.force_login(self.user)

        for prefix in ["user", "users"]:
            with self.subTest(prefix=prefix):
                response = self.complete_profile(self.other_user, prefix)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.id))
        self.assert_other_user_unchanged()
