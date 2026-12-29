from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django_otp.forms import otp_verification_failed

from .models import Article, SiteSettings, TeamMember, WebsiteImage
from .security import audit


@receiver(user_logged_in)
def logged_in(sender, request, user, **kwargs):
    audit("staff_signed_in", user)


@receiver(user_logged_out)
def logged_out(sender, request, user, **kwargs):
    if user:
        audit("staff_signed_out", user)


@receiver(user_login_failed)
def login_failed(sender, credentials, request, **kwargs):
    # Do not retain supplied credentials, usernames or client addresses.
    audit("staff_login_failed")


@receiver(otp_verification_failed)
def authenticator_failed(sender, user, **kwargs):
    audit("staff_authenticator_failed", user)


# The blobs and their owners share a database. Delete superseded bytes within
# the editor's transaction so a failed edit rolls back both changes together.
IMAGE_FIELDS = {
    Article: ("featured_image",),
    TeamMember: ("profile_picture",),
    SiteSettings: ("logo", "favicon", "hero_image", "about_image"),
}


@receiver(pre_save, sender=Article)
@receiver(pre_save, sender=TeamMember)
@receiver(pre_save, sender=SiteSettings)
def remember_images(sender, instance, raw, update_fields, **kwargs):
    if raw or not instance.pk:
        return
    fields = [field for field in IMAGE_FIELDS[sender] if update_fields is None or field in update_fields]
    if fields:
        instance._previous_images = sender.objects.filter(pk=instance.pk).values(*fields).first() or {}


@receiver(post_save, sender=Article)
@receiver(post_save, sender=TeamMember)
@receiver(post_save, sender=SiteSettings)
@receiver(post_delete, sender=Article)
@receiver(post_delete, sender=TeamMember)
@receiver(post_delete, sender=SiteSettings)
def remove_unused_images(sender, instance, signal, **kwargs):
    previous = vars(instance).pop("_previous_images", {})
    if signal is post_delete:
        previous = {field: getattr(instance, field).name for field in IMAGE_FIELDS[sender]}
    for field, path in previous.items():
        if path and (signal is post_delete or path != getattr(instance, field).name):
            if not sender.objects.filter(**{field: path}).exists():
                WebsiteImage.objects.filter(pk=path).delete()
