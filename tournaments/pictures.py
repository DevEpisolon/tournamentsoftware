import io

from PIL import Image, ImageOps

SIZE = 256
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000


class PictureError(Exception):
    pass


def make_avatar(upload):
    """Crop an uploaded picture square and re-encode it, which also drops hidden data like location."""
    if upload.size > MAX_BYTES:
        raise PictureError("Use a picture under 5 MB.")
    try:
        with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise PictureError("That picture has too many pixels. Use a smaller one.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image = ImageOps.fit(image, (SIZE, SIZE))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise PictureError("Use a JPEG, PNG or WebP picture.")
    out = io.BytesIO()
    image.save(out, "WEBP", quality=85)
    return out.getvalue()
