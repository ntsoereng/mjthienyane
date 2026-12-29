import time
import ipaddress
from datetime import timedelta

from django.db.models import F
from django.conf import settings
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AuditEvent, ThrottleBucket


def client_address(request):
    """Accept one proxy-overwritten header only from explicitly trusted peers."""
    remote = request.META.get("REMOTE_ADDR", "unknown")
    try:
        peer = ipaddress.ip_address(remote)
        if any(peer in network for network in settings.TRUSTED_PROXY_NETWORKS):
            return str(ipaddress.ip_address(request.META.get("HTTP_X_FIRM_CLIENT_IP", "")))
    except ValueError:
        pass
    return remote


def digest(namespace, value):
    return salted_hmac(namespace, str(value), algorithm="sha256").hexdigest()


def enquiry_network(request):
    """Group temporary IPv6 addresses on one subnet, normalise IPv4 aliases."""
    try:
        address = ipaddress.ip_address(client_address(request))
    except ValueError:
        return "unknown"
    if address.version == 6:
        return str(address.ipv4_mapped or ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def retry_after(namespace, identity, limit, seconds):
    """Consume one slot atomically, or return seconds until this fixed window resets."""
    window, elapsed = divmod(int(time.time()), seconds)
    key = digest(namespace, f"{window}:{identity}")
    ThrottleBucket.objects.get_or_create(key=key, defaults={"expires_at": timezone.now() + timedelta(seconds=seconds)})
    updated = ThrottleBucket.objects.filter(pk=key, count__lt=limit).update(count=F("count") + 1)
    return 0 if updated else seconds - elapsed


def rate_allowed(namespace, identity, limit, seconds):
    return retry_after(namespace, identity, limit, seconds) == 0


def audit(action, actor=None, target=""):
    return AuditEvent.objects.create(action=action, actor=actor if getattr(actor, "is_authenticated", False) else None, target=str(target)[:80])
