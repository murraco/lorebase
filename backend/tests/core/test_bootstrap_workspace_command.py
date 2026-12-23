from io import StringIO

import pytest
from django.core.management import call_command

from core.factories import UserFactory
from core.models import Membership, User, Workspace

pytestmark = pytest.mark.django_db

_VARIABLES = (
    "LOREBASE_ADMIN_USERNAME",
    "LOREBASE_ADMIN_PASSWORD",
    "LOREBASE_ADMIN_EMAIL",
    "LOREBASE_WORKSPACE_NAME",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def first_user_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOREBASE_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("LOREBASE_ADMIN_PASSWORD", "change-me")
    monkeypatch.setenv("LOREBASE_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("LOREBASE_WORKSPACE_NAME", "My notes")


def run_command() -> str:
    out = StringIO()
    call_command("bootstrap_workspace", stdout=out)
    return out.getvalue()


@pytest.mark.usefixtures("first_user_variables")
def test_first_run_creates_a_superuser_a_workspace_and_an_owner_membership() -> None:
    output = run_command()

    user = User.objects.get(username="admin")
    assert user.is_superuser
    assert user.is_staff
    assert user.email == "admin@example.com"
    assert user.check_password("change-me")

    workspace = Workspace.objects.get()
    assert workspace.name == "My notes"
    membership = Membership.objects.get()
    assert (membership.user, membership.workspace) == (user, workspace)
    assert membership.role == Membership.Role.OWNER
    assert "Created user 'admin'" in output
    assert "change-me" not in output


@pytest.mark.usefixtures("first_user_variables")
def test_second_run_changes_nothing_and_says_so() -> None:
    run_command()

    output = run_command()

    assert User.objects.count() == 1
    assert Workspace.objects.count() == 1
    assert Membership.objects.count() == 1
    assert "nothing changed" in output


def test_without_variables_it_does_nothing_and_says_so() -> None:
    output = run_command()

    assert not User.objects.exists()
    assert not Workspace.objects.exists()
    assert "LOREBASE_ADMIN_USERNAME is not set" in output


def test_username_without_password_creates_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOREBASE_ADMIN_USERNAME", "admin")

    output = run_command()

    assert not User.objects.exists()
    assert not Workspace.objects.exists()
    assert "LOREBASE_ADMIN_PASSWORD is not set" in output


@pytest.mark.usefixtures("first_user_variables")
def test_an_existing_users_password_is_never_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    run_command()
    user = User.objects.get(username="admin")
    user.set_password("chosen-later")
    user.save()
    monkeypatch.setenv("LOREBASE_ADMIN_PASSWORD", "something-else")

    run_command()

    user.refresh_from_db()
    assert user.check_password("chosen-later")


@pytest.mark.usefixtures("first_user_variables")
def test_an_existing_user_without_a_workspace_gets_one_and_keeps_the_password() -> None:
    user = UserFactory(username="admin")
    user.set_password("already-set")
    user.save()

    output = run_command()

    user.refresh_from_db()
    assert user.check_password("already-set")
    assert not user.is_superuser
    membership = Membership.objects.get()
    assert membership.user == user
    assert membership.role == Membership.Role.OWNER
    assert "existing user 'admin'" in output


def test_email_and_workspace_name_are_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOREBASE_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("LOREBASE_ADMIN_PASSWORD", "change-me")

    run_command()

    assert User.objects.get(username="admin").email == ""
    assert Workspace.objects.get().name == "My notes"
