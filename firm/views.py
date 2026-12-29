import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.paginator import InvalidPage, Paginator
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .forms import EnquiryForm, issue_form_token
from .middleware import too_many_requests
from .models import Article, Enquiry, FAQ, LegalDocument, PracticeArea, SiteSettings, TeamMember, WebsiteImage
from .security import audit, digest, retry_after

logger = logging.getLogger(__name__)


def published_articles():
    return Article.objects.filter(published=True, published_at__lte=timezone.now())


@require_safe
def website_image(request, kind, filename):
    """Only serve a file while its owner is visible to this visitor."""
    owners = {
        "about": (SiteSettings, "about_image"),
        "heroes": (SiteSettings, "hero_image"),
        "portraits": (TeamMember, "profile_picture"),
        "articles": (Article, "featured_image"),
        "logos": (SiteSettings, "logo"),
        "icons": (SiteSettings, "favicon"),
    }
    if kind not in owners:
        raise Http404
    model, field = owners[kind]
    path = f"{kind}/{filename}"
    user = request.user
    staff = user.is_active and user.is_staff and user.is_verified()
    preview = staff and (model is SiteSettings or any(
        user.has_perm(f"firm.{action}_{model._meta.model_name}") for action in ("view", "change")
    ))
    owners_query = model.objects.all()
    if not preview:
        if settings.PRODUCTION and (not settings.SITE_APPROVED or not SiteSettings.load().ready_for_launch):
            raise Http404
        if model is Article:
            owners_query = published_articles()
        elif model is TeamMember:
            owners_query = owners_query.filter(published=True)
    if not owners_query.filter(**{field: path}).exists():
        raise Http404
    image = get_object_or_404(WebsiteImage, pk=path)
    response = HttpResponse(bytes(image.data), content_type="image/png" if kind == "icons" else "image/webp")
    if preview:
        response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_safe
def home(request):
    firm = SiteSettings.load()
    return render(request, "firm/home.html", {
        "page": "home", "page_title": "Law firm in Maseru, Lesotho",
        "page_description": firm.hero_description,
        "heading_lines": firm.hero_heading.splitlines(),
        "areas": PracticeArea.objects.filter(published=True)[:3],
        "articles": published_articles()[:3],
        "faqs": FAQ.objects.filter(published=True),
    })


@require_safe
def about(request):
    return render(request, "firm/about.html", {
        "team": TeamMember.objects.filter(published=True),
        "page": "about", "page_title": "About our firm in Maseru",
        "page_description": "Meet the firm in Lower Thetsane, Maseru. Learn how we review new matters, consider conflicts of interest and agree on fees and the scope of work.",
    })


@require_safe
def practice_list(request):
    return render(request, "firm/practices.html", {
        "areas": PracticeArea.objects.filter(published=True),
        "page": "practices", "page_title": "Legal practice areas in Lesotho",
        "page_description": "Explore the legal matters you can discuss with our Maseru office and find out how to make a first enquiry for yourself, your family or your business.",
    })


@require_safe
def practice_detail(request, slug):
    area = get_object_or_404(PracticeArea, slug=slug, published=True)
    return render(request, "firm/practice_detail.html", {
        "area": area, "other_areas": PracticeArea.objects.filter(published=True).exclude(pk=area.pk)[:3],
        "page": "practices", "page_title": f"{area.title} in Lesotho",
        "page_description": f"{area.title} in Lesotho. {area.summary} Contact our Maseru office to discuss your matter.",
    })


@require_safe
def insights(request):
    raw_page = request.GET.get("page", "1")
    try:
        articles = Paginator(published_articles(), 9).page(raw_page)
    except InvalidPage as exc:
        raise Http404 from exc
    path = reverse("insights")
    suffix = ""
    if articles.number > 1:
        path += f"?page={articles.number}"
        suffix = f" – Page {articles.number}"
    if "page" in request.GET and (articles.number == 1 or raw_page != str(articles.number)):
        return redirect(path, permanent=True)
    return render(request, "firm/insights.html", {
        "articles": articles, "page": "insights", "canonical_url": settings.SITE_URL + path,
        "page_title": "Legal insights and guides" + suffix,
        "page_description": "Practical guides for contacting a law firm in Lesotho, preparing for a consultation and sharing your information safely." + suffix,
    })


@require_safe
def article_detail(request, slug):
    article = get_object_or_404(published_articles(), slug=slug)
    return render(request, "firm/article_detail.html", {
        "article": article, "page": "insights",
        "page_title": article.title, "page_description": article.summary,
    })


def notice_version():
    required = ("privacy", "terms", "disclaimer")
    documents = dict(LegalDocument.objects.filter(kind__in=required).values_list("kind", "version"))
    if len(documents) != len(required):
        return None
    return ";".join(f"{kind}:{documents[kind]}" for kind in required)


def notify_staff():
    if not settings.ENQUIRY_NOTIFICATION_EMAIL:
        return
    try:
        send_mail(
            "New website enquiry — staff review required",
            "A new enquiry is available in the protected staff inbox.\n\nSign in at " + settings.SITE_URL + "/staff/\n\nNo client information is included in this notification.",
            settings.DEFAULT_FROM_EMAIL,
            [settings.ENQUIRY_NOTIFICATION_EMAIL],
            fail_silently=False,
        )
    except Exception:
        # No exception text: SMTP errors can include mailbox credentials or content.
        logger.warning("Staff notification failed. Enquiry remains in the protected inbox.")
        audit("notification_failed")


@sensitive_post_parameters()
@require_http_methods(["GET", "HEAD", "POST"])
def contact(request):
    firm = SiteSettings.load()
    context = {
        "page": "contact", "page_title": "Contact our Maseru office",
        "page_description": f"Call {firm.phone}, arrange a visit to our office in Lower Thetsane, Maseru, or send a brief legal enquiry. Please leave out confidential information.",
        "noindex": request.method == "POST",
        "retention_days": settings.ENQUIRY_RETENTION_DAYS,
    }
    version = notice_version()
    enabled = settings.INTAKE_ENABLED and firm.accepting_enquiries and version is not None
    get_token(request)
    csrf_secret = request.META["CSRF_COOKIE"]
    if request.method == "POST":
        if not enabled:
            return render(request, "firm/contact.html", context, status=503)
        form = EnquiryForm(request.POST, csrf_secret=csrf_secret, notice_version=version)
        if form.is_valid():
            data = form.cleaned_data
            wait = retry_after("enquiry-mailbox", data["email"].casefold(), 5, 3600)
            if wait:
                return too_many_requests(request, wait)
            enquiry = Enquiry(
                consent_version=version,
                submission_digest=digest("submission", form.token_data["nonce"]),
                delete_after=timezone.now() + timedelta(days=settings.ENQUIRY_RETENTION_DAYS),
            )
            enquiry.set_details({key: data.get(key, "") for key in ["full_name", "email", "phone", "area", "preferred_contact", "message"]} | {"notes": ""})
            try:
                with transaction.atomic():
                    enquiry.save(force_insert=True)
                    audit("enquiry_received", target=enquiry.pk)
                    transaction.on_commit(notify_staff)
            except IntegrityError:
                # Replaying a submitted form does not create duplicate enquiries.
                if not Enquiry.objects.filter(submission_digest=enquiry.submission_digest).exists():
                    raise
            return redirect("contact_success")
        # Fresh anti-spam token on an invalid POST; preserve the visitor's actual fields.
        refreshed = form.data.copy()
        refreshed["form_token"] = issue_form_token(csrf_secret, version)
        if form.token_data is None:
            # A renewed token must not silently carry consent across a policy change.
            refreshed.pop("consent", None)
        form.data = refreshed
        return render(request, "firm/contact.html", {**context, "form": form}, status=422)
    area = request.GET.get("area", "")[:80]
    form = EnquiryForm(initial={"form_token": issue_form_token(csrf_secret, version), "area": area}, csrf_secret=csrf_secret, notice_version=version) if enabled else None
    return render(request, "firm/contact.html", {**context, "form": form})


@require_safe
def contact_success(request):
    # No personal data or public enquiry lookup tokens in the URL or session.
    return render(request, "firm/contact_success.html", {"page_title": "Enquiry received", "page": "contact", "noindex": True})


@require_safe
def legal(request, kind):
    document = get_object_or_404(LegalDocument, kind=kind)
    sections = []
    current = {"heading": "", "paragraphs": []}
    for paragraph in document.body.replace("\r\n", "\n").split("\n\n"):
        if paragraph.startswith("## "):
            if current["heading"] or current["paragraphs"]:
                sections.append(current)
            lines = paragraph.split("\n", 1)
            current = {"heading": lines[0][3:], "paragraphs": [lines[1]] if len(lines) > 1 else []}
        elif paragraph.strip():
            current["paragraphs"].append(paragraph)
    if current["heading"] or current["paragraphs"]:
        sections.append(current)
    return render(request, "firm/legal.html", {
        "document": document, "sections": sections, "page_title": document.title,
        "page_description": document.introduction or document.title,
    })


@require_safe
def robots(request):
    if not settings.SITE_APPROVED or (settings.PRODUCTION and not SiteSettings.load().ready_for_launch):
        body = "User-agent: *\nDisallow: /\n"
    else:
        body = f"User-agent: *\nDisallow: /manage/\nDisallow: /staff/\nDisallow: /health/\nSitemap: {settings.SITE_URL}/sitemap.xml\n"
    return HttpResponse(body, content_type="text/plain")


@require_safe
def health(request):
    # Liveness only. No database details, dependency versions or configuration.
    return HttpResponse("ok", content_type="text/plain")


def csrf_failure(request, reason=""):
    return render(request, "errors/error.html", {"error_code": "403", "error_title": "Please refresh the form.", "error_message": "Your security token has expired or could not be verified. Return to the contact page and try again."}, status=403)


def bad_request(request, exception=None):
    return render(request, "errors/error.html", {"error_code": "400", "error_title": "We could not read that request.", "error_message": "Please return to the website and try again."}, status=400)


def permission_denied(request, exception=None):
    user = getattr(request, "user", None)
    if request.path.startswith("/staff/") and user and user.is_authenticated and user.is_staff and user.is_verified():
        from .workspace.views import workspace_render
        return workspace_render(request, "forbidden.html", {"workspace_title": "Access not assigned", "workspace_page": ""}, status=403)
    return render(request, "errors/error.html", {"error_code": "403", "error_title": "This page is protected.", "error_message": "Please sign in with an authorised staff account to continue."}, status=403)


def not_found(request, exception=None):
    return render(request, "errors/error.html", {"error_code": "404", "error_title": "A different direction.", "error_message": "The page you are looking for may have moved. Let us help you find your way."}, status=404)


def server_error(request):
    # Static response still works if the database or encryption service is unavailable.
    return HttpResponse(render_to_string("errors/500.html"), status=500)
