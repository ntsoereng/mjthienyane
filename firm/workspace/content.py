from dataclasses import dataclass

from django import forms
from django.forms import modelform_factory

from firm.models import Article, FAQ, LegalDocument, PracticeArea, TeamMember


@dataclass(frozen=True)
class ContentSection:
    key: str
    title: str
    singular: str
    description: str
    model: type
    fields: tuple
    can_create: bool = True
    can_delete: bool = True

    def permission(self, action):
        return f"firm.{action}_{self.model._meta.model_name}"

    def form_class(self):
        widgets = {}
        for field in self.fields:
            if field == "published_at":
                widgets[field] = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
            elif field == "effective_date":
                widgets[field] = forms.DateInput(attrs={"type": "date"})
            elif field in {"summary", "introduction"}:
                widgets[field] = forms.Textarea(attrs={"rows": 3})
            elif field in {"body", "biography", "answer"}:
                widgets[field] = forms.Textarea(attrs={"rows": 13})
            elif field in {"topics", "credentials"}:
                widgets[field] = forms.Textarea(attrs={"rows": 4})
        return modelform_factory(self.model, fields=self.fields, widgets=widgets, labels={
            "slug": "Page address", "body": "Main text", "order": "Display order", "published": "Publish on the website", "published_at": "Publish from (Maseru time)", "reviewed": "The firm has reviewed and approved this notice", "reviewed_by": "Approved reviewer", "reading_minutes": "Reading time in minutes", "version": "Notice version",
        }, help_texts={"slug": "Use a short address with words separated by hyphens. Keep existing addresses when possible.", "order": "Lower numbers appear first.", "body": "Plain text only. Use blank lines between paragraphs." + (" Start section headings with ## followed by a space." if self.key in {"resources", "policies"} else ""), "version": "Choose a new version whenever the wording or effective date changes. Earlier versions are preserved."})


SECTIONS = {
    section.key: section for section in [
        ContentSection("resources", "Insights & resources", "resource", "Prepare useful reading, save drafts and schedule publication.", Article, ("title", "slug", "category", "summary", "featured_image", "featured_image_alt", "body", "published", "published_at", "reviewed_by", "reading_minutes", "order")),
        ContentSection("areas", "Areas of enquiry", "area of enquiry", "Explain the matters visitors can contact the firm about.", PracticeArea, ("title", "slug", "summary", "body", "topics", "published", "order")),
        ContentSection("questions", "Frequently asked questions", "question", "Answer practical questions about contacting and engaging the firm.", FAQ, ("question", "answer", "published", "order")),
        ContentSection("people", "Team profiles", "team profile", "Publish verified biographies and professional information.", TeamMember, ("name", "role", "profile_picture", "biography", "credentials", "published", "order")),
        ContentSection("policies", "Legal & privacy notices", "notice", "Review public policies and preserve the wording accepted by visitors.", LegalDocument, ("title", "version", "introduction", "body", "effective_date", "reviewed"), can_create=False, can_delete=False),
    ]
}


def visible_sections(user):
    return [section for section in SECTIONS.values() if user.has_perm(section.permission("view")) or user.has_perm(section.permission("change"))]
