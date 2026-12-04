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
        # Only Artículo is wired up so far (MV3-c): Servicio (MV3-d) and
        # Evento (MV3-e) each add their own choice and field group when
        # they land, instead of this form offering categories whose fields
        # don't exist yet.
        self.fields["categoria"].choices = [
            (Anuncio.Categoria.ARTICULO, Anuncio.Categoria.ARTICULO.label)
        ]
        self.initial.setdefault("categoria", Anuncio.Categoria.ARTICULO)

    def clean_fotos(self):
        fotos = self.cleaned_data.get("fotos") or []
        if not fotos:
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
