from datetime import timedelta
from io import BytesIO, StringIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import transaction
from django.forms.models import model_to_dict
from django.templatetags.static import static
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from django.utils.html import escape
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from firm.images import MAX_FILE_BYTES
from firm.models import Article, SiteSettings, TeamMember, WebsiteImage


def upload(size=(90, 90), fmt="PNG"):
    buffer = BytesIO()
    image = Image.new("RGB", size, "#55257b")
    metadata = PngInfo()
    metadata.add_text("Comment", "Private original info")
    image.save(buffer, fmt, pnginfo=metadata)
    return SimpleUploadedFile("private-name." + fmt.lower(), buffer.getvalue(), content_type="image/" + fmt.lower())


class WebsiteImagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=StringIO())
        call_command("setup_roles", stdout=StringIO())
        cls.editor = get_user_model().objects.create_user("image-editor", is_staff=True)
        cls.editor.groups.add(Group.objects.get(name="Website editors"))
        cls.device = TOTPDevice.objects.create(user=cls.editor, name="Test device", confirmed=True)

    def setUp(self):
        self.visitor = Client()
        self.client.force_login(self.editor)
        session = self.client.session
        session[DEVICE_ID_SESSION_KEY] = self.device.persistent_id
        session.save()
        self.person = {"name": "Test Practitioner", "role": "Advocate", "biography": "An introduction.", "order": 1}
        self.settings_data = model_to_dict(SiteSettings.load(), exclude=["logo", "favicon", "hero_image", "about_image"])

    def test_portrait_requires_publication_and_is_removed_with_profile(self):
        path = "/staff/content/people/new/"
        self.assertContains(self.client.get(path), 'enctype="multipart/form-data"')
        result = self.client.post(path, {**self.person, "profile_picture": upload((1000, 1250))})
        self.assertEqual(result.status_code, 302)
        member = TeamMember.objects.get(name=self.person["name"])
        url = member.profile_picture.url
        self.assertNotIn("private-name", url)
        self.assertNotContains(self.visitor.get("/the-firm/"), url)
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertContains(self.client.get(f"/staff/content/people/{member.pk}/"), url)
        preview = self.client.get(url)
        self.assertEqual(preview.status_code, 200)
        self.assertIn("noindex", preview["X-Robots-Tag"])
        self.assertIn("no-store", preview["Cache-Control"])
        member.published = True
        member.save()
        self.assertContains(self.visitor.get("/the-firm/"), f'alt="{member.name}"')
        self.assertContains(self.visitor.get("/the-firm/"), url)
        response = self.visitor.get(url)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertNotIn(b"Private original info", response.content)
        with Image.open(BytesIO(response.content)) as photo:
            self.assertEqual(photo.size, (800, 1000))
        member.delete()
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertFalse(WebsiteImage.objects.exists())

    def test_article_cards_detail_and_search_metadata_use_featured_image(self):
        article = Article.objects.first()
        data = model_to_dict(article, exclude=["featured_image"])
        data.update(published_at=timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
                    featured_image=upload((400, 260), "JPEG"), featured_image_alt='Example "valley"')
        result = self.client.post(f"/staff/content/resources/{article.pk}/", data)
        self.assertEqual(result.status_code, 302)
        article.refresh_from_db()
        url = article.featured_image.url
        for path in ["/", "/insights/", article.get_absolute_url()]:
            page = self.visitor.get(path)
            self.assertContains(page, f'src="{url}"')
            self.assertContains(page, 'alt="Example &quot;valley&quot;"')
        self.assertContains(page, f'property="og:image" content="{settings.SITE_URL}{url}"')
        self.assertContains(page, f'"image": "{settings.SITE_URL}{url}"')
        self.assertEqual(self.visitor.get(url).status_code, 200)
        article.published_at = timezone.now() + timedelta(days=1)
        article.save()
        self.assertNotContains(self.visitor.get("/insights/"), url)
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertContains(self.client.get(f"/staff/content/resources/{article.pk}/preview/"), url)
        self.assertEqual(self.client.get(url).status_code, 200)
        article.published = False
        article.save()
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.editor.groups.clear()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_branding_can_be_replaced_and_cleared(self):
        def post(**images):
            result = self.client.post("/staff/settings/", {**self.settings_data, **images})
            self.assertEqual(result.status_code, 302)
            return SiteSettings.load()

        brand = post(logo=upload((500, 100), "WEBP"), favicon=upload((256, 256)))
        page = self.visitor.get("/")
        self.assertContains(page, f'src="{brand.logo.url}"', count=2)
        self.assertContains(page, f'"logo": "{settings.SITE_URL}{brand.logo.url}"')
        self.assertContains(page, f'rel="icon" href="{brand.favicon.url}"')
        self.assertContains(self.visitor.get("/staff/sign-in/"), brand.favicon.url)
        icon = self.visitor.get(brand.favicon.url)
        self.assertEqual(icon["Content-Type"], "image/png")
        self.assertEqual(Image.open(BytesIO(icon.content)).size, (192, 192))
        self.assertNotIn(b"Private original info", icon.content)
        replacement = post(logo=upload())
        self.assertNotEqual(brand.logo.url, replacement.logo.url)
        self.assertEqual(brand.favicon.url, replacement.favicon.url)
        self.assertEqual(self.visitor.get(brand.logo.url).status_code, 404)
        self.assertEqual(WebsiteImage.objects.count(), 2)
        post(**{"logo-clear": "on", "favicon-clear": "on"})
        self.assertFalse(WebsiteImage.objects.exists())
        self.assertContains(self.visitor.get("/"), 'class="wordmark"')
        self.assertContains(self.visitor.get("/"), 'type="image/svg+xml"')

    def test_hero_overlay_replacement_and_default_restoration(self):
        default = static("img/lady-justice.webp")
        homepage = self.visitor.get("/")
        self.assertContains(homepage, f'class="hero-image" src="{default}"')
        self.assertNotContains(homepage, "data-focus=")
        self.assertContains(self.client.get("/staff/settings/"), "Default homepage image")
        self.assertContains(self.client.get("/manage/firm/sitesettings/1/change/"), 'name="hero_image"')
        response = self.client.post("/staff/settings/", {
            **self.settings_data, "hero_image": upload((2700, 1080)), "hero_image_focus": "right",
            "logo": upload((500, 100)), "favicon": upload(),
        })
        self.assertEqual(response.status_code, 302)
        saved = SiteSettings.load()
        self.assertTrue(saved.logo and saved.favicon)
        url = saved.hero_image.url
        self.assertContains(self.client.get("/staff/settings/"), f'src="{url}"')
        response = self.visitor.get(url)
        self.assertEqual(response["Content-Type"], "image/webp")
        with Image.open(BytesIO(response.content)) as hero:
            self.assertEqual(hero.size, (2400, 960))
        homepage = self.visitor.get("/")
        self.assertContains(homepage, 'class="hero" data-focus="right"')
        self.assertContains(homepage, f'class="hero-image" src="{url}" alt="" fetchpriority="high"')
        self.assertContains(homepage, f'property="og:image" content="{settings.SITE_URL}{url}"')
        self.assertContains(homepage, f'"image": "{settings.SITE_URL}{url}"')
        self.assertNotContains(homepage, "Lady Justice")
        self.assertNotContains(homepage, default)
        self.assertContains(homepage, escape(saved.hero_description))
        self.assertContains(homepage, "Make an enquiry")
        self.assertContains(homepage, saved.phone_uri)

        invalid = self.client.post("/staff/settings/", {**self.settings_data, "hero_image": upload(fmt="GIF")})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(SiteSettings.load().hero_image.url, url)
        self.client.post("/staff/settings/", {**self.settings_data, "hero_image": upload((640, 320), "JPEG")})
        replacement = SiteSettings.load().hero_image.url
        self.assertNotEqual(replacement, url)
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertContains(self.visitor.get("/"), 'data-focus="center"')
        self.client.post("/staff/settings/", {**self.settings_data, "hero_image-clear": "on"})
        self.assertEqual(self.visitor.get(replacement).status_code, 404)
        self.assertEqual(WebsiteImage.objects.count(), 2)
        self.assertContains(self.visitor.get("/"), f'class="hero-image" src="{default}"')

    def test_hero_focus_does_not_replace_file_or_override_article_image(self):
        result = self.client.post("/staff/settings/", {**self.settings_data, "hero_image": upload()})
        self.assertEqual(result.status_code, 302)
        url = SiteSettings.load().hero_image.url
        self.client.post("/staff/settings/", {**self.settings_data, "hero_image_focus": "left"})
        self.assertEqual(SiteSettings.load().hero_image.url, url)
        self.assertContains(self.visitor.get("/"), 'data-focus="left"')
        article = Article.objects.first()
        self.assertContains(self.visitor.get(article.get_absolute_url()), f'property="og:image" content="{settings.SITE_URL}{url}"')
        article.featured_image = upload()
        article.save()
        self.assertContains(self.visitor.get(article.get_absolute_url()), f'property="og:image" content="{settings.SITE_URL}{article.featured_image.url}"')

    def test_homepage_about_image_is_independent_and_can_be_restored(self):
        landscape = static("img/lesotho-landscape.jpg")
        for path in ("/", "/the-firm/"):
            page = self.visitor.get(path)
            self.assertContains(page, landscape)
            self.assertContains(page, "Tjeerd Wiersma")
        for path in ("/staff/settings/", "/manage/firm/sitesettings/1/change/"):
            editor = self.client.get(path)
            self.assertContains(editor, 'name="about_image"')
            self.assertContains(editor, 'name="about_image_alt"')
        result = self.client.post("/staff/settings/", {
            **self.settings_data, "hero_image": upload(), "logo": upload(), "favicon": upload(),
            "about_image": upload((2000, 1500)), "about_image_alt": 'The "Maseru" office',
        })
        self.assertEqual(result.status_code, 302)
        firm = SiteSettings.load()
        self.assertEqual(WebsiteImage.objects.count(), 4)
        photo = firm.about_image.url
        response = self.visitor.get(photo)
        self.assertEqual(response["Content-Type"], "image/webp")
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual(image.size, (1600, 1200))
        homepage = self.visitor.get("/")
        self.assertContains(homepage, f'class="about-image" src="{photo}" alt="The &quot;Maseru&quot; office"')
        self.assertNotContains(homepage, landscape)
        self.assertNotContains(homepage, "Tjeerd Wiersma")
        about = self.visitor.get("/the-firm/")
        self.assertNotContains(about, photo)
        self.assertContains(about, landscape)
        self.assertContains(about, "Tjeerd Wiersma")
        invalid = self.client.post("/staff/settings/", {**self.settings_data, "about_image": upload(fmt="GIF")})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(SiteSettings.load().about_image.url, photo)
        self.client.post("/staff/settings/", {**self.settings_data, "about_image": upload(fmt="JPEG")})
        replacement = SiteSettings.load().about_image.url
        self.assertNotEqual(replacement, photo)
        self.assertEqual(self.visitor.get(photo).status_code, 404)
        self.client.post("/staff/settings/", {**self.settings_data, "about_image-clear": "on"})
        self.assertEqual(self.visitor.get(replacement).status_code, 404)
        self.assertEqual(WebsiteImage.objects.count(), 3)
        homepage = self.visitor.get("/")
        self.assertContains(homepage, landscape)
        self.assertContains(homepage, "Tjeerd Wiersma")
        self.assertContains(homepage, firm.hero_image.url)

    def test_invalid_uploads_are_never_saved(self):
        files = [
            SimpleUploadedFile("picture.png", b"<svg></svg>", "image/png"),
            SimpleUploadedFile("photo.jpg", b"x" * (MAX_FILE_BYTES + 1), "image/jpeg"),
            upload((10001, 10)), upload(fmt="GIF"), upload(fmt="TIFF"),
        ]
        for file in files:
            with self.subTest(name=file.name):
                response = self.client.post("/staff/content/people/new/", {**self.person, "profile_picture": file})
                self.assertEqual(response.status_code, 422)
                self.assertIn("profile_picture", response.context["form"].errors)
        response = self.client.post("/staff/settings/", {**self.settings_data, "favicon": upload((60, 30)), "logo": upload()})
        self.assertContains(response, "square image", status_code=422)
        self.assertFalse(WebsiteImage.objects.exists())

    def test_staff_permissions_and_non_editor_limits(self):
        self.assertEqual(self.visitor.post("/contact/", {"attachment": upload()}).status_code, 400)
        self.assertEqual(self.client.post("/staff/content/questions/new/", {"file": upload()}).status_code, 400)
        self.assertEqual(self.client.post("/staff/settings/", {}, CONTENT_LENGTH=str(settings.SITE_SETTINGS_BODY_LIMIT + 1)).status_code, 413)
        self.assertEqual(self.client.post("/staff/content/people/new/", {}, CONTENT_LENGTH=str(settings.IMAGE_REQUEST_BODY_LIMIT + 1)).status_code, 413)
        self.assertEqual(self.client.post("/staff/content/people/new/", {"profile_picture": [upload(), upload()]}).status_code, 400)
        self.assertEqual(self.client.post("/staff/account/", {"file": "x" * 140000}).status_code, 413)
        self.visitor.force_login(self.editor)
        self.assertEqual(self.visitor.post("/staff/settings/", {"logo": upload()}).status_code, 403)
        self.editor.groups.clear()
        self.assertEqual(self.client.post("/staff/settings/", {"logo": upload()}).status_code, 403)
        self.assertFalse(WebsiteImage.objects.exists())

    @override_settings(PRODUCTION=True, SITE_APPROVED=False)
    def test_publication_gate_and_rollback(self):
        brand = SiteSettings.load()
        brand.logo = upload()
        brand.save()
        url = brand.logo.url
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 200)
        with self.assertRaises(ValueError), transaction.atomic():
            brand.logo = upload()
            brand.save()
            raise ValueError("Roll back the edit")
        self.assertEqual(SiteSettings.load().logo.url, url)
        self.assertEqual(WebsiteImage.objects.count(), 1)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_admin_editor_shares_validation_and_widgets(self):
        url = "/manage/firm/teammember/add/"
        self.assertContains(self.client.get(url), 'accept="image/jpeg,image/png,image/webp"')
        response = self.client.post(url, {**self.person, "profile_picture": upload(), "_save": "Save"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(WebsiteImage.objects.count(), 1)
        response = self.client.post(url, {**self.person, "profile_picture": upload(fmt="GIF"), "_save": "Save"})
        self.assertContains(response, "valid JPEG")
        self.assertEqual(WebsiteImage.objects.count(), 1)
