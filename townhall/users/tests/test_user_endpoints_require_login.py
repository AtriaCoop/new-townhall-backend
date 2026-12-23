from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from users.models import User


class TestUserEndpointsRequireLogin(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email="alice@example.com", password="pw", full_name="Alice"
        )
        self.urls = [
            "/users/",
            "/user/",
            f"/user/{self.user.id}/",
            "/user/mention/?query=Alice",
        ]

    def test_logged_out_requests_are_rejected(self):
        for url in self.urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
                self.assertNotContains(
                    response, self.user.email, status_code=response.status_code
                )

    def test_logged_in_requests_work(self):
        self.client.force_authenticate(user=self.user)
        for url in self.urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, self.user.email)
