from typing import Optional, List
from dataclasses import dataclass
import datetime


@dataclass
class CreateUserData:
    email: str
    password: str


@dataclass
class UpdateUserData:
    id: int
    full_name: Optional[str] = None
    email: Optional[str] = None
    pronouns: Optional[str] = None
    title: Optional[str] = None
    primary_organization: Optional[str] = None
    other_organizations: Optional[str] = None
    other_networks: Optional[str] = None
    about_me: Optional[str] = None
    skills_interests: Optional[str] = None
    profile_image: Optional[str] = None
    profile_header: Optional[str] = None
    remove_profile_header: Optional[bool] = None
    receive_emails: Optional[bool] = None
    show_email: Optional[bool] = None
    show_in_directory: Optional[bool] = None
    allow_dms: Optional[bool] = None
    is_notification_enabled: Optional[bool] = None
    tags: Optional[List[str]] = None
    linkedin_url: Optional[str] = None
    facebook_url: Optional[str] = None
    x_url: Optional[str] = None
    instagram_url: Optional[str] = None
    bluesky_url: Optional[str] = None
    is_verified: Optional[bool] = None


@dataclass
class FilterUserData:
    full_name: Optional[str] = None
    email: Optional[str] = None
    tags: Optional[List[str]] = None


@dataclass
class CreateTagData:
    name: str


@dataclass
class CreateReportData:
    user_id: int
    content: str
    created_at: datetime
