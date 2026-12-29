from django import forms
from django.contrib import admin, messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from .models import Article, AuditEvent, Enquiry, FAQ, LegalDocument, LegalRevision, PracticeArea, SiteSettings, TeamMember
from .security import audit


class AuditedAdmin(admin.ModelAdmin):
    save_on_top = True

    def log_addition(self, request, obj, message):
        audit("content_created", request.user, f"{obj._meta.model_name}:{obj.pk}")
        return super().log_addition(request, obj, message)

    def log_change(self, request, obj, message):
        audit("content_updated", request.user, f"{obj._meta.model_name}:{obj.pk}")
        return super().log_change(request, obj, message)

    def log_deletions(self, request, queryset):
        for obj in queryset:
            audit("content_deleted", request.user, f"{obj._meta.model_name}:{obj.pk}")
        return super().log_deletions(request, queryset)


@admin.register(SiteSettings)
class SiteSettingsAdmin(AuditedAdmin):
    fieldsets = [
        ("Firm identity", {"fields": ("name", "tagline", "address", "postal_address", "phone", "email", "office_hours")}),
        ("Website branding", {"fields": ("logo", "favicon")}),
        ("Homepage & firm introduction", {"fields": ("hero_image", "hero_image_focus", "hero_heading", "hero_description", "about_image", "about_image_alt", "firm_introduction")}),
        ("Enquiries & launch review", {"fields": ("accepting_enquiries", "contact_details_verified", "practice_areas_verified", "legal_notices_reviewed"), "description": "Confirm all three review steps before production launch. Deployment also requires the SITE_APPROVED environment flag."}),
    ]

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PracticeArea)
class PracticeAreaAdmin(AuditedAdmin):
    list_display = ["title", "published", "order", "updated_at"]
    list_filter = ["published"]
    search_fields = ["title", "summary"]
    prepopulated_fields = {"slug": ("title",)}
    fields = ["title", "slug", "summary", "body", "topics", "published", "order"]


@admin.register(Article)
class ArticleAdmin(AuditedAdmin):
    list_display = ["title", "category", "published", "published_at", "reviewed_by"]
    list_filter = ["published", "category"]
    search_fields = ["title", "summary"]
    prepopulated_fields = {"slug": ("title",)}
    fieldsets = [(None, {"fields": ["title", "slug", "category", "summary", "featured_image", "featured_image_alt", "body"]}), ("Publication", {"fields": ["published", "published_at", "reviewed_by", "reading_minutes", "order"]})]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "published_at":
            date, time = field.widget.widgets
            date.attrs["aria-label"] = "Publication date"
            time.attrs["aria-label"] = "Publication time"
        return field


@admin.register(FAQ)
class FAQAdmin(AuditedAdmin):
    list_display = ["question", "published", "order"]
    list_filter = ["published"]


@admin.register(LegalDocument)
class LegalDocumentAdmin(AuditedAdmin):
    list_display = ["title", "version", "effective_date", "reviewed"]
    fields = ["kind", "title", "version", "introduction", "body", "effective_date", "reviewed"]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LegalRevision)
class LegalRevisionAdmin(admin.ModelAdmin):
    list_display = ["title", "version", "effective_date", "archived_at"]
    list_filter = ["kind"]
    readonly_fields = ["kind", "version", "title", "introduction", "body", "effective_date", "archived_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TeamMember)
class TeamMemberAdmin(AuditedAdmin):
    list_display = ["name", "role", "published", "order"]


class EnquiryAdminForm(forms.ModelForm):
    internal_notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 5}), help_text="Encrypted. Keep notes proportionate. Put client casework in the firm's approved case management system.")

    class Meta:
        model = Enquiry
        fields = ["status", "assigned_to", "legal_hold"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.encrypted_payload:
            self.fields["internal_notes"].initial = self.instance.details.get("notes", "")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("legal_hold") and not cleaned.get("internal_notes", "").strip():
            raise forms.ValidationError("Record the reason and review date for a legal hold in the encrypted notes.")
        return cleaned


@admin.register(Enquiry)
class EnquiryAdmin(admin.ModelAdmin):
    form = EnquiryAdminForm
    list_display = ["reference", "status", "assigned_to", "created_at", "delete_after", "legal_hold"]
    list_filter = ["status", "legal_hold", "assigned_to"]
    readonly_fields = ["reference", "submitted_name", "submitted_email", "submitted_phone", "submitted_area", "contact_preference", "submitted_message", "created_at", "delete_after", "consent_version"]
    fieldsets = [
        ("Protected enquiry", {"fields": ["reference", "submitted_name", "submitted_email", "submitted_phone", "submitted_area", "contact_preference", "submitted_message"]}),
        ("Workflow", {"fields": ["status", "assigned_to", "internal_notes"]}),
        ("Privacy & retention", {"fields": ["created_at", "delete_after", "consent_version", "legal_hold"]}),
    ]
    actions = None

    @admin.display(description="Reference")
    def reference(self, obj):
        return str(obj.pk)[:8].upper()

    @admin.display(description="Name")
    def submitted_name(self, obj):
        return obj.details.get("full_name", "")

    @admin.display(description="Email")
    def submitted_email(self, obj):
        return obj.details.get("email", "")

    @admin.display(description="Telephone")
    def submitted_phone(self, obj):
        return obj.details.get("phone", "") or "Not provided"

    @admin.display(description="Area of enquiry")
    def submitted_area(self, obj):
        return obj.details.get("area", "") or "Not specified"

    @admin.display(description="Preferred contact")
    def contact_preference(self, obj):
        return obj.details.get("preferred_contact", "")

    @admin.display(description="Introduction")
    def submitted_message(self, obj):
        return obj.details.get("message", "")

    def changelist_view(self, request, extra_context=None):
        if self.has_view_permission(request):
            audit("enquiry_inbox_viewed", request.user)
        return super().changelist_view(request, extra_context)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        if object_id and self.has_view_permission(request):
            audit("enquiry_opened", request.user, object_id)
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        details = obj.details
        details["notes"] = form.cleaned_data.get("internal_notes", "")
        obj.set_details(details)
        super().save_model(request, obj, form, change)
        audit("enquiry_updated", request.user, obj.pk)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and obj.legal_hold)

    def delete_model(self, request, obj):
        if obj.legal_hold:
            raise PermissionDenied
        audit("enquiry_deleted", request.user, obj.pk)
        super().delete_model(request, obj)


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "actor", "action", "target"]
    list_filter = ["action"]
    readonly_fields = ["created_at", "actor", "action", "target"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
