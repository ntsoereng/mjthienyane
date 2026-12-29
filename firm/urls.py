from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("images/<slug:kind>/<str:filename>", views.website_image, name="website_image"),
    path("the-firm/", views.about, name="about"),
    path("practice-areas/", views.practice_list, name="practices"),
    path("practice-areas/<slug:slug>/", views.practice_detail, name="practice_detail"),
    path("areas/", RedirectView.as_view(pattern_name="practices", permanent=True)),
    path("areas/<slug:slug>/", RedirectView.as_view(pattern_name="practice_detail", permanent=True)),
    path("insights/", views.insights, name="insights"),
    path("insights/<slug:slug>/", views.article_detail, name="article_detail"),
    path("contact/", views.contact, name="contact"),
    path("contact/received/", views.contact_success, name="contact_success"),
    path("legal/<slug:kind>/", views.legal, name="legal"),
    path("robots.txt", views.robots, name="robots"),
    path("health/", views.health, name="health"),
]
