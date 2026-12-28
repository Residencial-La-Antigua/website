from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_FOTO_ANUNCIO_SIZE_BYTES = 5 * 1024 * 1024
ALLOWED_FOTO_ANUNCIO_FORMATS = {"JPEG", "PNG", "WEBP"}

#: Extension to store/serve a foto under, keyed by its *verified* Pillow
#: format — never the extension of the originally uploaded filename, which
#: is attacker-controlled (see mercadito/images.py's resize_foto_anuncio and
#: FotoAnuncioImageView).
FOTO_ANUNCIO_FORMAT_EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
FOTO_ANUNCIO_FORMAT_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def validate_foto_anuncio_size(imagen):
    if imagen.size > MAX_FOTO_ANUNCIO_SIZE_BYTES:
        raise ValidationError(
            "La foto no puede pesar más de 5 MB.",
            code="foto_anuncio_demasiado_pesada",
        )


def validate_foto_anuncio_format(imagen):
    """Checks the file's real content, not its extension: a .txt renamed
    to .jpg must still be rejected."""
    try:
        with Image.open(imagen) as img:
            formato = img.format
    except (UnidentifiedImageError, OSError) as exc:
        raise ValidationError(
            "El archivo no es una imagen válida.",
            code="foto_anuncio_no_es_imagen",
        ) from exc
    finally:
        imagen.seek(0)

    # iPhone Portrait-mode photos are saved as MPO — a JPEG with an extra
    # embedded frame for depth data — which makes Pillow report the
    # container as "MPO" instead of "JPEG", even though it's an ordinary
    # photo. resize_foto_anuncio keeps only the first frame and re-encodes
    # it as plain JPEG regardless, so it's treated as one here too.
    if formato == "MPO":
        formato = "JPEG"

    if formato not in ALLOWED_FOTO_ANUNCIO_FORMATS:
        raise ValidationError(
            "Formato de imagen no permitido. Usá JPEG, PNG o WebP.",
            code="foto_anuncio_formato_no_permitido",
        )
