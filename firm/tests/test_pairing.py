from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from firm.authenticators import pairing_file
from firm.models import AuditEvent


def current_code(device):
    return f"{totp(device.bin_key):06d}"


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PairingTests(TestCase):
    password = "Fictional-Test-Password-3974"
    login = "/staff/sign-in/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("pair-test", is_staff=True, password=self.password)
        self.credentials = {"username": self.user.username, "password": self.password}
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.private_dir = Path(self.directory.name)
        self.enterContext(override_settings(LOCAL_DIR=self.private_dir, ENVIRONMENT="development"))

    def prepare(self):
        call_command("enroll_totp", self.user.username, "--prepare-local", stdout=StringIO())
        return TOTPDevice.objects.get(user=self.user, confirmed=False)

    def verify(self, code, **extra):
        return self.client.post(self.login, {"username": self.user.username, "otp_token": code, **extra})

    def test_password_alone_no_devices_no_empty_selector(self):
        response = self.client.post(self.login, self.credentials)
        self.assertContains(response, "No authenticator is ready")
        self.assertNotContains(response, 'name="otp_device"')
        self.assertNotIn("staff_challenge", self.client.session)
        self.assertNotIn("_auth_user_id", self.client.session)
        invalid = self.client.post(self.login, {**self.credentials, "password": "wrong"})
        self.assertNotContains(invalid, "No authenticator is ready")

    def test_local_setup_requires_both_factors_and_removes_qr(self):
        device = self.prepare()
        path = pairing_file(device)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn("<svg", path.read_text())
        with self.assertRaises(CommandError):
            self.prepare()
        response = self.client.post(self.login, self.credentials)
        self.assertContains(response, "Pair your app")
        self.assertNotContains(response, 'name="password"')
        self.assertNotContains(response, "<select")
        self.assertNotContains(response, device.key)
        self.assertNotContains(response, "otpauth://")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn(self.password, str(dict(self.client.session)))
        self.assertEqual(self.client.get("/staff/").status_code, 302)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.verify(current_code(device))
        self.assertRedirects(response, "/staff/")
        device.refresh_from_db()
        self.assertTrue(device.confirmed)
        self.assertFalse(path.exists())
        self.assertNotIn("staff_challenge", self.client.session)
        self.assertEqual(self.client.session[DEVICE_ID_SESSION_KEY], device.persistent_id)
        self.assertTrue(AuditEvent.objects.filter(actor=self.user, action="staff_authenticator_enrolled").exists())
        with self.assertRaises(CommandError):
            self.prepare()

    def test_wrong_code_keeps_pending_and_does_not_echo_token(self):
        device = self.prepare()
        self.client.post(self.login, self.credentials)
        with patch("django_otp.oath.TOTP.verify", return_value=False):
            response = self.verify("072735")
        self.assertContains(response, "Code invalid")
        self.assertNotContains(response, "072735")
        device.refresh_from_db()
        self.assertFalse(device.confirmed)
        self.assertEqual(device.throttling_failure_count, 1)
        self.assertTrue(pairing_file(device).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unconfirmed_ordinary_device_cannot_be_used(self):
        other = TOTPDevice.objects.create(user=self.user, confirmed=False, name="Unconfirmed")
        response = self.client.post(self.login, {
            **self.credentials, "otp_device": other.persistent_id, "otp_token": current_code(other),
        })
        self.assertContains(response, "No authenticator is ready")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_pending_is_local_only_and_expires(self):
        device = self.prepare()
        remote = self.client.post(self.login, self.credentials, REMOTE_ADDR="192.0.2.3")
        self.assertContains(remote, "No authenticator is ready")
        with override_settings(ENVIRONMENT="production"):
            response = self.client.post(self.login, self.credentials)
            self.assertContains(response, "No authenticator is ready")
            with self.assertRaises(CommandError):
                self.prepare()
        TOTPDevice.objects.filter(pk=device.pk).update(created_at=timezone.now() - timedelta(hours=25))
        response = self.client.post(self.login, self.credentials)
        self.assertContains(response, "No authenticator is ready")
        with self.captureOnCommitCallbacks(execute=True):
            replacement = self.prepare()
        self.assertFalse(pairing_file(device).exists())
        self.assertTrue(pairing_file(replacement).is_file())

    def test_single_device_code_only_on_second_step_for_both_entries(self):
        for login, destination in [(self.login, "/staff/"), ("/manage/login/", "/manage/")]:
            user = get_user_model().objects.create_user(destination.strip("/"), is_staff=True, password=self.password)
            device = TOTPDevice.objects.create(user=user, name="Authenticator")
            client = Client()
            response = client.post(login, {"username": user.username, "password": self.password})
            self.assertContains(response, "One more step")
            self.assertNotContains(response, 'name="password"')
            self.assertNotContains(response, "<select")
            self.assertNotIn("_auth_user_id", client.session)
            response = client.post(login, {"username": user.username, "otp_token": current_code(device)})
            self.assertRedirects(response, destination)

    def test_multiple_devices_require_own_explicit_choice(self):
        first = TOTPDevice.objects.create(user=self.user, name="First")
        second = TOTPDevice.objects.create(user=self.user, name="Second")
        response = self.client.post(self.login, self.credentials)
        self.assertContains(response, "<select")
        self.assertContains(response, "First")
        self.assertContains(response, "Second")
        self.assertEqual(self.verify(current_code(first)).status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        other = get_user_model().objects.create_user("other")
        foreign = TOTPDevice.objects.create(user=other, name="Other")
        self.verify(current_code(foreign), otp_device=foreign.persistent_id)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.verify(current_code(second), otp_device=second.persistent_id), "/staff/")

    def test_challenge_is_session_and_endpoint_bound(self):
        device = TOTPDevice.objects.create(user=self.user, name="Test")
        self.client.post(self.login, self.credentials)
        data = {"username": self.user.username, "otp_token": current_code(device)}
        other = Client()
        self.assertContains(other.post(self.login, data), "expired or changed")
        self.assertNotIn("_auth_user_id", other.session)
        self.assertContains(self.client.post("/manage/login/", data), "expired or changed")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_expired_challenge_and_password_change_require_restart(self):
        device = TOTPDevice.objects.create(user=self.user, name="Test")
        self.client.post(self.login, self.credentials)
        with override_settings(STAFF_CHALLENGE_SECONDS=0):
            self.assertContains(self.verify(current_code(device)), "expired or changed")
        self.client.post(self.login, self.credentials)
        self.user.set_password("New-Example-Passphrase-932")
        self.user.save()
        self.assertContains(self.verify(current_code(device)), "expired or changed")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_terminal_replacement_requires_verification_and_revokes_sessions(self):
        previous = TOTPDevice.objects.create(user=self.user, name="Old device")
        self.client.force_login(self.user)
        path = self.private_dir / "pair.svg"
        args = ("enroll_totp", self.user.username, "--qr-file", str(path), "--replace")
        with patch("getpass.getpass", return_value="invalid"), self.assertRaises(CommandError):
            call_command(*args, stdout=StringIO())
        self.assertFalse(path.exists())
        self.assertTrue(TOTPDevice.objects.filter(pk=previous.pk).exists())
        self.assertIn("_auth_user_id", self.client.session)
        with patch("getpass.getpass", return_value="test"), patch.object(TOTPDevice, "verify_token", return_value=True):
            call_command(*args, stdout=StringIO())
        self.assertFalse(path.exists())
        self.assertFalse(TOTPDevice.objects.filter(pk=previous.pk).exists())
        self.assertEqual(TOTPDevice.objects.filter(user=self.user, confirmed=True).count(), 1)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditEvent.objects.filter(actor=self.user, action="staff_authenticator_replaced").exists())
