from django.test import TestCase
from django.core.management import call_command
from users.types import CreateTagData
from users.services import TagServices
from users.models import Tag


class TestTagService(TestCase):
    def setUp(self):
        call_command("loaddata", "fixtures/tag_fixture.json", verbosity=0)

    def test_create_tag_success(self):
        # Arrange
        create_tag_data = CreateTagData(name="Python")

        # Act
        tag = TagServices.create_or_get_tag(create_tag_data)

        # Assert
        assert tag.name == "python"
        assert tag.history is not None

    def test_get_tag_success(self):
        # Arrange
        create_tag_data = CreateTagData(name="Django")

        # Act
        tag = TagServices.create_or_get_tag(create_tag_data)

        # Assert
        self.assertEqual(tag.id, 1)
        self.assertEqual(tag.name, "django")
        self.assertEqual(Tag.objects.filter(name="django").count(), 1)

    def test_create_tag_normalize(self):
        # Arrange
        # add some leading and trailing spaces
        create_tag_data = CreateTagData(name="        sql       ")

        # Act
        tag = TagServices.create_or_get_tag(create_tag_data)

        # Assert
        assert tag.name == "sql"
        assert tag.history is not None
