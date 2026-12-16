from datetime import timedelta

from django.test import TestCase
from django.core.management import call_command
from unittest.mock import patch
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.test import APIClient
from django.utils import timezone
from chats.models import Chat, Message
from users.models import User

# Running all tests: python3 manage.py test
# Running only chat tests: python3 manage.py test chats.tests
# Running only this specific test file:
#   python3 manage.py test chats.tests.test_chat_endpoint


class TestChatEndpoint(TestCase):
    def setUp(self):
        self.client = APIClient()

        call_command("loaddata", "fixtures/chat_fixture.json", verbosity=0)
        call_command("loaddata", "fixtures/user_fixture.json", verbosity=0)
        call_command("loaddata", "fixtures/message_fixture.json", verbosity=0)

        chat = Chat.objects.get(pk=3)
        bob = User.objects.get(pk=1)
        jerome = User.objects.get(pk=2)
        chat.participants.add(bob, jerome)

        self.client.force_authenticate(user=bob)

    def test_get_chat_success(self):
        # Arrange
        url = "/chats/3/"

        # Act
        response = self.client.get(url, format="json")

        # Assert
        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Chat Retrieved Successfully"
        assert response.data["data"]["name"] == "Bob's Workers"
        assert response.data["data"]["created_at"] == "2024-01-01T12:00:00Z"
        assert response.data["data"]["id"] == 3
        assert response.data["data"]["participants"][0]["id"] == 1
        assert response.data["data"]["participants"][1]["id"] == 2

    def test_get_chat_fail_service_error(self):
        # Arrange
        url = "/chats/99999999/"

        # Act
        response = self.client.get(url, format="json")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        assert not response.data["success"]
        assert (
            response.data["message"]
            == "['Chat with the given id: 99999999, does not exist.']"
        )

    def test_get_chat_messages_success(self):
        Message.objects.filter(pk=3).update(sent_at=timezone.now() + timedelta(days=1))
        Message.objects.filter(pk=4).update(sent_at=timezone.now())

        response = self.client.get("/chats/3/messages/", format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [message["id"] for message in response.data["messages"]], [4, 3]
        )
        self.assertEqual(
            [message["content"] for message in response.data["messages"]],
            ["Another test", "Test message"],
        )
        self.assertTrue(
            all(message["chat_id"] == 3 for message in response.data["messages"])
        )

    def test_delete_chat_success(self):
        # Arrange
        url = "/chats/3/"

        # Act
        response = self.client.delete(url, format="json")

        # Assert
        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Chat hidden successfully"

        chat = Chat.objects.get(id=3)
        assert chat.hidden_by.filter(id=1).exists()

        """
        Maybe need this in the future if we delete the chat instead of hiding it
        try:
            Chat.objects.get(id=3)
            self.fail("Should have returned a Chat Does Not Exist Error")
        except Chat.DoesNotExist:
            pass
        """

    def test_delete_chat_fail_does_not_exist(self):
        # Arrange
        url = "/chats/99999999/"

        # Act
        response = self.client.delete(url, format="json")

        print(f"\nFAIL DELETE STATUS: {response.status_code}")
        print(f"FAIL DELETE RESPONSE DATA: {response.data}\n")

        # Assert
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not response.data["success"]
        assert response.data["message"] == "Chat not found"

    def test_create_chat_success(self):
        # Arrange
        url = "/chats/"
        new_user = User.objects.create(
            email="newuser@example.com", full_name="Tony Stark"
        )
        valid_data = {
            "name": "The Avengers",
            "participants": [1, new_user.id],
        }

        # Act
        response = self.client.post(url, valid_data, format="json")

        print(f"\nSTATUS CODE: {response.status_code}")
        print(f"RESPONSE DATA: {response.data}\n")

        # Assert
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["success"]
        assert response.data["message"] == "Chat Created Successfully"
        assert response.data["data"]["name"] == "The Avengers"
        assert response.data["data"]["created_at"] is not None
        assert response.data["data"]["id"] is not None
        assert response.data["data"]["participants"][0]["id"] == 1
        assert response.data["data"]["participants"][1]["id"] == new_user.id

    def test_create_chat_fail_invalid_data(self):
        # Arrange
        url = "/chats/"
        invalid_data = {
            "name": "The Avengers",
            # doesn't have participants
        }

        # Act
        response = self.client.post(url, invalid_data, format="json")

        # Assert
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not response.data["success"]

    @patch("chats.views.get_channel_layer", return_value=None)
    def test_create_direct_message_success(self, _mock_get_channel_layer):
        response = self.client.post(
            "/chats/send/",
            {"chat_id": 3, "content": "Direct message"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["success"])
        self.assertEqual(response.data["data"]["sender"], 1)
        self.assertEqual(response.data["data"]["full_name"], "Bob The Builder")
        self.assertEqual(response.data["data"]["content"], "Direct message")

        message = Message.objects.get(pk=response.data["data"]["id"])
        self.assertEqual(message.user_id, 1)
        self.assertEqual(message.chat_id, 3)
        self.assertEqual(message.content, "Direct message")

    def test_create_direct_message_rejects_invalid_chat_id(self):
        response = self.client.post(
            "/chats/send/",
            {"chat_id": "not-an-integer", "content": "Direct message"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(response.data["success"])
        self.assertEqual(response.data["error"], "chat_id must be a valid integer")

    @patch("chats.services.ChatServices.get_or_create_chat")
    def test_create_chat_fail_service_error(self, mock_create_chat):
        # Arrange
        mock_create_chat.side_effect = ValidationError("random message")
        url = "/chats/"
        valid_data = {
            "name": "The Avengers",
            "participants": [1, 2],
        }

        # Act
        response = self.client.post(url, valid_data, format="json")

        # Assert
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not response.data["success"]
        assert response.data["message"] == "['random message']"

    def test_update_chat_participants_success(self):
        # Arrange
        chat_id = 3
        url = f"/chats/{chat_id}/"
        updated_participants = {"participant_ids": [1, 2, 3]}

        # Act
        response = self.client.patch(url, updated_participants, format="json")

        # Assert
        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert response.data["message"] == "Chat participants updated successfully."
        participant_ids = [p["id"] for p in response.data["data"]["participants"]]
        assert sorted(participant_ids) == sorted(
            updated_participants["participant_ids"]
        )

    def test_update_chat_participants_fail_invalid_data(self):
        # Arrange
        chat_id = 3
        url = f"/chats/{chat_id}/"

        # Act
        response = self.client.patch(url, {"participant_ids": []}, format="json")

        # Assert
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not response.data["success"]
        assert "at least two participants" in response.data["message"].lower()

    def test_mark_chat_read_own_message(self):
        chat_id = 3
        message_id = 3  # user 1 (Bob) sent this message

        url = f"/chats/{chat_id}/read/"

        response = self.client.post(url, message_id, format="json")
        message = Message.objects.get(id=message_id)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert (
            message.status == Message.Status.DELIVERED
        )  # should not change since its your message

    def test_mark_chat_read_success(self):
        chat_id = 3
        message_id = 4

        url = f"/chats/{chat_id}/read/"

        response = self.client.post(url, message_id, format="json")
        message = Message.objects.get(id=message_id)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["success"]
        assert message.status == Message.Status.READ

    def test_mark_chat_read_fail_no_chat(self):
        chat_id = 9999  # assume this does not exist
        message_id = -1

        url = f"/chats/{chat_id}/read/"

        response = self.client.post(url, message_id, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not response.data["success"]
        assert response.data["error"] == "Chat not found"
