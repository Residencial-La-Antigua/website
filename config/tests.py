from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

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
