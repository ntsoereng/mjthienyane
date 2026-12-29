from django.db.models import Count
from django_otp.admin import OTPAdminSite

from .models import Article, AuditEvent, Enquiry, LegalDocument, SiteSettings
from .staff_login import StaffLoginView


class FirmAdminSite(OTPAdminSite):
    site_header = "M.J. Thienyane & Associates"
    site_title = "Firm administration"
    index_title = "Your firm, at a glance"
    index_template = "admin/firm_index.html"
    login_template = "admin/firm_login.html"

    def login(self, request, extra_context=None):
        request.current_app = self.name
        context = {**self.each_context(request), "title": "Sign in", **(extra_context or {})}
        return StaffLoginView.as_view(
            administration=True, template_name=self.login_template, extra_context=context,
        )(request)

    def index(self, request, extra_context=None):
        context = extra_context or {}
        context["launch_settings"] = SiteSettings.load()
        context["notices_to_review"] = LegalDocument.objects.filter(reviewed=False).count()
        context["article_count"] = Article.objects.filter(published=True).count()
        if request.user.has_perm("firm.view_enquiry"):
            context["inbox_counts"] = dict(Enquiry.objects.values("status").annotate(total=Count("id")).values_list("status", "total"))
            context["recent_enquiries"] = Enquiry.objects.all()[:5]
            context["show_inbox"] = True
        if request.user.has_perm("firm.view_auditevent"):
            context["recent_audit"] = AuditEvent.objects.select_related("actor")[:6]
        return super().index(request, extra_context=context)
