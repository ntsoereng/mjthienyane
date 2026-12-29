from django.urls import path
from firm.staff_login import StaffLoginView
from . import views

app_name = "workspace"
urlpatterns = [
    path("", views.home, name="home"),
    path("sign-in/", StaffLoginView.as_view(), name="login"),
    path("sign-out/", views.sign_out, name="logout"),
    path("enquiries/", views.enquiry_list, name="enquiries"),
    path("enquiries/<uuid:identifier>/", views.enquiry_detail, name="enquiry_detail"),
    path("enquiries/<uuid:identifier>/delete/", views.enquiry_delete, name="enquiry_delete"),
    path("content/<slug:section_key>/", views.content_list, name="content_list"),
    path("content/<slug:section_key>/new/", views.content_edit, name="content_new"),
    path("content/<slug:section_key>/<int:identifier>/", views.content_edit, name="content_edit"),
    path("content/<slug:section_key>/<int:identifier>/preview/", views.content_preview, name="content_preview"),
    path("content/<slug:section_key>/<int:identifier>/delete/", views.content_delete, name="content_delete"),
    path("settings/", views.firm_settings, name="settings"),
    path("notices/<int:identifier>/history/", views.notice_history, name="notice_history"),
    path("activity/", views.activity, name="activity"),
    path("account/", views.account, name="account"),
    path("access/", views.staff_access, name="staff_access"),
    path("access/<int:identifier>/", views.staff_access_edit, name="staff_access_edit"),
]
