"""Trusted local pairing and device selection shared by both staff sign-ins."""
import ipaddress
import logging
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone
from django_otp import devices_for_user
from django_otp.plugins.otp_totp.models import TOTPDevice

from .security import digest

logger = logging.getLogger(__name__)

DEVICE_NAME = "Staff authenticator"
PAIRING_NAME = "Pending local pairing"
PAIRING_LIFETIME = timedelta(hours=24)


def local_setup_enabled():
    return (
        settings.ENVIRONMENT == "development" and not settings.PRODUCTION
        and settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    )


def pairing_file(device):
    # A private file provisioned by the operator is required in addition to
    # the unconfirmed row. Never expose this directory or the QR over HTTP.
    tag = digest("local-pairing", f"{device.user_id}:{device.pk}:{device.key}")[:16]
    return Path(settings.LOCAL_DIR) / f"authenticator-{tag}.svg"


def discard_qr(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove a private authenticator QR. Delete it manually.")


def login_devices(user, request, *, for_verify=False):
    devices = list(devices_for_user(user, confirmed=True, for_verify=for_verify))
    if devices or not local_setup_enabled():
        return devices
    try:
        local = ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")).is_loopback
    except ValueError:
        local = False
    if not local:
        return []
    pending = TOTPDevice.objects.filter(user=user, confirmed=False, name=PAIRING_NAME)
    if for_verify:
        pending = pending.select_for_update()
    device = pending.order_by("-created_at").first()
    if not device or not device.created_at or device.created_at < timezone.now() - PAIRING_LIFETIME:
        return []
    path = pairing_file(device)
    return [device] if not path.is_symlink() and path.is_file() else []


def revoke_sessions(user):
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        data = session.get_decoded()
        if data.get("_auth_user_id") == str(user.pk) or data.get("staff_challenge", {}).get("uid") == user.pk:
            session.delete()
