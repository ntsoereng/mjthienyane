from django.conf import settings
from django.core.checks import Error, Tags, Warning, register


@register(Tags.security, deploy=True)
def production_checks(app_configs, **kwargs):
    issues = []
    if not settings.PRODUCTION:
        issues.append(Warning("DJANGO_ENV is not production. Development settings are for loopback preview only.", id="firm.W001"))
    if not settings.SITE_APPROVED:
        issues.append(Warning("Site is in review mode and search indexing is disabled. Run launch_review before setting SITE_APPROVED=true.", id="firm.W002"))
    if settings.PRODUCTION and settings.INTAKE_ENABLED and settings.EMAIL_BACKEND.endswith("dummy.EmailBackend"):
        issues.append(Warning("Enquiries are stored but email notifications are disabled; staff must monitor the workspace inbox.", id="firm.W003"))
    if settings.ENQUIRY_ENCRYPTION_KEYS and settings.ENQUIRY_ENCRYPTION_KEYS[0] == settings.SECRET_KEY:
        issues.append(Error("Enquiry encryption must use an independent key.", id="firm.E001"))
    return issues
