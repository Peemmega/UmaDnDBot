"""Decode user uploads without letting their pixel size exhaust memory."""

import io

from PIL import Image

# A 2 MB file can still hold a huge picture; 16 MP decodes to about 64 MB.
MAX_UPLOAD_PIXELS = 16_000_000


def open_upload_image(data: bytes, target: tuple[int, int] = (512, 512)) -> Image.Image:
    """Return a loaded image. Raises OSError for unreadable or oversized files."""
    image = Image.open(io.BytesIO(data))
    # JPEG only: decode at a reduced scale that still covers the target.
    image.draft("RGB", target)
    if image.width * image.height > MAX_UPLOAD_PIXELS:
        raise OSError("Image dimensions too large")
    image.load()
    return image
