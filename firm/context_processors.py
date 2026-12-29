from django.conf import settings
from .models import SiteSettings


def site_context(request):
    firm = SiteSettings.load()
    user = getattr(request, "user", None)
    return {
        "firm": firm,
        "show_branding": (
            not settings.PRODUCTION
            or (user and user.is_staff and user.is_verified())
            or (settings.SITE_APPROVED and firm.ready_for_launch)
        ),
        "site_origin": settings.SITE_URL,
        "preview_mode": not settings.SITE_APPROVED,
        "intake_enabled": settings.INTAKE_ENABLED and firm.accepting_enquiries,
        "canonical_url": settings.SITE_URL + request.path,
    }
