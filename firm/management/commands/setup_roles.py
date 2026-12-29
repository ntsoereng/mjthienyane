from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create least-privilege website roles without changing existing group permissions."

    def handle(self, *args, **options):
        roles = {
            "Website editors": [f"{action}_{model}" for model in ["article", "practicearea", "faq", "teammember", "sitesettings"] for action in ["add", "view", "change", "delete"]],
            "Enquiry team": ["view_enquiry", "change_enquiry"],
            "Privacy managers": ["view_enquiry", "change_enquiry", "delete_enquiry", "view_auditevent", "view_legaldocument", "change_legaldocument", "view_legalrevision"],
        }
        for name, codenames in roles.items():
            group, created = Group.objects.get_or_create(name=name)
            if created:
                group.permissions.set(Permission.objects.filter(content_type__app_label="firm", codename__in=codenames))
            self.stdout.write(f"{name}: {'created' if created else 'preserved existing permissions'}")
