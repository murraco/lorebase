import os
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Membership, User, Workspace

_DEFAULT_WORKSPACE_NAME = "My notes"


class Command(BaseCommand):
    help = (
        "Create the first user (a superuser), its workspace and the owner membership "
        "from LOREBASE_ADMIN_USERNAME, LOREBASE_ADMIN_PASSWORD, LOREBASE_ADMIN_EMAIL and "
        "LOREBASE_WORKSPACE_NAME. Safe to run on every start: it does nothing when the "
        "variables are not set or the user already has a workspace, and it never "
        "changes an existing user's password."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        username = os.environ.get("LOREBASE_ADMIN_USERNAME", "").strip()
        if not username:
            self.stdout.write("LOREBASE_ADMIN_USERNAME is not set: no user or workspace created.")
            return

        with transaction.atomic():
            user = User.objects.filter(username=username).first()
            created_user = False
            if user is None:
                password = os.environ.get("LOREBASE_ADMIN_PASSWORD", "")
                if not password:
                    # A user nobody can sign in as is worse than no user.
                    self.stdout.write(
                        f"LOREBASE_ADMIN_PASSWORD is not set: user '{username}' not created."
                    )
                    return
                user = User.objects.create_superuser(
                    username=username,
                    email=os.environ.get("LOREBASE_ADMIN_EMAIL", "").strip(),
                    password=password,
                )
                created_user = True
            elif user.memberships.exists():
                self.stdout.write(f"User '{username}' already has a workspace: nothing changed.")
                return

            workspace_name = (
                os.environ.get("LOREBASE_WORKSPACE_NAME", "").strip() or _DEFAULT_WORKSPACE_NAME
            )
            workspace = Workspace.objects.create(name=workspace_name)
            Membership.objects.create(user=user, workspace=workspace, role=Membership.Role.OWNER)

        if created_user:
            message = f"Created user '{username}' and workspace '{workspace_name}' (owner)."
        else:
            message = (
                f"Created workspace '{workspace_name}' for existing user '{username}' (owner)."
            )
        self.stdout.write(self.style.SUCCESS(message))
