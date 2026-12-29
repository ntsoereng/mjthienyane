import ipaddress
import time
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import IntegrityError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
from firm.crypto import cipher
from firm.models import AuditEvent, Enquiry, LegalDocument, LegalRevision, SiteSettings, ThrottleBucket
from firm.security import client_address, digest


class StaffPrivacyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=StringIO())
        call_command("setup_roles", stdout=StringIO())
        cls.user = get_user_model().objects.create_superuser("testadministrator", "admin@example.test", "OnlyForAutomatedTests-94672")
        cls.device = TOTPDevice.objects.create(user=cls.user, name="Test authenticator", confirmed=True)

    def otp_session(self, user=None):
        user = user or self.user
        device = TOTPDevice.objects.filter(user=user).first() or TOTPDevice.objects.create(user=user, name="Test device", confirmed=True)
        self.client.force_login(user)
        session = self.client.session
        session[DEVICE_ID_SESSION_KEY] = device.persistent_id
        session.save()

    def enquiry(self, **kwargs):
        obj = Enquiry(consent_version="privacy:1.0", submission_digest=digest("test", str(time.time_ns())), delete_after=timezone.now() + timedelta(days=90), **kwargs)
        obj.set_details({"full_name": "Private Example Name", "email": "private@example.test", "phone": "", "area": "other", "preferred_contact": "email", "message": "<script>alert('private')</script>", "notes": ""})
        obj.save()
        return obj

    def test_password_without_otp_cannot_sign_in(self):
        response = self.client.post("/manage/login/", {"username": self.user.username, "password": "OnlyForAutomatedTests-94672", "next": "/manage/"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/manage/").status_code, 302)

    def test_password_and_authenticator_sign_in(self):
        first = self.client.post("/manage/login/", {"username": self.user.username, "password": "OnlyForAutomatedTests-94672", "next": "/manage/"})
        self.assertEqual(first.status_code, 200)
        self.assertNotContains(first, 'value="OnlyForAutomatedTests-94672"')
        token = totp(self.device.bin_key)
        response = self.client.post("/manage/login/", {"username": self.user.username, "password": "OnlyForAutomatedTests-94672", "otp_device": self.device.persistent_id, "otp_token": f"{token:06d}", "next": "/manage/"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/manage/").status_code, 200)
        self.assertTrue(AuditEvent.objects.filter(action="staff_signed_in").exists())

    def test_password_session_without_verification_is_denied(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/manage/").status_code, 302)
        self.assertEqual(self.client.get("/manage/firm/enquiry/").status_code, 302)

    def test_authenticator_code_cannot_be_replayed(self):
        data = {"username": self.user.username, "password": "OnlyForAutomatedTests-94672", "otp_device": self.device.persistent_id, "otp_token": f"{totp(self.device.bin_key):06d}", "next": "/manage/"}
        self.assertEqual(self.client.post("/manage/login/", data).status_code, 302)
        other = Client()
        self.assertEqual(other.post("/manage/login/", data).status_code, 200)
        self.assertEqual(other.get("/manage/").status_code, 302)

    def test_staff_login_attempts_are_limited(self):
        for _ in range(10):
            self.assertEqual(self.client.post("/manage/login/", {"username": "unknown", "password": "wrong"}).status_code, 200)
        response = self.client.post("/manage/login/", {"username": "unknown", "password": "wrong"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "900")

    def test_content_editor_cannot_view_enquiries(self):
        user = get_user_model().objects.create_user("editor", password="EditorTestOnly-94672", is_staff=True)
        user.groups.add(Group.objects.get(name="Website editors"))
        self.otp_session(user)
        self.assertEqual(self.client.get("/manage/").status_code, 200)
        self.assertEqual(self.client.get("/manage/firm/article/").status_code, 200)
        self.assertEqual(self.client.get("/manage/firm/enquiry/").status_code, 403)
        self.assertEqual(self.client.get("/manage/auth/user/").status_code, 403)

    def test_dashboard_does_not_reveal_enquiry_content(self):
        self.enquiry()
        self.otp_session()
        response = self.client.get("/manage/")
        self.assertContains(response, "Recent enquiries")
        self.assertNotContains(response, "Private Example Name")
        self.assertNotContains(response, "private@example.test")

    def test_authorised_record_view_escaped_and_audited(self):
        item = self.enquiry()
        self.otp_session()
        response = self.client.get(f"/manage/firm/enquiry/{item.pk}/change/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Private Example Name")
        self.assertContains(response, "&lt;script&gt;")
        self.assertNotContains(response, "<script>alert")
        self.assertTrue(AuditEvent.objects.filter(action="enquiry_opened", target=str(item.pk), actor=self.user).exists())

    def test_enquiry_workflow_updates_encrypt_internal_notes(self):
        item = self.enquiry()
        self.otp_session()
        response = self.client.post(f"/manage/firm/enquiry/{item.pk}/change/", {"status": "contacted", "assigned_to": self.user.pk, "internal_notes": "Sensitive internal follow-up note.", "_save": "Save"})
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "contacted")
        self.assertEqual(item.assigned_to, self.user)
        self.assertEqual(item.details["notes"], "Sensitive internal follow-up note.")
        self.assertNotIn("Sensitive internal follow-up note.", item.encrypted_payload)
        self.assertTrue(AuditEvent.objects.filter(action="enquiry_updated", target=str(item.pk)).exists())

    def test_idle_staff_session_expires(self):
        self.otp_session()
        session = self.client.session
        session["staff_last_seen"] = int(time.time()) - 901
        session.save()
        self.assertEqual(self.client.get("/manage/").status_code, 302)
        self.assertTrue(AuditEvent.objects.filter(action="staff_session_expired").exists())

    def test_absolute_staff_session_expires(self):
        self.otp_session()
        session = self.client.session
        session["staff_started_at"] = int(time.time()) - 28801
        session.save()
        self.assertEqual(self.client.get("/manage/").status_code, 302)

    def test_enquiry_team_cannot_delete(self):
        user = get_user_model().objects.create_user("intake", password="IntakeTestOnly-94672", is_staff=True)
        user.groups.add(Group.objects.get(name="Enquiry team"))
        self.otp_session(user)
        item = self.enquiry()
        self.assertEqual(self.client.get(f"/manage/firm/enquiry/{item.pk}/change/").status_code, 200)
        self.assertEqual(self.client.post(f"/manage/firm/enquiry/{item.pk}/delete/", {"post": "yes"}).status_code, 403)

    def test_retention_purge_preserves_legal_holds(self):
        expired = self.enquiry()
        expired.delete_after = timezone.now() - timedelta(days=1)
        expired.save()
        held = self.enquiry(legal_hold=True)
        held.delete_after = timezone.now() - timedelta(days=1)
        held.save()
        current = self.enquiry()
        ThrottleBucket.objects.create(key="a" * 64, expires_at=timezone.now() - timedelta(minutes=1))
        AuditEvent.objects.create(action="old_event", created_at=timezone.now() - timedelta(days=366))
        call_command("purge_expired", dry_run=True, stdout=StringIO())
        self.assertTrue(Enquiry.objects.filter(pk=expired.pk).exists())
        call_command("purge_expired", stdout=StringIO())
        self.assertFalse(Enquiry.objects.filter(pk=expired.pk).exists())
        self.assertTrue(Enquiry.objects.filter(pk=held.pk).exists())
        self.assertTrue(Enquiry.objects.filter(pk=current.pk).exists())
        self.assertFalse(ThrottleBucket.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action="old_event").exists())

    def test_held_enquiry_cannot_be_deleted_in_admin(self):
        item = self.enquiry(legal_hold=True)
        self.otp_session()
        self.assertEqual(self.client.post(f"/manage/firm/enquiry/{item.pk}/delete/", {"post": "yes"}).status_code, 403)
        self.assertTrue(Enquiry.objects.filter(pk=item.pk).exists())

    def test_encryption_rotation_retains_access(self):
        item = self.enquiry()
        from django.conf import settings
        old_key = settings.ENQUIRY_ENCRYPTION_KEYS[0]
        new_key = Fernet.generate_key().decode()
        with override_settings(ENQUIRY_ENCRYPTION_KEYS=[new_key, old_key]):
            call_command("rotate_enquiry_keys", stdout=StringIO())
        item.refresh_from_db()
        with override_settings(ENQUIRY_ENCRYPTION_KEYS=[new_key]):
            self.assertEqual(item.details["full_name"], "Private Example Name")

    def test_legal_edit_requires_new_version_and_preserves_snapshot(self):
        document = LegalDocument.objects.get(kind="privacy")
        old_version = document.version
        old_body = document.body
        document.body = "A reviewed replacement policy."
        with self.assertRaises(ValidationError):
            document.full_clean()
        document.version = "updated"
        document.save()
        self.assertEqual(LegalRevision.objects.get(kind="privacy", version=old_version).body, old_body)
        self.assertEqual(LegalRevision.objects.get(kind="privacy", version="updated").body, document.body)

    def test_legal_archive_and_audit_history_are_read_only(self):
        self.otp_session()
        revision = LegalRevision.objects.first()
        self.assertEqual(self.client.post(f"/manage/firm/legalrevision/{revision.pk}/delete/", {"post": "yes"}).status_code, 403)
        event = AuditEvent.objects.create(action="test")
        self.assertEqual(self.client.post(f"/manage/firm/auditevent/{event.pk}/delete/", {"post": "yes"}).status_code, 403)

    def test_legal_notice_cannot_change_if_archiving_fails(self):
        document = LegalDocument.objects.get(kind="privacy")
        old_version = document.version
        original_body = document.body
        document.body = "A changed notice."
        document.version = "updated"
        with patch("firm.models.LegalRevision.objects.get_or_create", side_effect=IntegrityError("Archive unavailable")):
            with self.assertRaises(IntegrityError):
                document.save()
        document.refresh_from_db()
        self.assertEqual(document.body, original_body)
        self.assertEqual(document.version, old_version)

    def test_launch_review_checks_firm_and_legal_approvals(self):
        with self.assertRaises(CommandError):
            call_command("launch_review", stdout=StringIO())
        firm = SiteSettings.load()
        firm.contact_details_verified = firm.practice_areas_verified = firm.legal_notices_reviewed = True
        firm.save()
        LegalDocument.objects.update(reviewed=True)
        call_command("launch_review", stdout=StringIO())

    def test_forwarded_header_ignored_from_untrusted_peer(self):
        request = RequestFactory().get("/", REMOTE_ADDR="198.51.100.1", HTTP_X_FORWARDED_FOR="203.0.113.3", HTTP_X_FIRM_CLIENT_IP="203.0.113.4")
        self.assertEqual(client_address(request), "198.51.100.1")

    @override_settings(TRUSTED_PROXY_NETWORKS=[ipaddress.ip_network("172.30.53.10/32")])
    def test_exact_trusted_proxy_accepts_single_overwritten_address(self):
        factory = RequestFactory()
        request = factory.get("/", REMOTE_ADDR="172.30.53.10", HTTP_X_FIRM_CLIENT_IP="203.0.113.4")
        self.assertEqual(client_address(request), "203.0.113.4")
        request = factory.get("/", REMOTE_ADDR="172.30.53.10", HTTP_X_FIRM_CLIENT_IP="203.0.113.4, 203.0.113.5")
        self.assertEqual(client_address(request), "172.30.53.10")
