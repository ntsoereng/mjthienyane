from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.conf import settings
from firm.models import AuditEvent, Enquiry, ThrottleBucket
from firm.security import audit


class Command(BaseCommand):
    help = "Delete expired enquiries except legal holds, expired throttle counters and old audit events. Schedule daily."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        now = timezone.now()
        queries = {
            "enquiries": Enquiry.objects.filter(delete_after__lte=now, legal_hold=False),
            "throttle counters": ThrottleBucket.objects.filter(expires_at__lte=now),
            "audit events": AuditEvent.objects.filter(created_at__lt=now - timedelta(days=settings.AUDIT_RETENTION_DAYS)),
        }
        for label, queryset in queries.items():
            if options["dry_run"]:
                self.stdout.write(f"{label}: {queryset.count()} eligible (dry run)")
            else:
                with transaction.atomic():
                    if label == "enquiries":
                        for item in queryset.select_for_update().iterator():
                            audit("enquiry_expired", target=item.pk)
                            item.delete()
                            self.stdout.write("Expired enquiry deleted.")
                    else:
                        count, _ = queryset.delete()
                        self.stdout.write(f"{label}: {count} deleted")
