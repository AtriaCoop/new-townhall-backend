import logging
from urllib.parse import urlparse, urljoin

import requests
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.forms import ValidationError
import typing

from core.url_safety import is_safe_url
from .link_preview_parser import parse_metadata, extract_first_url
from .models import Post, ReportedPost, Comment, Reaction
from .types import (
    CreatePostData,
    UpdatePostData,
    CreateCommentData,
    ReportedPostData,
    UpdateCommentData,
    ToggleReactionData,
)
from .daos import PostDao, PostImageDao, CommentDao, ReportedPostDao, ReactionDao
from users.models import User
from .profanity import _CENSOR_RE

from mentions.services import MentionServices
from mentions.types import CreateMentionData

logger = logging.getLogger(__name__)

_LINK_PREVIEW_TIMEOUT = (3, 5)  # (connect, read) seconds
_LINK_PREVIEW_MAX_BYTES = 1 * 1024 * 1024  # 1 MB
_LINK_PREVIEW_MAX_REDIRECTS = 3
_LINK_PREVIEW_CACHE_TTL = 60 * 60  # 1 hour
_LINK_PREVIEW_USER_AGENT = "TownhallLinkPreviewBot/1.0"


class PostServices:
    MAX_TAG_LENGTH = 20
    MAX_TAG_AMOUNT = 5

    @staticmethod
    def get_post(id: int) -> typing.Optional[Post]:
        try:
            post = PostDao.get_post(id=id)
            return post
        except Post.DoesNotExist:
            raise ValidationError(f"Post with the given id: {id}, does not exist.")

    @staticmethod
    def get_all_posts(
        page: int = 1, limit: int = 10, tag_names: list[str] | None = None
    ) -> tuple[typing.List[Post], int]:
        """Return a paginated list of posts for a given page and limit.
        Also returns total number of pages based on limit."""
        page = max(1, page)
        limit = max(1, min(limit, 100))
        offset = (page - 1) * limit

        posts, total_count = PostDao.get_all_posts(offset, limit, tag_names)
        total_pages = (total_count + limit - 1) // limit
        return posts, total_pages

    @staticmethod
    def get_trending_tags(limit: int = 10) -> list[dict]:
        return PostDao.get_trending_tags(limit)

    @staticmethod
    def get_link_preview(url: str) -> typing.Optional[dict]:
        """Fetch and parse metadata for a URL that a user is
        typing in a post. Returns None on any failure."""
        cache_key = f"link_preview:{url}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        if not is_safe_url(url):
            return None

        current_url = url
        response = None
        try:
            for _ in range(_LINK_PREVIEW_MAX_REDIRECTS + 1):
                response = requests.get(
                    current_url,
                    timeout=_LINK_PREVIEW_TIMEOUT,
                    allow_redirects=False,
                    headers={"User-Agent": _LINK_PREVIEW_USER_AGENT},
                    stream=True,
                )

                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    response.close()
                    if not location:
                        return None
                    next_url = urljoin(current_url, location)
                    if not is_safe_url(next_url):
                        return None
                    current_url = next_url
                    continue

                break
            else:
                return None

            if response.status_code != 200:
                return None

            content_type = response.headers.get("Content-Type", "")
            if "text/html" not in content_type:
                return None

            raw = response.raw.read(_LINK_PREVIEW_MAX_BYTES, decode_content=True)
            html = raw.decode(response.encoding or "utf-8", errors="ignore")
        except requests.RequestException:
            logger.exception("Unexpected error fetching link preview for %s", url)
            return None
        finally:
            if response is not None:
                response.close()

        metadata = parse_metadata(html)
        result = {
            "title": metadata["title"],
            "image": metadata["image"],
            "description": metadata["description"],
            "domain": urlparse(current_url).netloc,
        }

        cache.set(cache_key, result, _LINK_PREVIEW_CACHE_TTL)
        return result

    @staticmethod
    def create_post(create_post_data: CreatePostData) -> Post:
        user = User.objects.get(id=create_post_data.user_id)
        if not user.is_staff and create_post_data.pinned:
            raise PermissionDenied("You are not authorized to pin posts.")

        # Validate tags for the post
        PostServices._validate_tags(create_post_data.tags)

        link_preview = None
        url = extract_first_url(create_post_data.content)
        if url:
            link_preview = PostServices.get_link_preview(url)

        post = PostDao.create_post(
            post_data=create_post_data, link_preview=link_preview
        )

        # Images are uploaded at creation time as one atomic user action,
        # so the service orchestrates PostDao + PostImageDao together here.
        if create_post_data.images:
            PostImageDao.create_images(post.id, create_post_data.images)

        # Add mentions
        if create_post_data.has_mentions:
            create_mention_data = CreateMentionData(
                post_id=post.id,
                mentioned_user_ids=[
                    user.id for user in create_post_data.mentioned_user_ids
                ],
            )
            MentionServices.create_mentions(create_mention_data)

        return post

    @staticmethod
    def update_post(id: int, update_post_data: UpdatePostData) -> Post:
        # text fields only — images have dedicated endpoints (strict REST).
        user = User.objects.get(id=update_post_data.user_id)
        if not user.is_staff and update_post_data.pinned is not None:
            raise PermissionDenied("You are not authorized to pin posts.")

        # Validate tags for the post
        PostServices._validate_tags(update_post_data.tags)

        with transaction.atomic():
            has_mentions = PostDao.get_has_mentions(post_id=id)

            # Create cases for updating mentions
            # Case 1: If the post does not have mentions and the update data
            # does not have mentions, update the post without changing mentions.
            # Case 2: If the post does not have mentions but the update data has
            # mentions, update the post and set the mentions.
            # Case 3: If the post has mentions but the update data does not have
            # mentions, update the post and delete the mentions.
            # Case 4: If the post does have mentions and the update data has
            # mentions, update the post and set the mentions.
            if update_post_data.has_mentions:
                MentionServices.set_mentions(
                    CreateMentionData(
                        post_id=id,
                        mentioned_user_ids=update_post_data.mentioned_user_ids,
                    )
                )
            elif has_mentions:
                MentionServices.delete_all_mentions(post_id=id)

            post = PostDao.update_post(id=id, post_data=update_post_data)

            return post

    @staticmethod
    def add_post_images(post_id: int, images: list, requesting_user_id: int) -> list:
        # Only used when adding images to an EXISTING POST, not at creation time.
        try:
            post = PostDao.get_post(id=post_id)
        except Post.DoesNotExist:
            raise ValidationError(f"Post {post_id} does not exist.")
        if post.user_id != requesting_user_id:
            raise PermissionDenied("You can only add images to your own posts.")
        return PostImageDao.create_images(post_id, images)

    @staticmethod
    def delete_post(post_id: int) -> None:
        try:
            PostDao.delete_post(post_id)
        except ValueError as e:
            raise ValidationError(str(e))

    @staticmethod
    def delete_post_image(image_id: int, post_id: int, requesting_user_id: int) -> None:
        try:
            post = PostDao.get_post(id=post_id)
        except Post.DoesNotExist:
            raise ValidationError(f"Post {post_id} does not exist.")
        if post.user_id != requesting_user_id:
            raise PermissionDenied("You can only delete images from your own posts.")
        try:
            PostImageDao.delete_image(image_id=image_id, post_id=post_id)
        except ValueError as e:
            raise ValidationError(str(e))

    @staticmethod
    def _validate_tags(tags: list[str] | None):
        """
        Validate tag lengths and get or create Tag objects.

        - Enforces maximum tag length
        - Rejects profanity
        """
        if tags is None:
            return

        # Check max tag amount
        if len(tags) > PostServices.MAX_TAG_AMOUNT:
            raise ValidationError(
                f"Tags amount exceed max limit of "
                f"{PostServices.MAX_TAG_AMOUNT} for a post."
            )

        for tag_name in tags:
            # 1. Check max length
            if len(tag_name) > PostServices.MAX_TAG_LENGTH:
                raise ValidationError(
                    (
                        f"Tag '{tag_name}' exceeds the maximum length of "
                        f"{PostServices.MAX_TAG_LENGTH} characters."
                    )
                )

            # 2. Check for profanity
            if _CENSOR_RE.search(tag_name):
                raise ValidationError(
                    f"Tag '{tag_name}' contains inappropriate language."
                )

    @staticmethod
    def _validate_content(content: str):
        if content and _CENSOR_RE.search(content):
            raise ValidationError("Content contains inappropriate language.")


class CommentServices:
    @staticmethod
    def get_comment(id: int) -> typing.Optional[Comment]:
        return CommentDao.get_comment(id=id)

    @staticmethod
    def create_comment(create_comment_data: CreateCommentData) -> None:
        return CommentDao.create_comment(create_comment_data=create_comment_data)

    @staticmethod
    def update_comment(id: int, update_comment_data: UpdateCommentData) -> Comment:
        return CommentDao.update_comment(id, update_comment_data)


class ReportedPostServices:
    @staticmethod
    def create_reported_post(
        create_reported_post_data: ReportedPostData,
    ) -> ReportedPost:

        # handle invlaid inputs
        if (
            not create_reported_post_data.user_id
            or not create_reported_post_data.post_id
        ):
            raise ValidationError("Invalid user_id or post_id")

        # Check if the user exists
        uid = create_reported_post_data.user_id
        if not User.objects.filter(id=uid).exists():
            raise ValidationError(f"User with id {uid} doesn't exist.")

        # Check if the post exists
        pid = create_reported_post_data.post_id
        if not Post.objects.filter(id=pid).exists():
            raise ValidationError(f"Post with id {pid} doesn't exist.")

        # A user should only be able to report a post once
        if ReportedPost.objects.filter(
            user_id=create_reported_post_data.user_id,
            post_id=create_reported_post_data.post_id,
        ).exists():
            raise IntegrityError("You have already reported this post.")

        reported_post = ReportedPostDao.create_reported_post(
            create_reported_post_data=create_reported_post_data
        )

        return reported_post


class ReactionServices:
    @staticmethod
    def _validate_user_exists(user_id: int) -> None:
        if not User.objects.filter(id=user_id).exists():
            raise ValidationError(f"User with id {user_id} does not exist.")

    @staticmethod
    def _validate_reaction_type(reaction_type: str) -> None:
        valid_reactions = [choice[0] for choice in Reaction.Reaction_Choices]
        if reaction_type not in valid_reactions:
            valid_str = ", ".join(valid_reactions)
            raise ValidationError(f"Invalid reaction type. Must be one of: {valid_str}")

    @staticmethod
    def _reaction_result(
        was_added: bool, reaction_type: str
    ) -> typing.Tuple[bool, str]:
        action = "Added" if was_added else "Removed"
        return was_added, f"{action} {reaction_type} reaction"

    @staticmethod
    def _toggle_reaction(
        reaction_type: str,
        get_existing: typing.Callable[[], typing.Optional[Reaction]],
        create: typing.Callable[[], None],
        delete: typing.Callable[[Reaction], None],
    ) -> typing.Tuple[bool, str]:
        existing = get_existing()
        if existing:
            delete(existing)
            return ReactionServices._reaction_result(False, reaction_type)

        try:
            create()
            return ReactionServices._reaction_result(True, reaction_type)
        except IntegrityError:
            # Race: reaction created between check and insert — treat as toggle-off
            existing = get_existing()
            if not existing:
                raise ValidationError(
                    "Failed to create reaction due to database constraint"
                )
            delete(existing)
            return ReactionServices._reaction_result(False, reaction_type)

    @staticmethod
    def _get_post_reaction(reaction_data: ToggleReactionData):
        return ReactionDao.get_reaction(
            post_id=reaction_data.post_id,
            user_id=reaction_data.user_id,
            reaction_type=reaction_data.reaction_type,
        )

    @staticmethod
    def _toggle_post_reaction(
        reaction_data: ToggleReactionData,
    ) -> typing.Tuple[bool, str]:
        return ReactionServices._toggle_reaction(
            reaction_data.reaction_type,
            lambda: ReactionServices._get_post_reaction(reaction_data),
            lambda: ReactionDao.create_reaction(reaction_data),
            ReactionDao.delete_reaction,
        )

    @staticmethod
    def toggle_reaction_on_post(
        reaction_data: ToggleReactionData,
    ) -> typing.Tuple[bool, str]:
        PostServices.get_post(id=reaction_data.post_id)
        ReactionServices._validate_user_exists(reaction_data.user_id)
        ReactionServices._validate_reaction_type(reaction_data.reaction_type)
        return ReactionServices._toggle_post_reaction(reaction_data)
