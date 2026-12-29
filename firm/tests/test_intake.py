import re
from io import StringIO
from unittest.mock import patch
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase, override_settings
from firm.notice_drafts_v2 import VERSION
from firm.models import AuditEvent, Enquiry, LegalDocument, ThrottleBucket


@override_settings(FORM_MIN_SECONDS=0)
class IntakeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=StringIO())

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def data(self):
        response = self.client.get("/contact/")
        csrf = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)
        return {"full_name": "Example Visitor", "email": "visitor@example.test", "phone": "+266 5000 0000", "area": "civil-disputes", "preferred_contact": "email", "message": "I would like to arrange an initial conversation.", "consent": "on", "website": "", "form_token": response.context["form"].initial["form_token"], "csrfmiddlewaretoken": csrf}

    def test_valid_submission_stored_encrypted_and_redirected(self):
        data = self.data()
        response = self.client.post("/contact/", data)
        self.assertRedirects(response, "/contact/received/")
        self.assertEqual(Enquiry.objects.count(), 1)
        enquiry = Enquiry.objects.get()
        self.assertEqual(enquiry.details["full_name"], data["full_name"])
        with connection.cursor() as cursor:
            cursor.execute("SELECT encrypted_payload FROM firm_enquiry")
            stored = cursor.fetchone()[0]
        self.assertNotIn(data["email"], stored)
        self.assertNotIn(data["message"], stored)
        self.assertNotIn(data["full_name"], str(enquiry))
        self.assertIn(f"privacy:{VERSION}", enquiry.consent_version)
        self.assertAlmostEqual((enquiry.delete_after - enquiry.created_at).total_seconds(), 90 * 86400, delta=2)
        self.assertTrue(AuditEvent.objects.filter(action="enquiry_received", target=str(enquiry.pk)).exists())
        self.assertNotIn("sessionid", response.cookies)
        self.assertNotIn("messages", response.cookies)

    def test_csrf_required(self):
        data = self.data()
        data.pop("csrfmiddlewaretoken")
        self.assertEqual(self.client.post("/contact/", data).status_code, 403)
        self.assertFalse(Enquiry.objects.exists())

    def test_notice_consent_required(self):
        data = self.data()
        data.pop("consent")
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)
        self.assertFalse(Enquiry.objects.exists())

    def test_honeypot_rejected(self):
        data = self.data()
        data["website"] = "https://spam.example"
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)
        self.assertFalse(Enquiry.objects.exists())

    def test_tampered_token_rejected(self):
        data = self.data()
        data["form_token"] += "tampered"
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)
        self.assertFalse(Enquiry.objects.exists())

    @override_settings(FORM_MIN_SECONDS=3)
    def test_immediate_automated_submission_rejected(self):
        response = self.client.post("/contact/", self.data())
        self.assertEqual(response.status_code, 422)
        self.assertFalse(Enquiry.objects.exists())

    @override_settings(FORM_MAX_AGE=-1)
    def test_expired_signed_form_rejected(self):
        self.assertEqual(self.client.post("/contact/", self.data()).status_code, 422)

    def test_token_cannot_be_transferred_to_another_browser(self):
        data = self.data()
        other = Client(enforce_csrf_checks=True)
        response = other.get("/contact/")
        data["csrfmiddlewaretoken"] = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)
        self.assertEqual(other.post("/contact/", data).status_code, 422)
        self.assertFalse(Enquiry.objects.exists())

    def test_form_replay_is_idempotent(self):
        data = self.data()
        self.assertEqual(self.client.post("/contact/", data).status_code, 302)
        self.assertEqual(self.client.post("/contact/", data).status_code, 302)
        self.assertEqual(Enquiry.objects.count(), 1)

    def test_preferred_phone_requires_phone(self):
        data = self.data()
        data.update(preferred_contact="phone", phone="")
        response = self.client.post("/contact/", data)
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, "Enter a telephone number so we can call you", status_code=422)

    def test_long_messages_rejected(self):
        data = self.data()
        data["message"] = "a" * 1501
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)

    def test_large_request_rejected_without_echoing_body(self):
        data = self.data()
        data["message"] = "PRIVATE_REQUEST_BODY_" * 2000
        response = self.client.post("/contact/", data)
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, "PRIVATE_REQUEST_BODY_", status_code=400)

    def test_invalid_email_rejected(self):
        data = self.data()
        data["email"] = "not-an-email"
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)

    def test_user_input_not_lost_on_validation_error(self):
        data = self.data()
        data["email"] = "invalid"
        response = self.client.post("/contact/", data)
        self.assertContains(response, "Example Visitor", status_code=422)
        self.assertNotEqual(response.context["form"].data["form_token"], data["form_token"])

    @patch("firm.security.time")
    def test_rate_limit_and_private_counters(self, clock):
        clock.time.return_value = 120
        data = self.data()
        data["website"] = "spam"
        for _ in range(6):
            self.assertEqual(self.client.post("/contact/", data, REMOTE_ADDR="198.51.100.47").status_code, 422)
        response = self.client.post("/contact/", data, REMOTE_ADDR="198.51.100.47")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "60")
        for bucket in ThrottleBucket.objects.all():
            self.assertNotIn("198.51.100.47", bucket.key)
            self.assertEqual(len(bucket.key), 64)

    @override_settings(INTAKE_ENABLED=False)
    def test_intake_can_be_disabled(self):
        self.assertNotContains(self.client.get("/contact/"), 'id="enquiry-form"')
        self.assertEqual(self.client.post("/contact/", {"csrfmiddlewaretoken": self.client.cookies["csrftoken"].value}).status_code, 503)
        self.assertFalse(Enquiry.objects.exists())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ENQUIRY_NOTIFICATION_EMAIL="staff@example.test", DEFAULT_FROM_EMAIL="website@example.test")
    def test_notification_does_not_disclose_client_data(self):
        data = self.data()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post("/contact/", data)
        self.assertEqual(len(mail.outbox), 1)
        text = mail.outbox[0].body + mail.outbox[0].subject
        for field in ["full_name", "email", "phone", "message"]:
            self.assertNotIn(data[field], text)

    @override_settings(ENQUIRY_NOTIFICATION_EMAIL="staff@example.test")
    def test_email_failure_does_not_lose_submission(self):
        with patch("firm.views.send_mail", side_effect=RuntimeError("secret SMTP detail")):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post("/contact/", self.data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Enquiry.objects.count(), 1)
        self.assertTrue(AuditEvent.objects.filter(action="notification_failed").exists())

    @patch("firm.security.time")
    def test_daily_limit_and_reset_across_minute_windows(self, clock):
        data = self.data()
        data["email"] = "invalid"
        for minute in range(5):
            clock.time.return_value = 86400 + minute * 60
            for _ in range(6):
                self.assertEqual(self.client.post("/contact/", data).status_code, 422)
        clock.time.return_value = 86400 + 317
        denied = self.client.post("/contact/", data)
        self.assertEqual(denied.status_code, 429)
        self.assertEqual(denied["Retry-After"], str(86400 - 317))
        clock.time.return_value = 2 * 86400
        self.assertEqual(self.client.post("/contact/", data).status_code, 422)

    @patch("firm.security.time")
    def test_mailbox_limits_across_networks_ignore_case(self, clock):
        clock.time.return_value = 3610
        for n in range(5):
            self.assertEqual(self.client.post("/contact/", self.data(), REMOTE_ADDR=f"192.0.2.{n}").status_code, 302)
        data = self.data()
        data["email"] = data["email"].upper()
        denied = self.client.post("/contact/", data, REMOTE_ADDR="203.0.113.1")
        self.assertEqual(denied.status_code, 429)
        self.assertEqual(denied["Retry-After"], "3590")
        self.assertNotContains(denied, data["email"], status_code=429)
        self.assertEqual(Enquiry.objects.count(), 5)
        clock.time.return_value = 7200
        self.assertEqual(self.client.post("/contact/", data).status_code, 302)

    @patch("firm.security.time")
    def test_ipv6_network_budget_includes_missing_csrf(self, clock):
        clock.time.return_value = 149
        for n in range(6):
            self.assertEqual(self.client.post("/contact/", {}, REMOTE_ADDR=f"2001:db8::{n}").status_code, 403)
        response = self.client.post("/contact/", {}, REMOTE_ADDR="2001:db8::99")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "31")
        self.assertEqual(self.client.post("/contact/", {}, REMOTE_ADDR="2001:db8:0:1::99").status_code, 403)
        self.assertFalse(Enquiry.objects.exists())

    def test_policy_update_needs_fresh_consent(self):
        data = self.data()
        policy = LegalDocument.objects.get(kind="privacy")
        policy.version = "changed"
        policy.body += "\n\nUpdated policy text."
        policy.save()
        response = self.client.post("/contact/", data)
        self.assertContains(response, "notices have changed", status_code=422)
        self.assertFalse(response.context["form"]["consent"].value())
        self.assertFalse(Enquiry.objects.exists())

    def test_message_error_is_linked_and_input_stays_private(self):
        data = self.data()
        data["message"] = "Too short"
        response = self.client.post("/contact/", data)
        self.assertContains(response, 'aria-describedby="message-help id_message_error"', status_code=422)
        self.assertContains(response, 'href="#id_message"', status_code=422)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotContains(response, 'application/ld+json', status_code=422)
        self.assertFalse(Enquiry.objects.exists())

    def test_missing_notice_pauses_intake(self):
        data = self.data()
        LegalDocument.objects.filter(kind="privacy").delete()
        self.assertNotContains(self.client.get("/contact/"), 'id="enquiry-form"')
        self.assertEqual(self.client.post("/contact/", data).status_code, 503)
        self.assertFalse(Enquiry.objects.exists())

    def test_same_origin_form_policy_and_foreign_origin_rejection(self):
        for path in ["/contact/", "/staff/sign-in/", "/manage/login/"]:
            self.assertEqual(self.client.get(path, secure=True)["Referrer-Policy"], "same-origin")
        data = self.data()
        for origin in ["null", "https://untrusted.example"]:
            response = self.client.post("/contact/", data, secure=True, HTTP_ORIGIN=origin)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Enquiry.objects.exists())
        response = self.client.post("/contact/", data, secure=True, HTTP_ORIGIN="https://testserver")
        self.assertEqual(response.status_code, 302)
