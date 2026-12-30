from django.test import TestCase
from rest_framework.test import APIClient
from django.core.management import call_command
from users.models import User, Tag
from rest_framework import status
from django.contrib.auth.hashers import make_password


class TestTagEndpoint(TestCase):
    def setUp(self):
        self.client = APIClient()

        call_command("loaddata", "fixtures/user_fixture.json", verbosity=0)

        bob = User.objects.get(pk=1)
        bob.password = make_password("987password")
        bob.save()

        self.client.login(username=bob.email, password="987password")

        self.url = "/user/tag/"

    def test_create_tag_success(self):
        valid_data = {"name": "python"}

        response = self.client.post(self.url, valid_data, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Tag Gotten or Created Successfully"
        assert response.data["data"]["id"] == 1
        assert response.data["data"]["name"] == "python"

    def test_create_existing_tag_success(self):
        Tag.objects.create(name="python")

        valid_data = {"name": "python"}

        response = self.client.post(self.url, valid_data, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Tag Gotten or Created Successfully"
        assert response.data["data"]["name"] == "python"

        # Ensure an existing tag was returned rather than duplicated.
        assert Tag.objects.filter(name="python").count() == 1

    def test_create_tag_without_authentication(self):
        self.client.logout()

        valid_data = {"name": "python"}

        response = self.client.post(self.url, valid_data, format="json")

        assert response.status_code in [
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        ]

        # Ensure the unauthenticated request did not create a tag.
        assert not Tag.objects.filter(name="python").exists()
