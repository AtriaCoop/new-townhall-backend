import re
import typing

import requests
from django.conf import settings

from django.db.models import Count
from django.forms import ValidationError
from django.db import IntegrityError
from .models import Post, PostImage, Comment, ReportedPost, Reaction, Tag
from .types import (
    CreatePostData,
    UpdatePostData,
    CreateCommentData,
    UpdateCommentData,
    ReportedPostData,
    ToggleReactionData,
    GifProviderError,
    GifProviderNotConfigured,
)


class PostDao:

    def get_post(id: int) -> typing.Optional[Post]:
        return Post.objects.prefetch_related("tags", "images").get(id=id)

    def get_all_posts(
        offset: int, limit: int, tag_names: list[str] | None = None
    ) -> tuple[typing.List[Post], int]:
        """Return recent posts paginated with total count,
        optionally filtered by tags."""
        qs = Post.objects.prefetch_related("tags", "images").order_by(
            "-pinned", "-created_at"
        )
        if tag_names:
            qs = qs.filter(tags__name__in=tag_names).distinct()
        total_count = qs.count()
        items = list(qs[offset : offset + limit])
        return items, total_count

    def get_trending_tags(limit: int = 10) -> list[dict]:
        """Return tags sorted by post usage count."""
        tags = (
            Tag.objects.annotate(post_count=Count("posts", distinct=True))
            .filter(post_count__gte=2)
            .order_by("-post_count")[:limit]
        )
        return [{"name": t.name, "count": t.post_count} for t in tags]

    def create_post(
        post_data: CreatePostData, link_preview: dict | None = None
    ) -> Post:
        post = Post.objects.create(
            user_id=post_data.user_id,
            content=post_data.content,
            created_at=post_data.created_at,
            pinned=post_data.pinned,
            anonymous=post_data.anonymous,
            gif=post_data.gif,
            link_preview=link_preview,
        )

        tag_objects = PostDao._create_tag_objects(post_data.tags)
        post.tags.set(tag_objects)

        return post

    def update_post(id: int, post_data: UpdatePostData) -> Post:
        # text fields only — image operations belong to PostImageDao
        try:
            post = Post.objects.get(id=id)
        except Post.DoesNotExist:
            raise ValidationError(f"Post with ID {id} does not exist.")

        if post_data.content is not None:
            post.content = post_data.content
        if post_data.pinned is not None:
            post.pinned = post_data.pinned
        if post_data.remove_gif:
            post.gif = None

        tag_objects = PostDao._create_tag_objects(post_data.tags)
        post.tags.set(tag_objects)

        post.save()

        return post

    def delete_post(post_id):
        try:
            post = Post.objects.get(id=post_id)
            post.delete()
        except Post.DoesNotExist:
            raise ValueError(f"Post with ID {post_id} does not exist.")

    def _create_tag_objects(tags: list[str]) -> list[Tag]:
        """Convert tag strings to Tag objects, normalizing and deduplicating."""
        tag_objects = []
        if tags is not None:
            seen = set()
            for tag_name in tags[:5]:  # hard cap at 5
                clean = re.sub(r"[^a-z0-9-]", "", tag_name.strip().lower())
                if len(clean) < 2 or len(clean) > 20:
                    continue
                if clean in seen:
                    continue
                seen.add(clean)
                tag_obj, _ = Tag.objects.get_or_create(name=clean)
                tag_objects.append(tag_obj)
        return tag_objects


class PostImageDao:
    # Separated from PostDao because PostImage is its own table.
    # Adding images (POST /post/images/) and deleting an image
    # (DELETE /post/images/{id}/) are distinct REST operations on a
    # child resource — keeping them in a dedicated DAO reflects that.

    def create_images(post_id: int, images: list) -> list:
        created = []
        for image_file in images:
            created.append(PostImage.objects.create(post_id=post_id, image=image_file))
        return created

    def delete_image(image_id: int, post_id: int) -> None:
        try:
            image = PostImage.objects.get(id=image_id, post_id=post_id)
            image.delete()
        except PostImage.DoesNotExist:
            raise ValueError(f"Image {image_id} not found on post {post_id}.")


class CommentDao:

    def get_comment(id: int) -> typing.Optional[Comment]:
        return Comment.objects.get(id=id)

    def create_comment(create_comment_data: CreateCommentData) -> None:
        comment = Comment.objects.create(
            user_id=create_comment_data.user_id,
            post_id=create_comment_data.post_id,
            content=create_comment_data.content,
            created_at=create_comment_data.created_at,
            anonymous=create_comment_data.anonymous,
        )

        return comment

    def update_comment(id: int, update_content_data: UpdateCommentData) -> Comment:
        try:
            comment = Comment.objects.get(id=id)
        except Comment.DoesNotExist:
            msg = f"Comment with ID {id} does not exist."
            raise ValidationError(msg)

        if update_content_data.content is not None:
            comment.content = update_content_data.content

        comment.save()
        return comment


class ReportedPostDao:
    @staticmethod
    def create_reported_post(
        create_reported_post_data: ReportedPostData,
    ) -> ReportedPost:

        try:
            reported_post = ReportedPost.objects.create(
                user_id=create_reported_post_data.user_id,
                post_id=create_reported_post_data.post_id,
                created_at=create_reported_post_data.created_at,
            )
        except IntegrityError:
            raise IntegrityError("User already reported this post")

        return reported_post


class ReactionDao:
    @staticmethod
    def _get_reaction(**filters) -> typing.Optional[Reaction]:
        try:
            return Reaction.objects.get(**filters)
        except Reaction.DoesNotExist:
            return None

    @staticmethod
    def _create_reaction(**fields) -> Reaction:
        return Reaction.objects.create(**fields)

    @staticmethod
    def get_reaction(
        post_id: int, user_id: int, reaction_type: str
    ) -> typing.Optional[Reaction]:
        return ReactionDao._get_reaction(
            post_id=post_id,
            user_id=user_id,
            reaction_type=reaction_type,
        )

    @staticmethod
    def create_reaction(reaction_data: ToggleReactionData) -> Reaction:
        return ReactionDao._create_reaction(
            post_id=reaction_data.post_id,
            user_id=reaction_data.user_id,
            reaction_type=reaction_data.reaction_type,
        )

    @staticmethod
    def delete_reaction(reaction: Reaction) -> None:
        reaction.delete()


class GifDao:
    """Fetches GIFs from GIPHY and converts them to our small Gif dict."""

    BASE_URL = "https://api.giphy.com/v1/gifs"
    RATING = "pg"
    TIMEOUT_SECONDS = 5

    @staticmethod
    def search(query: str, limit: int) -> list[dict]:
        return GifDao._fetch("search", {"q": query, "limit": limit})

    @staticmethod
    def trending(limit: int) -> list[dict]:
        return GifDao._fetch("trending", {"limit": limit})

    @staticmethod
    def normalize_giphy_item(item: dict) -> dict | None:
        """Turn one GIPHY result into a Gif dict, or None if fields are missing."""
        try:
            images = item["images"]
            original = images["original"]
            gif = {
                "provider": "giphy",
                "id": item["id"],
                "title": item.get("title") or "",
                "video_url": original["mp4"],
                "preview_url": images["fixed_width"]["mp4"],
                "still_url": images["original_still"]["url"],
                "width": int(original["width"]),
                "height": int(original["height"]),
            }
        except (KeyError, TypeError, ValueError):
            return None
        if not all(gif[k] for k in ("id", "video_url", "preview_url", "still_url")):
            return None
        return gif

    @staticmethod
    def _fetch(endpoint: str, params: dict) -> list[dict]:
        api_key = getattr(settings, "GIPHY_API_KEY", None)
        if not api_key:
            raise GifProviderNotConfigured()

        try:
            response = requests.get(
                f"{GifDao.BASE_URL}/{endpoint}",
                params={"api_key": api_key, **params, "rating": GifDao.RATING},
                timeout=GifDao.TIMEOUT_SECONDS,
            )
            if not response.ok:
                raise GifProviderError(f"GIPHY returned {response.status_code}")
            items = response.json().get("data")
        except (requests.RequestException, ValueError) as e:
            raise GifProviderError(str(e)) from e

        if not isinstance(items, list):
            raise GifProviderError("GIPHY response has no data list")

        gifs = (GifDao.normalize_giphy_item(item) for item in items)
        return [gif for gif in gifs if gif is not None]
