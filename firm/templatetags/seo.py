"""Structured data from the same published content as the visible page."""
import json

from django import template
from django.conf import settings
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag(takes_context=True)
def structured_data(context):
    firm = context["firm"]
    origin = settings.SITE_URL
    url = context["canonical_url"]
    name = context["page_title"]
    image = origin + firm.hero_image_url
    business = {
        "@type": "LegalService",
        "@id": origin + "/#firm",
        "name": firm.name,
        "url": origin + "/",
        "image": image,
        "telephone": firm.phone,
        "email": firm.email,
        "address": ", ".join(firm.address.splitlines()),
    }
    # Keep arbitrary editor-entered addresses intact. Only split the known local format.
    lines = [part.strip() for part in firm.address.splitlines() if part.strip()]
    if len(lines) == 3 and lines[1].endswith(", Maseru") and lines[2] == "Lesotho":
        business["address"] = {
            "@type": "PostalAddress",
            "streetAddress": lines[0] + ", " + lines[1].removesuffix(", Maseru"),
            "addressLocality": "Maseru",
            "addressCountry": "LS",
        }
    if firm.logo:
        business["logo"] = origin + firm.logo.url
    graph = [business]
    article = context.get("article")
    if article:
        graph.append({
            "@type": "Article", "headline": article.title, "url": url,
            "description": article.summary,
            "image": origin + article.featured_image.url if article.featured_image else image,
            "publisher": {"@id": business["@id"]},
            "datePublished": article.published_at.isoformat(),
            "dateModified": max(article.published_at, article.updated_at).isoformat(),
        })
    if context.get("page") != "home":
        trail = [("Home", origin + "/")]
        if context.get("area"):
            trail.append(("Practice areas", origin + reverse("practices")))
        elif article:
            trail.append(("Insights", origin + reverse("insights")))
        trail.append((name, url))
        graph.append({
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": label, "item": href}
                for i, (label, href) in enumerate(trail, start=1)
            ],
        })
    # Escape HTML delimiters even inside JSON strings supplied by editors.
    data = json.dumps({"@context": "https://schema.org", "@graph": graph})
    data = data.translate({60: r"\u003C", 62: r"\u003E", 38: r"\u0026"})
    return format_html('<script type="application/ld+json">{}</script>', mark_safe(data))
