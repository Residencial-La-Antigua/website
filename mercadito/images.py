import io
import uuid

from django.core.files.base import ContentFile
from PIL import Image

from .validators import FOTO_ANUNCIO_FORMAT_EXTENSIONS

FOTO_ANUNCIO_MAX_DIMENSION_PX = 1200


def resize_foto_anuncio(imagen):
    """Shrinks imagen so its longer side is at most
    FOTO_ANUNCIO_MAX_DIMENSION_PX, preserving aspect ratio and format.
    A no-op for images already within that bound, but still re-encodes.

    The returned file is named from the *verified* format, as a random
    UUID — never from imagen.name, which is the originally uploaded
    filename and so attacker-controlled: keeping it would let someone
    upload a real image under e.g. "x.html" and have it served back
    with a browser-guessable Content-Type that doesn't match its actual
    content (see FotoAnuncioImageView, which also no longer trusts the
    stored name for this same reason)."""
    with Image.open(imagen) as img:
        formato = img.format
        # MPO (iPhone Portrait-mode JPEGs with an embedded depth frame)
        # only has read support in Pillow; re-saving keeps just this
        # first frame, so store it as what it actually is: plain JPEG.
        if formato == "MPO":
            formato = "JPEG"
        if formato == "JPEG" and img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail(
            (FOTO_ANUNCIO_MAX_DIMENSION_PX, FOTO_ANUNCIO_MAX_DIMENSION_PX)
        )
        # Drops EXIF/ICC/etc. metadata carried over from the original
        # upload (e.g. GPS location) — img.save() only omits what's not
        # passed explicitly, and thumbnail() doesn't clear img.info.
        img.info = {}
        buffer = io.BytesIO()
        img.save(buffer, format=formato)
    nombre = f"{uuid.uuid4().hex}.{FOTO_ANUNCIO_FORMAT_EXTENSIONS[formato]}"
    return ContentFile(buffer.getvalue(), name=nombre)
