"""Fitting an image to the frame, as the dashboard card does in the browser.

A change to the backgrounds or the blur here needs the same one in the card.

No Home Assistant imports. Pillow is one of Home Assistant's own requirements,
so it isn't listed in the manifest. Everything here blocks: run it in an
executor.
"""

from __future__ import annotations

import io

from PIL import Image, ImageCms, ImageColor, ImageFilter, ImageOps

# Screen resolution of each frame size (in inches), as (long side, short side).
# Kept in step with SIZES in frontend/art-frame-card.js.
SIZES = {
    "13.3": (1600, 1200),
    "7.3": (800, 480),
    "31.5": (2560, 1440),
}
DEFAULT_SIZE = "13.3"

PORTRAIT = "portrait"
LANDSCAPE = "landscape"
ORIENTATIONS = (PORTRAIT, LANDSCAPE)

FILL = "fill"  # crop to fill the frame
FIT = "fit"  # show the whole image, with borders
FITS = (FILL, FIT)

# What goes in the borders, and behind transparent areas: one of these or a
# colour as #rrggbb.
WHITE = "white"
BLACK = "black"
BLUR = "blur"  # borders: the image, enlarged and blurred; otherwise white
BACKGROUNDS = (WHITE, BLACK, BLUR)

# The only formats Pillow may try. Its other readers are rarely needed here,
# and some (EPS, for example) run external programs.
# JPEG includes phones' multi-picture JPEGs (MPO).
FORMATS = ("PNG", "JPEG", "WEBP", "AVIF", "GIF", "BMP")

# A small file can decode to a huge image, so this is checked before decoding.
# 64 MP is above what most phones produce, and takes up to 256 MB to decode.
MAX_PIXELS = 64_000_000

# How to turn a picture upright, by the clockwise angle it needs. (Pillow's are
# anticlockwise.)
TURNS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}

# JPEG qualities to try, best first, when the PNG is too large to send.
JPEG_QUALITIES = (92, 85, 75, 65, 50, 40, 30)


class ImageFormatError(Exception):
    """The image can't be read, or can't be made small enough."""


def fit_image(
    raw: bytes,
    fit: str,
    max_bytes: int,
    size: str = DEFAULT_SIZE,
    orientation: str = PORTRAIT,
    background: str = WHITE,
) -> bytes:
    """Return the image at the frame's resolution, as a PNG or JPEG.

    PNG keeps flat colours clean for the frame's dithering; JPEG is used when
    the PNG would be over `max_bytes`.
    """
    long, short = SIZES[size]
    target = (long, short) if orientation == LANDSCAPE else (short, long)
    try:
        image = _resize(raw, fit, target, background)
    except Image.DecompressionBombError as err:
        raise _too_many_pixels() from err
    except (OSError, SyntaxError, ValueError) as err:
        # Pillow's messages can include a memory address, so aren't passed on.
        raise ImageFormatError(
            "The image couldn't be read (it must be a PNG, JPEG, WebP, AVIF, "
            "GIF or BMP)"
        ) from err
    return _encode(image, max_bytes)


def turn_upright(raw: bytes, angle: object) -> bytes:
    """Turn one of SwitchBot's pictures clockwise by `angle`; return a JPEG.

    SwitchBot stores pictures the way the panel is built, so those for a frame
    mounted in landscape are on their side. An angle that isn't a quarter turn
    is ignored.
    """
    turn = TURNS.get(angle % 360) if isinstance(angle, int) else None
    try:
        with Image.open(io.BytesIO(raw), formats=FORMATS) as source:
            if source.width * source.height > MAX_PIXELS:
                raise _too_many_pixels()
            if turn is None and source.format == "JPEG":
                return raw
            image = source.convert("RGB")
    except Image.DecompressionBombError as err:
        raise _too_many_pixels() from err
    except (OSError, SyntaxError, ValueError) as err:
        raise ImageFormatError("The picture couldn't be read") from err
    if turn is not None:
        image = image.transpose(turn)
    return _save(image, "JPEG", quality=90)


def _too_many_pixels() -> ImageFormatError:
    return ImageFormatError(
        f"The image has too many pixels (the limit is {MAX_PIXELS // 1_000_000} "
        "megapixels)"
    )


def _resize(
    raw: bytes, fit: str, target: tuple[int, int], background: str
) -> Image.Image:
    """Decode, turn upright, crop or shrink to `target`, and add the background."""
    with Image.open(io.BytesIO(raw), formats=FORMATS) as source:
        if source.width * source.height > MAX_PIXELS:
            raise _too_many_pixels()
        profile = source.info.get("icc_profile")
        # Let the JPEG decoder skip detail that resizing would throw away. Both
        # sides get the long one, as the photo may still need turning.
        source.draft("RGB", (2 * max(target), 2 * max(target)))
        image = ImageOps.exif_transpose(source)
    if image.mode.startswith("I;16"):
        # A 16-bit greyscale PNG: converting straight to RGB clips to white.
        image = image.convert("I").point(lambda value: value / 256).convert("L")
        profile = None
    elif image.mode not in ("RGB", "RGBA", "P"):
        profile = None  # not an RGB profile
    image = image.convert("RGBA" if image.has_transparency_data else "RGB")
    scale = ImageOps.fit if fit == FILL else ImageOps.contain
    image = scale(image, target, Image.Resampling.LANCZOS)
    alpha = image.getchannel("A") if image.mode == "RGBA" else None
    # The background is added after this, so that its colour isn't changed.
    image = _to_srgb(image.convert("RGB"), profile)

    colour = ImageColor.getrgb(WHITE if background == BLUR else background)
    if alpha is not None:
        image = Image.composite(image, Image.new("RGB", image.size, colour), alpha)
    if image.size == target:
        return image
    if background == BLUR:
        canvas = ImageOps.fit(image, target).filter(
            ImageFilter.GaussianBlur(min(target) // 20)
        )
    else:
        canvas = Image.new("RGB", target, colour)
    canvas.paste(
        image, ((target[0] - image.width) // 2, (target[1] - image.height) // 2)
    )
    return canvas


def _to_srgb(image: Image.Image, profile: bytes | None) -> Image.Image:
    """Convert from the image's colour profile (phones often use Display P3)."""
    if not profile:
        return image
    try:
        return ImageCms.profileToProfile(
            image,
            ImageCms.ImageCmsProfile(io.BytesIO(profile)),
            ImageCms.createProfile("sRGB"),
        )
    except ImageCms.PyCMSError, ImportError, OSError:
        return image  # an unusable profile: the colours are close enough


def _encode(image: Image.Image, max_bytes: int) -> bytes:
    """Encode as PNG, or as the best JPEG that fits in `max_bytes`."""
    image.info.clear()  # no metadata or profile in the file
    data = _save(image, "PNG")
    for quality in JPEG_QUALITIES:
        if len(data) <= max_bytes:
            break
        data = _save(image, "JPEG", quality=quality)
    if len(data) > max_bytes:
        raise ImageFormatError(
            "The image is too large to send, even as a low-quality JPEG"
        )
    return data


def _save(image: Image.Image, file_format: str, **options: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, file_format, **options)
    return buffer.getvalue()
