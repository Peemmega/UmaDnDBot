"""Helpers for encoding Pillow images without blocking the Discord event loop."""

import asyncio
from io import BytesIO

from PIL import Image


def _encode_png(image: Image.Image) -> BytesIO:
    buffer = BytesIO()
    # The previews are transient Discord attachments; fast compression keeps
    # interactions responsive while preserving lossless PNG output.
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    buffer.seek(0)
    return buffer


async def encode_png(image: Image.Image) -> BytesIO:
    return await asyncio.to_thread(_encode_png, image)


def _encode_webp(image: Image.Image) -> BytesIO:
    buffer = BytesIO()
    # Lossy WebP is several times smaller than PNG for these cards, which cuts
    # the bytes uploaded to Discord on every interaction.  method=4 keeps the
    # encode fast enough to run inside interaction handlers.  Alpha is kept
    # when the image has it so transparent areas do not turn black.
    has_alpha = image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    )
    prepared = image.convert("RGBA" if has_alpha else "RGB")
    prepared.save(buffer, format="WEBP", quality=85, method=4)
    buffer.seek(0)
    return buffer


async def encode_webp(image: Image.Image) -> BytesIO:
    return await asyncio.to_thread(_encode_webp, image)
