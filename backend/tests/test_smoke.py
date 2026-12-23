from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.test import Client
from django.urls import reverse


def test_test_settings_are_active() -> None:
    assert settings.DEBUG is False
    assert settings.PASSWORD_HASHERS == ["django.contrib.auth.hashers.MD5PasswordHasher"]


def test_files_saved_by_tests_stay_out_of_the_developers_storage() -> None:
    real_storage = (Path(settings.BASE_DIR) / "storage").resolve()

    assert not Path(default_storage.location).resolve().is_relative_to(real_storage)


def test_admin_login_page_resolves() -> None:
    """Exercises URLConf, middleware, and templates together."""
    response = Client().get(reverse("admin:login"))

    assert response.status_code == 200
