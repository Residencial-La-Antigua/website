from typing import ClassVar

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from .dates import add_months
from .models import Anuncio, FotoAnuncio
from .validators import validate_foto_anuncio_format, validate_foto_anuncio_size

#: How far into the future an Evento's fecha_evento may be set (MV3-e).
EVENTO_FECHA_MAX_MESES = 3


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """A FileField whose widget accepts several files; clean() runs the
    normal per-file validation (including our size/format validators) on
    each one. Standard Django pattern for multiple file uploads —
    ModelForm doesn't support this natively since FotoAnuncio is a
    separate model, one row per photo."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_file_clean(d, initial) for d in data]
        return [single_file_clean(data, initial)]


class AnuncioForm(forms.ModelForm):
    fotos = MultipleFileField(
        label="Fotos",
        required=False,
        validators=[validate_foto_anuncio_size, validate_foto_anuncio_format],
        # Read by static/js/mercadito.js (MV3-i) to cap the client-side
        # cumulative preview at the same limit clean_fotos enforces below.
        widget=MultipleFileInput(
            attrs={"data-max-fotos": FotoAnuncio.MAX_FOTOS_POR_ANUNCIO}
        ),
    )

    class Meta:
        model = Anuncio
        fields = (
            "categoria",
            "titulo",
            "descripcion",
            "precio",
            "fecha_evento",
            "hora_evento",
            "lugar_evento",
            "incluir_direccion",
            "calle",
            "numero_casa",
            "usar_numero_perfil",
            "numero_telefono",
        )
        labels: ClassVar = {
            # Generic enough to cover both an item's price and an event's
            # cost, so it doesn't need to change per category (MV3-e).
            "precio": "Precio o costo (opcional)",
            "incluir_direccion": "Incluir dirección de mi casa",
            "numero_telefono": "Número de teléfono",
        }
        widgets: ClassVar = {
            # Rendered as pills, not a dropdown (_campos_anuncio.html).
            "categoria": forms.RadioSelect,
            "descripcion": forms.Textarea(attrs={"maxlength": 200}),
            "fecha_evento": forms.DateInput(attrs={"type": "date"}),
            "hora_evento": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Artículo (MV3-c) and Servicio (MV3-d) share this same field set
        # (only whether a foto is required differs — see clean_fotos).
        # Evento (MV3-e) is the one with its own field group
        # (fecha/hora/lugar del evento, shown via data-categoria-fields in
        # the template + static/js/mercadito.js).
        self.fields["categoria"].choices = [
            (Anuncio.Categoria.ARTICULO, Anuncio.Categoria.ARTICULO.label),
            (Anuncio.Categoria.SERVICIO, Anuncio.Categoria.SERVICIO.label),
            (Anuncio.Categoria.EVENTO, Anuncio.Categoria.EVENTO.label),
        ]
        self.initial.setdefault("categoria", Anuncio.Categoria.ARTICULO)
        self.user = user
        # Prefills calle/numero_casa from the resident's own profile
        # (MV3-f); only matters for a brand-new, unbound render — a
        # submitted value always wins over this, and editing an existing
        # anuncio (MV5-b) must keep its own saved address instead.
        if user is not None and not self.is_bound and not self.instance.pk:
            self.fields["calle"].initial = user.street
            self.fields["numero_casa"].initial = user.house_number
        # The checkbox's label carries the registered number (MV4-b); the
        # template only renders this field at all when the user has one.
        if user is not None and user.phone_number:
            self.fields[
                "usar_numero_perfil"
            ].label = f"Usar número de perfil: {user.phone_number}"
        # Editing (MV5-b) locks categoría (disabled, not just readonly —
        # Django then ignores whatever the POST says and keeps the
        # instance's own value).
        if self.instance.pk:
            self.fields["categoria"].disabled = True
            # Leaving this empty keeps the anuncio's current fotos as-is
            # (EditarAnuncioView.form_valid); submitting any files replaces
            # the whole existing set, since a plain file input can't show
            # what's already there for the provider to pick from.
            self.fields["fotos"].label = "Fotos (dejar vacío para no cambiar)"

    def clean_fotos(self):
        fotos = self.cleaned_data.get("fotos") or []
        # Only Artículo requires at least one foto (MV3-c); Servicio's and
        # Evento's are optional (MV3-d, MV3-e). On an edit with no new
        # upload, the anuncio's existing fotos (left untouched) already
        # satisfy this — only a brand-new anuncio, or one being stripped
        # of all its fotos, must supply at least one here.
        sigue_teniendo_fotos = self.instance.pk and self.instance.fotos.exists()
        if (
            not fotos
            and not sigue_teniendo_fotos
            and self.cleaned_data.get("categoria") == Anuncio.Categoria.ARTICULO
        ):
            raise ValidationError(
                "Agregá al menos una foto.", code="fotos_requeridas"
            )
        if len(fotos) > FotoAnuncio.MAX_FOTOS_POR_ANUNCIO:
            raise ValidationError(
                "Podés subir como máximo "
                f"{FotoAnuncio.MAX_FOTOS_POR_ANUNCIO} fotos.",
                code="demasiadas_fotos",
            )
        return fotos

    def clean_fecha_evento(self):
        fecha_evento = self.cleaned_data.get("fecha_evento")
        if self.cleaned_data.get("categoria") != Anuncio.Categoria.EVENTO:
            return fecha_evento

        if not fecha_evento:
            raise ValidationError(
                "Ingresá la fecha del evento.", code="fecha_evento_requerida"
            )

        hoy = timezone.now().date()
        if fecha_evento < hoy:
            raise ValidationError(
                "La fecha del evento no puede ser anterior a hoy.",
                code="fecha_evento_pasada",
            )
        if fecha_evento > add_months(hoy, EVENTO_FECHA_MAX_MESES):
            raise ValidationError(
                "La fecha del evento no puede ser posterior a "
                f"{EVENTO_FECHA_MAX_MESES} meses desde hoy.",
                code="fecha_evento_muy_lejana",
            )
        return fecha_evento

    def clean_hora_evento(self):
        hora_evento = self.cleaned_data.get("hora_evento")
        if (
            self.cleaned_data.get("categoria") == Anuncio.Categoria.EVENTO
            and not hora_evento
        ):
            raise ValidationError(
                "Ingresá la hora del evento.", code="hora_evento_requerida"
            )
        return hora_evento

    def clean(self):
        cleaned_data = super().clean()
        # calle/numero_casa are only required while incluir_direccion is
        # checked (MV3-f); unchecked, no address is kept at all — this
        # also covers unchecking it on an edit (#72 reuses this form),
        # which must clear whatever address was there before.
        if cleaned_data.get("incluir_direccion"):
            if not cleaned_data.get("calle"):
                self.add_error("calle", "Ingresá la calle.")
            if not cleaned_data.get("numero_casa"):
                self.add_error("numero_casa", "Ingresá el número de casa.")
        else:
            cleaned_data["calle"] = ""
            cleaned_data["numero_casa"] = ""

        # usar_numero_perfil only means anything when the user actually
        # has a registered phone_number (the checkbox isn't even rendered
        # otherwise, but a tampered submission could still set it); and
        # the text field is disabled by JS while it's checked, so the
        # profile number always wins over whatever a stale/tampered
        # numero_telefono value says (MV4-b).
        if not (self.user and self.user.phone_number):
            cleaned_data["usar_numero_perfil"] = False
        if cleaned_data.get("usar_numero_perfil"):
            cleaned_data["numero_telefono"] = ""

        # Only applies to a brand-new Anuncio (MV3-g): editing an existing
        # one (#72 reuses this form) must not re-count it against its own
        # provider's limit. This check is unlocked, fast UX feedback in
        # the common case; PublicarAnuncioView.form_valid() re-checks it
        # again under a row lock right before the INSERT, which is the
        # authoritative guard against two concurrent submissions both
        # passing this check before either lands (TOCTOU).
        if not self.instance.pk:
            publicados = Anuncio.objects.filter(
                proveedor=self.user, estado=Anuncio.Estado.PUBLICADO
            ).count()
            if publicados >= settings.MAX_ANUNCIOS_PUBLICADOS:
                raise ValidationError(
                    "Alcanzaste el límite de "
                    f"{settings.MAX_ANUNCIOS_PUBLICADOS} anuncios "
                    "publicados. Podés archivar anuncios para publicar "
                    "más.",
                    code="limite_anuncios_publicados",
                )
        return cleaned_data
