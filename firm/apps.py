from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class FirmAdminConfig(AdminConfig):
    default_site = "firm.admin_site.FirmAdminSite"


class FirmConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "firm"
    verbose_name = "Firm website"

    def ready(self):
        from . import checks, signals  # noqa: F401
