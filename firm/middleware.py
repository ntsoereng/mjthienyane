import re
import time

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse

from .security import audit, client_address, enquiry_network, rate_allowed, retry_after
from .models import SiteSettings


SETTINGS_EDITOR = re.compile(r"/(?:staff/settings|manage/firm/sitesettings/(?:add|[0-9]+/change))/")
CONTENT_IMAGE_EDITOR = re.compile(
    r"/(?:staff/content/(?:people|resources)/(?:new|[0-9]+)"
    r"|manage/firm/(?:article|teammember)/(?:add|[0-9]+/change))/"
)


def too_many_requests(request, seconds):
    response = render(request, "errors/rate_limit.html", {"retry_seconds": seconds}, status=429)
    response["Retry-After"] = str(seconds)
    return response


class PrivacySecurityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        staff_path = request.path.startswith(("/manage/", "/staff/"))
        contact_path = request.path == reverse("contact")
        public_path = not staff_path and not request.path.startswith("/images/") and request.path not in {"/health/", "/robots.txt"}
        body_limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE if staff_path else settings.PUBLIC_REQUEST_BODY_LIMIT
        if request.method == "POST":
            if SETTINGS_EDITOR.fullmatch(request.path):
                body_limit = settings.SITE_SETTINGS_BODY_LIMIT
            elif CONTENT_IMAGE_EDITOR.fullmatch(request.path):
                body_limit = settings.IMAGE_REQUEST_BODY_LIMIT
        try:
            body_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except (TypeError, ValueError):
            body_length = body_limit + 1
        if body_length > body_limit and staff_path:
            response = HttpResponse("Request too large. Choose images of 5 MB or less and shorten any long text.", status=413, content_type="text/plain")
        elif body_length > body_limit:
            response = HttpResponse(render_to_string("errors/oversized.html"), status=400)
        elif settings.PRODUCTION and public_path and (not settings.SITE_APPROVED or not SiteSettings.load().ready_for_launch):
            response = HttpResponse(render_to_string("errors/maintenance.html"), status=503)
            response["Retry-After"] = "3600"
        elif request.method == "POST" and contact_path:
            # Limit requests before parsing form fields, including invalid CSRF attempts.
            remote = enquiry_network(request)
            wait = retry_after("enquiry-minute", remote, 6, 60) or retry_after("enquiry-day", remote, 30, 86400)
            response = too_many_requests(request, wait) if wait else self.get_response(request)
        elif request.path in {"/manage/login/", "/staff/sign-in/"} and request.method == "POST":
            ip_allowed = rate_allowed("staff-ip", client_address(request), 30, 900)
            username_allowed = rate_allowed("staff-user", request.POST.get("username", "").casefold()[:150], 10, 900)
            if not ip_allowed or not username_allowed:
                response = too_many_requests(request, 900)
            else:
                response = self.get_response(request)
        elif request.method in {"TRACE", "TRACK", "CONNECT"}:
            response = HttpResponse(status=405)
        else:
            response = self.get_response(request)
        is_admin = request.path.startswith("/manage/")
        # Django admin uses inline styles for widgets. Scripts remain self-only.
        script_src = "'self'"
        style_src = "'self' 'unsafe-inline'" if is_admin else "'self'"
        response["Content-Security-Policy"] = (
            f"default-src 'none'; script-src {script_src}; style-src {style_src}; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), browsing-topics=()"
        response["Cross-Origin-Opener-Policy"] = "same-origin"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        response["X-Content-Type-Options"] = "nosniff"
        # no-referrer can turn a same-origin form POST's Origin into "null".
        # Preserve Django's origin checks without sharing referrers off-site.
        if staff_path or contact_path:
            response["Referrer-Policy"] = "same-origin"
        response["Cache-Control"] = "private, no-store, max-age=0"
        if (
            not settings.SITE_APPROVED or staff_path or request.method == "POST"
            or request.path in {"/contact/received/", "/health/"} or response.status_code >= 400
        ):
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method == "POST" and request.content_type == "multipart/form-data":
            settings_editor = SETTINGS_EDITOR.fullmatch(request.path)
            if settings_editor or CONTENT_IMAGE_EDITOR.fullmatch(request.path):
                if not (request.user.is_staff and request.user.is_active and request.user.is_verified()):
                    return HttpResponse(status=403)
                if not settings_editor and sum(len(files) for _, files in request.FILES.lists()) > 1:
                    return HttpResponse("Choose a single image.", status=400, content_type="text/plain")
            elif request.FILES:
                return HttpResponse("Attachments are not accepted.", status=400, content_type="text/plain")


class StaffSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and request.path.startswith(("/manage/", "/staff/", "/images/")):
            now = int(time.time())
            started = request.session.get("staff_started_at", now)
            last_seen = request.session.get("staff_last_seen", now)
            if now - last_seen > settings.STAFF_IDLE_TIMEOUT or now - started > settings.STAFF_ABSOLUTE_TIMEOUT:
                audit("staff_session_expired", request.user)
                logout(request)
            elif not request.path.startswith("/images/"):
                request.session["staff_started_at"] = started
                request.session["staff_last_seen"] = now
        return self.get_response(request)
