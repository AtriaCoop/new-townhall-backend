from rest_framework import serializers
from users.serializers import UserMiniSerializer
from .models import Reaction, ReportedPost, User, Post, Comment
from .profanity import censor_text


class CreateCommentSerializer(serializers.ModelSerializer):

    class Meta:
        model = Comment
        fields = ["id", "post", "content", "created_at", "anonymous"]


class PostCreateUpdateSerializer(serializers.ModelSerializer):
    content = serializers.CharField(max_length=1000)
    tags = serializers.ListField(child=serializers.CharField(), required=False)

    mentioned_user_ids = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        many=True,
        required=False,
    )

    class Meta:
        model = Post
        fields = [
            "content",
            "tags",
            "pinned",
            "anonymous",
            "mentioned_user_ids",
        ]

    read_only_fields = ["has_mentions"]


class CommentUserMiniSerializer(serializers.ModelSerializer):
    profile_image = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "full_name", "profile_image"]

    def get_profile_image(self, obj):
        if obj.profile_image:
            return obj.profile_image.url
        return None


class CommentSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()
    content = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ["id", "user", "post", "content", "created_at", "anonymous"]

    def get_user(self, obj):
        request = self.context.get("request")

        if obj.anonymous:
            if request and request.user.id == obj.user_id:
                return CommentUserMiniSerializer(obj.user).data  # show to owner
            return None  # hide from others

        return CommentUserMiniSerializer(obj.user).data

    def get_content(self, obj):
        return censor_text(obj.content)


class PostSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    images = serializers.SerializerMethodField()

    mentioned_users = serializers.SerializerMethodField()

    comments = CommentSerializer(many=True, read_only=True, source="comment_set")

    liked_by = UserMiniSerializer(many=True, read_only=True)

    reactions = serializers.SerializerMethodField()

    tags = serializers.SerializerMethodField()

    content = serializers.SerializerMethodField()

    class Meta:
        model = Post
        fields = [
            "id",
            "user",
            "content",
            "mentioned_users",
            "created_at",
            "images",
            "likes",
            "liked_by",
            "comments",
            "pinned",
            "tags",
            "reactions",
            "anonymous",
            "link_preview",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "likes",
            "liked_by",
            "comments",
            "user",
            "reactions",
            "tags",
            "images",
            "link_preview",
        ]

    def get_images(self, obj):
        return [{"id": img.id, "url": img.image.url} for img in obj.images.all()]

    def get_mentioned_users(self, obj):
        prefetched_mentions = getattr(obj, "_prefetched_objects_cache", {}).get(
            "mentions"
        )
        if prefetched_mentions is None:
            mentions = obj.mentions.select_related("mentioned_user").all()
        else:
            mentions = prefetched_mentions

        return [
            {
                "id": mention.mentioned_user.id,
                "full_name": mention.mentioned_user.full_name,
            }
            for mention in mentions
        ]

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

    def get_tags(self, obj):
        """Return a list of tag names instead of tag IDs"""
        return [tag.name for tag in obj.tags.all()]

    def get_user(self, obj):
        request = self.context.get("request")

        if obj.anonymous:
            # Show User Name to Owner, else Hide
            if request and request.user.id == obj.user_id:
                return UserMiniSerializer(obj.user).data
            return None

        return UserMiniSerializer(obj.user).data

    def get_content(self, obj):
        return censor_text(obj.content)


class ReportedPostSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(read_only=True)

    post = PostSerializer(read_only=True)

    post_id = serializers.PrimaryKeyRelatedField(
        queryset=Post.objects.all(), write_only=True, source="post"
    )

    class Meta:
        model = ReportedPost
        fields = ["id", "user", "post", "post_id", "created_at"]
        read_only_fields = ["id", "created_at", "user", "post"]


class ReactionSerializer(serializers.ModelSerializer):
    user = UserMiniSerializer(read_only=True)

    class Meta:
        model = Reaction
        fields = ["id", "user", "reaction_type", "created_at"]
        read_only_fields = ["id", "user", "created_at"]
