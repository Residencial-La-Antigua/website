from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

# Rendering any page under the manifest storage needs `collectstatic` to have
# run; the footer is all these tests care about.
_STORAGES_WITHOUT_MANIFEST = {
    **settings.STORAGES,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class FooterContactEmailTests(TestCase):
    def test_footer_links_the_configured_contact_email(self):
        with override_settings(CONTACT_EMAIL="hola@ejemplo.org"):
            response = self.client.get(reverse("login"))

        self.assertContains(
            response, '<a href="mailto:hola@ejemplo.org">hola@ejemplo.org</a>'
        )

    def test_footer_omits_the_contact_line_when_unset(self):
        with override_settings(CONTACT_EMAIL=""):
            response = self.client.get(reverse("login"))

        self.assertNotContains(response, "Comunicate con nosotros")
        self.assertNotContains(response, "mailto:")


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class FooterCopyrightTests(TestCase):
    def test_footer_shows_a_range_from_2026_to_the_current_year(self):
        response = self.client.get(reverse("login"))

        self.assertContains(
            response,
            f'<span class="foot-copy">© 2026 - {timezone.localdate().year}</span>',
        )


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class FaviconTests(TestCase):
    def test_pages_link_the_site_icons(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, 'rel="icon"', count=2)
        self.assertContains(response, "images/favicon/favicon.ico")
        self.assertContains(response, "images/favicon/icon-192.png")
        self.assertContains(
            response,
            'rel="apple-touch-icon" href="/static/images/favicon/apple-touch-icon.png"',
        )
