import re
import secrets
import time

from django import forms
from django.conf import settings
from django.core import signing

from .models import PracticeArea
from .security import digest


def issue_form_token(csrf_secret, notice_version):
    return signing.dumps({"nonce": secrets.token_urlsafe(24), "issued": int(time.time()), "binding": digest("form-csrf", csrf_secret), "notice": notice_version}, salt="firm.enquiry")


class EnquiryForm(forms.Form):
    full_name = forms.CharField(label="Your name", max_length=120, widget=forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Full name"}))
    email = forms.EmailField(label="Email address", max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}))
    phone = forms.CharField(label="Telephone number", max_length=30, required=False, widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel", "placeholder": "+266 …"}))
    area = forms.ChoiceField(label="What would you like to discuss?", choices=[], required=False)
    preferred_contact = forms.ChoiceField(label="How should we contact you?", choices=[("email", "By email"), ("phone", "By telephone")])
    message = forms.CharField(label="A brief introduction", max_length=1500, min_length=15, widget=forms.Textarea(attrs={"rows": 5, "placeholder": "In a few sentences, tell us the general nature of your enquiry. Please leave out confidential details.", "aria-describedby": "message-help"}))
    consent = forms.BooleanField(label="I have read the privacy policy and legal disclaimer. I agree to the terms of use and to being contacted about this enquiry.")
    website = forms.CharField(required=False, max_length=200, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off", "aria-hidden": "true"}))
    form_token = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, csrf_secret="", notice_version="", **kwargs):
        super().__init__(*args, **kwargs)
        self.csrf_secret = csrf_secret
        self.notice_version = notice_version
        self.token_data = None
        self.fields["area"].choices = [("", "Please select")] + list(PracticeArea.objects.filter(published=True).values_list("slug", "title")) + [("other", "Something else / not sure")]
        if self.is_bound and "message" in self.errors:
            self.fields["message"].widget.attrs["aria-describedby"] = "message-help id_message_error"

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if phone and (not re.fullmatch(r"\+?[0-9 ()-]+", phone) or not 7 <= sum(c.isdigit() for c in phone) <= 15):
            raise forms.ValidationError("Enter a valid telephone number, including the country code.")
        return phone

    def clean_full_name(self):
        value = " ".join(self.cleaned_data["full_name"].split())
        if len(value) < 2 or any(ord(char) < 32 for char in value):
            raise forms.ValidationError("Enter your name.")
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("website"):
            raise forms.ValidationError("We could not accept this submission. Please telephone the firm instead.")
        if cleaned.get("preferred_contact") == "phone" and "phone" in cleaned and not cleaned["phone"]:
            self.add_error("phone", "Enter a telephone number so we can call you.")
        try:
            token = signing.loads(cleaned.get("form_token", ""), salt="firm.enquiry", max_age=settings.FORM_MAX_AGE)
            age = time.time() - token["issued"]
            if age < settings.FORM_MIN_SECONDS:
                raise forms.ValidationError("Please take a moment to review the notices, then submit again.")
            if token["binding"] != digest("form-csrf", self.csrf_secret) or token["notice"] != self.notice_version:
                raise forms.ValidationError("The form or its notices have changed. Please review them and submit again.")
            self.token_data = token
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            raise forms.ValidationError("This form has expired. Please review your details and submit again.")
        return cleaned
