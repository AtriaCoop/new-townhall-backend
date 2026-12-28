from django.db import models
from django.utils import timezone
from users.models import User, Tag
from cloudinary.models import CloudinaryField
from simple_history.models import HistoricalRecords


class Post(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True)
    content = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    likes = models.IntegerField(default=0)
    liked_by = models.ManyToManyField(User, blank=True, related_name="liked_posts")
    history = HistoricalRecords()
    pinned = models.BooleanField(default=False)
    tags = models.ManyToManyField(Tag, blank=True, related_name="posts")
    anonymous = models.BooleanField(default=False)
    link_preview = models.JSONField(null=True, blank=True)

    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PUBLISHED,
        null=True,
        blank=True,
    )

    def __str__(self):
        return str(self.id)


class PostImage(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="images")
    image = CloudinaryField("image")

    def __str__(self):
        return f"Image for Post {self.post_id}"


class Comment(models.Model):
    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, null=True)
    content = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    history = HistoricalRecords()
    anonymous = models.BooleanField(default=False)

    def __str__(self):
        return str(self.id)


class ReportedPost(models.Model):
    id = models.AutoField(primary_key=True)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, null=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True)
    created_at = models.DateTimeField(default=timezone.now)
    history = HistoricalRecords()

    def __str__(self):
        return str(self.id)


class Reaction(models.Model):
    Reaction_Choices = [
        ("love", "Love"),
        ("appreciate", "Appreciate"),
        ("respect", "Respect"),
        ("support", "Support"),
        ("inspired", "Inspired"),
        ("helpful", "Helpful"),
        ("celebrate", "Celebrate"),
        ("laugh", "Laugh"),
        ("fire", "Fire"),
        ("clap", "Clap"),
        ("grateful", "Grateful"),
        ("mindblown", "Mind Blown"),
    ]

    id = models.AutoField(primary_key=True)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    reaction_type = models.CharField(max_length=20, choices=Reaction_Choices)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ["post", "user", "reaction_type"]

    def __str__(self):
        return (
            f"{self.user.full_name} - {self.reaction_type} on Post " f"{self.post.id}"
        )
