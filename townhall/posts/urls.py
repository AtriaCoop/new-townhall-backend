from django.urls import path

from posts.views import (
    PostViewSet,
    CommentViewSet,
    GifViewSet,
    LinkPreviewThrottle,
)


urlpatterns = [
    path(
        "post/tags/trending/",
        PostViewSet.as_view({"get": "get_trending_tags"}),
        name="post_trending_tags",
    ),
    path(
        "post/link-preview/",
        PostViewSet.as_view(
            {"get": "get_link_preview"}, throttle_classes=[LinkPreviewThrottle]
        ),
        name="post_link_preview",
    ),
    path(
        "post/",
        PostViewSet.as_view(
            {
                "get": "get_post_all",
                "post": "create_post",
            }
        ),
        name="post",
    ),
    path(
        "post/<int:pk>/",
        PostViewSet.as_view(
            {
                "get": "get_post",
                "patch": "update_post",
                "delete": "delete_post",
            }
        ),
        name="post_id",
    ),
    path(
        "post/<int:pk>/like/",
        PostViewSet.as_view({"patch": "like_post"}),
    ),
    path(
        "comment/",
        CommentViewSet.as_view(
            {
                "post": "create_comment",
            }
        ),
        name="comment",
    ),
    path(
        "comment/<int:pk>/",
        CommentViewSet.as_view({"delete": "destroy", "patch": "update_comment"}),
    ),
    path("post/<int:pk>/report", PostViewSet.as_view({"post": "report_post"})),
    path(
        "post/<int:pk>/reaction/",
        PostViewSet.as_view({"patch": "toggle_reaction_on_post"}),
    ),
    path(
        "post/<int:pk>/images/",
        PostViewSet.as_view({"post": "add_post_images"}),
        name="post_add_images",
    ),
    path(
        "post/<int:pk>/images/<int:image_id>/",
        PostViewSet.as_view({"delete": "delete_post_image"}),
        name="post_delete_image",
    ),
    path(
        "gifs/trending/",
        GifViewSet.as_view({"get": "trending"}),
        name="gifs_trending",
    ),
    path(
        "gifs/search/",
        GifViewSet.as_view({"get": "search"}),
        name="gifs_search",
    ),
]
