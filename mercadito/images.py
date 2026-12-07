import io

from django.core.files.base import ContentFile
from PIL import Image

FOTO_ANUNCIO_MAX_DIMENSION_PX = 1200


def resize_foto_anuncio(imagen):
    """Shrinks imagen so its longer side is at most
    FOTO_ANUNCIO_MAX_DIMENSION_PX, preserving aspect ratio and format.
    A no-op for images already within that bound, but still re-encodes."""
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
        buffer = io.BytesIO()
        img.save(buffer, format=formato)
    return ContentFile(buffer.getvalue(), name=imagen.name)
