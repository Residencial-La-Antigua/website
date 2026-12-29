import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from config.choices import STREET_CHOICES

from .images import resize_foto_anuncio
from .validators import (
    validate_foto_anuncio_format,
    validate_foto_anuncio_size,
)


def anuncios_storage():
    """Passed as a callable (not storages["anuncios"] directly) so
    FileField.deconstruct() freezes this dotted reference in migrations
    instead of baking in whatever concrete backend happens to be
    configured when `makemigrations` is run (see MV3-h)."""
    return storages["anuncios"]


class Anuncio(models.Model):
    """A neighbor's listing in the Mercadito de Vecinos classifieds board.

    fecha_evento/hora_evento/lugar_evento only apply to the Evento category;
    fecha_verificacion/fecha_vencimiento drive the periodic re-verification
    and auto-expiry business logic built in later tickets (MV5)."""

    class Categoria(models.TextChoices):
        ARTICULO = "articulo", "Artículo"
        SERVICIO = "servicio", "Servicio"
        EVENTO = "evento", "Evento"

    class Estado(models.TextChoices):
        PUBLICADO = "publicado", "Publicado"
        VENCIDO = "vencido", "Vencido"
        ARCHIVADO = "archivado", "Archivado"
        OCULTO_REPORTES = "oculto_reportes", "Oculto por reportes"

    proveedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="proveedor",
        on_delete=models.CASCADE,
        related_name="anuncios",
    )
    categoria = models.CharField(
        "categoría", max_length=20, choices=Categoria.choices
    )
    titulo = models.CharField("título", max_length=60)
    descripcion = models.CharField("descripción", max_length=200)
    precio = models.CharField("precio", max_length=12, blank=True)
    estado = models.CharField(
        "estado",
        max_length=20,
        choices=Estado.choices,
        default=Estado.PUBLICADO,
    )
    incluir_direccion = models.BooleanField("incluir dirección", default=False)
    calle = models.CharField(
        "calle", max_length=20, choices=STREET_CHOICES, blank=True
    )
    numero_casa = models.CharField("número de casa", max_length=20, blank=True)
    fecha_evento = models.DateField("fecha del evento", null=True, blank=True)
    hora_evento = models.TimeField("hora del evento", null=True, blank=True)
    lugar_evento = models.CharField(
        "lugar del evento", max_length=200, blank=True
    )
    usar_numero_perfil = models.BooleanField(
        "usar número de perfil", default=False
    )
    numero_telefono = models.CharField(
        "número de teléfono", max_length=20, blank=True
    )
    fecha_verificacion = models.DateField("fecha de verificación")
    fecha_vencimiento = models.DateField(
        "fecha de vencimiento", null=True, blank=True
    )

    class Meta:
        verbose_name = "anuncio"
        verbose_name_plural = "anuncios"

    def __str__(self):
        return self.titulo

    @property
    def foto_portada(self):
        return self.fotos.first()

    @property
    def whatsapp_url(self):
        """wa.me link for the "Contactar por WhatsApp" link (MV4-b), or ""
        if the proveedor didn't opt into either contact method."""
        numero = (
            self.proveedor.phone_number
            if self.usar_numero_perfil
            else self.numero_telefono
        )
        digitos = re.sub(r"\D", "", numero)
        return f"https://wa.me/{digitos}" if digitos else ""

    @property
    def puede_reactivarse(self):
        """Whether "Reactivar" (MV5-c) should work on this anuncio right
        now: only archivado anuncios are reactivatable at all (an
        oculto_reportes one never reaches archivado in the first place —
        see ArchivarAnuncioView — so there's nothing to special-case for
        it here), and an Evento whose date already passed can't be
        reactivated regardless. Doesn't check MAX_ANUNCIOS_PUBLICADOS:
        that's a soft limit resolved with an error message on attempt,
        same as publishing, not a reason to hide the button."""
        if self.estado != self.Estado.ARCHIVADO:
            return False
        if self.categoria == self.Categoria.EVENTO:
            return self.fecha_evento >= timezone.now().date()
        return True

    @property
    def necesita_verificacion(self):
        """Whether "Mis anuncios" should show the "Sigue disponible"
        banner+button (MV5-d): an Artículo/Servicio either close to its
        own fecha_vencimiento (still publicado, within
        settings.DIAS_AVISO_VENCIMIENTO) or already vencido but still
        within settings.DIAS_GRACIA_VENCIDO of it — past that, MV5-e's
        vencer_anuncios archives it for good and this stops applying.
        Eventos never need this: they have no periodic re-verification
        at all (MV3-e), just their own fecha_evento. fecha_vencimiento is
        nullable at the DB level (e.g. a row created directly through
        Django admin, which doesn't require it); every real Artículo/
        Servicio always has one set by the time it's publicado or
        vencido, but this guards against that bad-data case anyway."""
        if self.categoria == self.Categoria.EVENTO:
            return False
        if self.fecha_vencimiento is None:
            return False
        hoy = timezone.now().date()
        if self.estado == self.Estado.PUBLICADO:
            dias_para_vencer = (self.fecha_vencimiento - hoy).days
            return 0 <= dias_para_vencer <= settings.DIAS_AVISO_VENCIMIENTO
        if self.estado == self.Estado.VENCIDO:
            dias_desde_vencido = (hoy - self.fecha_vencimiento).days
            return dias_desde_vencido <= settings.DIAS_GRACIA_VENCIDO
        return False


class FotoAnuncio(models.Model):
    MAX_FOTOS_POR_ANUNCIO = 3

    anuncio = models.ForeignKey(
        Anuncio,
        verbose_name="anuncio",
        on_delete=models.CASCADE,
        related_name="fotos",
    )
    imagen = models.ImageField(
        "imagen",
        upload_to="mercadito/fotos/%Y/%m/",
        storage=anuncios_storage,
        validators=[validate_foto_anuncio_size, validate_foto_anuncio_format],
    )
    orden = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        verbose_name = "foto de anuncio"
        verbose_name_plural = "fotos de anuncio"
        ordering = ("anuncio", "orden")

    def __str__(self):
        return f"Foto {self.orden} de {self.anuncio}"

    def clean(self):
        super().clean()
        existentes = self.anuncio.fotos.exclude(pk=self.pk).count()
        if existentes >= self.MAX_FOTOS_POR_ANUNCIO:
            raise ValidationError(
                f"Un anuncio no puede tener más de "
                f"{self.MAX_FOTOS_POR_ANUNCIO} fotos.",
                code="foto_anuncio_limite_alcanzado",
            )

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.imagen = resize_foto_anuncio(self.imagen)
        super().save(*args, **kwargs)


@receiver(post_delete, sender=FotoAnuncio)
def eliminar_archivo_de_foto_anuncio(sender, instance, **kwargs):
    """Deletes the backing file from storage (bucket or disk) whenever a
    FotoAnuncio row is deleted — directly, or cascaded from deleting its
    Anuncio. post_delete (not an override of delete()) is what reliably
    fires for both: Django's cascade collector bulk-deletes rows without
    calling each instance's delete() method, but it does send this signal
    for every row it removes."""
    instance.imagen.delete(save=False)


class ReporteAnuncio(models.Model):
    anuncio = models.ForeignKey(
        Anuncio,
        verbose_name="anuncio",
        on_delete=models.CASCADE,
        related_name="reportes",
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="reportes_mercadito",
    )
    fecha = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        verbose_name = "reporte de anuncio"
        verbose_name_plural = "reportes de anuncio"
        constraints = (
            models.UniqueConstraint(
                fields=("anuncio", "usuario"),
                name="unique_reporte_por_anuncio_y_usuario",
            ),
        )

    def __str__(self):
        return f"{self.usuario} reportó {self.anuncio}"
