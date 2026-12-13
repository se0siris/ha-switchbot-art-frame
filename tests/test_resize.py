"""Fitting images to the frame's resolution."""

import io

from PIL import Image, ImageCms, ImageColor
import pytest

from custom_components.switchbot_art_frame import resize
from custom_components.switchbot_art_frame.resize import (
    ImageFormatError,
    fit_image,
    turn_upright,
)

MAX_BYTES = 674_000
RED, BLUE, WHITE = (255, 0, 0), (0, 0, 255), (255, 255, 255)


def encode(image: Image.Image, file_format: str = "PNG", **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, file_format, **options)
    return buffer.getvalue()


def opened(raw: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(raw))
    image.load()
    return image


def rgb_rotated_profile() -> bytes:
    """A valid RGB profile that isn't sRGB: changing its red primary's name is
    enough to make red decode as something else."""
    raw = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    return (
        raw.replace(b"rXYZ", b"tmpX")
        .replace(b"gXYZ", b"rXYZ")
        .replace(b"tmpX", b"gXYZ")
    )


def near(colour, expected) -> bool:
    return all(abs(a - b) < 12 for a, b in zip(colour, expected, strict=True))


@pytest.mark.parametrize(
    ("size", "orientation", "expected"),
    [
        ("13.3", "portrait", (1200, 1600)),
        ("13.3", "landscape", (1600, 1200)),
        ("7.3", "portrait", (480, 800)),
        ("31.5", "landscape", (2560, 1440)),
    ],
)
@pytest.mark.parametrize("fit", ["fill", "fit"])
def test_resolution(size, orientation, expected, fit) -> None:
    raw = encode(Image.new("RGB", (300, 200), RED))
    image = opened(fit_image(raw, fit, MAX_BYTES, size, orientation))
    assert image.size == expected
    assert image.format == "PNG"


def test_fill_crops_and_fit_adds_borders() -> None:
    raw = encode(Image.new("RGB", (400, 100), RED))
    assert opened(fit_image(raw, "fill", MAX_BYTES)).getpixel((600, 5)) == RED
    fitted = opened(fit_image(raw, "fit", MAX_BYTES))
    assert fitted.getpixel((600, 5)) == WHITE
    assert fitted.getpixel((600, 800)) == RED


@pytest.mark.parametrize(
    ("background", "colour"),
    [("white", WHITE), ("black", (0, 0, 0)), ("#0a1A2f", (10, 26, 47))],
)
def test_background_colour(background, colour) -> None:
    raw = encode(Image.new("RGB", (400, 100), RED))
    image = opened(fit_image(raw, "fit", MAX_BYTES, background=background))
    assert image.getpixel((600, 5)) == colour
    assert image.getpixel((600, 1595)) == colour
    assert image.getpixel((600, 800)) == RED


@pytest.mark.parametrize("fit", ["fill", "fit"])
def test_background_behind_transparency(fit) -> None:
    raw = encode(Image.new("RGBA", (400, 100), (255, 0, 0, 0)))
    image = opened(fit_image(raw, fit, MAX_BYTES, background="black"))
    assert image.getcolors() == [(1200 * 1600, (0, 0, 0))]


def test_background_not_changed_by_colour_profile() -> None:
    raw = encode(Image.new("RGB", (400, 100), RED), icc_profile=rgb_rotated_profile())
    image = opened(fit_image(raw, "fit", MAX_BYTES, background="#ff0000"))
    assert not near(image.getpixel((600, 800)), RED)  # the profile was applied
    assert image.getpixel((600, 5)) == RED


def test_blurred_background() -> None:
    """The borders show the image's own colours, next to where they are in it."""
    source = Image.new("RGB", (400, 400), RED)
    source.paste(BLUE, (200, 0, 400, 400))
    image = opened(fit_image(encode(source), "fit", MAX_BYTES, background="blur"))
    for y in (5, 1595):
        assert near(image.getpixel((100, y)), RED)
        assert near(image.getpixel((1100, y)), BLUE)
        middle = image.getpixel((600, y))
        assert not near(middle, RED) and not near(middle, BLUE)
    assert image.getpixel((590, 800)) == RED  # the image itself stays sharp


def test_blurred_background_behind_transparency_is_white() -> None:
    raw = encode(Image.new("RGBA", (400, 400), (255, 0, 0, 0)))
    image = opened(fit_image(raw, "fit", MAX_BYTES, background="blur"))
    assert image.getpixel((600, 800)) == WHITE


@pytest.mark.parametrize("width", [400, 6000])  # 6000: decoded at reduced size
def test_photo_is_turned_upright(width) -> None:
    """A phone's portrait photo: stored sideways, with a tag saying so."""
    photo = Image.new("RGB", (width, width * 3 // 4), RED)
    photo.paste(BLUE, (width // 2, 0, width, width * 3 // 4))
    exif = Image.Exif()
    exif[0x0112] = 6  # turn 90 degrees clockwise to view
    raw = encode(photo, "JPEG", exif=exif)
    image = opened(fit_image(raw, "fill", MAX_BYTES))
    assert near(image.getpixel((600, 100)), RED)  # the left is now the top
    assert near(image.getpixel((600, 1500)), BLUE)
    assert not image.getexif()


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_transparency_becomes_white(mode) -> None:
    image = Image.new("RGBA", (120, 160), (0, 0, 0, 0)).convert(mode)
    options = {"transparency": image.getpixel((0, 0))} if mode == "P" else {}
    result = opened(fit_image(encode(image, **options), "fill", MAX_BYTES))
    assert result.getpixel((600, 800)) == WHITE


@pytest.mark.parametrize("file_format", ["WEBP", "AVIF", "GIF", "BMP", "MPO"])
def test_other_formats(file_format) -> None:
    raw = encode(Image.new("RGB", (120, 160), RED), file_format)
    image = opened(fit_image(raw, "fill", MAX_BYTES))
    assert image.format == "PNG"
    assert near(image.getpixel((600, 800)), RED)


def test_cmyk_jpeg() -> None:
    raw = encode(Image.new("CMYK", (120, 160), (0, 255, 255, 0)), "JPEG")
    assert near(opened(fit_image(raw, "fill", MAX_BYTES)).getpixel((9, 9)), RED)


def test_sixteen_bit_greyscale() -> None:
    raw = encode(Image.new("I;16", (120, 160), 0x8000))
    image = opened(fit_image(raw, "fill", MAX_BYTES))
    assert near(image.getpixel((9, 9)), (128, 128, 128))


def test_colour_profiles() -> None:
    image = Image.new("RGB", (120, 160), RED)
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    for profile in (srgb, b"not a profile"):
        result = opened(
            fit_image(encode(image, icc_profile=profile), "fill", MAX_BYTES)
        )
        assert near(result.getpixel((9, 9)), RED)
        assert "icc_profile" not in result.info


def test_large_png_becomes_jpeg() -> None:
    noise = Image.effect_noise((1200, 1600), 60).convert("RGB")
    raw = fit_image(encode(noise), "fill", MAX_BYTES)
    assert len(raw) <= MAX_BYTES
    assert opened(raw).format == "JPEG"


def test_too_large_at_any_quality() -> None:
    noise = Image.effect_noise((1200, 1600), 60).convert("RGB")
    with pytest.raises(ImageFormatError, match="too large"):
        fit_image(encode(noise), "fill", 10_000)


@pytest.mark.parametrize("side", [101, 200])  # 200: over Pillow's own limit too
def test_too_many_pixels(monkeypatch, side) -> None:
    monkeypatch.setattr(resize, "MAX_PIXELS", 100 * 100)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10_300)
    with pytest.raises(ImageFormatError, match="too many pixels"):
        fit_image(encode(Image.new("RGB", (side, side))), "fill", MAX_BYTES)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"<html>",
        encode(Image.new("RGB", (120, 160)))[:60],  # cut short
        encode(Image.new("RGB", (120, 160)), "EPS"),
        encode(Image.new("RGB", (5000, 1))),  # no height left once fitted
    ],
)
def test_unreadable(raw) -> None:
    with pytest.raises(ImageFormatError, match="couldn't be read"):
        fit_image(raw, "fit", MAX_BYTES)


@pytest.mark.parametrize(
    ("angle", "top_left"),
    [(0, "red"), (90, "blue"), (180, "white"), (270, "lime"), (-90, "lime")],
)
def test_turn_upright(angle, top_left) -> None:
    """Turned clockwise: at 90 degrees the bottom left corner ends up top left."""
    image = Image.new("RGB", (40, 60))
    corners = {(0, 0): "red", (20, 0): "lime", (0, 30): "blue", (20, 30): "white"}
    for corner, colour in corners.items():
        image.paste(colour, (*corner, corner[0] + 20, corner[1] + 30))
    turned = Image.open(io.BytesIO(turn_upright(encode(image, "PNG"), angle)))
    assert turned.format == "JPEG"
    assert turned.size == ((60, 40) if angle % 180 else (40, 60))
    assert near(turned.getpixel((5, 5)), ImageColor.getrgb(top_left))


@pytest.mark.parametrize("angle", [0, 360, 45, None, "90"])
def test_turn_upright_leaves_jpeg_alone(angle) -> None:
    raw = encode(Image.new("RGB", (40, 60), RED), "JPEG")
    assert turn_upright(raw, angle) is raw


def test_turn_upright_unreadable() -> None:
    with pytest.raises(ImageFormatError):
        turn_upright(b"<Error>AccessDenied</Error>", 90)
