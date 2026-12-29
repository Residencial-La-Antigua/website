import datetime
import io
import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image as PILImage

from config.storages import anuncios_storage_backend

from .dates import add_months
from .forms import AnuncioForm
from .images import resize_foto_anuncio
from .models import Anuncio, FotoAnuncio, ReporteAnuncio
from .validators import (
    validate_foto_anuncio_format,
    validate_foto_anuncio_size,
)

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


def create_user(username, **overrides):
    fields = {
        "username": username,
        "password": "clave-segura-123",
        "street": "Jade",
        "house_number": "1",
        "is_active": True,
        **overrides,
    }
    return User.objects.create_user(**fields)


def create_superuser(username):
    return User.objects.create_superuser(
        username=username,
        email=f"{username}@example.com",
        password="clave-segura-123",
        street="Jade",
        house_number="1",
    )


def create_anuncio(proveedor, **overrides):
    fields = {
        "proveedor": proveedor,
        "categoria": Anuncio.Categoria.ARTICULO,
        "titulo": "Bicicleta usada",
        "descripcion": "Bicicleta en buen estado, poco uso",
        "fecha_verificacion": timezone.now().date(),
        # Defaults to still-valid (MV2-b's listing filters on this); tests
        # of expiry (e.g. ListadoArticulosRenderTests) override it directly.
        "fecha_vencimiento": timezone.now().date() + datetime.timedelta(90),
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


def make_png(width, height):
    buffer = io.BytesIO()
    PILImage.new("RGB", (width, height), color="red").save(buffer, format="PNG")
    return SimpleUploadedFile(
        "foto.png", buffer.getvalue(), content_type="image/png"
    )


def make_mpo(width, height):
    """An iPhone Portrait-mode-style JPEG: two embedded frames, which
    makes Pillow report its format as "MPO" instead of "JPEG"."""
    buffer = io.BytesIO()
    primera = PILImage.new("RGB", (width, height), color="red")
    segunda = PILImage.new("RGB", (width, height), color="blue")
    primera.save(buffer, format="MPO", save_all=True, append_images=[segunda])
    return SimpleUploadedFile(
        "foto.jpeg", buffer.getvalue(), content_type="image/jpeg"
    )


class TempMediaRootTestCase(TestCase):
    """Base for tests that save a FotoAnuncio and so write a real file via
    FileSystemStorage; MEDIA_ROOT is overridden to a throwaway temp dir so
    the test doesn't leave files behind in media/."""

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


class ListadoAnunciosViewTests(TestCase):
    def setUp(self):
        self.url = reverse("mercadito-listado")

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

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_inactive_user_cannot_log_in_and_so_cannot_reach_it(self):
        """MV2-a's third criterion: is_active=False already blocks site
        access globally (ModelBackend refuses to authenticate an inactive
        user) — this just confirms that holds for the mercadito too,
        rather than adding any new gating."""
        create_user("vecina_inactiva", is_active=False)
        logged_in = self.client.login(
            username="vecina_inactiva", password="clave-segura-123"
        )
        self.assertFalse(logged_in)

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )


@override_settings(
    MERCADITO_ALPHA_ENABLED=True, STORAGES=_STORAGES_WITHOUT_MANIFEST
)
class ListadoAnunciosRenderTests(TestCase):
    """mercadito/listado.html (MV2-b) renders through {% extends "base.html" %},
    hence _STORAGES_WITHOUT_MANIFEST (see its own comment above)."""

    def setUp(self):
        self.url = reverse("mercadito-listado")
        self.proveedor = create_user("vecino")
        self.client.force_login(self.proveedor)

    def test_enabled_renders_for_logged_in_user_with_noindex_header(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")

    def test_the_todos_tab_lists_every_categoria(self):
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.ARTICULO,
            titulo="Bicicleta usada",
        )
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.SERVICIO,
            titulo="Jardineria a domicilio",
        )
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            titulo="Bazar navideno",
            fecha_evento=timezone.now().date(),
            hora_evento=datetime.time(10, 0),
        )

        response = self.client.get(self.url)

        self.assertContains(response, "Bicicleta usada")
        self.assertContains(response, "Jardineria a domicilio")
        self.assertContains(response, "Bazar navideno")

    def test_the_articulo_tab_only_lists_articulos(self):
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.ARTICULO,
            titulo="Bicicleta usada",
        )
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.SERVICIO,
            titulo="Jardineria a domicilio",
        )

        response = self.client.get(self.url, {"categoria": "articulo"})

        self.assertContains(response, "Bicicleta usada")
        self.assertNotContains(response, "Jardineria a domicilio")

    def test_the_servicio_tab_only_lists_servicios(self):
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.ARTICULO,
            titulo="Bicicleta usada",
        )
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.SERVICIO,
            titulo="Jardineria a domicilio",
        )

        response = self.client.get(self.url, {"categoria": "servicio"})

        self.assertContains(response, "Jardineria a domicilio")
        self.assertNotContains(response, "Bicicleta usada")

    def test_the_evento_tab_only_lists_eventos(self):
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.ARTICULO,
            titulo="Bicicleta usada",
        )
        create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            titulo="Bazar navideno",
            fecha_evento=timezone.now().date(),
            hora_evento=datetime.time(10, 0),
        )

        response = self.client.get(self.url, {"categoria": "evento"})

        self.assertContains(response, "Bazar navideno")
        self.assertNotContains(response, "Bicicleta usada")

    def test_an_invalid_categoria_falls_back_to_todos(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")

        response = self.client.get(self.url, {"categoria": "no-existe"})

        self.assertContains(response, "Bicicleta usada")

    def test_articulos_and_servicios_sort_newest_first(self):
        hoy = timezone.now().date()
        create_anuncio(
            self.proveedor, titulo="Mas antiguo", fecha_verificacion=hoy
        )
        create_anuncio(
            self.proveedor,
            titulo="Mas reciente",
            fecha_verificacion=hoy + datetime.timedelta(days=1),
        )

        response = self.client.get(self.url)

        self.assertLess(
            response.content.index(b"Mas reciente"),
            response.content.index(b"Mas antiguo"),
        )

    def test_eventos_sort_by_soonest_fecha_evento_first(self):
        hoy = timezone.now().date()
        create_anuncio(
            self.proveedor,
            titulo="Evento lejano",
            categoria=Anuncio.Categoria.EVENTO,
            fecha_evento=hoy + datetime.timedelta(days=30),
            hora_evento=datetime.time(10, 0),
            fecha_vencimiento=hoy + datetime.timedelta(days=30),
        )
        create_anuncio(
            self.proveedor,
            titulo="Evento proximo",
            categoria=Anuncio.Categoria.EVENTO,
            fecha_evento=hoy + datetime.timedelta(days=1),
            hora_evento=datetime.time(10, 0),
            fecha_vencimiento=hoy + datetime.timedelta(days=1),
        )

        response = self.client.get(self.url, {"categoria": "evento"})

        self.assertLess(
            response.content.index(b"Evento proximo"),
            response.content.index(b"Evento lejano"),
        )

    def test_shows_the_four_category_tabs(self):
        response = self.client.get(self.url)

        self.assertContains(response, ">Todos<")
        self.assertContains(response, ">Artículos<")
        self.assertContains(response, ">Servicios<")
        self.assertContains(response, ">Eventos<")

    def test_marks_the_active_tab(self):
        response = self.client.get(self.url, {"categoria": "servicio"})

        self.assertContains(
            response, 'class="tab is-active" href="?categoria=servicio"'
        )
        self.assertContains(response, 'class="tab" href="?categoria=articulo"')

    def test_only_lists_anuncios_publicados(self):
        create_anuncio(self.proveedor, titulo="Vigente y publicado")
        create_anuncio(
            self.proveedor,
            titulo="Archivado",
            estado=Anuncio.Estado.ARCHIVADO,
        )
        create_anuncio(
            self.proveedor,
            titulo="Oculto por reportes",
            estado=Anuncio.Estado.OCULTO_REPORTES,
        )

        response = self.client.get(self.url)

        self.assertContains(response, "Vigente y publicado")
        self.assertNotContains(response, "Archivado")
        self.assertNotContains(response, "Oculto por reportes")

    def test_only_lists_anuncios_vigentes_por_fecha(self):
        hoy = timezone.now().date()
        create_anuncio(
            self.proveedor,
            titulo="Todavia vigente",
            fecha_vencimiento=hoy,
        )
        create_anuncio(
            self.proveedor,
            titulo="Ya vencido",
            fecha_vencimiento=hoy - datetime.timedelta(days=1),
        )

        response = self.client.get(self.url)

        self.assertContains(response, "Todavia vigente")
        self.assertNotContains(response, "Ya vencido")

    def test_renders_using_the_anuncio_card(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")

        response = self.client.get(self.url)

        self.assertContains(response, "anuncio-card")
        self.assertContains(response, "Bicicleta usada")

    def test_shows_a_link_to_publicar(self):
        response = self.client.get(self.url)

        self.assertContains(response, reverse("mercadito-publicar"))

    def test_paginates_at_items_por_pagina_per_page(self):
        for i in range(21):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self.client.get(self.url)

        self.assertEqual(len(response.context["anuncios"]), 20)
        self.assertTrue(response.context["is_paginated"])
        self.assertContains(response, "Página 1 de 2")
        self.assertContains(response, "Siguiente")

    def test_does_not_paginate_with_items_por_pagina_or_fewer(self):
        for i in range(20):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self.client.get(self.url)

        self.assertFalse(response.context["is_paginated"])
        self.assertNotContains(response, "pagination")

    @override_settings(ITEMS_POR_PAGINA=2)
    def test_items_por_pagina_is_configurable_via_settings(self):
        for i in range(3):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self.client.get(self.url)

        self.assertEqual(len(response.context["anuncios"]), 2)

    @override_settings(ITEMS_POR_PAGINA=2)
    def test_pagination_links_preserve_the_active_categoria(self):
        for i in range(3):
            create_anuncio(
                self.proveedor,
                categoria=Anuncio.Categoria.SERVICIO,
                titulo=f"Anuncio {i}",
            )

        response = self.client.get(self.url, {"categoria": "servicio"})

        self.assertContains(response, "page=2&categoria=servicio")

    def test_shows_an_invitation_to_publish_when_there_are_no_anuncios(self):
        response = self.client.get(self.url)

        self.assertContains(
            response, "Todavía no hay anuncios en esta categoría."
        )
        self.assertContains(response, "Publicá el primero")
        self.assertNotContains(response, "anuncio-grid")

    def test_does_not_show_the_invitation_when_there_are_anuncios(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")

        response = self.client.get(self.url)

        self.assertNotContains(
            response, "Todavía no hay anuncios en esta categoría."
        )


@override_settings(
    MERCADITO_ALPHA_ENABLED=True, STORAGES=_STORAGES_WITHOUT_MANIFEST
)
class MisAnunciosViewTests(TestCase):
    def setUp(self):
        self.url = reverse("mercadito-mis-anuncios")
        self.proveedor = create_user("vecino")
        self.client.force_login(self.proveedor)

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    def test_publicados_tab_is_active_by_default(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")

        response = self.client.get(self.url)

        self.assertContains(response, "Bicicleta usada")

    def test_renders_without_crashing_for_an_anuncio_with_no_fecha_vencimiento(
        self,
    ):
        # Reproduces a production 500: a publicado Artículo/Servicio with
        # fecha_vencimiento=None (possible via Django admin, which
        # doesn't require it even though a real publish/reactivate
        # always sets one) made necesita_verificacion crash while
        # rendering this page's "Sigue disponible" banner.
        create_anuncio(
            self.proveedor,
            titulo="Bicicleta sin fecha de vencimiento",
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=None,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Bicicleta sin fecha de vencimiento")

    def test_only_shows_the_requesting_users_own_anuncios(self):
        create_anuncio(self.proveedor, titulo="Mi bicicleta")
        otro_vecino = create_user("otro_vecino")
        create_anuncio(otro_vecino, titulo="Bicicleta de otro vecino")

        response = self.client.get(self.url)

        self.assertContains(response, "Mi bicicleta")
        self.assertNotContains(response, "Bicicleta de otro vecino")

    def test_publicados_tab_label_shows_the_count_against_the_max(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")

        response = self.client.get(self.url)

        self.assertContains(
            response,
            f"Publicados (1/{settings.MAX_ANUNCIOS_PUBLICADOS})",
        )

    def test_publicados_tab_excludes_vencido_oculto_and_archivado(self):
        create_anuncio(self.proveedor, titulo="Anuncio publicado")
        create_anuncio(
            self.proveedor,
            titulo="Anuncio vencido",
            estado=Anuncio.Estado.VENCIDO,
        )
        create_anuncio(
            self.proveedor,
            titulo="Anuncio oculto",
            estado=Anuncio.Estado.OCULTO_REPORTES,
        )
        create_anuncio(
            self.proveedor,
            titulo="Anuncio archivado",
            estado=Anuncio.Estado.ARCHIVADO,
        )

        response = self.client.get(self.url)

        self.assertContains(response, "Anuncio publicado")
        self.assertNotContains(response, "Anuncio vencido")
        self.assertNotContains(response, "Anuncio oculto")
        self.assertNotContains(response, "Anuncio archivado")

    def test_inactivos_tab_shows_vencido_and_oculto_but_not_archivado(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio vencido",
            estado=Anuncio.Estado.VENCIDO,
        )
        create_anuncio(
            self.proveedor,
            titulo="Anuncio oculto",
            estado=Anuncio.Estado.OCULTO_REPORTES,
        )
        create_anuncio(
            self.proveedor,
            titulo="Anuncio archivado",
            estado=Anuncio.Estado.ARCHIVADO,
        )

        response = self.client.get(self.url, {"tab": "inactivos"})

        self.assertContains(response, "Anuncio vencido")
        self.assertContains(response, "Anuncio oculto")
        self.assertNotContains(response, "Anuncio archivado")

    def test_archivados_tab_only_shows_archivado(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio archivado",
            estado=Anuncio.Estado.ARCHIVADO,
        )
        create_anuncio(
            self.proveedor,
            titulo="Anuncio vencido",
            estado=Anuncio.Estado.VENCIDO,
        )

        response = self.client.get(self.url, {"tab": "archivados"})

        self.assertContains(response, "Anuncio archivado")
        self.assertNotContains(response, "Anuncio vencido")

    def test_shows_the_oculto_reportes_notice(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio oculto",
            estado=Anuncio.Estado.OCULTO_REPORTES,
        )

        response = self.client.get(self.url, {"tab": "inactivos"})

        self.assertContains(
            response, "Oculto temporalmente: un administrador lo revisará."
        )

    def test_empty_tab_shows_an_empty_state(self):
        response = self.client.get(self.url)
        self.assertContains(response, "No tenés anuncios en esta pestaña.")

    def test_shows_archivar_for_a_publicado_row(self):
        create_anuncio(self.proveedor, titulo="Bicicleta usada")
        response = self.client.get(self.url)
        self.assertContains(response, "archivar-btn")

    def test_shows_archivar_for_a_vencido_row(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio vencido",
            estado=Anuncio.Estado.VENCIDO,
        )
        response = self.client.get(self.url, {"tab": "inactivos"})
        self.assertContains(response, "archivar-btn")

    def test_hides_archivar_for_an_oculto_reportes_row(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio oculto",
            estado=Anuncio.Estado.OCULTO_REPORTES,
        )
        response = self.client.get(self.url, {"tab": "inactivos"})
        self.assertNotContains(response, "archivar-btn")

    def test_shows_an_enabled_reactivar_for_an_archivado_articulo(self):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio archivado",
            estado=Anuncio.Estado.ARCHIVADO,
        )
        response = self.client.get(self.url, {"tab": "archivados"})
        self.assertContains(response, "Reactivar")
        self.assertNotContains(response, "disabled")

    def test_shows_a_disabled_reactivar_for_an_archivado_evento_in_the_past(
        self,
    ):
        create_anuncio(
            self.proveedor,
            titulo="Evento pasado",
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.ARCHIVADO,
            fecha_evento=timezone.now().date() - datetime.timedelta(5),
            hora_evento=datetime.time(10, 0),
        )
        response = self.client.get(self.url, {"tab": "archivados"})
        self.assertContains(response, "disabled")
        self.assertContains(
            response, "No se puede reactivar: la fecha del evento ya pasó."
        )

    def test_shows_the_verificacion_banner_for_a_publicado_close_to_vencer(
        self,
    ):
        create_anuncio(
            self.proveedor,
            titulo="Bicicleta usada",
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO),
        )
        response = self.client.get(self.url)
        self.assertContains(response, "Sigue disponible")
        self.assertContains(response, "¿Sigue disponible?")

    def test_hides_the_verificacion_banner_when_not_close_to_vencer(self):
        create_anuncio(
            self.proveedor,
            titulo="Bicicleta usada",
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO + 1),
        )
        response = self.client.get(self.url)
        self.assertNotContains(response, "Sigue disponible")

    def test_shows_the_simplified_banner_for_a_vencido_within_grace_period(
        self,
    ):
        create_anuncio(
            self.proveedor,
            titulo="Anuncio vencido",
            estado=Anuncio.Estado.VENCIDO,
            fecha_vencimiento=timezone.now().date() - datetime.timedelta(5),
        )
        response = self.client.get(self.url, {"tab": "inactivos"})
        self.assertContains(
            response,
            "Anuncio vencido: confirmá que sigue disponible para reactivarlo.",
        )

    def test_hides_the_verificacion_banner_for_un_evento(self):
        create_anuncio(
            self.proveedor,
            titulo="Bazar navideno",
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date(),
            fecha_evento=timezone.now().date(),
            hora_evento=datetime.time(10, 0),
        )
        response = self.client.get(self.url)
        self.assertNotContains(response, "Sigue disponible")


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

    def test_whatsapp_url_is_empty_without_any_contact_number(self):
        anuncio = create_anuncio(create_user("vecino"))
        self.assertEqual(anuncio.whatsapp_url, "")

    def test_whatsapp_url_uses_numero_telefono(self):
        anuncio = create_anuncio(
            create_user("vecino"), numero_telefono="8888-8888"
        )
        self.assertEqual(anuncio.whatsapp_url, "https://wa.me/88888888")

    def test_whatsapp_url_uses_proveedores_profile_number(self):
        proveedor = create_user("vecino", phone_number="8777-7777")
        anuncio = create_anuncio(proveedor, usar_numero_perfil=True)
        self.assertEqual(anuncio.whatsapp_url, "https://wa.me/87777777")

    def test_whatsapp_url_prefers_profile_number_over_numero_telefono(self):
        proveedor = create_user("vecino", phone_number="8777-7777")
        anuncio = create_anuncio(
            proveedor, usar_numero_perfil=True, numero_telefono="8888-8888"
        )
        self.assertEqual(anuncio.whatsapp_url, "https://wa.me/87777777")

    def test_whatsapp_url_is_empty_when_profile_number_was_removed(self):
        """usar_numero_perfil can outlive the proveedor's own phone_number
        being cleared later (MV4-b) — the link just disappears rather than
        falling back to a stale number."""
        proveedor = create_user("vecino", phone_number="")
        anuncio = create_anuncio(proveedor, usar_numero_perfil=True)
        self.assertEqual(anuncio.whatsapp_url, "")

    def test_puede_reactivarse_false_when_not_archivado(self):
        anuncio = create_anuncio(
            create_user("vecino"), estado=Anuncio.Estado.PUBLICADO
        )
        self.assertFalse(anuncio.puede_reactivarse)

    def test_puede_reactivarse_true_for_an_archivado_articulo(self):
        anuncio = create_anuncio(
            create_user("vecino"), estado=Anuncio.Estado.ARCHIVADO
        )
        self.assertTrue(anuncio.puede_reactivarse)

    def test_puede_reactivarse_true_for_an_archivado_evento_in_the_future(
        self,
    ):
        anuncio = create_anuncio(
            create_user("vecino"),
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.ARCHIVADO,
            fecha_evento=timezone.now().date() + datetime.timedelta(5),
            hora_evento=datetime.time(10, 0),
        )
        self.assertTrue(anuncio.puede_reactivarse)

    def test_puede_reactivarse_false_for_an_archivado_evento_in_the_past(
        self,
    ):
        anuncio = create_anuncio(
            create_user("vecino"),
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.ARCHIVADO,
            fecha_evento=timezone.now().date() - datetime.timedelta(5),
            hora_evento=datetime.time(10, 0),
        )
        self.assertFalse(anuncio.puede_reactivarse)

    def test_necesita_verificacion_false_for_un_evento(self):
        anuncio = create_anuncio(
            create_user("vecino"),
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date(),
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_when_not_yet_close_to_vencer(self):
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO + 1),
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_true_within_dias_aviso_vencimiento(self):
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO),
        )
        self.assertTrue(anuncio.necesita_verificacion)

    def test_necesita_verificacion_true_for_vencido_within_grace_period(self):
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.VENCIDO,
            fecha_vencimiento=timezone.now().date()
            - datetime.timedelta(settings.DIAS_GRACIA_VENCIDO),
        )
        self.assertTrue(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_for_vencido_past_grace_period(self):
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.VENCIDO,
            fecha_vencimiento=timezone.now().date()
            - datetime.timedelta(settings.DIAS_GRACIA_VENCIDO + 1),
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_for_archivado(self):
        anuncio = create_anuncio(
            create_user("vecino"), estado=Anuncio.Estado.ARCHIVADO
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_for_oculto_reportes(self):
        anuncio = create_anuncio(
            create_user("vecino"), estado=Anuncio.Estado.OCULTO_REPORTES
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_when_publicado_with_no_fecha_vencimiento(
        self,
    ):
        # fecha_vencimiento is nullable at the DB level (e.g. a row
        # created directly through Django admin, which doesn't require
        # it); this must not crash even though a real publish/reactivate
        # always sets one.
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=None,
        )
        self.assertFalse(anuncio.necesita_verificacion)

    def test_necesita_verificacion_false_when_vencido_with_no_fecha_vencimiento(
        self,
    ):
        anuncio = create_anuncio(
            create_user("vecino"),
            estado=Anuncio.Estado.VENCIDO,
            fecha_vencimiento=None,
        )
        self.assertFalse(anuncio.necesita_verificacion)


class FotoAnuncioModelTests(TempMediaRootTestCase):
    def test_deleting_anuncio_deletes_fotos(self):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png()
        )

        anuncio.delete()

        self.assertFalse(FotoAnuncio.objects.filter(pk=foto.pk).exists())

    def test_deleting_foto_also_deletes_the_file_from_storage(self):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png()
        )
        storage, name = foto.imagen.storage, foto.imagen.name
        self.assertTrue(storage.exists(name))

        foto.delete()

        self.assertFalse(storage.exists(name))

    def test_deleting_anuncio_also_deletes_its_fotos_files_from_storage(
        self,
    ):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png()
        )
        storage, name = foto.imagen.storage, foto.imagen.name
        self.assertTrue(storage.exists(name))

        anuncio.delete()

        self.assertFalse(storage.exists(name))

    def test_cannot_add_a_fourth_foto(self):
        anuncio = create_anuncio(create_user("vecino"))
        for _ in range(FotoAnuncio.MAX_FOTOS_POR_ANUNCIO):
            FotoAnuncio.objects.create(anuncio=anuncio, imagen=one_pixel_png())

        cuarta = FotoAnuncio(anuncio=anuncio, imagen=one_pixel_png())
        with self.assertRaises(ValidationError):
            cuarta.full_clean()

    def test_foto_portada_is_the_first_by_orden(self):
        anuncio = create_anuncio(create_user("vecino"))
        FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png(), orden=1
        )
        primera = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png(), orden=0
        )

        self.assertEqual(anuncio.foto_portada, primera)

    def test_resizes_on_save(self):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=make_png(2000, 1000)
        )

        with PILImage.open(foto.imagen) as img:
            self.assertEqual(img.size, (1200, 600))

    def test_does_not_upscale_small_images_on_save(self):
        anuncio = create_anuncio(create_user("vecino"))
        foto = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=make_png(100, 50)
        )

        with PILImage.open(foto.imagen) as img:
            self.assertEqual(img.size, (100, 50))


class FotoAnuncioValidatorTests(TestCase):
    def test_rejects_non_image_content_regardless_of_extension(self):
        fake = SimpleUploadedFile(
            "foto.jpg", b"esto no es una imagen", content_type="image/jpeg"
        )
        with self.assertRaises(ValidationError):
            validate_foto_anuncio_format(fake)

    def test_accepts_a_real_image(self):
        validate_foto_anuncio_format(one_pixel_png())

    def test_accepts_an_iphone_portrait_mode_mpo_photo(self):
        # Pillow reports these as format "MPO", not "JPEG" (see
        # make_mpo's docstring) — a real photo must still pass.
        validate_foto_anuncio_format(make_mpo(100, 50))

    def test_rejects_files_over_5mb(self):
        demasiado_grande = SimpleUploadedFile(
            "foto.png",
            b"0" * (5 * 1024 * 1024 + 1),
            content_type="image/png",
        )
        with self.assertRaises(ValidationError):
            validate_foto_anuncio_size(demasiado_grande)

    def test_accepts_files_at_exactly_5mb(self):
        justo_en_el_limite = SimpleUploadedFile(
            "foto.png", b"0" * (5 * 1024 * 1024), content_type="image/png"
        )
        validate_foto_anuncio_size(justo_en_el_limite)


class ResizeFotoAnuncioTests(TestCase):
    def test_shrinks_image_with_longer_side_over_1200px(self):
        resized = resize_foto_anuncio(make_png(2000, 1000))
        with PILImage.open(resized) as img:
            self.assertEqual(img.size, (1200, 600))

    def test_does_not_upscale_small_images(self):
        resized = resize_foto_anuncio(make_png(100, 50))
        with PILImage.open(resized) as img:
            self.assertEqual(img.size, (100, 50))

    def test_saves_an_mpo_photo_as_plain_jpeg(self):
        resized = resize_foto_anuncio(make_mpo(100, 50))
        with PILImage.open(resized) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size, (100, 50))

    def test_names_the_file_from_the_verified_format_not_the_upload(self):
        # A real PNG, but uploaded under a filename/content_type crafted to
        # look like something else — the stored name must come from the
        # format Pillow actually verified, never from this.
        disfrazada = SimpleUploadedFile(
            "parece-un-script.html",
            make_png(10, 10).read(),
            content_type="text/html",
        )

        resized = resize_foto_anuncio(disfrazada)

        self.assertRegex(resized.name, r"^[0-9a-f]{32}\.png$")


class FotoAnuncioImageViewTests(TempMediaRootTestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(self.proveedor)
        self.foto = FotoAnuncio.objects.create(
            anuncio=self.anuncio, imagen=one_pixel_png()
        )
        self.url = reverse(
            "foto-anuncio-imagen", args=[self.anuncio.pk, self.foto.pk]
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_serves_the_image_to_any_logged_in_resident(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        contenido = b"".join(response.streaming_content)
        with PILImage.open(io.BytesIO(contenido)) as img:
            self.assertEqual(img.size, (1, 1))

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_404_when_foto_does_not_belong_to_the_given_anuncio(self):
        self.client.force_login(self.proveedor)
        otro_anuncio = create_anuncio(self.proveedor, titulo="Otro anuncio")
        url = reverse(
            "foto-anuncio-imagen", args=[otro_anuncio.pk, self.foto.pk]
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_404_for_a_stranger_when_the_anuncio_is_not_published(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save(update_fields=["estado"])
        self.client.force_login(create_user("otro_vecino"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_owner_can_still_view_photos_of_their_own_unpublished_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save(update_fields=["estado"])
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_staff_can_view_photos_of_any_unpublished_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save(update_fields=["estado"])
        self.client.force_login(create_superuser("staff_vecinal"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_content_type_reflects_verified_format_even_if_the_stored_name_lies(
        self,
    ):
        # Simulates a row whose stored filename doesn't match its real
        # content (e.g. predating the resize_foto_anuncio fix, or any
        # future bypass of it) — Content-Type must still come out right.
        self.foto.imagen.save(
            "parece-html.html", ContentFile(_ONE_PIXEL_PNG_BYTES), save=True
        )
        self.client.force_login(create_user("otro_vecino"))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")


@override_settings(
    MERCADITO_ALPHA_ENABLED=True, STORAGES=_STORAGES_WITHOUT_MANIFEST
)
class DetalleAnuncioViewTests(TempMediaRootTestCase):
    def setUp(self):
        self.proveedor = create_user(
            "vecino", first_name="Ana", last_name="Pérez"
        )
        self.anuncio = create_anuncio(
            self.proveedor,
            titulo="Bicicleta usada",
            descripcion="Bicicleta en buen estado",
            precio="₡50,000",
        )
        self.url = reverse("mercadito-detalle", args=[self.anuncio.pk])

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_shows_categoria_titulo_descripcion_precio_and_proveedor(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "Bicicleta usada")
        self.assertContains(response, "Bicicleta en buen estado")
        self.assertContains(response, "₡50,000")
        self.assertContains(response, "Artículo")
        self.assertContains(response, "Ana Pérez")

    def test_omits_precio_when_anuncio_has_no_precio(self):
        self.anuncio.precio = ""
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, "detalle-anuncio__precio")

    def test_omits_whatsapp_link_without_any_contact_number(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, "Contactar por WhatsApp")

    def test_shows_whatsapp_link_using_numero_telefono(self):
        self.anuncio.numero_telefono = "8888-8888"
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "Contactar por WhatsApp")
        self.assertContains(response, "https://wa.me/88888888")

    def test_shows_whatsapp_link_using_profile_number(self):
        self.proveedor.phone_number = "8777-7777"
        self.proveedor.save()
        self.anuncio.usar_numero_perfil = True
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "Contactar por WhatsApp")
        self.assertContains(response, "https://wa.me/87777777")

    def test_omits_direccion_when_not_incluida(self):
        self.anuncio.incluir_direccion = False
        self.anuncio.calle = "Jade"
        self.anuncio.numero_casa = "42"
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, "detalle-anuncio__direccion")
        self.assertNotContains(response, "Jade")

    def test_shows_direccion_when_incluida(self):
        self.anuncio.incluir_direccion = True
        self.anuncio.calle = "Jade"
        self.anuncio.numero_casa = "42"
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "detalle-anuncio__direccion")
        self.assertContains(response, "Calle Jade, casa #42")

    def test_shows_up_to_3_fotos_in_the_gallery(self):
        for i in range(3):
            FotoAnuncio.objects.create(
                anuncio=self.anuncio, imagen=one_pixel_png(), orden=i
            )
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "detalle-anuncio__foto-principal")
        self.assertContains(response, 'aria-label="Ver foto', count=3)

    def test_shows_no_gallery_when_anuncio_has_no_fotos(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, "detalle-anuncio__foto-principal")

    def test_shows_fecha_hora_y_lugar_for_un_evento(self):
        evento = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            titulo="Bazar navideno",
            fecha_evento=datetime.date(2026, 12, 25),
            hora_evento=datetime.time(18, 0),
            lugar_evento="Salón comunal",
        )
        url = reverse("mercadito-detalle", args=[evento.pk])
        self.client.force_login(self.proveedor)

        response = self.client.get(url)

        self.assertContains(response, "25 de diciembre de 2026")
        self.assertContains(response, "18:00")
        self.assertContains(response, "Salón comunal")
        self.assertContains(response, "detalle-anuncio__meta-row", count=3)

    def test_omits_lugar_row_when_not_provided_for_un_evento(self):
        evento = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            titulo="Bazar navideno",
            fecha_evento=datetime.date(2026, 12, 25),
            hora_evento=datetime.time(18, 0),
            lugar_evento="",
        )
        url = reverse("mercadito-detalle", args=[evento.pk])
        self.client.force_login(self.proveedor)

        response = self.client.get(url)

        self.assertContains(response, "detalle-anuncio__meta-row", count=2)

    def test_does_not_show_the_evento_meta_block_for_articulo_or_servicio(
        self,
    ):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, 'detalle-anuncio__meta"')

    def test_returns_404_for_a_non_published_anuncio_to_another_resident(
        self,
    ):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save()
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

    def test_allows_the_proveedor_to_see_their_own_non_published_anuncio(
        self,
    ):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_allows_staff_to_see_a_non_published_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save()
        staff = create_user("staff", is_staff=True)
        self.client.force_login(staff)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_returns_404_for_a_nonexistent_anuncio(self):
        self.client.force_login(self.proveedor)
        url = reverse("mercadito-detalle", args=[999999])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_hides_reportar_button_for_own_anuncio(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertNotContains(response, "reportar-btn")

    def test_shows_reportar_button_for_an_anuncio_ajeno(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertContains(response, "Reportar este anuncio")
        self.assertNotContains(response, "Revertir reporte")

    def test_shows_revertir_reporte_when_already_reported(self):
        otro_vecino = create_user("otro_vecino")
        ReporteAnuncio.objects.create(anuncio=self.anuncio, usuario=otro_vecino)
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertContains(response, "Revertir reporte")
        self.assertNotContains(response, "Reportar este anuncio")

    def test_hides_editar_and_archivar_for_an_anuncio_ajeno(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertNotContains(
            response, reverse("mercadito-editar", args=[self.anuncio.pk])
        )
        self.assertNotContains(response, "archivar-btn")

    def test_shows_editar_and_archivar_for_a_publicado_own_anuncio(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(
            response, reverse("mercadito-editar", args=[self.anuncio.pk])
        )
        self.assertContains(response, "archivar-btn")

    def test_shows_editar_without_archivar_for_an_oculto_reportes_own_anuncio(
        self,
    ):
        self.anuncio.estado = Anuncio.Estado.OCULTO_REPORTES
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(
            response, reverse("mercadito-editar", args=[self.anuncio.pk])
        )
        self.assertNotContains(response, "archivar-btn")

    def test_shows_editar_without_archivar_for_an_archivado_own_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(
            response, reverse("mercadito-editar", args=[self.anuncio.pk])
        )
        self.assertNotContains(response, "archivar-btn")

    def test_shows_archivar_for_a_vencido_own_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.VENCIDO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertContains(response, "archivar-btn")

    def test_never_shows_both_action_groups_at_once(self):
        """MV4-f: reportar and editar/archivar are mutually exclusive by
        construction (one {% if %}/{% else %} in detalle.html), but this
        pins that down explicitly for both viewer roles."""
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertContains(response, "detalle-anuncio__acciones", count=1)
        self.assertNotContains(response, "reportar-btn")

        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)
        response = self.client.get(self.url)
        self.assertContains(response, "detalle-anuncio__acciones", count=1)
        self.assertContains(response, "reportar-btn")
        self.assertNotContains(
            response, reverse("mercadito-editar", args=[self.anuncio.pk])
        )
        self.assertNotContains(response, "archivar-btn")


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class ReportarAnuncioViewTests(TempMediaRootTestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(self.proveedor)
        self.otro_vecino = create_user("otro_vecino")
        self.url = reverse("mercadito-reportar", args=[self.anuncio.pk])

    def test_requires_login(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.otro_vecino)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_reporting_creates_a_reporte_and_redirects_to_detalle(self):
        self.client.force_login(self.otro_vecino)

        response = self.client.post(self.url)

        self.assertRedirects(
            response,
            reverse("mercadito-detalle", args=[self.anuncio.pk]),
            fetch_redirect_response=False,
        )
        self.assertTrue(
            ReporteAnuncio.objects.filter(
                anuncio=self.anuncio, usuario=self.otro_vecino
            ).exists()
        )

    def test_reporting_again_reverts_the_reporte(self):
        ReporteAnuncio.objects.create(
            anuncio=self.anuncio, usuario=self.otro_vecino
        )
        self.client.force_login(self.otro_vecino)

        self.client.post(self.url)

        self.assertFalse(
            ReporteAnuncio.objects.filter(
                anuncio=self.anuncio, usuario=self.otro_vecino
            ).exists()
        )

    def test_cannot_report_own_anuncio(self):
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)
        self.assertFalse(ReporteAnuncio.objects.exists())

    def test_404_for_a_non_published_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save(update_fields=["estado"])
        self.client.force_login(self.otro_vecino)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)
        self.assertFalse(ReporteAnuncio.objects.exists())

    @override_settings(REPORTES_PARA_OCULTAR=3)
    def test_stays_publicado_below_the_threshold(self):
        # 1 pre-existing + this test's own report = 2, still below 3.
        ReporteAnuncio.objects.create(
            anuncio=self.anuncio, usuario=create_user("reportante")
        )
        self.client.force_login(self.otro_vecino)

        self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.PUBLICADO)

    @override_settings(REPORTES_PARA_OCULTAR=3)
    def test_reaching_the_threshold_hides_the_anuncio(self):
        for i in range(2):
            ReporteAnuncio.objects.create(
                anuncio=self.anuncio, usuario=create_user(f"reportante{i}")
            )
        self.client.force_login(self.otro_vecino)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.OCULTO_REPORTES)
        self.assertRedirects(
            response,
            reverse("mercadito-listado"),
            fetch_redirect_response=False,
        )

    @override_settings(REPORTES_PARA_OCULTAR=3)
    def test_hidden_anuncio_no_longer_lists(self):
        for i in range(2):
            ReporteAnuncio.objects.create(
                anuncio=self.anuncio, usuario=create_user(f"reportante{i}")
            )
        self.client.force_login(self.otro_vecino)
        self.client.post(self.url)

        response = self.client.get(reverse("mercadito-listado"))

        self.assertNotContains(response, self.anuncio.titulo)


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class PublicarAnuncioViewTests(TempMediaRootTestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.url = reverse("mercadito-publicar")

    def _post(self, **overrides):
        data = {
            "categoria": Anuncio.Categoria.ARTICULO,
            "titulo": "Bicicleta usada",
            "descripcion": "Bicicleta en buen estado, poco uso",
            "precio": "₡50 000",
            "fotos": [one_pixel_png()],
            **overrides,
        }
        self.client.force_login(self.proveedor)
        return self.client.post(self.url, data)

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_valid_submission_creates_a_published_anuncio(self):
        hoy = timezone.now().date()

        response = self._post()

        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertEqual(anuncio.proveedor, self.proveedor)
        self.assertEqual(anuncio.categoria, Anuncio.Categoria.ARTICULO)
        self.assertEqual(anuncio.estado, Anuncio.Estado.PUBLICADO)
        self.assertEqual(anuncio.fecha_verificacion, hoy)
        self.assertEqual(anuncio.fecha_vencimiento, add_months(hoy, 3))
        self.assertEqual(anuncio.fotos.count(), 1)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_valid_submission_shows_success_message(self):
        response = self._post()
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertEqual(str(messages_list[0]), "Tu anuncio fue publicado.")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_requires_at_least_one_foto(self):
        response = self._post(fotos=[])
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "Agregá al menos una foto.")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_rejects_more_than_max_fotos(self):
        fotos = [
            one_pixel_png()
            for _ in range(FotoAnuncio.MAX_FOTOS_POR_ANUNCIO + 1)
        ]
        response = self._post(fotos=fotos)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "como máximo")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_rejects_non_image_foto_content(self):
        fake = SimpleUploadedFile(
            "foto.jpg", b"esto no es una imagen", content_type="image/jpeg"
        )
        response = self._post(fotos=[fake])
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_categoria_field_offers_articulo_servicio_and_evento(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertEqual(
            response.context["form"].fields["categoria"].choices,
            [
                (Anuncio.Categoria.ARTICULO, Anuncio.Categoria.ARTICULO.label),
                (Anuncio.Categoria.SERVICIO, Anuncio.Categoria.SERVICIO.label),
                (Anuncio.Categoria.EVENTO, Anuncio.Categoria.EVENTO.label),
            ],
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_servicio_does_not_require_fotos(self):
        response = self._post(categoria=Anuncio.Categoria.SERVICIO, fotos=[])
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertEqual(anuncio.categoria, Anuncio.Categoria.SERVICIO)
        self.assertEqual(anuncio.fotos.count(), 0)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_servicio_still_rejects_more_than_max_fotos(self):
        fotos = [
            one_pixel_png()
            for _ in range(FotoAnuncio.MAX_FOTOS_POR_ANUNCIO + 1)
        ]
        response = self._post(categoria=Anuncio.Categoria.SERVICIO, fotos=fotos)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "como máximo")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_servicio_fecha_vencimiento_is_12_months_later(self):
        hoy = timezone.now().date()

        self._post(categoria=Anuncio.Categoria.SERVICIO)

        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertEqual(anuncio.fecha_vencimiento, add_months(hoy, 12))

    def _post_evento(self, **overrides):
        hoy = timezone.now().date()
        data = {
            "categoria": Anuncio.Categoria.EVENTO,
            "fecha_evento": (hoy + datetime.timedelta(days=7)).isoformat(),
            "hora_evento": "14:30",
            "lugar_evento": "Casa comunal",
            "fotos": [],
            **overrides,
        }
        return self._post(**data)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_does_not_require_fotos(self):
        response = self._post_evento()
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertEqual(anuncio.categoria, Anuncio.Categoria.EVENTO)
        self.assertEqual(anuncio.fotos.count(), 0)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_saves_fecha_hora_y_lugar(self):
        hoy = timezone.now().date()
        self._post_evento()

        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertEqual(anuncio.fecha_evento, hoy + datetime.timedelta(days=7))
        self.assertEqual(anuncio.hora_evento, datetime.time(14, 30))
        self.assertEqual(anuncio.lugar_evento, "Casa comunal")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_fecha_vencimiento_equals_fecha_evento(self):
        self._post_evento()
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertEqual(anuncio.fecha_vencimiento, anuncio.fecha_evento)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_requires_fecha(self):
        response = self._post_evento(fecha_evento="")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "Ingresá la fecha del evento.")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_requires_hora(self):
        response = self._post_evento(hora_evento="")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "Ingresá la hora del evento.")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_rejects_fecha_before_today(self):
        ayer = timezone.now().date() - datetime.timedelta(days=1)
        response = self._post_evento(fecha_evento=ayer.isoformat())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(
            response, "La fecha del evento no puede ser anterior a hoy."
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_rejects_fecha_more_than_3_months_out(self):
        hoy = timezone.now().date()
        demasiado_lejos = add_months(hoy, 3) + datetime.timedelta(days=1)
        response = self._post_evento(fecha_evento=demasiado_lejos.isoformat())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "no puede ser posterior a 3 meses")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_accepts_fecha_exactly_3_months_out(self):
        hoy = timezone.now().date()
        limite = add_months(hoy, 3)
        response = self._post_evento(fecha_evento=limite.isoformat())
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertEqual(anuncio.fecha_evento, limite)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_evento_still_rejects_more_than_max_fotos(self):
        fotos = [
            one_pixel_png()
            for _ in range(FotoAnuncio.MAX_FOTOS_POR_ANUNCIO + 1)
        ]
        response = self._post_evento(fotos=fotos)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "como máximo")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_incluir_direccion_unchecked_by_default(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertFalse(response.context["form"]["incluir_direccion"].value())

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_calle_and_numero_casa_prefilled_from_profile(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        form = response.context["form"]
        self.assertEqual(form["calle"].value(), self.proveedor.street)
        self.assertEqual(
            form["numero_casa"].value(), self.proveedor.house_number
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_incluir_direccion_checked_requires_calle_and_numero_casa(self):
        response = self._post(incluir_direccion=True, calle="", numero_casa="")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())
        self.assertContains(response, "Ingresá la calle.")
        self.assertContains(response, "Ingresá el número de casa.")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_incluir_direccion_checked_saves_address(self):
        response = self._post(
            incluir_direccion=True, calle="Jade", numero_casa="42"
        )
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertTrue(anuncio.incluir_direccion)
        self.assertEqual(anuncio.calle, "Jade")
        self.assertEqual(anuncio.numero_casa, "42")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_incluir_direccion_unchecked_never_saves_an_address(self):
        # incluir_direccion absent from the POST data == unchecked, same as
        # a real browser submission; calle/numero_casa are still sent
        # (e.g. a stale value in the DOM) to confirm the server ignores
        # them regardless, not just the browser hiding the fields.
        response = self._post(calle="Jade", numero_casa="42")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertFalse(anuncio.incluir_direccion)
        self.assertEqual(anuncio.calle, "")
        self.assertEqual(anuncio.numero_casa, "")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_calle_rejects_a_street_not_in_street_choices(self):
        response = self._post(
            incluir_direccion=True,
            calle="Calle Principal",
            numero_casa="42",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Anuncio.objects.exists())

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_usar_numero_perfil_checkbox_hidden_without_a_profile_number(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertNotContains(response, "id_usar_numero_perfil")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_usar_numero_perfil_checkbox_shown_with_a_profile_number(self):
        self.proveedor.phone_number = "8888-8888"
        self.proveedor.save()
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertContains(response, "id_usar_numero_perfil")
        self.assertContains(response, "Usar número de perfil: 8888-8888")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_usar_numero_perfil_checked_saves_it_and_clears_numero_telefono(
        self,
    ):
        self.proveedor.phone_number = "8888-8888"
        self.proveedor.save()
        response = self._post(
            usar_numero_perfil=True, numero_telefono="7777-7777"
        )
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertTrue(anuncio.usar_numero_perfil)
        self.assertEqual(anuncio.numero_telefono, "")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_numero_telefono_saved_when_usar_numero_perfil_unchecked(self):
        response = self._post(numero_telefono="7777-7777")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertFalse(anuncio.usar_numero_perfil)
        self.assertEqual(anuncio.numero_telefono, "7777-7777")

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_usar_numero_perfil_ignored_without_a_profile_number(self):
        # A tampered submission (the checkbox isn't even rendered without
        # a profile number) must not save it as checked (MV4-b).
        response = self._post(usar_numero_perfil=True)
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        anuncio = Anuncio.objects.get(titulo="Bicicleta usada")
        self.assertFalse(anuncio.usar_numero_perfil)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_rejects_the_31st_published_anuncio(self):
        for i in range(30):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self._post()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            Anuncio.objects.filter(proveedor=self.proveedor).count(), 30
        )
        self.assertContains(
            response,
            "Alcanzaste el límite de 30 anuncios publicados. Podés "
            "archivar anuncios para publicar más.",
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_accepts_exactly_the_30th_published_anuncio(self):
        for i in range(29):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self._post()

        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertEqual(
            Anuncio.objects.filter(proveedor=self.proveedor).count(), 30
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True, MAX_ANUNCIOS_PUBLICADOS=2)
    def test_limit_is_configurable_via_settings(self):
        for i in range(2):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")

        response = self._post()

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Anuncio.objects.filter(titulo="Bicicleta usada").exists()
        )
        self.assertContains(
            response, "Alcanzaste el límite de 2 anuncios publicados."
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_archived_anuncios_dont_count_toward_the_limit(self):
        for i in range(30):
            create_anuncio(
                self.proveedor,
                titulo=f"Anuncio {i}",
                estado=Anuncio.Estado.ARCHIVADO,
            )

        response = self._post()

        self.assertRedirects(response, self.url, fetch_redirect_response=False)

    @override_settings(MERCADITO_ALPHA_ENABLED=True)
    def test_limit_only_counts_the_current_users_own_anuncios(self):
        otro_vecino = create_user("otro_vecino")
        for i in range(30):
            create_anuncio(otro_vecino, titulo=f"Anuncio de otro {i}")

        response = self._post()

        self.assertRedirects(response, self.url, fetch_redirect_response=False)


@override_settings(
    MERCADITO_ALPHA_ENABLED=True, STORAGES=_STORAGES_WITHOUT_MANIFEST
)
class EditarAnuncioViewTests(TempMediaRootTestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(
            self.proveedor,
            titulo="Bicicleta usada",
            descripcion="Bicicleta en buen estado",
            precio="₡50,000",
        )
        # A real Artículo always has at least one foto by the time it
        # reaches this view — PublicarAnuncioView requires it up front
        # (clean_fotos) — so most of this class's edits (none of which
        # are about fotos) need this to not trip that same requirement.
        # Tests about fotos specifically override/build on this directly.
        self.foto = FotoAnuncio.objects.create(
            anuncio=self.anuncio, imagen=one_pixel_png()
        )
        self.url = reverse("mercadito-editar", args=[self.anuncio.pk])

    def _post(self, **overrides):
        data = {
            "categoria": Anuncio.Categoria.ARTICULO,
            "titulo": "Bicicleta usada (editado)",
            "descripcion": "Descripción actualizada",
            "precio": "₡45,000",
            **overrides,
        }
        self.client.force_login(self.proveedor)
        return self.client.post(self.url, data)

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_someone_elses_anuncio(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_a_nonexistent_anuncio(self):
        self.client.force_login(self.proveedor)
        url = reverse("mercadito-editar", args=[999999])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_get_prefills_the_existing_values(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        form = response.context["form"]
        self.assertEqual(form["titulo"].value(), "Bicicleta usada")
        self.assertEqual(
            form["descripcion"].value(), "Bicicleta en buen estado"
        )
        self.assertEqual(form["precio"].value(), "₡50,000")

    def test_does_not_prefill_calle_from_the_profile(self):
        # The publish form prefills calle/numero_casa from the resident's
        # profile (MV3-f) on a brand-new, unbound render; editing must
        # instead keep the anuncio's own saved address.
        self.proveedor.street = "Rubí"
        self.proveedor.house_number = "99"
        self.proveedor.save()
        self.anuncio.incluir_direccion = True
        self.anuncio.calle = "Jade"
        self.anuncio.numero_casa = "7"
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        form = response.context["form"]
        self.assertEqual(form["calle"].value(), "Jade")
        self.assertEqual(form["numero_casa"].value(), "7")

    def test_the_fotos_field_is_present_and_optional(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertIn("fotos", response.context["form"].fields)
        self.assertFalse(response.context["form"].fields["fotos"].required)
        self.assertContains(response, 'name="fotos"')

    def test_leaving_fotos_empty_keeps_the_existing_ones(self):
        self._post()

        self.assertEqual(self.anuncio.fotos.count(), 1)
        self.assertEqual(self.anuncio.fotos.get(), self.foto)

    def test_submitting_new_fotos_replaces_the_existing_ones(self):
        nueva = one_pixel_png()

        self._post(fotos=[nueva])

        self.assertEqual(self.anuncio.fotos.count(), 1)
        self.assertNotEqual(self.anuncio.fotos.get().pk, self.foto.pk)

    def test_articulo_without_any_existing_foto_still_requires_one(self):
        self.foto.delete()

        response = self._post()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Agregá al menos una foto.")

    def test_articulo_with_an_existing_foto_does_not_require_a_new_upload(self):
        response = self._post()

        self.assertRedirects(
            response,
            reverse("mercadito-detalle", args=[self.anuncio.pk]),
            fetch_redirect_response=False,
        )

    def test_rejects_more_than_max_fotos(self):
        fotos = [
            one_pixel_png()
            for _ in range(FotoAnuncio.MAX_FOTOS_POR_ANUNCIO + 1)
        ]

        response = self._post(fotos=fotos)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "como máximo")
        self.assertEqual(self.anuncio.fotos.count(), 1)

    def test_can_edit_titulo_descripcion_and_precio(self):
        response = self._post()

        self.assertRedirects(
            response,
            reverse("mercadito-detalle", args=[self.anuncio.pk]),
            fetch_redirect_response=False,
        )
        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.titulo, "Bicicleta usada (editado)")
        self.assertEqual(self.anuncio.descripcion, "Descripción actualizada")
        self.assertEqual(self.anuncio.precio, "₡45,000")

    def test_cannot_change_the_categoria(self):
        response = self._post(categoria=Anuncio.Categoria.SERVICIO)

        self.assertRedirects(
            response,
            reverse("mercadito-detalle", args=[self.anuncio.pk]),
            fetch_redirect_response=False,
        )
        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.categoria, Anuncio.Categoria.ARTICULO)

    def test_does_not_modify_fecha_verificacion_or_fecha_vencimiento(self):
        fecha_verificacion_original = self.anuncio.fecha_verificacion
        fecha_vencimiento_original = self.anuncio.fecha_vencimiento

        self._post()

        self.anuncio.refresh_from_db()
        self.assertEqual(
            self.anuncio.fecha_verificacion, fecha_verificacion_original
        )
        self.assertEqual(
            self.anuncio.fecha_vencimiento, fecha_vencimiento_original
        )

    def test_same_validations_as_publishing_apply(self):
        # incluir_direccion checked without calle/numero_casa fails the
        # same way it does when publishing (MV3-f's AnuncioForm.clean()).
        response = self._post(incluir_direccion=True, calle="", numero_casa="")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ingresá la calle.")
        self.assertContains(response, "Ingresá el número de casa.")

    def test_shows_success_message_after_saving(self):
        response = self._post()
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertEqual(str(messages_list[0]), "Tu anuncio fue actualizado.")


@override_settings(MERCADITO_ALPHA_ENABLED=True)
class ArchivarAnuncioViewTests(TestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(self.proveedor)
        self.url = reverse("mercadito-archivar", args=[self.anuncio.pk])

    def test_requires_login(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_someone_elses_anuncio(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_a_nonexistent_anuncio(self):
        self.client.force_login(self.proveedor)
        url = reverse("mercadito-archivar", args=[999999])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

    def test_archives_a_publicado_anuncio(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.ARCHIVADO)
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=publicados",
            fetch_redirect_response=False,
        )

    def test_archives_a_vencido_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.VENCIDO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.ARCHIVADO)

    def test_cannot_archive_an_oculto_reportes_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.OCULTO_REPORTES
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)
        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.OCULTO_REPORTES)

    def test_cannot_archive_an_already_archivado_anuncio(self):
        self.anuncio.estado = Anuncio.Estado.ARCHIVADO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)

    def test_redirects_preserving_the_posted_tab(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url, {"tab": "inactivos"})
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=inactivos",
            fetch_redirect_response=False,
        )

    def test_ignores_an_invalid_posted_tab(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url, {"tab": "no-existe"})
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=publicados",
            fetch_redirect_response=False,
        )

    def test_shows_success_message(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertEqual(str(messages_list[0]), "Tu anuncio fue archivado.")


@override_settings(MERCADITO_ALPHA_ENABLED=True)
class ReactivarAnuncioViewTests(TestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(
            self.proveedor, estado=Anuncio.Estado.ARCHIVADO
        )
        self.url = reverse("mercadito-reactivar", args=[self.anuncio.pk])

    def test_requires_login(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_someone_elses_anuncio(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_a_nonexistent_anuncio(self):
        self.client.force_login(self.proveedor)
        url = reverse("mercadito-reactivar", args=[999999])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_when_not_archivado(self):
        self.anuncio.estado = Anuncio.Estado.PUBLICADO
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)

    def test_reactivates_an_articulo_with_a_fresh_verificacion_y_vencimiento(
        self,
    ):
        hoy = timezone.now().date()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.PUBLICADO)
        self.assertEqual(self.anuncio.fecha_verificacion, hoy)
        self.assertEqual(self.anuncio.fecha_vencimiento, add_months(hoy, 3))
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=publicados",
            fetch_redirect_response=False,
        )

    def test_reactivating_an_evento_keeps_fecha_evento_as_vencimiento(self):
        fecha_evento = timezone.now().date() + datetime.timedelta(10)
        evento = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.ARCHIVADO,
            fecha_evento=fecha_evento,
            hora_evento=datetime.time(10, 0),
        )
        url = reverse("mercadito-reactivar", args=[evento.pk])
        self.client.force_login(self.proveedor)

        self.client.post(url)

        evento.refresh_from_db()
        self.assertEqual(evento.estado, Anuncio.Estado.PUBLICADO)
        self.assertEqual(evento.fecha_vencimiento, fecha_evento)

    def test_cannot_reactivate_an_evento_whose_date_already_passed(self):
        evento = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.ARCHIVADO,
            fecha_evento=timezone.now().date() - datetime.timedelta(5),
            hora_evento=datetime.time(10, 0),
        )
        url = reverse("mercadito-reactivar", args=[evento.pk])
        self.client.force_login(self.proveedor)

        response = self.client.post(url)

        evento.refresh_from_db()
        self.assertEqual(evento.estado, Anuncio.Estado.ARCHIVADO)
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=archivados",
            fetch_redirect_response=False,
        )
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(
            str(messages_list[0]),
            "La fecha del evento ya pasó: no se puede reactivar.",
        )

    def test_cannot_reactivate_past_the_max_anuncios_publicados_limit(self):
        for i in range(30):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.ARCHIVADO)
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=archivados",
            fetch_redirect_response=False,
        )

    def test_shows_success_message(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertEqual(str(messages_list[0]), "Tu anuncio fue reactivado.")


@override_settings(MERCADITO_ALPHA_ENABLED=True)
class VerificarAnuncioViewTests(TestCase):
    def setUp(self):
        self.proveedor = create_user("vecino")
        self.anuncio = create_anuncio(
            self.proveedor,
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO),
        )
        self.url = reverse("mercadito-verificar", args=[self.anuncio.pk])

    def test_requires_login(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    @override_settings(MERCADITO_ALPHA_ENABLED=False)
    def test_disabled_returns_404_even_when_logged_in(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_someone_elses_anuncio(self):
        otro_vecino = create_user("otro_vecino")
        self.client.force_login(otro_vecino)
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_a_nonexistent_anuncio(self):
        self.client.force_login(self.proveedor)
        url = reverse("mercadito-verificar", args=[999999])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

    def test_returns_404_when_not_close_to_vencer(self):
        self.anuncio.fecha_vencimiento = (
            timezone.now().date()
            + datetime.timedelta(settings.DIAS_AVISO_VENCIMIENTO + 1)
        )
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_un_evento(self):
        evento = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date(),
            fecha_evento=timezone.now().date(),
            hora_evento=datetime.time(10, 0),
        )
        url = reverse("mercadito-verificar", args=[evento.pk])
        self.client.force_login(self.proveedor)

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)

    def test_verifying_a_publicado_articulo_resets_verificacion_y_vencimiento(
        self,
    ):
        hoy = timezone.now().date()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.PUBLICADO)
        self.assertEqual(self.anuncio.fecha_verificacion, hoy)
        self.assertEqual(self.anuncio.fecha_vencimiento, add_months(hoy, 3))
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=publicados",
            fetch_redirect_response=False,
        )

    def test_verifying_a_publicado_servicio_adds_12_meses(self):
        servicio = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.SERVICIO,
            estado=Anuncio.Estado.PUBLICADO,
            fecha_vencimiento=timezone.now().date(),
        )
        url = reverse("mercadito-verificar", args=[servicio.pk])
        hoy = timezone.now().date()
        self.client.force_login(self.proveedor)

        self.client.post(url)

        servicio.refresh_from_db()
        self.assertEqual(servicio.fecha_vencimiento, add_months(hoy, 12))

    def test_verifying_a_vencido_anuncio_reactivates_it(self):
        self.anuncio.estado = Anuncio.Estado.VENCIDO
        self.anuncio.fecha_vencimiento = (
            timezone.now().date() - datetime.timedelta(5)
        )
        self.anuncio.save()
        hoy = timezone.now().date()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.PUBLICADO)
        self.assertEqual(self.anuncio.fecha_verificacion, hoy)
        self.assertEqual(self.anuncio.fecha_vencimiento, add_months(hoy, 3))
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=publicados",
            fetch_redirect_response=False,
        )

    def test_does_not_reactivate_past_the_max_anuncios_publicados_limit(self):
        self.anuncio.estado = Anuncio.Estado.VENCIDO
        self.anuncio.fecha_vencimiento = (
            timezone.now().date() - datetime.timedelta(5)
        )
        self.anuncio.save()
        for i in range(30):
            create_anuncio(self.proveedor, titulo=f"Anuncio {i}")
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        self.anuncio.refresh_from_db()
        self.assertEqual(self.anuncio.estado, Anuncio.Estado.VENCIDO)
        self.assertRedirects(
            response,
            f"{reverse('mercadito-mis-anuncios')}?tab=inactivos",
            fetch_redirect_response=False,
        )

    def test_shows_success_message_when_still_publicado(self):
        self.client.force_login(self.proveedor)
        response = self.client.post(self.url)
        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn("Verificamos tu anuncio", str(messages_list[0]))

    def test_shows_success_message_when_reactivating_from_vencido(self):
        self.anuncio.estado = Anuncio.Estado.VENCIDO
        self.anuncio.fecha_vencimiento = (
            timezone.now().date() - datetime.timedelta(5)
        )
        self.anuncio.save()
        self.client.force_login(self.proveedor)

        response = self.client.post(self.url)

        messages_list = list(get_messages(response.wsgi_request))
        self.assertEqual(len(messages_list), 1)
        self.assertIn("volvió a publicarse", str(messages_list[0]))


class AnuncioFormLimitTests(TempMediaRootTestCase):
    def test_editing_an_existing_anuncio_does_not_count_against_its_own_limit(
        self,
    ):
        proveedor = create_user("vecino")
        for i in range(30):
            create_anuncio(proveedor, titulo=f"Anuncio {i}")
        existente = Anuncio.objects.first()
        # A real Artículo always has a foto by the time it's edited
        # (PublicarAnuncioView requires one up front); without it, the
        # disabled categoria field keeps cleaned_data["categoria"] at its
        # original ARTICULO regardless of the SERVICIO posted below, and
        # clean_fotos would otherwise reject this unrelated test.
        FotoAnuncio.objects.create(anuncio=existente, imagen=one_pixel_png())

        form = AnuncioForm(
            data={
                "categoria": Anuncio.Categoria.SERVICIO,
                "titulo": "Anuncio editado",
                "descripcion": "Descripción actualizada",
                "precio": "",
            },
            instance=existente,
            user=proveedor,
        )

        self.assertTrue(form.is_valid(), form.errors)


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class FotoPreviewTests(TempMediaRootTestCase):
    """MV3-i: the cumulative client-side preview itself is JS (static/js/
    mercadito.js), verified by hand via the run-website skill — these just
    pin the server-rendered scaffolding it depends on."""

    def test_fotos_widget_carries_the_max_fotos_limit(self):
        form = AnuncioForm()

        self.assertEqual(
            form.fields["fotos"].widget.attrs["data-max-fotos"],
            FotoAnuncio.MAX_FOTOS_POR_ANUNCIO,
        )

    def test_publicar_page_renders_the_preview_placeholders(self):
        proveedor = create_user("vecino")
        self.client.force_login(proveedor)

        response = self.client.get(reverse("mercadito-publicar"))

        self.assertContains(response, 'id="foto-preview-list"')
        self.assertContains(response, 'id="foto-preview-error"')

    def test_editar_page_renders_the_preview_placeholders(self):
        proveedor = create_user("vecino")
        anuncio = create_anuncio(proveedor)
        FotoAnuncio.objects.create(anuncio=anuncio, imagen=one_pixel_png())
        self.client.force_login(proveedor)

        response = self.client.get(
            reverse("mercadito-editar", args=[anuncio.pk])
        )

        self.assertContains(response, 'id="foto-preview-list"')
        self.assertContains(response, 'id="foto-preview-error"')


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


class AnunciosStorageBackendTests(TestCase):
    """anuncios_storage_backend (config/storages.py) is a pure function of
    its env mapping, so it's tested directly instead of through
    STORAGES/override_settings: FotoAnuncio.imagen's storage is resolved
    once at import time, so overriding settings.STORAGES in a test doesn't
    change what an already-defined field actually uses."""

    def test_falls_back_to_local_disk_when_bucket_name_is_unset(self):
        backend = anuncios_storage_backend({})
        self.assertEqual(
            backend,
            {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        )

    def test_uses_s3_storage_when_bucket_name_is_set(self):
        backend = anuncios_storage_backend(
            {
                "ANUNCIOS_BUCKET_NAME": "anuncios-la-antigua",
                "ANUNCIOS_BUCKET_ENDPOINT_URL": "https://storage.googleapis.com",
                "ANUNCIOS_BUCKET_REGION": "us-central1",
                "ANUNCIOS_BUCKET_ACCESS_KEY_ID": "clave-id",
                "ANUNCIOS_BUCKET_SECRET_ACCESS_KEY": "clave-secreta",
            }
        )

        options = backend["OPTIONS"]
        self.assertEqual(backend["BACKEND"], "storages.backends.s3.S3Storage")
        self.assertEqual(
            {k: v for k, v in options.items() if k != "client_config"},
            {
                "bucket_name": "anuncios-la-antigua",
                "endpoint_url": "https://storage.googleapis.com",
                "region_name": "us-central1",
                "access_key": "clave-id",
                "secret_key": "clave-secreta",
                "default_acl": None,
                "querystring_auth": False,
                "file_overwrite": False,
            },
        )
        # Works around botocore >=1.36 defaulting to AWS-only checksums
        # that break GCS's S3-interoperability API (see config/storages.py).
        self.assertEqual(
            options["client_config"].request_checksum_calculation,
            "when_required",
        )
        self.assertEqual(
            options["client_config"].response_checksum_validation,
            "when_required",
        )

    def test_bucket_is_never_public_or_query_string_signed(self):
        backend = anuncios_storage_backend(
            {"ANUNCIOS_BUCKET_NAME": "anuncios-la-antigua"}
        )

        self.assertIsNone(backend["OPTIONS"]["default_acl"])
        self.assertFalse(backend["OPTIONS"]["querystring_auth"])


class TarjetaAnuncioTemplateTests(TempMediaRootTestCase):
    """mercadito/_tarjeta_anuncio.html (MV1-a) is a reusable {% include %}
    rendered inside listing pages (MV2-b) — exercised directly through
    render_to_string instead of a client.get(). It links to the detail
    page (MV4-a)."""

    def _render(self, anuncio):
        return render_to_string(
            "mercadito/_tarjeta_anuncio.html", {"anuncio": anuncio}
        )

    def setUp(self):
        self.proveedor = create_user(
            "vecino", first_name="Ana", last_name="Pérez"
        )

    def test_shows_titulo_precio_descripcion_and_proveedor(self):
        anuncio = create_anuncio(
            self.proveedor,
            titulo="Bicicleta usada",
            descripcion="Bicicleta en buen estado, poco uso",
            precio="₡50,000",
        )

        html = self._render(anuncio)

        self.assertIn("Bicicleta usada", html)
        self.assertIn("₡50,000", html)
        self.assertIn("Bicicleta en buen estado, poco uso", html)
        self.assertIn("Ana Pérez", html)

    def test_links_to_the_detalle_page(self):
        anuncio = create_anuncio(self.proveedor)

        html = self._render(anuncio)

        self.assertIn(reverse("mercadito-detalle", args=[anuncio.id]), html)

    def test_omits_precio_block_when_anuncio_has_no_precio(self):
        anuncio = create_anuncio(self.proveedor, precio="")

        html = self._render(anuncio)

        self.assertNotIn("anuncio-card__precio", html)

    def test_never_shows_the_address_even_when_incluir_direccion(self):
        anuncio = create_anuncio(
            self.proveedor,
            incluir_direccion=True,
            calle="Jade",
            numero_casa="42",
        )

        html = self._render(anuncio)

        self.assertNotIn("Jade", html)
        self.assertNotIn("42", html)

    def test_shows_a_placeholder_when_the_anuncio_has_no_fotos(self):
        anuncio = create_anuncio(self.proveedor)

        html = self._render(anuncio)

        self.assertIn("anuncio-card__foto-placeholder", html)
        self.assertNotIn("<img", html)

    def test_shows_a_briefcase_icon_for_a_servicio_without_fotos(self):
        anuncio = create_anuncio(
            self.proveedor, categoria=Anuncio.Categoria.SERVICIO
        )

        html = self._render(anuncio)

        self.assertIn('aria-label="Servicio"', html)
        self.assertNotIn("Sin foto", html)

    def test_shows_a_calendar_icon_for_an_evento_without_fotos(self):
        anuncio = create_anuncio(
            self.proveedor, categoria=Anuncio.Categoria.EVENTO
        )

        html = self._render(anuncio)

        self.assertIn('aria-label="Evento"', html)
        self.assertNotIn("Sin foto", html)

    def test_shows_the_first_uploaded_foto_as_the_cover_photo(self):
        anuncio = create_anuncio(self.proveedor)
        primera = FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png(), orden=0
        )
        FotoAnuncio.objects.create(
            anuncio=anuncio, imagen=one_pixel_png(), orden=1
        )

        html = self._render(anuncio)

        self.assertIn(
            reverse("foto-anuncio-imagen", args=[anuncio.id, primera.id]),
            html,
        )

    def test_shows_a_categoria_badge(self):
        for categoria, label in Anuncio.Categoria.choices:
            with self.subTest(categoria=categoria):
                anuncio = create_anuncio(self.proveedor, categoria=categoria)

                html = self._render(anuncio)

                self.assertIn(
                    f'<span class="anuncio-card__badge">{label}</span>', html
                )

    def test_shows_fecha_y_hora_above_the_titulo_for_an_evento(self):
        anuncio = create_anuncio(
            self.proveedor,
            categoria=Anuncio.Categoria.EVENTO,
            fecha_evento=datetime.date(2026, 12, 25),
            hora_evento=datetime.time(18, 0),
        )

        html = self._render(anuncio)

        self.assertIn("anuncio-card__fecha-evento", html)
        self.assertIn("25 de diciembre de 2026", html)
        self.assertIn("18:00", html)
        self.assertLess(
            html.index("anuncio-card__fecha-evento"),
            html.index("anuncio-card__titulo"),
        )

    def test_does_not_show_a_fecha_evento_line_for_articulo_or_servicio(self):
        for categoria in (
            Anuncio.Categoria.ARTICULO,
            Anuncio.Categoria.SERVICIO,
        ):
            with self.subTest(categoria=categoria):
                anuncio = create_anuncio(self.proveedor, categoria=categoria)

                html = self._render(anuncio)

                self.assertNotIn("anuncio-card__fecha-evento", html)


@override_settings(STORAGES=_STORAGES_WITHOUT_MANIFEST)
class AnuncioAdminTests(TestCase):
    """MV6-a: Anuncio in Django admin, gated by is_staff (admin's own
    built-in behavior, nothing custom needed) with the required columns."""

    def setUp(self):
        self.proveedor = create_user("vecina")
        self.anuncio = create_anuncio(self.proveedor)
        self.url = reverse("admin:mercadito_anuncio_changelist")

    def test_anonymous_user_is_redirected_to_admin_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"{reverse('admin:login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    def test_non_staff_resident_is_redirected_to_admin_login(self):
        self.client.force_login(self.proveedor)

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            f"{reverse('admin:login')}?next={self.url}",
            fetch_redirect_response=False,
        )

    def test_staff_user_can_reach_the_changelist(self):
        staff = create_superuser("staff_vecinal")
        self.client.force_login(staff)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_changelist_shows_the_required_columns(self):
        staff = create_superuser("staff_vecinal")
        self.client.force_login(staff)
        otro_vecino = create_user("otro_vecino")
        ReporteAnuncio.objects.create(anuncio=self.anuncio, usuario=otro_vecino)

        response = self.client.get(self.url)

        self.assertContains(response, self.anuncio.titulo)
        self.assertContains(response, "Artículo")
        self.assertContains(response, self.proveedor.username)
        self.assertContains(response, "Publicado")
        self.assertContains(response, ">1<")  # num_reportes column
