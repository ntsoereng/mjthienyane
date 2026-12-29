import getpass
import os
from pathlib import Path

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django_otp import user_has_device
from django_otp.plugins.otp_totp.models import TOTPDevice

from firm.authenticators import (
    DEVICE_NAME, PAIRING_LIFETIME, PAIRING_NAME, discard_qr,
    local_setup_enabled, pairing_file, revoke_sessions,
)
from firm.security import audit


def write_qr(device, path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        raise CommandError("Use a new, writable private QR file path.") from exc
    try:
        with os.fdopen(fd, "wb") as handle:
            qrcode.make(device.config_url, image_factory=qrcode.image.svg.SvgPathFillImage).save(handle)
    except BaseException:
        discard_qr(path)
        raise


class Command(BaseCommand):
    help = "Pair a staff authenticator on a trusted terminal. Verify identity before replacing a device."

    def add_arguments(self, parser):
        parser.add_argument("username")
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--qr-file", help="Absolute private path outside public directories. Removed after verification.")
        mode.add_argument("--prepare-local", action="store_true",
                          help="Development only. Finish initial pairing at the next local sign-in within 24 hours.")
        parser.add_argument("--replace", action="store_true",
                            help="Replace one existing TOTP device after successful terminal verification.")

    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["username"], is_active=True, is_staff=True).first()
        if not user:
            raise CommandError("An active staff account is required.")
        if options["prepare_local"]:
            if options["replace"] or not local_setup_enabled():
                raise CommandError("Local pairing is only for first-time setup on a development SQLite database.")
            self.prepare_local(user)
            return

        path = Path(options["qr_file"]).expanduser()
        if not path.is_absolute():
            raise CommandError("Use an absolute, non-public path for the QR file.")
        parent = path.parent.resolve()
        public_dirs = [settings.STATIC_ROOT, *settings.STATICFILES_DIRS, settings.BASE_DIR / "artifacts"]
        if "static" in parent.parts or "staticfiles" in parent.parts or any(
            parent.is_relative_to(Path(root).resolve()) for root in public_dirs
        ):
            raise CommandError("Use an absolute, non-public path for the QR file.")

        existing = list(TOTPDevice.objects.filter(user=user, confirmed=True).values_list("pk", flat=True))
        if options["replace"] and len(existing) != 1:
            raise CommandError("Replacement requires exactly one existing confirmed authenticator.")
        if existing and not options["replace"]:
            raise CommandError("Already enrolled. Verify identity before using --replace.")

        # Keep the new credential out of the database until the operator is
        # ready. Never hold a database transaction open during the prompt.
        device = TOTPDevice(user=user, name=DEVICE_NAME, confirmed=False)
        write_qr(device, path)
        try:
            self.stdout.write("Open the private QR file locally, scan it, then enter the current code here.")
            token = getpass.getpass("Authenticator code (hidden): ")
            with transaction.atomic():
                user = self.lock_user(user)
                current = list(TOTPDevice.objects.filter(user=user, confirmed=True).values_list("pk", flat=True))
                if current != existing:
                    raise CommandError("Authenticator settings changed. Start again.")
                device.save()
                if not device.verify_token(token):
                    raise CommandError("Code not verified. No authenticator settings were changed.")
                device.confirmed = True
                device.save(update_fields=["confirmed"])
                self.remove_pending(user)
                if existing:
                    TOTPDevice.objects.filter(user=user, pk=existing[0]).delete()
                    revoke_sessions(user)
                audit("staff_authenticator_replaced" if existing else "staff_authenticator_enrolled", user)
        finally:
            discard_qr(path)
        self.stdout.write(self.style.SUCCESS("Authenticator confirmed. Wait for the next code before signing in."))

    @staticmethod
    def lock_user(user):
        current = get_user_model().objects.select_for_update().filter(pk=user.pk, is_active=True, is_staff=True).first()
        if not current or current.password != user.password or current.username != user.username:
            raise CommandError("Account settings changed. Start again.")
        return current

    @staticmethod
    def remove_pending(user):
        for pending in TOTPDevice.objects.filter(user=user, confirmed=False, name=PAIRING_NAME):
            path = pairing_file(pending)
            pending.delete()
            transaction.on_commit(lambda path=path: discard_qr(path))

    def prepare_local(self, user):
        path = None
        try:
            with transaction.atomic():
                user = self.lock_user(user)
                if user_has_device(user):
                    raise CommandError("Already enrolled. Use the trusted terminal procedure to replace a device.")
                current = TOTPDevice.objects.filter(user=user, confirmed=False, name=PAIRING_NAME).first()
                if (current and current.created_at and current.created_at >= timezone.now() - PAIRING_LIFETIME
                        and pairing_file(current).is_file()):
                    raise CommandError(f"Pairing already prepared. Open the private file {pairing_file(current)}")
                self.remove_pending(user)
                device = TOTPDevice.objects.create(user=user, name=PAIRING_NAME, confirmed=False)
                destination = pairing_file(device)
                write_qr(device, destination)
                path = destination
                audit("staff_authenticator_prepared", user)
        except BaseException:
            if path:
                discard_qr(path)
            raise
        self.stdout.write(self.style.SUCCESS(
            f"Private pairing file created at {path}\n"
            "Scan it privately and sign in at /staff/ on this computer within 24 hours. "
            "The first accepted code completes pairing and removes the file."
        ))
