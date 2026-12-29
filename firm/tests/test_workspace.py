import time
from datetime import timedelta
from io import StringIO
from unittest.mock import PropertyMock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.forms.models import model_to_dict
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from firm.models import Article, AuditEvent, Enquiry, FAQ, LegalDocument, LegalRevision, PracticeArea, SiteSettings, TeamMember
from firm.security import digest


PASSWORD = "WorkspaceTestsOnly-53972"


class WorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=StringIO())
        call_command("setup_roles", stdout=StringIO())
        users = get_user_model()
        cls.owner = users.objects.create_superuser("workspace-owner", "owner@example.test", PASSWORD)
        for name, group in [("editor", "Website editors"), ("intake", "Enquiry team"), ("privacy", "Privacy managers")]:
            user = users.objects.create_user("workspace-" + name, password=PASSWORD, is_staff=True)
            user.groups.add(Group.objects.get(name=group))
            setattr(cls, name, user)
        cls.viewer = users.objects.create_user("workspace-viewer", password=PASSWORD, is_staff=True)
        cls.viewer.user_permissions.add(Permission.objects.get(content_type__app_label="firm", codename="view_enquiry"))
        for user in [cls.owner, cls.editor, cls.intake, cls.privacy, cls.viewer]:
            TOTPDevice.objects.create(user=user, name="Workspace authenticator", confirmed=True)

    def verified(self, user=None, client=None):
        user = user or self.owner
        client = client or self.client
        client.force_login(user)
        session = client.session
        session[DEVICE_ID_SESSION_KEY] = TOTPDevice.objects.get(user=user).persistent_id
        session.save()
        return client

    def enquiry(self, **kwargs):
        item = Enquiry(consent_version="privacy:1.0;terms:1.0;disclaimer:1.0", submission_digest=digest("workspace-tests", str(time.time_ns())), delete_after=timezone.now() + timedelta(days=90), **kwargs)
        item.set_details({"full_name": "Private Visitor Example", "email": "private-visitor@example.test", "phone": "+266 5000 0000", "area": "civil-disputes", "preferred_contact": "email", "message": "An initial introduction. <script>alert('test')</script>", "notes": ""})
        item.save()
        return item

    def test_anonymous_and_unverified_sessions_cannot_use_workspace(self):
        self.assertRedirects(self.client.get("/staff/"), "/staff/sign-in/?next=/staff/", fetch_redirect_response=False)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/staff/enquiries/").status_code, 302)

    def test_sign_in_requires_password_and_authenticator(self):
        credentials = {"username": self.owner.username, "password": PASSWORD}
        response = self.client.post("/staff/sign-in/", credentials)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "One more step")
        self.assertNotContains(response, 'value="' + PASSWORD + '"')
        self.assertNotIn("_auth_user_id", self.client.session)
        device = TOTPDevice.objects.get(user=self.owner)
        credentials.update(otp_device=device.persistent_id, otp_token=f"{totp(device.bin_key):06d}")
        self.assertRedirects(self.client.post("/staff/sign-in/", credentials), "/staff/")

    def test_non_staff_account_cannot_sign_in(self):
        user = get_user_model().objects.create_user("ordinary-account", password=PASSWORD)
        device = TOTPDevice.objects.create(user=user, name="Non-staff authenticator", confirmed=True)
        response = self.client.post("/staff/sign-in/", {"username": user.username, "password": PASSWORD, "otp_device": device.persistent_id, "otp_token": f"{totp(device.bin_key):06d}"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_does_not_redirect_to_external_or_admin_destinations(self):
        device = TOTPDevice.objects.get(user=self.owner)
        response = self.client.post("/staff/sign-in/?next=https://invalid.example/", {"username": self.owner.username, "password": PASSWORD, "otp_device": device.persistent_id, "otp_token": f"{totp(device.bin_key):06d}", "next": "https://invalid.example/"})
        self.assertEqual(response["Location"], "/staff/")

    def test_own_workspace_pages_render_without_admin_templates(self):
        self.verified()
        item = self.enquiry()
        AuditEvent.objects.create(action="enquiry_received", target=str(item.pk))
        TeamMember.objects.create(name="Example Practitioner", role="Example profile", biography="A draft profile.")
        routes = ["/staff/", "/staff/enquiries/", f"/staff/enquiries/{item.pk}/", "/staff/settings/", "/staff/activity/", "/staff/account/", "/staff/access/", f"/staff/access/{self.editor.pk}/"]
        for key, model in [("resources", Article), ("areas", PracticeArea), ("questions", FAQ), ("people", TeamMember), ("policies", LegalDocument)]:
            routes.extend([f"/staff/content/{key}/", f"/staff/content/{key}/{model.objects.first().pk}/"])
            if key != "policies":
                routes.append(f"/staff/content/{key}/new/")
        routes.append(f"/staff/notices/{LegalDocument.objects.first().pk}/history/")
        for path in routes:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "workspace/base.html")
                self.assertTemplateNotUsed(response, "admin/base.html")

    def test_dashboard_and_inbox_do_not_decrypt_or_reveal_contacts(self):
        self.enquiry()
        self.verified()
        with patch.object(Enquiry, "details", new_callable=PropertyMock, side_effect=AssertionError("Inbox must not decrypt")):
            for path in ["/staff/", "/staff/enquiries/"]:
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "Private Visitor Example")
                self.assertNotContains(response, "private-visitor@example.test")

    def test_enquiry_detail_is_escaped_and_audited(self):
        item = self.enquiry()
        self.verified(self.intake)
        response = self.client.get(f"/staff/enquiries/{item.pk}/")
        self.assertContains(response, "Private Visitor Example")
        self.assertContains(response, "&lt;script&gt;")
        self.assertNotContains(response, "<script>alert")
        self.assertTrue(AuditEvent.objects.filter(action="enquiry_opened", actor=self.intake, target=str(item.pk)).exists())

    def test_enquiry_updates_keep_notes_encrypted(self):
        item = self.enquiry()
        self.verified(self.intake)
        response = self.client.post(f"/staff/enquiries/{item.pk}/", {"status": "contacted", "assigned_to": self.intake.pk, "internal_notes": "A private follow-up note.", "legal_hold": "on"})
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "contacted")
        self.assertEqual(item.assigned_to, self.intake)
        self.assertEqual(item.details["notes"], "A private follow-up note.")
        self.assertNotIn("private follow-up", item.encrypted_payload)
        self.assertFalse(item.legal_hold)

    def test_view_only_staff_cannot_change_an_enquiry(self):
        item = self.enquiry()
        self.verified(self.viewer)
        self.assertEqual(self.client.get(f"/staff/enquiries/{item.pk}/").status_code, 200)
        self.assertEqual(self.client.post(f"/staff/enquiries/{item.pk}/", {"status": "closed"}).status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.status, "new")

    def test_editor_cannot_open_enquiries_or_change_staff_access(self):
        item = self.enquiry()
        self.verified(self.editor)
        for path in ["/staff/enquiries/", f"/staff/enquiries/{item.pk}/", "/staff/activity/", "/staff/access/", f"/staff/access/{self.intake.pk}/", "/staff/content/policies/"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_enquiry_filtering_uses_references_and_assignment(self):
        item = self.enquiry(assigned_to=self.intake)
        other = self.enquiry(status="closed")
        self.verified(self.intake)
        response = self.client.get("/staff/enquiries/", {"status": "new", "assigned": "me", "reference": str(item.pk)[:8]})
        self.assertContains(response, str(item.pk)[:8].upper())
        self.assertNotContains(response, str(other.pk)[:8].upper())
        self.assertContains(self.client.get("/staff/enquiries/", {"reference": "not a reference"}), "No enquiries to show")

    def test_hold_requires_reason_and_blocks_deletion(self):
        item = self.enquiry()
        self.verified(self.privacy)
        url = f"/staff/enquiries/{item.pk}/"
        self.assertEqual(self.client.post(url, {"status": "reviewing", "legal_hold": "on", "internal_notes": ""}).status_code, 422)
        self.assertEqual(self.client.post(url, {"status": "reviewing", "legal_hold": "on", "internal_notes": "Preserve pending review; review on 10 December 2026."}).status_code, 302)
        self.assertEqual(self.client.post(url + "delete/", {"confirm": "delete"}).status_code, 403)
        self.assertTrue(Enquiry.objects.filter(pk=item.pk).exists())

    def test_privacy_deletion_requires_post_and_explicit_confirmation(self):
        item = self.enquiry()
        self.verified(self.privacy)
        url = f"/staff/enquiries/{item.pk}/delete/"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Enquiry.objects.filter(pk=item.pk).exists())
        self.assertEqual(self.client.post(url).status_code, 422)
        self.assertEqual(self.client.post(url, {"confirm": "delete"}).status_code, 302)
        self.assertFalse(Enquiry.objects.filter(pk=item.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action="enquiry_deleted", target=str(item.pk)).exists())

    def test_intake_cannot_edit_public_content_or_delete_enquiries(self):
        item = self.enquiry()
        self.verified(self.intake)
        self.assertEqual(self.client.get("/staff/content/resources/").status_code, 403)
        self.assertEqual(self.client.post(f"/staff/enquiries/{item.pk}/delete/", {"confirm": "delete"}).status_code, 403)

    def test_editor_can_create_update_publish_and_remove_a_resource(self):
        self.verified(self.editor)
        data = {"title": "A reviewed resource", "slug": "reviewed-resource", "category": "Getting started", "summary": "A short, useful introduction.", "body": "General information for visitors.", "published_at": "2026-01-01T10:00", "reading_minutes": 3, "order": 0}
        self.assertEqual(self.client.post("/staff/content/resources/new/", data).status_code, 302)
        item = Article.objects.get(slug="reviewed-resource")
        self.assertFalse(item.published)
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        data.update(published="on")
        self.assertEqual(self.client.post(f"/staff/content/resources/{item.pk}/", data).status_code, 302)
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.post(f"/staff/content/resources/{item.pk}/delete/", {"confirm": "delete"}).status_code, 302)
        self.assertFalse(Article.objects.filter(pk=item.pk).exists())

    def test_policy_edits_require_version_and_create_read_only_history(self):
        self.verified(self.privacy)
        item = LegalDocument.objects.get(kind="privacy")
        data = {"title": item.title, "introduction": item.introduction, "body": "A revised privacy policy.", "effective_date": "2026-11-29", "version": item.version, "reviewed": "on"}
        url = f"/staff/content/policies/{item.pk}/"
        self.assertEqual(self.client.post(url, data).status_code, 422)
        item.refresh_from_db()
        self.assertNotEqual(item.body, data["body"])
        data["version"] = "updated"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(LegalRevision.objects.filter(kind="privacy").count(), 2)
        history = self.client.get(f"/staff/notices/{item.pk}/history/")
        self.assertContains(history, f"Version {item.version}")
        self.assertContains(history, "Version updated")
        self.assertEqual(self.client.post(url + "delete/", {"confirm": "delete"}).status_code, 403)
        self.assertEqual(self.client.post("/staff/content/policies/new/", data).status_code, 403)

    def test_long_policy_can_be_saved_without_raising_public_submission_limit(self):
        self.verified(self.privacy)
        item = LegalDocument.objects.get(kind="privacy")
        body = "A policy paragraph for the firm's review.\n\n" * 700
        data = {"title": item.title, "introduction": item.introduction, "body": body, "effective_date": "2026-11-29", "version": "updated"}
        self.assertEqual(self.client.post(f"/staff/content/policies/{item.pk}/", data).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.body.strip(), body.strip())

    def test_draft_preview_requires_verified_staff_and_stays_private(self):
        item = Article.objects.first()
        item.published = False
        item.save()
        url = f"/staff/content/resources/{item.pk}/preview/"
        self.assertEqual(self.client.get(url).status_code, 302)
        self.verified(self.editor)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Private staff preview")
        self.assertContains(response, item.title)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        self.verified(self.intake)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_unknown_content_section_is_not_a_generic_model_editor(self):
        self.verified()
        self.assertEqual(self.client.get("/staff/content/auth-user/").status_code, 404)
        self.assertEqual(self.client.post("/staff/content/auditevent/new/", {"action": "modified"}).status_code, 404)

    def test_editor_cannot_forge_legal_approval_in_firm_settings(self):
        self.verified(self.editor)
        item = SiteSettings.load()
        data = model_to_dict(item, exclude=["logo", "favicon", "hero_image", "about_image"])
        data["legal_notices_reviewed"] = "on"
        data["office_hours"] = "Visits by arrangement"
        self.assertEqual(self.client.post("/staff/settings/", data).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.office_hours, "Visits by arrangement")
        self.assertFalse(item.legal_notices_reviewed)

    def test_workspace_is_available_during_production_content_review(self):
        with override_settings(PRODUCTION=True, SITE_APPROVED=False):
            self.assertEqual(self.client.get("/").status_code, 503)
            self.assertEqual(self.client.get("/staff/sign-in/").status_code, 200)
            self.verified()
            self.assertEqual(self.client.get("/staff/").status_code, 200)

    @override_settings(SITE_APPROVED=True)
    def test_private_headers_and_robots_also_cover_staff_workspace(self):
        self.verified()
        response = self.client.get("/staff/")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotIn("unsafe-inline", response["Content-Security-Policy"])
        self.assertContains(self.client.get("/robots.txt"), "Disallow: /staff/")

    def test_workspace_uses_same_idle_timeout(self):
        self.verified()
        self.client.get("/staff/")
        session = self.client.session
        session["staff_last_seen"] = int(time.time()) - 901
        session.save()
        self.assertEqual(self.client.get("/staff/").status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sign_out_is_post_only_and_requires_csrf(self):
        client = self.verified(client=Client(enforce_csrf_checks=True))
        client.get("/staff/")
        self.assertEqual(client.get("/staff/sign-out/").status_code, 405)
        self.assertEqual(client.post("/staff/sign-out/").status_code, 403)
        response = client.post("/staff/sign-out/", {"csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertEqual(response["Location"], "/staff/sign-in/")
        self.assertNotIn("_auth_user_id", client.session)

    def test_authenticated_mutations_still_require_csrf(self):
        client = self.verified(self.intake, client=Client(enforce_csrf_checks=True))
        item = self.enquiry()
        response = client.post(f"/staff/enquiries/{item.pk}/", {"status": "closed", "internal_notes": "A note"})
        self.assertEqual(response.status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.status, "new")

    def test_shared_login_throttle_prevents_switching_entrypoints(self):
        for _ in range(10):
            self.client.post("/staff/sign-in/", {"username": "missing-user", "password": "bad"})
        self.assertEqual(self.client.post("/manage/login/", {"username": "missing-user", "password": "bad"}).status_code, 429)

    def test_owner_can_pause_access_without_elevating_account(self):
        paused_client = self.verified(self.editor, client=Client())
        self.verified()
        role = Group.objects.get(name="Enquiry team")
        self.assertEqual(self.client.post(f"/staff/access/{self.editor.pk}/", {"roles": [role.pk], "is_superuser": "on"}).status_code, 302)
        self.editor.refresh_from_db()
        self.assertFalse(self.editor.is_active)
        self.assertFalse(self.editor.is_superuser)
        self.assertEqual(list(self.editor.groups.values_list("name", flat=True)), ["Enquiry team"])
        self.assertEqual(self.client.post(f"/staff/access/{self.editor.pk}/", {"roles": [role.pk], "is_active": "on"}).status_code, 302)
        self.assertEqual(paused_client.get("/staff/").status_code, 302)
        self.assertEqual(self.client.post(f"/staff/access/{self.owner.pk}/", {}).status_code, 403)

    def test_staff_account_provisioning_does_not_require_admin(self):
        with patch("firm.management.commands.create_staff.getpass.getpass", return_value="ProvisioningOnly-493826"):
            call_command("create_staff", "new-workspace-member", role="Enquiry team", stdout=StringIO())
        user = get_user_model().objects.get(username="new-workspace-member")
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("ProvisioningOnly-493826"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Enquiry team"])
        self.assertFalse(TOTPDevice.objects.filter(user=user, confirmed=True).exists())

    def test_password_change_uses_validation_and_retains_verified_session(self):
        self.verified(self.editor)
        data = {"old_password": PASSWORD, "new_password1": "tiny", "new_password2": "tiny"}
        self.assertEqual(self.client.post("/staff/account/", data).status_code, 422)
        data.update(new_password1="UpdatedWorkspaceOnly-365947", new_password2="UpdatedWorkspaceOnly-365947")
        self.assertEqual(self.client.post("/staff/account/", data).status_code, 302)
        self.editor.refresh_from_db()
        self.assertTrue(self.editor.check_password(data["new_password1"]))
        self.assertEqual(self.client.get("/staff/").status_code, 200)
        self.assertTrue(AuditEvent.objects.filter(action="staff_password_changed", actor=self.editor).exists())
