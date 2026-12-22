import json
import logging
import re
from urllib.parse import urlparse

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from rest_framework import viewsets
from rest_framework.decorators import action, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.throttling import UserRateThrottle
from rest_framework import status
from rest_framework.response import Response
from django.forms import ValidationError
from django.utils import timezone
from .models import Post, Comment
from .types import (
    CreatePostData,
    UpdatePostData,
    CreateCommentData,
    ReportedPostData,
    UpdateCommentData,
    ToggleReactionData,
    GifProviderError,
    GifProviderNotConfigured,
)
from .serializers import (
    PostSerializer,
    PostCreateUpdateSerializer,
    CreateCommentSerializer,
    CommentSerializer,
    ReportedPostSerializer,
)
from .services import (
    PostServices,
    CommentServices,
    ReportedPostServices,
    ReactionServices,
    GifServices,
)

logger = logging.getLogger(__name__)

_MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB — matches Cloudinary free plan limit
_MAX_IMAGES_PER_POST = 10
_MAX_GIF_QUERY_LENGTH = 50
_GIF_UNAVAILABLE = "GIF search is unavailable right now."
_INVALID_GIF = "Invalid GIF."
_GIF_HOST_RE = re.compile(r"(media\d?|i)\.giphy\.com")
_GIF_URL_KEYS = ("video_url", "preview_url", "still_url")
_MAX_GIF_DIMENSION = 4096
_MAX_GIF_TITLE_LENGTH = 200


def _validate_images(images: list) -> str | None:
    # Image validation is done here in the view separately from serializer validation
    # because DRF serializers do not handle repeated file keys in multipart/form-data.
    # Cloudinary also validates images on its end, but we check here first to avoid
    # wasting a Cloudinary API call on clearly invalid images.
    if len(images) > _MAX_IMAGES_PER_POST:
        return f"A post can have at most {_MAX_IMAGES_PER_POST} images."
    for f in images:
        if not f.content_type.startswith("image/"):
            return f"'{f.name}' is not a supported image type."
        if f.size > _MAX_IMAGE_SIZE_BYTES:
            return f"'{f.name}' exceeds the 10 MB size limit."
    return None


def _is_giphy_url(value) -> bool:
    if not isinstance(value, str):
        return False
    url = urlparse(value)
    return url.scheme == "https" and bool(_GIF_HOST_RE.fullmatch(url.hostname or ""))


def _is_gif_dimension(value) -> bool:
    # bool is a subclass of int in Python, so rule it out explicitly.
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= _MAX_GIF_DIMENSION
    )


def _validate_gif(raw) -> tuple[dict | None, str | None]:
    # The GIF comes from the browser, so treat it as untrusted: accept only
    # https GIPHY media URLs and rebuild the dict from known keys only.
    # Returns (clean_gif, None) or (None, error message).
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None, _INVALID_GIF
    if not isinstance(raw, dict):
        return None, _INVALID_GIF

    gif_id = raw.get("id")
    if not isinstance(gif_id, str) or not gif_id:
        return None, _INVALID_GIF
    if not all(_is_giphy_url(raw.get(key)) for key in _GIF_URL_KEYS):
        return None, _INVALID_GIF
    if not (
        _is_gif_dimension(raw.get("width")) and _is_gif_dimension(raw.get("height"))
    ):
        return None, _INVALID_GIF

    gif = {
        "provider": "giphy",
        "id": gif_id,
        "title": str(raw.get("title") or "")[:_MAX_GIF_TITLE_LENGTH],
        "width": raw["width"],
        "height": raw["height"],
    }
    for key in _GIF_URL_KEYS:
        gif[key] = raw[key]
    return gif, None


class LinkPreviewThrottle(UserRateThrottle):
    rate = "20/min"


class PostViewSet(viewsets.ModelViewSet):

    # GET A POST
    @action(detail=True, methods=["get"], url_path="post")
    @permission_classes([AllowAny])
    def get_post(self, request, pk=None):
        try:
            post = PostServices.get_post(id=pk)
            serializer = PostSerializer(post, context={"request": request})
            return Response(
                {
                    "message": "Post fetched successfully",
                    "post": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_404_NOT_FOUND,
            )

    # GET ALL POSTS
    @action(detail=False, methods=["get"], url_path="post")
    @permission_classes([AllowAny])
    def get_post_all(self, request):
        try:
            page = int(request.query_params.get("page", 1))
            limit = int(request.query_params.get("limit", 10))
            tags_param = request.query_params.get("tags", "")
            tag_names = (
                [t.strip() for t in tags_param.split(",") if t.strip()]
                if tags_param
                else None
            )

            posts, total_pages = PostServices.get_all_posts(page, limit, tag_names)
            serializer = PostSerializer(posts, context={"request": request}, many=True)
            return Response(
                {
                    "message": "Posts fetched successfully",
                    "posts": serializer.data,
                    "page": page,
                    "limit": limit,
                    "total_pages": total_pages,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # GET TRENDING TAGS
    @action(detail=False, methods=["get"], url_path="trending-tags")
    @permission_classes([AllowAny])
    def get_trending_tags(self, request):
        try:
            limit = min(int(request.query_params.get("limit", 10)), 20)
            tags = PostServices.get_trending_tags(limit)
            return Response({"tags": tags}, status=status.HTTP_200_OK)
        except Exception:
            logger.exception("Unexpected error fetching trending tags")
            return Response(
                {"error": "An internal error occurred"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # GET LINK PREVIEW
    @action(detail=False, methods=["get"], url_path="link-preview")
    def get_link_preview(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        url = request.query_params.get("url")
        if not url:
            return Response(
                {"error": "Missing required 'url' query parameter"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            preview = PostServices.get_link_preview(url)
        except Exception:
            logger.exception("Unexpected error fetching link preview")
            return Response(
                {"error": "An internal error occurred"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if preview is None:
            return Response(
                {"error": "Unable to fetch a preview for this URL"},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        return Response(preview, status=status.HTTP_200_OK)

    # CREATE POST
    @action(detail=False, methods=["post"], url_path="post")
    def create_post(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = PostCreateUpdateSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data

        tag_names = request.data.getlist("tags")
        images = request.FILES.getlist("images")

        image_error = _validate_images(images)
        if image_error:
            return Response({"error": image_error}, status=status.HTTP_400_BAD_REQUEST)

        gif = None
        raw_gif = request.data.get("gif")
        if raw_gif:
            gif, gif_error = _validate_gif(raw_gif)
            if gif_error:
                return Response(
                    {"error": gif_error}, status=status.HTTP_400_BAD_REQUEST
                )

        create_post_data = CreatePostData(
            user_id=request.user.id,
            content=validated_data["content"],
            created_at=timezone.now(),
            images=images,
            pinned=validated_data.get("pinned", False),
            tags=tag_names if tag_names else None,
            anonymous=validated_data.get("anonymous", False),
            gif=gif,
        )

        try:
            post = PostServices.create_post(create_post_data)
            response_serializer = PostSerializer(post, context={"request": request})
            return Response(
                {
                    "message": "Post Created Successfully",
                    "post": response_serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"message": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PermissionDenied as e:
            return Response(
                {"message": str(e)},
                status=status.HTTP_403_FORBIDDEN,
            )

    # UPDATE POST
    @action(detail=True, methods=["patch"], url_path="post")
    def update_post(self, request, pk=None):
        # Check if user is authenticated
        user = request.user
        if not user.is_authenticated:
            return Response(
                {"message": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            post = Post.objects.get(pk=pk)
        except Post.DoesNotExist:
            return Response(
                {"error": "Post not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # text fields only — images are managed via dedicated endpoints:
        # POST /post/images/ to add, DELETE /post/images/{id}/ to remove.
        serializer = PostCreateUpdateSerializer(post, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        if post.user_id != user.id and serializer.validated_data.get("content"):
            return Response(
                {"message": "Permission denied"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Staff may remove a GIF from any post (moderation); others only their own.
        remove_gif = request.data.get("remove_gif") in ("true", True)
        if remove_gif and post.user_id != user.id and not user.is_staff:
            return Response(
                {"message": "Permission denied"},
                status=status.HTTP_403_FORBIDDEN,
            )

        tag_names = request.data.getlist("tags")

        update_post_data = UpdatePostData(
            content=serializer.validated_data.get("content", None),
            pinned=serializer.validated_data.get("pinned", None),
            tags=tag_names if tag_names else None,
            user_id=user.id,
            remove_gif=remove_gif,
        )

        try:
            PostServices.update_post(pk, update_post_data)
            return Response(
                {"message": "Post Updated Successfully"},
                status=status.HTTP_200_OK,
            )
        except PermissionDenied as e:
            return Response(
                {"message": str(e)},
                status=status.HTTP_403_FORBIDDEN,
            )

    # DELETE A POST
    @action(detail=True, methods=["delete"], url_path="post")
    def delete_post(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            post = Post.objects.get(pk=pk)
        except Post.DoesNotExist:
            return Response(
                {"error": "Post not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if request.user.id != post.user.id:
            return Response(
                {"error": "You can only delete your own posts"},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            PostServices.delete_post(post_id=pk)
            return Response(
                {"message": "Post deleted successfully"},
                status=status.HTTP_204_NO_CONTENT,
            )
        except ValidationError as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_404_NOT_FOUND,
            )

    # ADD IMAGES TO AN EXISTING POST
    # Separate endpoint from update post for strict REST
    @action(detail=True, methods=["post"], url_path="post/images")
    def add_post_images(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        images = request.FILES.getlist("images")
        if not images:
            return Response(
                {"error": "No images provided."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        image_error = _validate_images(images)
        if image_error:
            return Response({"error": image_error}, status=status.HTTP_400_BAD_REQUEST)

        try:
            created = PostServices.add_post_images(
                post_id=int(pk),
                images=images,
                requesting_user_id=request.user.id,
            )
            return Response(
                {
                    "message": "Images added successfully",
                    "images": [{"id": img.id, "url": img.image.url} for img in created],
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as e:
            return Response({"error": str(e)}, status=status.HTTP_403_FORBIDDEN)

    # Delete an image from a post
    # Separate endpoint from PATCH /post/ for strict REST
    @action(
        detail=True, methods=["delete"], url_path="post/images/(?P<image_id>[^/.]+)"
    )
    def delete_post_image(self, request, pk=None, image_id=None):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        try:
            PostServices.delete_post_image(
                image_id=int(image_id),
                post_id=int(pk),
                requesting_user_id=request.user.id,
            )
            return Response(
                {"message": "Image deleted successfully"},
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as e:
            return Response({"error": str(e)}, status=status.HTTP_403_FORBIDDEN)

    # LIKE A POST
    @action(detail=True, methods=["patch"], url_path="like")
    def like_post(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            post = Post.objects.get(pk=pk)

            if request.user in post.liked_by.all():
                post.liked_by.remove(request.user)
                post.likes -= 1
                post.save()
                return Response(
                    {"message": "Post unliked", "likes": post.likes},
                    status=status.HTTP_200_OK,
                )
            else:
                post.liked_by.add(request.user)
                post.likes += 1
                post.save()

                try:
                    from notifications.services import NotificationServices
                    from notifications.types import CreateNotificationData

                    NotificationServices.create_and_push(
                        CreateNotificationData(
                            recipient_id=post.user_id,
                            actor_id=request.user.id,
                            notification_type="like",
                            target_id=post.id,
                        )
                    )
                except Exception:
                    pass

                return Response(
                    {"message": "Post liked", "likes": post.likes},
                    status=status.HTTP_200_OK,
                )

        except Post.DoesNotExist:
            return Response(
                {"error": "Post not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

    # REPORT A POST
    @action(detail=True, methods=["post"], url_path="report")
    def report_post(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            post = Post.objects.get(pk=pk)
        except Post.DoesNotExist:
            return Response(
                {"error": "Post not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = ReportedPostSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        create_reported_post_data = ReportedPostData(
            user_id=request.user.id,
            post_id=post.id,
            created_at=timezone.now(),
        )

        try:
            reported_post = ReportedPostServices.create_reported_post(
                create_reported_post_data=create_reported_post_data
            )
            response_serializer = ReportedPostSerializer(reported_post)
            return Response(
                {
                    "message": "Successfully reported post",
                    "reported_post": response_serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            errorMessage = e.detail[0]
            return Response(
                {"message": errorMessage},
                status=status.HTTP_400_BAD_REQUEST,
            )

        except IntegrityError as e:
            return Response(
                {"message": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @staticmethod
    def _reaction_request_error(request) -> Response | None:
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if not request.data.get("reaction_type"):
            return Response(
                {"error": "Reaction type is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return None

    @staticmethod
    def _notify_reaction(
        *,
        recipient_id: int,
        actor_id: int,
        target_id: int,
        reaction_type: str,
        notification_type: str = "reaction",
    ) -> None:
        try:
            from notifications.services import NotificationServices
            from notifications.types import CreateNotificationData

            NotificationServices.create_and_push(
                CreateNotificationData(
                    recipient_id=recipient_id,
                    actor_id=actor_id,
                    notification_type=notification_type,
                    target_id=target_id,
                    detail=reaction_type,
                )
            )
        except Exception:
            logger.exception("Failed to send %s notification", notification_type)

    @action(detail=True, methods=["patch"], url_path="reaction")
    def toggle_reaction_on_post(self, request, pk=None):
        if error := self._reaction_request_error(request):
            return error

        reaction_type = request.data["reaction_type"]
        try:
            reaction_created, message = ReactionServices.toggle_reaction_on_post(
                ToggleReactionData(
                    user_id=request.user.id,
                    post_id=int(pk),
                    reaction_type=reaction_type,
                )
            )
        except ValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        post = Post.objects.get(pk=pk)
        if reaction_created:
            self._notify_reaction(
                recipient_id=post.user_id,
                actor_id=request.user.id,
                target_id=post.id,
                reaction_type=reaction_type,
            )

        serializer = PostSerializer(post, context={"request": request})
        return Response(
            {"message": message, "reactions": serializer.data["reactions"]},
            status=status.HTTP_200_OK,
        )


class CommentViewSet(viewsets.ModelViewSet):

    def get_queryset(self):
        return Comment.objects.all()

    # CREATE A COMMENT
    @action(detail=False, methods=["post"], url_path="comment")
    def create_comment(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = CreateCommentSerializer(data=request.data)

        # If the data is NOT valid return with a message serializers errors
        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_data = serializer.validated_data

        create_comment_data = CreateCommentData(
            user_id=request.user.id,
            post_id=validated_data["post"].id,
            content=validated_data["content"],
            created_at=validated_data["created_at"],
            anonymous=validated_data["anonymous"],
        )

        try:
            comment = CommentServices.create_comment(create_comment_data)

            try:
                from notifications.services import NotificationServices
                from notifications.types import CreateNotificationData

                post = Post.objects.get(id=create_comment_data.post_id)
                NotificationServices.create_and_push(
                    CreateNotificationData(
                        recipient_id=post.user_id,
                        actor_id=request.user.id,
                        notification_type="comment",
                        target_id=post.id,
                        detail=str(comment.id),
                    )
                )
            except Exception:
                pass

            response_serializer = CommentSerializer(
                comment, context={"request": request}
            )

            return Response(
                {
                    "message": "Comment Created Succesfully",
                    "comment": response_serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"message": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

    def update_comment(self, request, pk=None):
        user = request.user
        if not user or not user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            comment = CommentServices.get_comment(pk)
        except Comment.DoesNotExist:
            return Response(
                {"error": "Comment not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if comment.user != user:
            return Response(
                {"error": "Permission denied"},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CreateCommentSerializer(
            comment, data=request.data, partial=True, context={"request": request}
        )
        if not serializer.is_valid():
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "content" not in serializer.validated_data:
            return Response(
                {"error": "No updatable fields provided."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        update_comment_data = UpdateCommentData(
            content=serializer.validated_data["content"],
        )

        try:
            CommentServices.update_comment(pk, update_comment_data)
        except ValidationError as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"message": "Comment Updated Successfully"},
            status=status.HTTP_200_OK,
        )

    # DELETE COMMENT (only by author)
    def destroy(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            comment = self.get_object()
        except Comment.DoesNotExist:
            return Response(
                {"error": "Comment not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if comment.user.id != request.user.id:
            return Response(
                {"error": "Permission denied"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Authorized – delete it
        comment.delete()
        return Response(
            {"message": "Comment deleted"},
            status=status.HTTP_204_NO_CONTENT,
        )


class GifViewSet(viewsets.ViewSet):
    """Search proxy so the GIPHY API key never reaches the browser."""

    def trending(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return self._gif_response(GifServices.trending_gifs)

    def search(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"error": "Not authenticated"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        query = request.query_params.get("q", "").strip()
        if not query:
            return Response(
                {"error": "Search text is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(query) > _MAX_GIF_QUERY_LENGTH:
            return Response(
                {"error": "Search text is too long."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return self._gif_response(lambda: GifServices.search_gifs(query))

    @staticmethod
    def _gif_response(fetch_gifs) -> Response:
        # GifProviderNotConfigured is a subclass of GifProviderError,
        # so it must be caught first.
        try:
            return Response({"gifs": fetch_gifs()}, status=status.HTTP_200_OK)
        except GifProviderNotConfigured:
            logger.error("GIF search called but GIPHY_API_KEY is not set")
            return Response(
                {"error": _GIF_UNAVAILABLE},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except GifProviderError as e:
            logger.warning("GIF provider failed: %s", e)
            return Response(
                {"error": _GIF_UNAVAILABLE},
                status=status.HTTP_502_BAD_GATEWAY,
            )
