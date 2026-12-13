"""show_image with resizing, fetched URLs and media browser items."""

import base64
import io
import logging
import sys
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image
import probatio
import pytest

from homeassistant.components.media_source import PlayMedia
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.setup import async_setup_component

from pytest_homeassistant_custom_component.common import MockUser

from custom_components.switchbot_art_frame import fetch
from custom_components.switchbot_art_frame.const import DOMAIN

from .test_integration import ENTITY_ID, _sensor_entity, cloud_flow, setup_entry  # noqa: F401
from .test_resize import RED, encode

# pytest fixtures used by name are imported above.
# ruff: noqa: F811

PHOTO = encode(Image.new("RGB", (300, 200), RED), "WEBP")
URL = "http://camera.example/snap"
RESOLVE = "homeassistant.components.media_source.async_resolve_media"


async def show(hass: HomeAssistant, context=None, **data):
    return await hass.services.async_call(
        DOMAIN,
        "show_image",
        {"entity_id": ENTITY_ID, **data},
        blocking=True,
        context=context,
    )


def media(content_id: str) -> dict[str, str]:
    return {"media_content_id": content_id, "media_content_type": "image/webp"}


def sent_image(uploads) -> Image.Image:
    (parameter,) = uploads
    header, _, data = parameter["imageBase64"].partition(",")
    assert header == "data:image/png;base64"
    return Image.open(io.BytesIO(base64.b64decode(data)))


@pytest.fixture
def lan(monkeypatch):
    async def resolve(session, host):
        return [fetch.ip_address("192.0.2.1")]

    monkeypatch.setattr(fetch, "_async_resolve", resolve)


@pytest.fixture
def camera_importable(monkeypatch) -> None:
    """The camera component's own requirement isn't a development dependency."""
    if "homeassistant.components.camera" not in sys.modules:
        monkeypatch.setitem(sys.modules, "turbojpeg", MagicMock())


@pytest.mark.parametrize(
    ("options", "size"),
    [
        ({"fit": "fill"}, (1200, 1600)),
        ({"fit": "fit", "orientation": "landscape"}, (1600, 1200)),
        ({"fit": "fill", "size": 7.3}, (480, 800)),  # as YAML reads it
    ],
)
@pytest.mark.parametrize("prefix", ["", "data:image/webp;base64,"])
async def test_resizes_data(
    hass: HomeAssistant, cloud_flow, options, size, prefix
) -> None:
    data = prefix + base64.b64encode(PHOTO).decode()
    await show(hass, image_data=data, **options)
    assert sent_image(cloud_flow).size == size


@pytest.mark.parametrize(
    ("options", "size"),
    [
        ({}, (800, 480)),
        ({"orientation": "portrait"}, (480, 800)),
        ({"size": "13.3"}, (1600, 1200)),
    ],
)
async def test_resizes_for_the_frames_settings(
    hass: HomeAssistant, setup_entry, request, options, size
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={"size": "7.3", "orientation": "landscape"}
    )
    await hass.config_entries.async_reload(setup_entry.entry_id)
    # After the reload, which replaces the entity this puts its fakes in.
    uploads = request.getfixturevalue("cloud_flow")
    await show(hass, image_data=base64.b64encode(PHOTO).decode(), fit="fill", **options)
    assert sent_image(uploads).size == size


async def test_resizes_file(hass: HomeAssistant, cloud_flow, tmp_path) -> None:
    (tmp_path / "a.webp").write_bytes(PHOTO)
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    await show(hass, image_path=str(tmp_path / "a.webp"), fit="fill")
    assert sent_image(cloud_flow).size == (1200, 1600)


async def test_file_too_large(
    hass: HomeAssistant, cloud_flow, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "custom_components.switchbot_art_frame.sensor.MAX_SOURCE_BYTES", 10
    )
    (tmp_path / "a.webp").write_bytes(PHOTO)
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    with pytest.raises(ServiceValidationError, match="too large"):
        await show(hass, image_path=str(tmp_path / "a.webp"), fit="fill")


async def test_unreadable_image_leaves_the_frame_alone(
    hass: HomeAssistant, cloud_flow, frame
) -> None:
    frame.image_ids.append(0x19)  # full
    before = list(frame.image_ids)
    with pytest.raises(ServiceValidationError, match="couldn't be read"):
        await show(hass, image_data=base64.b64encode(b"text").decode(), fit="fill")
    assert frame.image_ids == before
    assert cloud_flow == []


@pytest.mark.parametrize(
    "option", [{"size": "7.3"}, {"orientation": "portrait"}, {"background": "black"}]
)
async def test_options_need_fit(hass: HomeAssistant, cloud_flow, option) -> None:
    with pytest.raises(ServiceValidationError, match="set fit"):
        await show(hass, image_url=URL, **option)


@pytest.mark.parametrize(
    ("background", "colour"), [("black", (0, 0, 0)), ("#0a1a2f", (10, 26, 47))]
)
async def test_background(hass: HomeAssistant, cloud_flow, background, colour) -> None:
    data = base64.b64encode(PHOTO).decode()
    await show(hass, image_data=data, fit="fit", background=background)
    assert sent_image(cloud_flow).getpixel((600, 5)) == colour


@pytest.mark.parametrize("background", ["pink", "#fff", "#12345g", "#123456\n", None])
async def test_background_not_valid(
    hass: HomeAssistant, cloud_flow, background
) -> None:
    with pytest.raises(probatio.Invalid):
        await show(hass, image_url=URL, fit="fit", background=background)


async def test_fetches_url_to_resize(
    hass: HomeAssistant, cloud_flow, aioclient_mock, lan
) -> None:
    aioclient_mock.get(URL, content=PHOTO)
    await show(hass, image_url=URL, fit="fill")
    assert sent_image(cloud_flow).size == (1200, 1600)


async def test_fetch_failures_look_the_same(
    hass: HomeAssistant, cloud_flow, aioclient_mock, lan, caplog
) -> None:
    """The caller can't tell a missing page from one that isn't an image."""
    caplog.set_level(logging.DEBUG)
    messages = set()
    for reply in ({"status": 404}, {"content": b"<html>"}, {"exc": TimeoutError()}):
        aioclient_mock.clear_requests()
        aioclient_mock.get(URL, **reply)
        with pytest.raises(HomeAssistantError) as err:
            await show(hass, image_url=URL, fit="fill")
        messages.add((type(err.value), str(err.value)))
    assert len(messages) == 1
    assert "answered HTTP 404" in caplog.text
    assert cloud_flow == []


async def test_url_on_this_machine(hass: HomeAssistant, cloud_flow) -> None:
    with pytest.raises(ServiceValidationError, match="machine itself"):
        await show(hass, image_url="http://localhost:8123/a.png", fit="fill")


async def test_media_file(hass: HomeAssistant, cloud_flow, tmp_path) -> None:
    """With the real media source. Media folders don't need to be in
    allowlist_external_dirs."""
    (tmp_path / "a.webp").write_bytes(PHOTO)
    hass.config.allowlist_external_dirs = set()
    hass.config.media_dirs = {"local": str(tmp_path)}
    assert await async_setup_component(hass, "media_source", {})
    await show(hass, media=media("media-source://media_source/local/a.webp"), fit="fit")
    assert sent_image(cloud_flow).size == (1200, 1600)


async def test_media_with_web_address(
    hass: HomeAssistant, cloud_flow, aioclient_mock, lan
) -> None:
    aioclient_mock.get(URL, content=PHOTO)
    with patch(RESOLVE, return_value=PlayMedia(URL, "image/webp")):
        await show(hass, media=media("media-source://photos/1"), fit="fill")
    assert sent_image(cloud_flow).size == (1200, 1600)


@pytest.mark.parametrize(
    ("content_id", "match"),
    [
        ("media-source://photos/1", "aren't supported"),
        ("https://example.com/a.jpg", "media browser"),
    ],
)
async def test_media_not_supported(
    hass: HomeAssistant, cloud_flow, content_id, match
) -> None:
    with (
        patch(RESOLVE, return_value=PlayMedia("/photos/1", "image/webp")),
        pytest.raises(ServiceValidationError, match=match),
    ):
        await show(hass, media=media(content_id), fit="fill")


@pytest.mark.parametrize("domain", ["camera", "image"])
async def test_media_snapshot(
    hass: HomeAssistant, cloud_flow, camera_importable, domain
) -> None:
    hass.config.components.add(domain)
    with patch(
        f"homeassistant.components.{domain}.async_get_image",
        AsyncMock(return_value=AsyncMock(content=PHOTO)),
    ) as get_image:
        await show(hass, media=media(f"media-source://{domain}/{domain}.x"), fit="fit")
    get_image.assert_awaited_once_with(hass, f"{domain}.x")
    assert sent_image(cloud_flow).size == (1200, 1600)


async def test_media_snapshot_not_loaded(hass: HomeAssistant, cloud_flow) -> None:
    with pytest.raises(HomeAssistantError, match="camera.x not found"):
        await show(hass, media=media("media-source://camera/camera.x"), fit="fit")


async def test_media_snapshot_needs_permission(
    hass: HomeAssistant, cloud_flow, camera_importable
) -> None:
    """A user who can control the frame but not see the camera is refused, even
    when another user's call replaces the context stored on the entity."""
    user = MockUser(is_owner=False).add_to_hass(hass)
    user.mock_policy({"entities": {"entity_ids": {ENTITY_ID: True}}})
    hass.config.components.add("camera")
    entity = _sensor_entity(hass)
    with (
        patch.object(entity, "async_set_context"),  # leaves no context stored
        patch(
            "homeassistant.components.camera.async_get_image",
            AsyncMock(return_value=AsyncMock(content=PHOTO)),
        ) as get_image,
        pytest.raises(Unauthorized),
    ):
        await show(
            hass,
            Context(user_id=user.id),
            media=media("media-source://camera/camera.x"),
            fit="fit",
        )
    get_image.assert_not_awaited()
    assert cloud_flow == []
