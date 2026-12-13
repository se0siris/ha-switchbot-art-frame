"""Pictures of the images on the frame, for the dashboard card."""

import asyncio
import io
import logging
from pathlib import Path
from unittest.mock import AsyncMock

from PIL import Image
import pytest

from homeassistant.core import HomeAssistant

from custom_components.switchbot_art_frame import fetch, picture
from custom_components.switchbot_art_frame.account import AccountError, AuthError
from custom_components.switchbot_art_frame.upload import PICTURE_URL

from .test_integration import (  # noqa: F401
    ENTITY_ID,
    TOKENS,
    _reauth_flows,
    _sensor_entity,
    _setup,
    _update,
    http,
)

# pytest fixtures used by name are imported above.
# ruff: noqa: F811

HOST = "https://pictures.example"
QUERY = "X-Amz-Credential=a%2Fb&X-Amz-Signature=secret"


def jpeg(colour: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (12, 16), colour).save(buffer, "JPEG")
    return buffer.getvalue()


RED = jpeg("red")
BLUE = jpeg("blue")


def record(record_id: int, image_id: int, **extra) -> dict:
    return {
        "id": record_id,
        "imageIndex": image_id,
        "status": 1,
        "angle": 0,
        "mainImageUrl": f"{HOST}/{record_id}.jpg?{QUERY}",
        **extra,
    }


class Album:
    """The account's cloud album and the pictures in it."""

    def __init__(self) -> None:
        self.records = [record(102, 0x19), record(101, 0x18)]
        self.pictures = {102: RED, 101: BLUE}
        self.error: Exception | None = None
        self.reads = 0
        self.downloads: list[str] = []

    async def async_list_images(self) -> list[dict]:
        self.reads += 1
        await asyncio.sleep(0)
        if self.error:
            raise self.error
        return self.records

    async def async_fetch(self, session, address, max_bytes, encoded=False) -> bytes:
        assert encoded  # a signed address must be sent as it is
        self.downloads.append(address)
        await asyncio.sleep(0)
        record_id = int(address.removeprefix(f"{HOST}/").partition(".")[0])
        if record_id not in self.pictures:
            raise fetch.FetchError("pictures.example answered HTTP 403")
        return self.pictures[record_id]


@pytest.fixture
def album(monkeypatch) -> Album:
    album = Album()
    monkeypatch.setattr(picture, "async_fetch", album.async_fetch)
    return album


@pytest.fixture
def folder(hass: HomeAssistant, tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(
        hass.config, "cache_path", lambda *path: str(tmp_path.joinpath(*path))
    )
    return tmp_path / "switchbot_art_frame"


@pytest.fixture
async def entry(hass: HomeAssistant, http, folder, core_entry, art_frame_device, album):
    """Our entry with an account, and the views registered."""
    await art_frame_device.update()
    entry = await _setup(hass, core_entry, email="a@b.c", token=TOKENS)
    _sensor_entity(hass)._account = album  # noqa: SLF001
    return entry


async def _reload(hass: HomeAssistant, entry, album) -> None:
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    _sensor_entity(hass)._account = album  # noqa: SLF001


@pytest.fixture
async def get(hass: HomeAssistant, entry, hass_client):
    """Ask for a picture as the card does; return (status, picture or message)."""

    async def get(image_id=0x19, entity_id=ENTITY_ID, token=None):
        client = await (hass_client(token) if token else hass_client())
        resp = await client.get(
            PICTURE_URL, params={"entity_id": entity_id, "image_id": image_id}
        )
        if resp.content_type == "image/jpeg":
            assert resp.headers["Cache-Control"] == "no-store"
            return resp.status, await resp.read()
        if resp.content_type == "application/json":
            return resp.status, (await resp.json())["message"]
        return resp.status, None

    return get


def _files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("*/*"))


async def test_fetched_once(get, album, folder, entry) -> None:
    assert await get() == (200, RED)
    assert await get() == (200, RED)
    assert (album.reads, len(album.downloads)) == (1, 1)
    assert _files(folder) == ["25_102_0.jpg"]
    assert (folder / entry.entry_id).is_dir()


async def test_nothing_fetched_until_asked(hass, entry, album, folder) -> None:
    await _update(hass)
    assert album.reads == 0
    assert not folder.exists()


async def test_cards_share_a_download(hass: HomeAssistant, entry, album) -> None:
    sensor = _sensor_entity(hass)
    pictures = await asyncio.gather(*(sensor.async_picture(0x19) for _ in range(3)))
    assert pictures == [RED] * 3
    assert len(album.downloads) == 1


async def test_turned_upright(get, album) -> None:
    album.records = [record(102, 0x19, angle=90)]
    status, data = await get()
    assert status == 200
    assert Image.open(io.BytesIO(data)).size == (16, 12)


async def test_turned_by_frame_size(hass, get, album, entry, folder) -> None:
    """7.3" pictures turn the other way; correcting the size replaces them."""
    image = Image.new("RGB", (12, 16), "red")
    image.paste("blue", (0, 8, 12, 16))  # the bottom half
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    album.pictures[102] = buffer.getvalue()
    album.records = [record(102, 0x19, angle=90)]

    async def left_is_blue() -> bool:
        status, data = await get()
        assert status == 200
        red, _, blue = Image.open(io.BytesIO(data)).getpixel((1, 6))
        return blue > red

    assert await left_is_blue()  # 13.3": clockwise, so the bottom goes left
    assert _files(folder) == ["25_102_90.jpg"]

    hass.config_entries.async_update_entry(entry, options={"size": "7.3"})
    await _reload(hass, entry, album)
    assert not await left_is_blue()
    assert _files(folder) == ["25_102_270.jpg"]


async def test_kept_over_a_restart(hass, get, album, entry) -> None:
    await get()
    await _reload(hass, entry, album)
    assert await get() == (200, RED)
    # The album is read to check the picture is still right; it is.
    assert (album.reads, len(album.downloads)) == (2, 1)


async def test_image_id_reused_while_stopped(hass, get, album, entry, folder) -> None:
    await get()
    album.records = [record(103, 0x19)]
    album.pictures[103] = BLUE
    await _reload(hass, entry, album)
    assert await get() == (200, BLUE)
    assert _files(folder) == ["25_103_0.jpg"]


async def test_image_id_reused_while_running(hass, get, album, frame, folder) -> None:
    await get()
    frame.image_ids.remove(0x19)
    await _update(hass)
    await hass.async_block_till_done()
    assert _files(folder) == []

    frame.image_ids.append(0x19)
    album.records = [record(103, 0x19)]
    album.pictures[103] = BLUE
    await _update(hass)
    assert await get() == (200, BLUE)


async def test_image_gone_while_stopped(hass, get, album, entry, frame, folder) -> None:
    await get(0x18)
    frame.image_ids.remove(0x18)
    await _update(hass)
    (folder / entry.entry_id / "24_101_0.jpg").write_bytes(BLUE)
    await _reload(hass, entry, album)
    await get(0x19)
    assert _files(folder) == ["25_102_0.jpg"]


async def test_saved_picture_used_while_switchbot_is_down(
    hass, get, album, entry
) -> None:
    await get()
    await _reload(hass, entry, album)
    album.error = AccountError("down")
    assert await get() == (200, RED)


async def test_waits_before_trying_again(hass, get, album, monkeypatch) -> None:
    now = 1000.0
    monkeypatch.setattr(picture.time, "monotonic", lambda: now)
    album.error = AccountError("down")
    for wait in (300, 600, 1200, 2400, 3600, 3600):
        reads = album.reads
        assert await get() == (404, "SwitchBot couldn't supply it; trying again later")
        assert album.reads == reads + 1
        now += wait - 1
        assert (await get())[0] == 404
        assert album.reads == reads + 1
        now += 1
    album.error = None
    assert await get() == (200, RED)


async def test_failed_download_hides_address(get, album, caplog) -> None:
    album.pictures.clear()
    with caplog.at_level(logging.DEBUG):
        status, message = await get()
    assert status == 404
    assert HOST not in message
    assert "HTTP 403" in caplog.text
    assert "secret" not in caplog.text


async def test_not_in_album(get, album) -> None:
    assert await get(0x10) == (404, "it isn't in the frame's SwitchBot album")
    await get(0x10)
    assert album.reads == 1
    # Other images aren't held up.
    assert await get() == (200, RED)


async def test_session_ended(hass: HomeAssistant, get, album) -> None:
    album.error = AuthError("expired")
    status, message = await get()
    assert status == 404
    assert "log in again" in message
    await get()
    assert album.reads == 1
    await hass.async_block_till_done()
    assert len(_reauth_flows(hass)) == 1


async def test_newest_synced_record_used(get, album) -> None:
    album.records = [record(104, 0x19, status=0), *album.records, record(90, 0x19)]
    assert await get() == (200, RED)


async def test_picture_that_cant_be_saved(get, monkeypatch) -> None:
    def fail(path, data):
        raise OSError("disk full")

    monkeypatch.setattr(picture, "_write", fail)
    assert await get() == (200, RED)


async def test_bad_requests(hass: HomeAssistant, get, album) -> None:
    assert (await get(0x77)) == (404, "it isn't on the frame")
    assert (await get("x"))[0] == 400
    assert (await get(entity_id="sensor.other"))[0] == 404
    _sensor_entity(hass)._account = None  # noqa: SLF001
    status, message = await get()
    assert status == 400
    assert "SwitchBot account" in message
    assert album.reads == 0


async def test_needs_read_permission(
    get, album, hass_access_token, hass_admin_user
) -> None:
    hass_admin_user.groups = []
    hass_admin_user.mock_policy({"entities": {"entity_ids": {"sensor.other": True}}})
    assert (await get(token=hass_access_token))[0] == 401
    assert album.reads == 0


async def test_read_only_user(get, hass_read_only_access_token) -> None:
    assert await get(token=hass_read_only_access_token) == (200, RED)


async def test_removing_the_entry_deletes_pictures(hass, get, entry, folder) -> None:
    await get()
    await hass.config_entries.async_remove(entry.entry_id)
    assert _files(folder) == []


async def test_signed_address_requested_as_given(monkeypatch) -> None:
    """Tidying the address would turn %2F in its query into a slash."""
    monkeypatch.setattr(fetch, "_async_is_this_machine", AsyncMock(return_value=False))
    asked = []

    class Session:
        def get(self, url, **kwargs):
            asked.append(str(url))
            raise OSError

    with pytest.raises(fetch.FetchError):
        await fetch.async_fetch(Session(), f"{HOST}/1.jpg?{QUERY}", 10, encoded=True)
    assert asked == [f"{HOST}/1.jpg?{QUERY}"]
