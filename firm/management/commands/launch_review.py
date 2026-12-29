from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from firm.models import LegalDocument, SiteSettings


class Command(BaseCommand):
    help = "Verify recorded content approvals and required legal pages before enabling a production launch."

    def handle(self, *args, **options):
        firm = SiteSettings.load()
        issues = []
        for field, description in [("contact_details_verified", "Verify the firm's address, email and telephone."), ("practice_areas_verified", "Confirm the advertised services and review all public articles."), ("legal_notices_reviewed", "Have the firm approve its legal notices, hosting providers and retention arrangements.")]:
            if not getattr(firm, field):
                issues.append(description)
        for kind in LegalDocument.Kind.values:
            if not LegalDocument.objects.filter(kind=kind, reviewed=True).exists():
                issues.append(f"Review the {kind} notice.")
        if issues:
            for issue in issues:
                self.stdout.write(f"• {issue}")
            raise CommandError("Launch review incomplete. Review mode remains appropriate; no settings were changed.")
        self.stdout.write(self.style.SUCCESS("Recorded content approvals are complete. Also complete the deployment runbook before enabling SITE_APPROVED=true."))
