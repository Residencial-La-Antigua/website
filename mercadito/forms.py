from typing import ClassVar

from django import forms
from django.core.exceptions import ValidationError

from .models import Anuncio, FotoAnuncio
from .validators import validate_foto_anuncio_format, validate_foto_anuncio_size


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
    )

    class Meta:
        model = Anuncio
        fields = ("categoria", "titulo", "descripcion", "precio")
        widgets: ClassVar = {
            "descripcion": forms.Textarea(attrs={"maxlength": 200}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Artículo (MV3-c) and Servicio (MV3-d) share this same field set
        # (only whether a foto is required differs — see clean_fotos).
        # Evento (MV3-e) is the one that needs its own field group, added
        # when it lands, since it has genuinely different fields
        # (fecha/hora/lugar del evento).
        self.fields["categoria"].choices = [
            (Anuncio.Categoria.ARTICULO, Anuncio.Categoria.ARTICULO.label),
            (Anuncio.Categoria.SERVICIO, Anuncio.Categoria.SERVICIO.label),
        ]
        self.initial.setdefault("categoria", Anuncio.Categoria.ARTICULO)

    def clean_fotos(self):
        fotos = self.cleaned_data.get("fotos") or []
        # Only Artículo requires at least one foto (MV3-c); Servicio's are
        # optional (MV3-d).
        if not fotos and self.cleaned_data.get("categoria") == (
            Anuncio.Categoria.ARTICULO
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
