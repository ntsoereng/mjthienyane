from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from firm.sitemaps import ArticleSitemap, NoticeSitemap, PageSitemap, PracticeSitemap

urlpatterns = [
    path("staff/", include("firm.workspace.urls")),
    path("manage/", admin.site.urls),
    path("sitemap.xml", sitemap, {"sitemaps": {"pages": PageSitemap, "areas": PracticeSitemap, "insights": ArticleSitemap, "notices": NoticeSitemap}}, name="sitemap"),
    path("", include("firm.urls")),
]
handler400 = "firm.views.bad_request"
handler403 = "firm.views.permission_denied"
handler404 = "firm.views.not_found"
handler500 = "firm.views.server_error"
