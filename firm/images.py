"""Small, re-encoded website images stored alongside the content they illustrate."""
from io import BytesIO
from uuid import uuid4

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.db import models
from django.urls import reverse
from django.utils.deconstruct import deconstructible
from PIL import Image, ImageOps


MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
SIZES = {
    "about": (1600, 1200),
    "heroes": (2400, 1600),
    "portraits": (800, 1000),
    "articles": (1600, 1200),
    "logos": (900, 360),
    "icons": (192, 192),
}


class ProcessedImage(ContentFile):
    """A validated upload ready to save without a second lossy conversion."""


def prepare_image(upload, kind):
    if upload.size > MAX_FILE_BYTES:
        raise ValidationError("Choose an image of 5 MB or less.")
    try:
        upload.seek(0)
        with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_PIXELS or max(image.size) > 10000:
                raise ValidationError("Choose an image up to 20 megapixels and 10,000 pixels per side.")
            if getattr(image, "is_animated", False):
                raise ValidationError("Please choose a still image.")
            if kind == "icons" and image.width != image.height:
                raise ValidationError("Choose a square image for the browser tab icon.")
            ImageOps.exif_transpose(image, in_place=True)
            # Convert palette and CMYK sources, retain transparency, discard metadata.
            pixels = image.convert("RGBA" if image.has_transparency_data else "RGB")
            pixels.thumbnail(SIZES[kind], Image.Resampling.LANCZOS)
            pixels.info.clear()
            output = BytesIO()
            if kind == "icons":
                pixels.save(output, "PNG")
                extension = "png"
            else:
                pixels.save(output, "WEBP", quality=85, lossless=(kind == "logos"))
                extension = "webp"
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, OverflowError) as exc:
        raise ValidationError("Choose a valid JPEG, PNG or WebP image.") from exc
    return ProcessedImage(output.getvalue(), name=f"{uuid4().hex}.{extension}")


class ImageInput(forms.ClearableFileInput):
    template_name = "firm/widgets/image.html"

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["description"] = name.replace("_", " ")
        return context


class ImageUpload(forms.FileField):
    def __init__(self, *, kind, **kwargs):
        self.kind = kind
        kwargs["max_length"] = 255
        kwargs["widget"] = ImageInput(attrs={"accept": "image/jpeg,image/png,image/webp"})
        super().__init__(**kwargs)

    def to_python(self, data):
        upload = super().to_python(data)
        return prepare_image(upload, self.kind) if upload else None


@deconstructible
class WebsiteImageStorage(Storage):
    """Keep uploads out of static files and in the same database transaction and backup as edits."""

    @property
    def records(self):
        from .models import WebsiteImage
        return WebsiteImage.objects

    def _save(self, name, content):
        kind = name.split("/")[0]
        if not isinstance(content, ProcessedImage):
            content = prepare_image(content, kind)
        path = f"{kind}/{content.name}"
        self.records.create(path=path, data=content.read())
        return path

    def _open(self, name, mode="rb"):
        try:
            data = self.records.values_list("data", flat=True).get(pk=name)
        except self.records.model.DoesNotExist as exc:
            raise FileNotFoundError(name) from exc
        return ContentFile(bytes(data), name=name)

    def exists(self, name):
        return self.records.filter(pk=name).exists()

    def delete(self, name):
        self.records.filter(pk=name).delete()

    def size(self, name):
        return self.open(name).size

    def url(self, name):
        return reverse("website_image", args=name.split("/"))


class WebsiteImageField(models.ImageField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("storage", WebsiteImageStorage())
        kwargs.setdefault("blank", True)
        super().__init__(*args, **kwargs)

    def formfield(self, **kwargs):
        return super().formfield(form_class=ImageUpload, kind=self.upload_to, **kwargs)
