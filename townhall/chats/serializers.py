from rest_framework import serializers
from chats.models import Chat, Message, GroupMessage
from users.models import User
from users.serializers import UserMiniSerializer


class UserProfileSerializer(serializers.ModelSerializer):
    profile_image = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "full_name", "profile_image", "title"]

    def get_profile_image(self, obj):
        if obj.profile_image:
            return obj.profile_image.url
        return None


class CreateChatSerializer(serializers.Serializer):
    name = serializers.CharField()
    participants = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=False
    )
    is_group = serializers.BooleanField(default=False)


class ChatSerializer(serializers.ModelSerializer):

    participants = UserProfileSerializer(many=True, read_only=True)

    class Meta:
        model = Chat
        fields = ["id", "name", "participants", "created_at", "is_group"]
        read_only_fields = ["id", "created_at", "is_group"]


class ChatMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Chat
        fields = ["id", "name", "is_group"]


class MessageSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(read_only=True)

    chat = ChatMiniSerializer(read_only=True)
    chat_id = serializers.PrimaryKeyRelatedField(
        many=False, queryset=Chat.objects.all(), source="chat"
    )
    reply_to_message_id = serializers.PrimaryKeyRelatedField(
        queryset=Message.objects.all(),
        source="reply_to",
        required=False,
        allow_null=True,
    )

    content = serializers.CharField(required=True, allow_blank=False)
    image_content = serializers.ImageField(required=False, allow_null=True)
    reactions = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = [
            "id",
            "user",
            "user_id",
            "chat",
            "chat_id",
            "reply_to_message_id",
            "content",
            "image_content",
            "sent_at",
            "reactions",
            "status",
        ]
        read_only_fields = ["id", "reactions"]

    def validate(self, attrs):
        reply_to = attrs.get("reply_to")
        chat = attrs.get("chat")
        if reply_to and chat and reply_to.chat_id != chat.id:
            raise serializers.ValidationError(
                {
                    "reply_to_message_id": (
                        "The reply target must be a message in the same chat."
                    )
                }
            )
        return attrs

    def get_reactions(self, obj):
        reactions_by_type = {}
        for reaction in obj.reactions.select_related("user").all():
            if reaction.reaction_type not in reactions_by_type:
                reactions_by_type[reaction.reaction_type] = []
            reactions_by_type[reaction.reaction_type].append(
                {
                    "id": reaction.user.id,
                    "full_name": reaction.user.full_name,
                }
            )
        return reactions_by_type


class OptionalMessageSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(required=False)
    chat = ChatMiniSerializer(required=False)
    content = serializers.CharField(required=False)
    image_content = serializers.ImageField(required=False, allow_null=True)
    sent_at = serializers.DateTimeField(required=False)

    class Meta:
        model = Message
        fields = [
            "id",
            "user",
            "user_id",
            "chat",
            "chat_id",
            "content",
            "image_content",
            "sent_at",
            "status",
        ]
        read_only_fields = ["id"]


class MessageStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Message.Status.choices)


class GroupMessageSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(read_only=True)
    image = serializers.ImageField(required=False, allow_null=True)
    reply_to_group_message_id = serializers.IntegerField(
        source="reply_to_id",
        read_only=True,
    )

    class Meta:
        model = GroupMessage
        fields = [
            "id",
            "user",
            "group_name",
            "reply_to_group_message_id",
            "content",
            "image",
            "sent_at",
        ]
