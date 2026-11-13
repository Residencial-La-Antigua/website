import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Anuncio, FotoAnuncio, ReporteAnuncio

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


def create_anuncio(proveedor, **overrides):
    fields = {
        "proveedor": proveedor,
        "categoria": Anuncio.Categoria.ARTICULO,
        "titulo": "Bicicleta usada",
        "descripcion": "Bicicleta en buen estado, poco uso",
        "fecha_verificacion": timezone.now().date(),
        **overrides,
    }
    return Anuncio.objects.create(**fields)


_ONE_PIXEL_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def one_pixel_png():
    return SimpleUploadedFile(
        "foto.png", _ONE_PIXEL_PNG_BYTES, content_type="image/png"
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


class AnuncioModelTests(TestCase):
    def test_default_estado_is_publicado(self):
        anuncio = create_anuncio(create_user("vecino"))
        self.assertEqual(anuncio.estado, Anuncio.Estado.PUBLICADO)

    def test_str_returns_titulo(self):
        anuncio = create_anuncio(
            create_user("vecino"), titulo="Bicicleta usada"
        )
        self.assertEqual(str(anuncio), "Bicicleta usada")

    def test_deleting_proveedor_deletes_anuncio(self):
        anuncio = create_anuncio(create_user("vecino"))
        anuncio.proveedor.delete()
        self.assertFalse(Anuncio.objects.filter(pk=anuncio.pk).exists())


class FotoAnuncioModelTests(TestCase):
    # Writes a real file via FileSystemStorage; MEDIA_ROOT is overridden to a
    # throwaway temp dir so the test doesn't leave files behind in media/.
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media_root = tempfile.TemporaryDirectory()
        cls._media_root_override = override_settings(
            MEDIA_ROOT=cls._media_root.name
        )
        cls._media_root_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_root_override.disable()
        cls._media_root.cleanup()
        super().tearDownClass()

    def test_deleting_anuncio_deletes_fotos(self):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png()
        )

        anuncio.delete()

        self.assertFalse(FotoAnuncio.objects.filter(pk=foto.pk).exists())


class ReporteAnuncioModelTests(TestCase):
    def test_same_user_cannot_report_the_same_anuncio_twice(self):
        anuncio = create_anuncio(create_user("vecino"))
        reportante = create_user("vecino_reportante")
        ReporteAnuncio.objects.create(anuncio=anuncio, usuario=reportante)

        with self.assertRaises(IntegrityError):
            ReporteAnuncio.objects.create(anuncio=anuncio, usuario=reportante)

    def test_deleting_anuncio_deletes_reportes(self):
        anuncio = create_anuncio(create_user("vecino"))
        reporte = ReporteAnuncio.objects.create(
            anuncio=anuncio, usuario=create_user("vecino_reportante")
        )

        anuncio.delete()

        self.assertFalse(ReporteAnuncio.objects.filter(pk=reporte.pk).exists())
