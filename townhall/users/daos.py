from django.db.models.query import QuerySet
from django.db import transaction
import typing
from .models import User
from .models import Tag, Report
from .types import CreateUserData, CreateReportData, CreateTagData
from django.db.models import Q, Case, When, Value, IntegerField
from django.db.models.functions import Lower
import re
from django.forms import ValidationError


class UserDao:

    @staticmethod
    def get_user_all() -> typing.List[User]:
        return User.objects.all()

    @staticmethod
    def get_user(id: int) -> typing.Optional[User]:
        return User.objects.get(id=id)

    @staticmethod
    def create_user(create_user_data: CreateUserData) -> User:
        user = User.objects.create(
            email=create_user_data.email, password=create_user_data.password
        )

        return user

    @staticmethod
    def delete_user(user_id: int) -> None:
        with transaction.atomic():
            user = User.objects.get(id=user_id)
            user._history_user = None
            user.delete()

    @staticmethod
    def filter_all_users(filtersDict) -> QuerySet[User]:
        return User.objects.filter(**filtersDict)

    @staticmethod
    def update_user_tags(user_id: int, tag_names: typing.List[str]) -> bool:
        """
        Sets the user's tags to the provided list of tag names.
        Returns True if successful, False if user does not exist.
        """
        try:
            user = User.objects.get(id=user_id)
            tags = Tag.objects.filter(name__in=tag_names)
            user.tags.set(tags)
            return True
        except User.DoesNotExist:
            return False

    def update_receive_emails(user_id: int, receive_emails: bool) -> bool:
        try:
            user = User.objects.get(id=user_id)
            user.receive_emails = receive_emails
            user.save()
            return True
        except User.DoesNotExist:
            return False

    @staticmethod
    def get_tags_given_prefix(prefix: str) -> QuerySet[Tag]:
        return Tag.objects.filter(name__istartswith=prefix)

    def get_all_tags() -> QuerySet[Tag]:
        return Tag.objects.all().order_by("name")

    def get_tags_for_user(user_id: int) -> QuerySet[Tag]:
        user = User.objects.get(id=user_id)
        return user.tags.all()

    @staticmethod
    def search_users(query: str) -> QuerySet[User]:

        return (
            # Use annotate() to temporarily create a field we can use to
            # compare and rank in the QuerySet
            User.objects.annotate(
                full_name_lowercase=Lower("full_name"),
                # Rank: exact match, starts with, or contains
                rank=Case(
                    When(full_name_lowercase=query, then=Value(3)),
                    When(full_name_lowercase__startswith=query, then=Value(2)),
                    When(
                        full_name_lowercase__icontains=query,
                        then=Value(1),
                    ),
                    default=Value(0),
                    output_field=IntegerField(),
                ),
                # Filter out results with no matches
            ).filter(Q(rank__gt=0))
            # Limit so we get maximum 15 results
            .order_by("-rank", "full_name")[:15]
        )


class TagDao:
    @staticmethod
    def normalize_name(name: str) -> str:
        clean = re.sub(r"[^a-z0-9-]", "", name.strip().lower())

        if len(clean) < 2:
            raise ValidationError("Tag must be at least 2 characters long.")

        if len(clean) > 50:
            raise ValidationError("Tag cannot exceed 50 characters.")

        return clean

    @staticmethod
    def create_tag(create_tag_data: CreateTagData) -> Tag:
        clean = TagDao.normalize_name(create_tag_data.name)
        tag, _ = Tag.objects.get_or_create(name=clean)

        return tag

    @staticmethod
    def rename_tag(tag: Tag, name: str) -> Tag:
        clean = TagDao.normalize_name(name)

        if Tag.objects.filter(name=clean).exclude(id=tag.id).exists():
            raise ValidationError("A tag with this name already exists.")

        tag.name = clean
        tag.save()

        return tag


class ReportDao:

    @staticmethod
    def create_report(report_data: CreateReportData) -> Report:
        report = Report.objects.create(
            user_id=report_data.user_id,
            content=report_data.content,
            created_at=report_data.created_at,
        )

        return report

    @staticmethod
    def get_report(id: int) -> typing.Optional[Report]:
        return Report.objects.get(id=id)
