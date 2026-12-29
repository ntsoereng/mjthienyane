from datetime import timedelta
from io import StringIO
import logging
from unittest.mock import patch
from django.db import OperationalError
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from firm.models import Article, PracticeArea
from firm.logging import SafeLogFilter


class PublicWebsiteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=StringIO())

    def test_all_public_pages_render(self):
        paths = ["/", "/the-firm/", "/practice-areas/", "/insights/", "/contact/", "/contact/received/", "/legal/privacy/", "/legal/terms/", "/legal/disclaimer/", "/legal/cookies/", "/legal/accessibility/", "/robots.txt", "/sitemap.xml", "/health/"]
        paths += [item.get_absolute_url() for item in PracticeArea.objects.all()]
        paths += [item.get_absolute_url() for item in Article.objects.all()]
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_plain_headings_and_functional_controls(self):
        for path in ("/", "/contact/", "/the-firm/", "/practice-areas/", "/insights/",
                     Article.objects.first().get_absolute_url(), PracticeArea.objects.first().get_absolute_url()):
            with self.subTest(path=path):
                page = self.client.get(path)
                for marker in ('class="eyebrow"', '#arrow"', '#diagonal"', 'class="area-icon"'):
                    self.assertNotContains(page, marker)
                self.assertContains(page, '#menu"')
                self.assertContains(page, '#phone"')
                self.assertContains(page, 'aria-label="Dark mode"')
        self.assertContains(self.client.get("/"), '#plus"')

    def test_private_drafts_and_scheduled_articles_do_not_leak(self):
        article = Article.objects.first()
        article.published = False
        article.save()
        self.assertEqual(self.client.get(article.get_absolute_url()).status_code, 404)
        article.published = True
        article.published_at = timezone.now() + timedelta(days=1)
        article.save()
        self.assertEqual(self.client.get(article.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get("/insights/"), article.title)
        area = PracticeArea.objects.first()
        area.published = False
        area.save()
        self.assertEqual(self.client.get(area.get_absolute_url()).status_code, 404)

    def test_public_headers_restrict_active_content_and_caching(self):
        response = self.client.get("/")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        csp = response["Content-Security-Policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("form-action 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("https:", csp)
        self.assertIn("camera=()", response["Permissions-Policy"])

    def test_no_public_session_or_analytics_cookie(self):
        self.assertFalse(self.client.get("/").cookies)
        response = self.client.get("/contact/")
        self.assertEqual(set(response.cookies), {"csrftoken"})
        self.assertTrue(response.cookies["csrftoken"]["httponly"])
        self.assertNotContains(response, "recaptcha")
        self.assertNotContains(response, "fonts.googleapis.com")

    def test_review_site_excluded_from_indexing(self):
        response = self.client.get("/")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertContains(self.client.get("/robots.txt"), "Disallow: /")
        self.assertNotContains(self.client.get("/sitemap.xml"), "<loc>")

    @override_settings(SITE_APPROVED=True, SITE_URL="https://firm.example")
    def test_live_sitemap_uses_canonical_origin(self):
        response = self.client.get("/sitemap.xml", HTTP_HOST="localhost")
        self.assertContains(response, "https://firm.example/practice-areas/")
        self.assertNotContains(response, "localhost")
        self.assertNotContains(response, "/manage/")
        self.assertContains(response, "https://firm.example/contact/")
        self.assertNotContains(response, "/contact/received/")

    @override_settings(PRODUCTION=True, SITE_APPROVED=False)
    def test_production_review_mode_shows_maintenance(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "website is being prepared", status_code=503)
        self.assertNotContains(response, "Civil disputes", status_code=503)
        self.assertEqual(self.client.get("/health/").status_code, 200)
        self.assertEqual(self.client.get("/manage/login/").status_code, 200)

    @override_settings(PRODUCTION=True, SITE_APPROVED=True)
    def test_live_flag_cannot_bypass_missing_firm_approvals(self):
        self.assertEqual(self.client.get("/").status_code, 503)
        self.assertEqual(self.client.get("/contact/").status_code, 503)

    def test_errors_do_not_echo_user_input(self):
        response = self.client.get("/not-a-page-private-detail/")
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "not-a-page-private-detail", status_code=404)

    def test_database_outage_has_a_static_private_error_page(self):
        client = Client(raise_request_exception=False)
        with patch("firm.context_processors.SiteSettings.load", side_effect=OperationalError("private infrastructure detail")):
            response = client.get("/")
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "temporarily unavailable", status_code=500)
        self.assertNotContains(response, "private infrastructure detail", status_code=500)

    def test_server_error_logs_do_not_retain_request_details(self):
        record = logging.LogRecord("django.server", logging.ERROR, "", 0, 'GET /private-detail/?email=private@example.test HTTP/1.1', (), None)
        SafeLogFilter().filter(record)
        self.assertNotIn("private-detail", record.getMessage())
        self.assertNotIn("private@example.test", record.getMessage())

    def test_unsafe_http_methods_rejected(self):
        self.assertEqual(self.client.generic("TRACE", "/").status_code, 405)
        self.assertEqual(self.client.post("/").status_code, 405)

    def test_editor_content_is_escaped(self):
        area = PracticeArea.objects.first()
        area.body = '<script src="https://invalid.example/tracker.js"></script>'
        area.save()
        response = self.client.get(area.get_absolute_url())
        self.assertNotContains(response, '<script src="https://invalid.example')
        self.assertContains(response, "&lt;script")

    def test_seeding_preserves_existing_edits(self):
        area = PracticeArea.objects.first()
        area.title = "Reviewed title"
        area.save()
        call_command("seed_site", stdout=StringIO())
        area.refresh_from_db()
        self.assertEqual(area.title, "Reviewed title")

    def test_permanent_redirects_from_previous_practice_urls(self):
        self.assertRedirects(self.client.get("/areas/"), "/practice-areas/", status_code=301)
        self.assertRedirects(self.client.get("/areas/civil-disputes/"), "/practice-areas/civil-disputes/", status_code=301)

    @override_settings(SITE_APPROVED=True, SITE_URL="https://firm.example")
    def test_public_contact_and_private_receipt(self):
        response = self.client.get("/contact/?area=civil-disputes")
        self.assertNotIn("X-Robots-Tag", response)
        self.assertContains(response, 'rel="canonical" href="https://firm.example/contact/"')
        self.assertNotContains(self.client.get("/robots.txt"), "Disallow: /contact/")
        for path in ["/contact/received/", "/health/", "/not-found/"]:
            self.assertIn("noindex", self.client.get(path)["X-Robots-Tag"])
        self.assertNotContains(self.client.get("/contact/received/"), "application/ld+json")
        self.assertEqual(self.client.head("/practice-areas/").status_code, 200)

    @override_settings(SITE_APPROVED=True, SITE_URL="https://firm.example")
    def test_pagination_keeps_unique_canonical_pages(self):
        for i in range(9):
            Article.objects.create(title=f"Guide {i}", slug=f"guide-{i}", body="A guide.", published=True)
        response = self.client.get("/insights/?page=2&tracking=ignored")
        self.assertContains(response, 'rel="canonical" href="https://firm.example/insights/?page=2"')
        self.assertContains(response, 'rel="prev" href="/insights/"')
        self.assertRedirects(self.client.get("/insights/?page=1"), "/insights/", status_code=301)
        self.assertEqual(self.client.get("/insights/?page=0").status_code, 404)
        self.assertEqual(self.client.get("/insights/?page=999").status_code, 404)

    @override_settings(SITE_APPROVED=True, SITE_URL="https://firm.example")
    def test_metadata_and_json_are_bound_to_published_content(self):
        import json
        import re
        item = Article.objects.first()
        item.summary = 'A guide </script><script>bad()</script> & "quotes"'
        item.save()
        response = self.client.get(item.get_absolute_url() + "?private=unwanted")
        content = response.content.decode()
        self.assertNotIn("unwanted", content)
        self.assertNotIn("<script>bad()", content)
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', content).group(1))
        firm, article, trail = data["@graph"]
        self.assertEqual(firm["@type"], "LegalService")
        self.assertEqual(article["description"], item.summary)
        self.assertEqual(trail["itemListElement"][-1]["item"], "https://firm.example" + item.get_absolute_url())

    @override_settings(SITE_APPROVED=True)
    def test_sitemap_excludes_unreviewed_notices_and_drafts(self):
        from firm.models import LegalDocument
        area = PracticeArea.objects.first()
        area.published = False
        area.save()
        LegalDocument.objects.filter(kind="terms").update(reviewed=True)
        response = self.client.get("/sitemap.xml")
        self.assertNotContains(response, "/legal/privacy/")
        self.assertContains(response, "/legal/terms/")
        self.assertNotContains(response, area.get_absolute_url())
