from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied

from .services import ChatServices, MessageServices


class LoginRequired(APIException):
    # DRF's NotAuthenticated becomes 403 with session authentication, but the
    # frontend redirects to the login page on 401.
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Not authenticated"


class ChatAccessMixin:
    """
    Access checks for the chat viewsets.

    Every endpoint requires login. The check methods only reject existing chats
    and messages, so each view still handles the ones that don't exist.
    """

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.user.is_authenticated:
            raise LoginRequired()

    def check_chat_participant(self, chat_id):
        if ChatServices.is_chat_outsider(chat_id, self.request.user.id):
            raise PermissionDenied("You are not a participant in this chat")

    def check_message_participant(self, message_id):
        if MessageServices.is_message_outsider(message_id, self.request.user.id):
            raise PermissionDenied("You are not a participant in this chat")

    def check_message_author(self, message_id):
        if MessageServices.is_other_users_message(message_id, self.request.user.id):
            raise PermissionDenied("You can only change your own messages")

    def check_group_message_author(self, message_id):
        if ChatServices.is_other_users_group_message(message_id, self.request.user.id):
            raise PermissionDenied("You can only change your own messages")
