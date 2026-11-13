from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()

# The default STORAGES config uses a manifest-based static files storage
# (see config/settings.py) that requires `collectstatic` to have run. This
# view extends base.html, which renders {% static %} tags, so rendering it
# needs the plain storage instead (see accounts/tests.py for the same note).
_STORAGES_WITHOUT_MANIFEST = {
    **settings.STORAGES,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def create_user(username):
    return User.objects.create_user(
        username=username,
        password="clave-segura-123",
        street="Calle Principal",
        house_number="1",
        is_active=True,
    )


class AlphaPlaceholderViewTests(TestCase):
    def setUp(self):
        self.url = reverse("mercadito-alpha")

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_for_anonymous_user(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        user = create_user("vecino")
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_enabled_redirects_anonymous_user_to_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )


@override_settings(
    MERCADITO_ALPHA_ENABLED=True, STORAGES=_STORAGES_WITHOUT_MANIFEST
)
class AlphaPlaceholderRenderTests(TestCase):
    def test_enabled_renders_for_logged_in_user_with_noindex_header(self):
        user = create_user("vecino")
        self.client.force_login(user)
        response = self.client.get(reverse("mercadito-alpha"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
