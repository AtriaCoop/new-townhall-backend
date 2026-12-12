# Mentions: Frontend Integration Guide

This document describes how the frontend sends post mentions, how the backend
stores them, and what the current post API returns.

## What a mention represents

A mention connects one post to one user. The relationship is stored separately
from the post's text:

- `Post.content` stores the text shown in the post.
- A `Mention` record links that post to a `mentioned_user`.
- The backend does not parse `@name` text to create mention records. The
  frontend must send the IDs of users selected in its mention picker.

A post can mention the same user only once. Deleting a post or a user also
deletes related mention records. See `townhall/mentions/models.py`.

## Creating a post with mentions

Create a post with `POST /post/`. Include `mentioned_user_ids` as an optional
array of existing user IDs:

```http
POST /post/
Content-Type: application/json
```

```json
{
  "content": "Thanks for your help, Alex!",
  "mentioned_user_ids": [42, 57]
}
```

For example, the frontend can send:

```json
{
  "content": "Hello @Alex",
  "mentioned_user_ids": [42]
}
```

The visible `@Alex` text and the selected user's ID are independent values; the
backend stores the ID relationship and does not infer it from the text.

Post creation requires an authenticated user. Each ID must refer to an
existing user. Omit the field or send an empty array when there are no
mentions. A valid request creates the post and its mention relationships.

### Request validation and response

`PostCreateUpdateSerializer` validates each `mentioned_user_ids` entry by
looking it up as a user primary key. Invalid IDs produce `400 Bad Request`.
Unauthenticated post creation returns `401 Unauthorized`.

A successful request returns `201 Created` with a `post` object, for example:

```json
{
  "message": "Post Created Successfully",
  "post": {
    "id": 123,
    "user": {
      "id": 10,
      "full_name": "Post Author",
      "primary_organization": "Example Org",
      "profile_image": null,
      "is_verified": false
    },
    "content": "Thanks for your help, Alex!",
    "mentioned_users": [
      {
        "id": 42,
        "full_name": "Alex Example"
      }
    ],
    "created_at": "2026-12-11T20:00:00Z",
    "images": [],
    "likes": 0,
    "liked_by": [],
    "comments": [],
    "pinned": false,
    "tags": [],
    "reactions": {},
    "anonymous": false,
    "link_preview": null
  }
}
```

The response includes a `mentioned_users` array containing compact user objects
for every user mentioned in the post. When there are no mentions, this is an
empty array.

## Fetching posts and mention persistence

Posts can be fetched from:

- `GET /post/` for the paginated post list.
- `GET /post/{post_id}/` for one post.

The list response contains a `posts` array, plus `page`, `limit`, and
`total_pages`. The single-post response contains a `post` object. Both
endpoints use `PostSerializer`.

Both responses include a `mentioned_users` array. The frontend can use it to
restore the mentioned users from fetched post data. Each entry contains only
the user's ID and full name:

```json
{
  "id": 123,
  "content": "Thanks for your help, Alex!",
  "mentioned_users": [
    {
      "id": 42,
      "full_name": "Alex Example"
    }
  ]
}
```

The frontend should use the `mentioned_users` array on each fetched post to
repopulate its mention display/selection state.

## Serializer responsibilities

| Serializer | Current role |
| --- | --- |
| `PostCreateUpdateSerializer` | Accepts `mentioned_user_ids` as a list of user IDs when creating or validating post input. The field is optional. |
| `PostSerializer` | Serializes posts returned by create and fetch endpoints. Its read-only `mentioned_users` field returns objects containing only `id` and `full_name`. |
| `UserMiniSerializer` | Provides the compact user representation for post authors and other post-related users. The `mentioned_users` field does not use this serializer; it returns only `id` and `full_name`. |

The create flow passes validated user IDs from the post serializer to the post
service. The service creates `Mention` records that reference the created post
and each selected user. Duplicate IDs do not create duplicate relationships.
See `townhall/posts/serializers.py`, `townhall/posts/services.py`, and
`townhall/mentions/services.py`.

## Updating mentions

The frontend can update mentions while editing a post with
`PATCH /post/{post_id}/`. The request uses the same `mentioned_user_ids` array
as post creation:

```json
{
  "mentioned_user_ids": [42, 57]
}
```

PATCH semantics for this field are:

- If `mentioned_user_ids` is omitted, existing mentions are left unchanged.
- If it contains user IDs, the post's mention list is replaced with those
  users.
- If it is an empty array (`[]`), all mentions are removed.

Only the post owner can update its mentions. IDs must refer to existing users.
After a successful update, fetching the post returns the current
`mentioned_users` array.

## Frontend integration summary

1. When a user selects people in the mention picker, keep their user IDs.
2. Send those IDs in `mentioned_user_ids` when creating the post.
3. Keep the text in `content`; the backend does not create mentions by parsing
   handles in that text.
4. Create and fetch responses include a `mentioned_users` array with compact
   user objects, including an empty array when no users are mentioned.
5. To edit mentions, send the complete desired `mentioned_user_ids` list in
   the PATCH request; send `[]` to clear all mentions and omit the field to
   leave them unchanged.
