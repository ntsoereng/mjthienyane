from django.core.management.base import BaseCommand
from django.db import transaction
from firm.crypto import cipher
from firm.models import Enquiry
from firm.security import audit


class Command(BaseCommand):
    help = "Re-encrypt all enquiries with the first configured key; retain old keys until backup expiry."

    def handle(self, *args, **options):
        count = 0
        for identifier in Enquiry.objects.values_list("pk", flat=True).iterator():
            with transaction.atomic():
                item = Enquiry.objects.select_for_update().get(pk=identifier)
                item.encrypted_payload = cipher().rotate(item.encrypted_payload.encode("ascii")).decode("ascii")
                item.save(update_fields=["encrypted_payload"])
                count += 1
        audit("enquiry_keys_rotated")
        self.stdout.write(self.style.SUCCESS(f"Rotated {count} encrypted records. No enquiry content was output."))
