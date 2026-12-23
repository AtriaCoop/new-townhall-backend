from django.test import TestCase
from rest_framework.test import APIClient
from django.core.management import call_command
from users.models import User
from rest_framework import status
from django.contrib.auth.hashers import make_password


class TestReportEndpoint(TestCase):
    def setUp(self):
        self.client = APIClient()

        call_command("loaddata", "fixtures/user_fixture.json", verbosity=0)

        bob = User.objects.get(pk=1)
        bob.password = make_password("987password")
        bob.save()

        self.client.login(username=bob.email, password="987password")

    def test_create_report_success(self):
        url = "/user/tag/"
        valid_data = {"name": "python"}

        response = self.client.post(url, valid_data, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Tag Gotten or Created Successfully"
        assert response.data["data"]["id"] == 1
        assert response.data["data"]["name"] == "python"
