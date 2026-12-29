"""Password first, then a short-lived, session-bound authenticator challenge."""
import time

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django_otp.plugins.otp_totp.models import TOTPDevice

from .authenticators import DEVICE_NAME, discard_qr, login_devices, pairing_file
from .security import audit


class StaffPasswordForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise self.get_invalid_login_error()


class StaffCodeForm(forms.Form):
    otp_device = forms.ChoiceField(label="Your authenticator")
    otp_token = forms.CharField(
        label="Authenticator code", max_length=32,
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code", "autofocus": True}),
    )

    def __init__(self, user, devices, data=None):
        self.user = user
        self.devices = {d.persistent_id: d for d in devices}
        self.pairing = not devices[0].confirmed
        if len(devices) == 1 and data is not None and not data.get("otp_device"):
            data = data.copy()
            data["otp_device"] = devices[0].persistent_id
        super().__init__(data=data)
        choices = [(d.persistent_id, d.name) for d in devices]
        if len(choices) == 1:
            self.fields["otp_device"].widget = forms.HiddenInput()
            self.fields["otp_device"].initial = choices[0][0]
        else:
            choices.insert(0, ("", "Select an authenticator"))
        self.fields["otp_device"].choices = choices
        if all(isinstance(d, TOTPDevice) for d in devices):
            self.fields["otp_token"].widget.attrs["inputmode"] = "numeric"

    def get_user(self):
        return self.user

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        # The view locks the eligible devices for this account until the
        # transaction commits, including on a failed attempt (throttling).
        device = self.devices[cleaned["otp_device"]]
        code = cleaned["otp_token"]
        if isinstance(device, TOTPDevice):
            code = code.replace(" ", "")
            if not (code.isascii() and code.isdigit() and len(code) == device.digits):
                self.add_error("otp_token", f"Enter the {device.digits}-digit code from your authenticator.")
                return cleaned
        if not device.verify_is_allowed()[0]:
            self.add_error("otp_token", "Too many attempts. Wait for a fresh code before trying again.")
        elif not device.verify_token(code):
            audit("staff_authenticator_failed", self.user)
            self.add_error("otp_token", "Code invalid or already used. Check your phone’s time and try the next code.")
        else:
            if self.pairing:
                path = pairing_file(device)
                device.confirmed = True
                device.name = DEVICE_NAME
                device.save(update_fields=["confirmed", "name"])
                audit("staff_authenticator_enrolled", self.user)
                transaction.on_commit(lambda: discard_qr(path))
            self.user.otp_device = device
        return cleaned


class StaffLoginView(LoginView):
    template_name = "workspace/login.html"
    authentication_form = StaffPasswordForm
    administration = False

    def get_success_url(self):
        home = reverse("admin:index" if self.administration else "workspace:home")
        target = self.get_redirect_url()
        return target if target.startswith(home) else home

    def get(self, request, *args, **kwargs):
        user = request.user
        if user.is_authenticated and user.is_active and user.is_staff and user.is_verified():
            return redirect("admin:index" if self.administration else "workspace:home")
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if "password" not in request.POST:
            return self.verify_code()

        request.session.pop("staff_challenge", None)
        password = self.get_form()
        if not password.is_valid():
            return self.form_invalid(password)
        user = password.get_user()
        devices = login_devices(user, request)
        if not devices:
            return self.restart(
                "No authenticator is ready for this account. Ask your administrator to prepare a new setup QR."
            )

        # No Django login or access permissions exist until a device verifies.
        request.session.cycle_key()
        request.session["staff_challenge"] = {
            "uid": user.pk, "binding": user.get_session_auth_hash(),
            "issued": int(time.time()), "path": request.path,
            "devices": [d.persistent_id for d in devices],
        }
        if request.POST.get("otp_token"):
            # Support clients submitting both factors together.
            return self.verify_code()
        return self.code_page(StaffCodeForm(user, devices))

    def code_page(self, form):
        return self.render_to_response(self.get_context_data(
            form=form, verifying=True, pairing=form.pairing, staff_username=form.user.get_username(),
        ))

    def restart(self, message="Your verification step expired or changed. Please sign in again."):
        self.request.session.pop("staff_challenge", None)
        form = self.authentication_form(request=self.request)
        return self.render_to_response(self.get_context_data(form=form, login_message=message))

    @transaction.atomic
    def verify_code(self):
        request = self.request
        challenge = request.session.get("staff_challenge")
        if not challenge or challenge["path"] != request.path or not (
            0 <= time.time() - challenge["issued"] < settings.STAFF_CHALLENGE_SECONDS
        ):
            return self.restart()
        user = get_user_model().objects.select_for_update().filter(
            pk=challenge["uid"], is_active=True, is_staff=True,
        ).first()
        if (not user or request.POST.get("username") != user.get_username()
                or not constant_time_compare(user.get_session_auth_hash(), challenge["binding"])):
            return self.restart()
        devices = login_devices(user, request, for_verify=True)
        devices = [d for d in devices if d.persistent_id in challenge["devices"]]
        if not devices:
            return self.restart()
        form = StaffCodeForm(user, devices, data=request.POST)
        if not form.is_valid():
            return self.code_page(form)
        del request.session["staff_challenge"]
        return super().form_valid(form)
