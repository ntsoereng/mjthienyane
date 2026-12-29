import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, Count
from django.db.models.functions import Cast
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_otp.plugins.otp_totp.models import TOTPDevice

from firm.authenticators import revoke_sessions
from firm.models import Article, AuditEvent, Enquiry, LegalDocument, LegalRevision, PracticeArea, SiteSettings
from firm.security import audit
from .access import require_permission, staff_required
from .content import SECTIONS, visible_sections
from .forms import EnquiryWorkflowForm, FirmSettingsForm, ROLE_NAMES, StaffAccessForm


def workspace_render(request, template, context=None, status=200):
    base = {"workspace_sections": visible_sections(request.user), "workspace_title": "Overview", "workspace_page": "overview"}
    base.update(context or {})
    return render(request, f"workspace/{template}", base, status=status)


@require_POST
def sign_out(request):
    logout(request)
    return redirect("workspace:login")


@staff_required
@require_GET
def home(request):
    context = {"firm_settings": SiteSettings.load(), "notice_count": LegalDocument.objects.filter(reviewed=False).count(), "resource_count": Article.objects.filter(published=True, published_at__lte=timezone.now()).count() if request.user.has_perm("firm.view_article") else None}
    if request.user.has_perm("firm.view_enquiry"):
        context["enquiry_counts"] = dict(Enquiry.objects.values("status").annotate(total=Count("id")).values_list("status", "total"))
        context["recent_enquiries"] = list(Enquiry.objects.select_related("assigned_to")[:6])
        audit("enquiry_inbox_viewed", request.user)
    if request.user.has_perm("firm.view_auditevent"):
        context["recent_activity"] = list(AuditEvent.objects.select_related("actor")[:5])
        for event in context["recent_activity"]:
            event.display_action = event.action.replace("_", " ").capitalize()
    return workspace_render(request, "home.html", context)


@staff_required
@require_GET
def enquiry_list(request):
    require_permission(request.user, "firm.view_enquiry")
    queryset = Enquiry.objects.select_related("assigned_to")
    selected_status = request.GET.get("status", "")
    assigned = request.GET.get("assigned", "")
    reference = request.GET.get("reference", "").strip()[:36]
    if selected_status in Enquiry.Status.values:
        queryset = queryset.filter(status=selected_status)
    if assigned == "me":
        queryset = queryset.filter(assigned_to=request.user)
    elif assigned == "unassigned":
        queryset = queryset.filter(assigned_to__isnull=True)
    if reference:
        if re.fullmatch(r"[a-fA-F0-9-]{1,36}", reference):
            queryset = queryset.annotate(reference_text=Cast("id", CharField())).filter(reference_text__istartswith=reference)
        else:
            queryset = queryset.none()
    enquiries = Paginator(queryset, 25).get_page(request.GET.get("page"))
    audit("enquiry_inbox_viewed", request.user)
    return workspace_render(request, "enquiries.html", {"workspace_title": "Enquiries", "workspace_page": "enquiries", "enquiries": enquiries, "statuses": Enquiry.Status.choices, "selected_status": selected_status, "assigned_filter": assigned, "reference_filter": reference})


@staff_required
@sensitive_post_parameters("internal_notes")
@require_http_methods(["GET", "POST"])
def enquiry_detail(request, identifier):
    require_permission(request.user, "firm.view_enquiry")
    can_change = request.user.has_perm("firm.change_enquiry")
    can_delete = request.user.has_perm("firm.delete_enquiry")
    with transaction.atomic():
        queryset = Enquiry.objects.select_related("assigned_to")
        if request.method == "POST":
            require_permission(request.user, "firm.change_enquiry")
            queryset = queryset.select_for_update(of=("self",))
        enquiry = get_object_or_404(queryset, pk=identifier)
        details = enquiry.details
        form = EnquiryWorkflowForm(request.POST if request.method == "POST" else None, instance=enquiry, can_manage_retention=can_delete)
        if request.method == "POST" and form.is_valid():
            item = form.save(commit=False)
            details["notes"] = form.cleaned_data["internal_notes"]
            item.set_details(details)
            item.save()
            audit("enquiry_updated", request.user, item.pk)
            messages.success(request, "Enquiry updated.")
            return redirect("workspace:enquiry_detail", identifier=item.pk)
        audit("enquiry_opened", request.user, enquiry.pk)
    area_slug = details.get("area", "")
    area_label = PracticeArea.objects.filter(slug=area_slug).values_list("title", flat=True).first() or area_slug.replace("-", " ").capitalize()
    return workspace_render(request, "enquiry_detail.html", {"workspace_title": "Enquiry " + str(enquiry.pk)[:8].upper(), "workspace_page": "enquiries", "enquiry": enquiry, "details": details, "area_label": area_label, "form": form, "can_change": can_change, "can_delete": can_delete and not enquiry.legal_hold}, status=422 if request.method == "POST" else 200)


@staff_required
@require_http_methods(["GET", "POST"])
def enquiry_delete(request, identifier):
    require_permission(request.user, "firm.delete_enquiry")
    with transaction.atomic():
        enquiry = get_object_or_404(Enquiry.objects.select_for_update(), pk=identifier)
        if enquiry.legal_hold:
            raise PermissionDenied("This enquiry is preserved under a legal hold.")
        if request.method == "POST" and request.POST.get("confirm") == "delete":
            audit("enquiry_deleted", request.user, enquiry.pk)
            enquiry.delete()
            messages.success(request, "The enquiry and its private notes were deleted.")
            return redirect("workspace:enquiries")
    return workspace_render(request, "confirm_delete.html", {"workspace_title": "Delete enquiry", "workspace_page": "enquiries", "object_label": str(enquiry), "cancel_url": reverse("workspace:enquiry_detail", args=[enquiry.pk]), "deletion_note": "This permanently deletes the enquiry's contact details, introduction and notes. The audit retains an opaque reference. Backups follow the firm's approved expiry policy."}, status=422 if request.method == "POST" else 200)


def get_section(key):
    try:
        return SECTIONS[key]
    except KeyError:
        raise Http404 from None


def can_view_section(user, section):
    if not (user.has_perm(section.permission("view")) or user.has_perm(section.permission("change"))):
        raise PermissionDenied


@staff_required
@require_GET
def content_list(request, section_key):
    section = get_section(section_key)
    can_view_section(request.user, section)
    records_page = Paginator(section.model.objects.all(), 25).get_page(request.GET.get("page"))
    records = []
    for item in records_page:
        record = {"item": item, "title": str(item), "edit_url": reverse("workspace:content_edit", args=[section.key, item.pk])}
        if isinstance(item, LegalDocument):
            record.update(status="Reviewed" if item.reviewed else "Needs review", detail=f"Version {item.version}")
        elif isinstance(item, Article) and item.published and item.published_at > timezone.now():
            record.update(status="Scheduled", detail=timezone.localtime(item.published_at).strftime("%d %b %Y, %H:%M"))
        else:
            record.update(status="Published" if item.published else "Draft", detail=getattr(item, "summary", "") or getattr(item, "role", ""))
        records.append(record)
    records_page.object_list = records
    return workspace_render(request, "content_list.html", {"workspace_title": section.title, "workspace_page": section.key, "section": section, "records": records_page, "can_create": section.can_create and request.user.has_perm(section.permission("add")), "can_change": request.user.has_perm(section.permission("change"))})


@staff_required
@require_http_methods(["GET", "POST"])
def content_edit(request, section_key, identifier=None):
    section = get_section(section_key)
    creating = identifier is None
    if creating:
        if not section.can_create:
            raise PermissionDenied
        require_permission(request.user, section.permission("add"))
    else:
        can_view_section(request.user, section)
    can_change = creating or request.user.has_perm(section.permission("change"))
    if request.method == "POST" and not can_change:
        raise PermissionDenied
    with transaction.atomic():
        item = None if creating else get_object_or_404(section.model.objects.select_for_update() if request.method == "POST" else section.model.objects, pk=identifier)
        form = section.form_class()(request.POST if request.method == "POST" else None, request.FILES or None, instance=item)
        if request.method == "POST" and form.is_valid():
            item = form.save()
            audit("content_created" if creating else "content_updated", request.user, f"{item._meta.model_name}:{item.pk}")
            messages.success(request, "Your changes were saved.")
            return redirect("workspace:content_list", section_key=section.key)
        if not can_change:
            for field in form.fields.values():
                field.disabled = True
    history_url = reverse("workspace:notice_history", args=[item.pk]) if isinstance(item, LegalDocument) and request.user.has_perm("firm.view_legalrevision") else None
    public_available = item and (isinstance(item, LegalDocument) or (getattr(item, "published", False) and not (isinstance(item, Article) and item.published_at > timezone.now())))
    preview_url = reverse("workspace:content_preview", args=[section.key, item.pk]) if item and section.key in {"resources", "areas"} else None
    return workspace_render(request, "editor.html", {"workspace_title": ("Add " if creating else "Edit ") + section.singular, "workspace_page": section.key, "section": section, "form": form, "can_change": can_change, "cancel_url": reverse("workspace:content_list", args=[section.key]), "delete_url": reverse("workspace:content_delete", args=[section.key, item.pk]) if item and section.can_delete and request.user.has_perm(section.permission("delete")) else None, "history_url": history_url, "preview_url": preview_url, "public_url": item.get_absolute_url() if public_available and hasattr(item, "get_absolute_url") else None}, status=422 if request.method == "POST" else 200)


@staff_required
@require_GET
def content_preview(request, section_key, identifier):
    section = get_section(section_key)
    if section.key not in {"resources", "areas"}:
        raise Http404
    can_view_section(request.user, section)
    item = get_object_or_404(section.model, pk=identifier)
    context = {"workspace_preview": True, "workspace_editor_url": reverse("workspace:content_edit", args=[section.key, item.pk]), "page_title": item.title, "page_description": item.summary}
    if section.key == "resources":
        context.update(article=item, page="insights")
        template = "firm/article_detail.html"
    else:
        context.update(area=item, page="practices", other_areas=PracticeArea.objects.filter(published=True).exclude(pk=item.pk)[:3])
        template = "firm/practice_detail.html"
    return render(request, template, context)


@staff_required
@require_http_methods(["GET", "POST"])
def content_delete(request, section_key, identifier):
    section = get_section(section_key)
    if not section.can_delete:
        raise PermissionDenied
    require_permission(request.user, section.permission("delete"))
    with transaction.atomic():
        item = get_object_or_404(section.model.objects.select_for_update(), pk=identifier)
        if request.method == "POST" and request.POST.get("confirm") == "delete":
            audit("content_deleted", request.user, f"{item._meta.model_name}:{item.pk}")
            item.delete()
            messages.success(request, "The item was deleted.")
            return redirect("workspace:content_list", section_key=section.key)
    return workspace_render(request, "confirm_delete.html", {"workspace_title": "Delete " + section.singular, "workspace_page": section.key, "object_label": str(item), "cancel_url": reverse("workspace:content_edit", args=[section.key, item.pk]), "deletion_note": "This permanently removes the item from website management and the public website. Consider saving it as a draft if you may want it later."}, status=422 if request.method == "POST" else 200)


@staff_required
@require_http_methods(["GET", "POST"])
def firm_settings(request):
    can_change = request.user.has_perm("firm.change_sitesettings")
    if not (can_change or request.user.has_perm("firm.view_sitesettings")):
        raise PermissionDenied
    if request.method == "POST" and not can_change:
        raise PermissionDenied
    with transaction.atomic():
        item = SiteSettings.objects.select_for_update().filter(pk=1).first() if request.method == "POST" else SiteSettings.load()
        item = item or SiteSettings(pk=1)
        form = FirmSettingsForm(request.POST if request.method == "POST" else None, request.FILES or None, instance=item, can_review_legal=request.user.has_perm("firm.change_legaldocument"))
        if request.method == "POST" and form.is_valid():
            form.save()
            audit("firm_settings_updated", request.user)
            messages.success(request, "Firm details and website settings saved.")
            return redirect("workspace:settings")
        if not can_change:
            for field in form.fields.values():
                field.disabled = True
    return workspace_render(request, "settings.html", {"workspace_title": "Firm & website settings", "workspace_page": "settings", "form": form, "can_change": can_change}, status=422 if request.method == "POST" else 200)


@staff_required
@require_GET
def notice_history(request, identifier):
    require_permission(request.user, "firm.view_legalrevision")
    document = get_object_or_404(LegalDocument, pk=identifier)
    revisions = LegalRevision.objects.filter(kind=document.kind)
    return workspace_render(request, "notice_history.html", {"workspace_title": "Notice history", "workspace_page": "policies", "document": document, "revisions": revisions})


@staff_required
@require_GET
def activity(request):
    require_permission(request.user, "firm.view_auditevent")
    events = Paginator(AuditEvent.objects.select_related("actor"), 50).get_page(request.GET.get("page"))
    for event in events:
        event.display_action = event.action.replace("_", " ").capitalize()
    return workspace_render(request, "activity.html", {"workspace_title": "Activity & audit", "workspace_page": "activity", "events": events})


@staff_required
@sensitive_post_parameters("old_password", "new_password1", "new_password2")
@require_http_methods(["GET", "POST"])
def account(request):
    form = PasswordChangeForm(request.user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        audit("staff_password_changed", user)
        messages.success(request, "Your password was updated. Other signed-in sessions will need to sign in again.")
        return redirect("workspace:account")
    return workspace_render(request, "account.html", {"workspace_title": "Your account", "workspace_page": "account", "form": form}, status=422 if request.method == "POST" else 200)


@staff_required
@require_GET
def staff_access(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    users = list(get_user_model().objects.filter(is_staff=True).prefetch_related("groups").order_by("username"))
    enrolled = set(TOTPDevice.objects.filter(confirmed=True, user_id__in=[user.pk for user in users]).values_list("user_id", flat=True))
    for user in users:
        user.authenticator_ready = user.pk in enrolled
    return workspace_render(request, "staff_access.html", {"workspace_title": "Staff access", "workspace_page": "access", "staff_users": users})


@staff_required
@require_http_methods(["GET", "POST"])
def staff_access_edit(request, identifier):
    if not request.user.is_superuser:
        raise PermissionDenied
    with transaction.atomic():
        user = get_object_or_404(get_user_model().objects.select_for_update(), pk=identifier, is_staff=True)
        # Privileged accounts and the current operator cannot be demoted/disabled here.
        if user.is_superuser or user.pk == request.user.pk:
            raise PermissionDenied
        form = StaffAccessForm(request.POST if request.method == "POST" else None, staff_user=user)
        if request.method == "POST" and form.is_valid():
            retained = list(user.groups.exclude(name__in=ROLE_NAMES))
            user.groups.set(retained + list(form.cleaned_data["roles"]))
            user.is_active = form.cleaned_data["is_active"]
            user.save(update_fields=["is_active"])
            if not user.is_active:
                revoke_sessions(user)
            audit("staff_access_updated", request.user, f"staff:{user.pk}")
            messages.success(request, "Staff access updated.")
            return redirect("workspace:staff_access")
    return workspace_render(request, "access_edit.html", {"workspace_title": "Update staff access", "workspace_page": "access", "staff_user": user, "form": form}, status=422 if request.method == "POST" else 200)
