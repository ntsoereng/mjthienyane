import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models, transaction
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from .crypto import decrypt_details, encrypt_details
from .images import WebsiteImageField


class WebsiteImage(models.Model):
    path = models.CharField(max_length=100, primary_key=True)
    data = models.BinaryField()

    class Meta:
        default_permissions = ()


class SiteSettings(models.Model):
    name = models.CharField(max_length=120, default="M.J. Thienyane & Associates")
    tagline = models.CharField(max_length=120, default="Advocates of the Courts of Lesotho")
    logo = WebsiteImageField(upload_to="logos", help_text="Use a horizontal logo that reads well on white. JPEG, PNG or WebP, up to 5 MB.")
    favicon = WebsiteImageField(upload_to="icons", help_text="Square browser tab icon. Use a simple mark, ideally 192 × 192 pixels. JPEG, PNG or WebP, up to 5 MB.")
    address = models.TextField(default="House No. 792, Fairview Avenue\nLower Thetsane, Maseru\nLesotho")
    postal_address = models.CharField(max_length=160, default="P.O. Box 16156, Maseru, Lesotho")
    phone = models.CharField(max_length=25, default="+266 2232 7548", validators=[RegexValidator(r"^\+?[\d ()-]{7,25}$", "Enter a telephone number.")])
    email = models.EmailField(default="Thienyane@gmail.com")
    office_hours = models.CharField(max_length=120, blank=True, help_text="Leave blank until the firm confirms its opening hours.")
    hero_image = WebsiteImageField(
        upload_to="heroes",
        help_text="Choose a wide photo, ideally 2000 × 800 pixels, with space for text on the left. JPEG, PNG or WebP, up to 5 MB. Remove it to restore Lady Justice.",
    )
    hero_image_focus = models.CharField(
        "Hero image focus", max_length=5, blank=True,
        choices=[("left", "Left"), ("", "Centre"), ("right", "Right")],
        help_text="Which part of the uploaded photo should stay in view on narrow screens?",
    )
    hero_heading = models.CharField(max_length=160, default="Clear counsel.\nSteadfast representation.")
    hero_description = models.TextField(default="Legal matters are personal. Start with a conversation with M.J. Thienyane & Associates, advocates based in Maseru, Lesotho.")
    about_image = WebsiteImageField(
        "Homepage About image", upload_to="about",
        help_text="Choose a landscape photo for the firm introduction on the homepage. JPEG, PNG or WebP, up to 5 MB. Remove it to restore the Lesotho landscape.",
    )
    about_image_alt = models.CharField(
        "About image description", max_length=200, blank=True,
        help_text="Describe the photo for screen readers. Leave blank for a decorative image.",
    )
    firm_introduction = models.TextField(default="Based on Fairview Avenue in Lower Thetsane, M.J. Thienyane & Associates welcomes enquiries from individuals, families and businesses.\n\nTell us what brings you here. The firm will confirm whether it can assist, check for conflicts of interest and discuss the next steps before accepting instructions.")
    accepting_enquiries = models.BooleanField(default=True)
    contact_details_verified = models.BooleanField(default=False)
    practice_areas_verified = models.BooleanField(default=False)
    legal_notices_reviewed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Firm settings"
        verbose_name_plural = "Firm settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Firm settings cannot be deleted.")

    @classmethod
    def load(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)

    @property
    def hero_image_url(self):
        return self.hero_image.url if self.hero_image else static("img/lady-justice.webp")

    @property
    def phone_uri(self):
        return "tel:" + "".join(char for char in self.phone if char.isdigit() or char == "+")

    @property
    def ready_for_launch(self):
        return self.contact_details_verified and self.practice_areas_verified and self.legal_notices_reviewed and LegalDocument.objects.filter(reviewed=True).count() == len(LegalDocument.Kind.values)

    def __str__(self):
        return "Firm details & website settings"


class OrderedContent(models.Model):
    title = models.CharField(max_length=160)
    slug = models.SlugField(unique=True)
    published = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["order", "title"]

    def __str__(self):
        return self.title


class PracticeArea(OrderedContent):
    summary = models.TextField(max_length=350)
    body = models.TextField(help_text="Plain text. Separate paragraphs with a blank line; HTML is escaped.")
    topics = models.TextField(blank=True, help_text="One topic per line.")
    icon = models.CharField(max_length=20, choices=[(value, value.title()) for value in ["scales", "briefcase", "people", "home", "document", "shield"]], default="scales")

    def get_absolute_url(self):
        return reverse("practice_detail", args=[self.slug])

    @property
    def topic_list(self):
        return self.topics.splitlines()


class Article(OrderedContent):
    featured_image = WebsiteImageField(upload_to="articles", help_text="Use a landscape image with the subject near the centre. JPEG, PNG or WebP, up to 5 MB.")
    featured_image_alt = models.CharField("Image description", max_length=200, blank=True, help_text="Describe the image for screen readers. Leave blank for a decorative image.")
    category = models.CharField(max_length=60, default="Practical guidance")
    summary = models.TextField(max_length=350)
    body = models.TextField(help_text="Plain text. Blank lines create paragraphs; no HTML or tracking embeds.")
    published_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.CharField(max_length=120, blank=True, help_text="Only enter a reviewer who approved this content.")
    reading_minutes = models.PositiveSmallIntegerField(default=3, validators=[MinValueValidator(1), MaxValueValidator(60)])

    class Meta:
        ordering = ["-published_at", "title"]

    def get_absolute_url(self):
        return reverse("article_detail", args=[self.slug])

    @property
    def paragraphs(self):
        """Preserve plain text, including the standalone headings in the starter guides."""
        for block in self.body.replace("\r\n", "\n").split("\n\n"):
            text = block.strip()
            if text:
                heading = text.startswith("## ") or (
                    len(text) <= 65 and "\n" not in text and text[-1].isalnum()
                )
                yield {"text": text.removeprefix("## "), "heading": heading}


class FAQ(models.Model):
    question = models.CharField(max_length=220)
    answer = models.TextField()
    published = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]
        verbose_name = "Frequently asked question"

    def __str__(self):
        return self.question


class LegalDocument(models.Model):
    class Kind(models.TextChoices):
        PRIVACY = "privacy", "Privacy policy"
        TERMS = "terms", "Terms of use"
        DISCLAIMER = "disclaimer", "Legal disclaimer"
        COOKIES = "cookies", "Cookie notice"
        ACCESSIBILITY = "accessibility", "Accessibility"

    kind = models.CharField(max_length=20, choices=Kind, unique=True)
    title = models.CharField(max_length=160)
    version = models.CharField(max_length=30, default="1.0")
    introduction = models.TextField(blank=True)
    body = models.TextField(help_text="Use ## for headings. All content is escaped; HTML is not supported.")
    effective_date = models.DateField(default=timezone.localdate)
    reviewed = models.BooleanField(default=False, help_text="Confirm that the firm approved this notice and its operational promises.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["kind"]

    def clean(self):
        super().clean()
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).first()
            if previous:
                changed = any(getattr(previous, field) != getattr(self, field) for field in ["body", "title", "introduction", "effective_date"])
                if changed and previous.version == self.version:
                    raise ValidationError({"version": "Use a new version when changing a notice. Previous accepted versions are preserved."})
                if previous.version != self.version and LegalRevision.objects.filter(kind=self.kind, version=self.version).exists():
                    raise ValidationError({"version": "This version already exists in the notice archive. Choose a new version."})

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        LegalRevision.objects.get_or_create(kind=self.kind, version=self.version, defaults={
            "title": self.title, "introduction": self.introduction, "body": self.body,
            "effective_date": self.effective_date,
        })

    def get_absolute_url(self):
        return reverse("legal", args=[self.kind])

    def __str__(self):
        return f"{self.title} (v{self.version})"


class LegalRevision(models.Model):
    kind = models.CharField(max_length=20, choices=LegalDocument.Kind)
    version = models.CharField(max_length=30)
    title = models.CharField(max_length=160)
    introduction = models.TextField(blank=True)
    body = models.TextField()
    effective_date = models.DateField()
    archived_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-archived_at"]
        constraints = [models.UniqueConstraint(fields=["kind", "version"], name="unique_notice_version")]
        verbose_name = "Legal notice archive"
        verbose_name_plural = "Legal notice archive"

    def __str__(self):
        return f"{self.get_kind_display()} v{self.version}"


class TeamMember(models.Model):
    profile_picture = WebsiteImageField(upload_to="portraits", help_text="Use an approved portrait with the face near the centre. JPEG, PNG or WebP, up to 5 MB.")
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=120)
    biography = models.TextField()
    credentials = models.TextField(blank=True, help_text="Only verified professional qualifications, one per line.")
    published = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class Enquiry(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        REVIEWING = "reviewing", "Under review"
        CONTACTED = "contacted", "Contacted"
        CLOSED = "closed", "Closed"
        DECLINED = "declined", "Unable to assist"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    encrypted_payload = models.TextField(editable=False)
    status = models.CharField(max_length=20, choices=Status, default=Status.NEW)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, blank=True, null=True, on_delete=models.SET_NULL, limit_choices_to={"is_staff": True, "is_active": True})
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    delete_after = models.DateTimeField(db_index=True)
    legal_hold = models.BooleanField(default=False, help_text="Exceptional preservation only. Record the reason and review date in the encrypted notes.")
    consent_version = models.CharField(max_length=160, editable=False)
    submission_digest = models.CharField(max_length=64, unique=True, editable=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        # Never place personal information in admin history, log messages or URLs.
        return f"Enquiry {str(self.pk)[:8].upper()}"

    @property
    def details(self):
        return decrypt_details(self.encrypted_payload)

    def set_details(self, details):
        self.encrypted_payload = encrypt_details(details)

    def save(self, *args, **kwargs):
        if not self.delete_after:
            self.delete_after = timezone.now() + timedelta(days=settings.ENQUIRY_RETENTION_DAYS)
        super().save(*args, **kwargs)


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=50)
    target = models.CharField(max_length=80, blank=True, help_text="Opaque reference only; no enquiry text or contact details.")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} — {self.created_at:%Y-%m-%d %H:%M}"


class ThrottleBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
