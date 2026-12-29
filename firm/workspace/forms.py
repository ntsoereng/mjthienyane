from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from firm.models import Enquiry, SiteSettings


class EnquiryWorkflowForm(forms.ModelForm):
    internal_notes = forms.CharField(required=False, max_length=8000, widget=forms.Textarea(attrs={"rows": 7}), label="Private staff notes", help_text="Encrypted with the enquiry. Keep case files in the firm's approved client system.")

    class Meta:
        model = Enquiry
        fields = ["status", "assigned_to", "legal_hold"]
        labels = {"assigned_to": "Who is following up?", "legal_hold": "Preserve this enquiry beyond its normal expiry"}

    def __init__(self, *args, can_manage_retention=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = get_user_model().objects.filter(is_active=True, is_staff=True).order_by("first_name", "username")
        self.fields["assigned_to"].empty_label = "Not yet assigned"
        if not can_manage_retention:
            self.fields.pop("legal_hold")
        self.fields["internal_notes"].initial = self.instance.details.get("notes", "")

    def clean(self):
        cleaned = super().clean()
        if "legal_hold" in self.fields and cleaned.get("legal_hold") and not cleaned.get("internal_notes", "").strip():
            self.add_error("internal_notes", "Record the reason for preservation and its next review date.")
        return cleaned


class FirmSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = [
            "name", "tagline", "address", "postal_address", "phone", "email", "office_hours",
            "logo", "favicon", "hero_image", "hero_image_focus", "hero_heading", "hero_description",
            "about_image", "about_image_alt", "firm_introduction", "accepting_enquiries", "contact_details_verified",
            "practice_areas_verified", "legal_notices_reviewed",
        ]
        labels = {"hero_heading": "Homepage heading", "hero_description": "Homepage introduction", "firm_introduction": "About the firm", "accepting_enquiries": "Accept online enquiries", "contact_details_verified": "The firm has verified these contact details", "practice_areas_verified": "The firm has approved the services and resources", "legal_notices_reviewed": "The firm has approved its legal and privacy arrangements"}
        widgets = {"hero_heading": forms.Textarea(attrs={"rows": 2}), "address": forms.Textarea(attrs={"rows": 3}), "hero_description": forms.Textarea(attrs={"rows": 4}), "firm_introduction": forms.Textarea(attrs={"rows": 7})}

    def __init__(self, *args, can_review_legal=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_review_legal:
            self.fields.pop("legal_notices_reviewed")


ROLE_NAMES = ("Website editors", "Enquiry team", "Privacy managers")


class StaffAccessForm(forms.Form):
    roles = forms.ModelMultipleChoiceField(queryset=Group.objects.none(), required=False, widget=forms.CheckboxSelectMultiple, label="Responsibilities")
    is_active = forms.BooleanField(required=False, label="Allow this person to sign in")

    def __init__(self, *args, staff_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["roles"].queryset = Group.objects.filter(name__in=ROLE_NAMES).order_by("name")
        self.fields["roles"].initial = staff_user.groups.filter(name__in=ROLE_NAMES)
        self.fields["is_active"].initial = staff_user.is_active
