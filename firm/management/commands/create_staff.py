import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from firm.security import audit
from firm.workspace.forms import ROLE_NAMES


class Command(BaseCommand):
    help = "Provision an individual workspace account without Django admin. Prompts privately for a password."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--role", required=True, choices=ROLE_NAMES)
        parser.add_argument("--email", default="")

    def handle(self, *args, **options):
        users = get_user_model()
        if users.objects.filter(username=options["username"]).exists():
            raise CommandError("That username already exists; no account was changed.")
        role = Group.objects.filter(name=options["role"]).first()
        if not role:
            raise CommandError("Run setup_roles before provisioning staff.")
        user = users(username=options["username"], email=options["email"], is_staff=True, is_active=True, is_superuser=False)
        password = getpass.getpass("Password (hidden): ")
        if password != getpass.getpass("Confirm password (hidden): "):
            raise CommandError("Passwords did not match; no account was created.")
        try:
            validate_password(password, user=user)
            user.set_password(password)
            user.full_clean()
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        with transaction.atomic():
            user.save()
            user.groups.add(role)
            audit("staff_account_created", target=f"staff:{user.pk}")
        self.stdout.write(self.style.SUCCESS("Staff account created. Enroll its authenticator with enroll_totp before signing in at /staff/."))
