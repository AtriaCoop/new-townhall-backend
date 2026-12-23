import logging
from django.forms import ValidationError
from django.core.validators import EmailValidator
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.hashers import make_password
from django.db.models.query import QuerySet
import typing
from .models import User, Report, Tag
from .types import (
    CreateUserData,
    UpdateUserData,
    FilterUserData,
    CreateReportData,
    CreateTagData,
)
from .daos import UserDao, ReportDao, TagDao


logger = logging.getLogger(__name__)


class UserServices:

    def validate_user(email: str, password: str) -> None:
        # Validates the email
        validator = EmailValidator()
        try:
            validator(email)
        except ValidationError:
            logger.error(f"Invalid email format: {email}")
            raise ValidationError("Invalid email format.")

        # Validates the password
        try:
            validate_password(password)
        except ValidationError as e:
            logger.error(
                f"Password validation error for email: {email} | "
                f"Reason: {e.messages}"
            )
            raise ValidationError(e.messages[0])

        # Prevent emails that are too similar to the password
        email_lower = email.lower()
        pwd_lower = password.lower()
        if email_lower in pwd_lower or pwd_lower in email_lower:
            logger.error(f"Password is too similar to the email: {email}")
            raise ValidationError("Password is too similar to the email.")

        # Add any additional validation logic here

    def create_user(create_user_data: CreateUserData) -> User:
        try:
            if User.objects.filter(email=create_user_data.email).exists():
                raise ValidationError("A User with this email already exists.")
            UserServices.validate_user(
                create_user_data.email,
                create_user_data.password,
            )
            create_user_data.password = make_password(create_user_data.password)
            user = UserDao.create_user(create_user_data=create_user_data)

            return user
        except ValidationError:
            raise

    def get_user(id: int) -> typing.Optional[User]:
        try:
            user = UserDao.get_user(id=id)
            return user
        except User.DoesNotExist:
            raise ValidationError(f"User with the given id: {id}, does not exist.")

    def get_user_all(
        filter_user_data: typing.Optional[FilterUserData] = None,
    ) -> QuerySet[User]:
        if filter_user_data is not None:
            filters = {}
            if filter_user_data.full_name:
                filters["full_name__icontains"] = filter_user_data.full_name
            if filter_user_data.email:
                filters["email__iexact"] = filter_user_data.email

            users = (
                UserDao.filter_all_users(filtersDict=filters)
                if filters
                else UserDao.get_user_all()
            )

            if filter_user_data.tags:
                users = users.filter(tags__name__in=filter_user_data.tags).distinct()

            return users
        else:
            return UserDao.get_user_all()

    def update_user(update_user_data: UpdateUserData) -> User:
        try:
            user = User.objects.get(id=update_user_data.id)
        except User.DoesNotExist:
            raise ValidationError("User does not exist.")

        if update_user_data.full_name is not None:
            user.full_name = update_user_data.full_name

        if update_user_data.email is not None:
            user.email = update_user_data.email

        if update_user_data.pronouns is not None:
            user.pronouns = update_user_data.pronouns

        if update_user_data.title is not None:
            user.title = update_user_data.title

        if update_user_data.primary_organization is not None:
            user.primary_organization = update_user_data.primary_organization

        if update_user_data.other_organizations is not None:
            user.other_organizations = update_user_data.other_organizations

        if update_user_data.other_networks is not None:
            user.other_networks = update_user_data.other_networks

        if update_user_data.about_me is not None:
            user.about_me = update_user_data.about_me

        if update_user_data.skills_interests is not None:
            user.skills_interests = update_user_data.skills_interests

        if update_user_data.profile_image is not None:
            user.profile_image = update_user_data.profile_image

        if update_user_data.remove_profile_header:
            user.profile_header = None
        elif update_user_data.profile_header is not None:
            user.profile_header = update_user_data.profile_header

        if update_user_data.linkedin_url is not None:
            user.linkedin_url = update_user_data.linkedin_url

        if update_user_data.facebook_url is not None:
            user.facebook_url = update_user_data.facebook_url

        if update_user_data.x_url is not None:
            user.x_url = update_user_data.x_url

        if update_user_data.instagram_url is not None:
            user.instagram_url = update_user_data.instagram_url

        if update_user_data.bluesky_url is not None:
            user.bluesky_url = update_user_data.bluesky_url

        if update_user_data.receive_emails is not None:
            user.receive_emails = update_user_data.receive_emails

        if update_user_data.show_email is not None:
            user.show_email = update_user_data.show_email

        if update_user_data.show_in_directory is not None:
            user.show_in_directory = update_user_data.show_in_directory

        if update_user_data.allow_dms is not None:
            user.allow_dms = update_user_data.allow_dms

        if update_user_data.is_notification_enabled is not None:
            user.is_notification_enabled = update_user_data.is_notification_enabled

        if update_user_data.tags is not None:
            tags = Tag.objects.filter(name__in=update_user_data.tags)
            user.tags.set(tags)

        if update_user_data.is_verified is not None:
            user.is_verified = update_user_data.is_verified

        user.save()
        return user

    def delete_user(id: int) -> None:
        try:
            UserDao.delete_user(user_id=id)
        except User.DoesNotExist:
            raise ValidationError(f"User with the given id: {id}, does not exist.")

    def search_users_for_mention(query: str) -> QuerySet[User]:

        if not query or not isinstance(query, str):
            # Return empty QuerySet
            return User.objects.none()

        # Normalize input to remove white spaces and convert to lowercase
        query = query.strip().lower()

        try:
            search_results = UserDao.search_users(query)
            return search_results
        except ValueError:
            raise ValueError("Error searching users")

    def get_all_tags() -> QuerySet[Tag]:
        return UserDao.get_all_tags()

    def get_tags_given_prefix(prefix: str) -> typing.List[str]:
        tags = UserDao.get_tags_given_prefix(prefix=prefix)
        return [tag.name for tag in tags]

    def get_tags_for_user(user_id: int) -> QuerySet[Tag]:
        try:
            tags = UserDao.get_tags_for_user(user_id=user_id)
            return tags
        except User.DoesNotExist:
            raise ValidationError(f"User with the given id: {user_id}, does not exist.")

    def get_users_by_tags(tag_names: typing.List[str]) -> QuerySet[User]:
        return UserDao.get_users_by_tags(tag_names=tag_names)


class TagServices:
    @staticmethod
    def create_or_get_tag(create_tag_data: CreateTagData) -> Tag:
        tag = TagDao.create_tag(create_tag_data=create_tag_data)
        return tag


class ReportServices:
    @staticmethod
    def create_report(create_report_data: CreateReportData) -> Report:
        report = ReportDao.create_report(report_data=create_report_data)
        return report

    @staticmethod
    def get_report(id: int) -> typing.Optional[Report]:
        try:
            report = ReportDao.get_report(id=id)
            return report
        except Report.DoesNotExist:
            raise ValidationError(f"Report with the given id: {id}, does not exist.")
