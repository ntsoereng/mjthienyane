from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse
from django.utils import timezone
from .models import Article, LegalDocument, PracticeArea


class CanonicalSitemap(Sitemap):
    protocol = "https"

    def get_urls(self, page=1, site=None, protocol=None):
        from urllib.parse import urlsplit
        parsed = urlsplit(settings.SITE_URL)
        canonical_site = type("CanonicalSite", (), {"domain": parsed.netloc})()
        return super().get_urls(page=page, site=canonical_site, protocol=parsed.scheme)


class PageSitemap(CanonicalSitemap):
    def items(self):
        return ["home", "about", "practices", "insights", "contact"] if settings.SITE_APPROVED else []

    def location(self, item):
        return reverse(item)


class PracticeSitemap(CanonicalSitemap):
    def items(self):
        return PracticeArea.objects.filter(published=True) if settings.SITE_APPROVED else PracticeArea.objects.none()

    def lastmod(self, item):
        return item.updated_at


class ArticleSitemap(CanonicalSitemap):
    def items(self):
        return Article.objects.filter(published=True, published_at__lte=timezone.now()) if settings.SITE_APPROVED else Article.objects.none()

    def lastmod(self, item):
        return item.updated_at


class NoticeSitemap(CanonicalSitemap):
    def items(self):
        return LegalDocument.objects.filter(reviewed=True) if settings.SITE_APPROVED else LegalDocument.objects.none()

    def lastmod(self, item):
        return item.updated_at
