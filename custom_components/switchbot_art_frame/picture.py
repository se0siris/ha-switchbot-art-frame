"""Pictures of the images on the frame, for the dashboard card.

The frame can't send its images back, so they come from its cloud album in the
SwitchBot account. They are fetched only when a card asks, and kept in Home
Assistant's cache folder (which backups leave out) until the image leaves the
frame.

SwitchBot Cloud's image entity isn't used, as it goes on showing the last
upload after the frame has switched to another stored image.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection
import logging
from pathlib import Path
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.file import WriteError, write_utf8_file
from homeassistant.util.hass_dict import HassKey

from .account import STATUS_SYNCED, AccountError, AuthError, SwitchBotAccount
from .const import DOMAIN
from .fetch import FetchError, async_fetch
from .resize import ImageFormatError, turn_upright

_LOGGER = logging.getLogger(__name__)

# SwitchBot's copies are at the frame's resolution, so well under this.
MAX_PICTURE_BYTES = 10 * 1024 * 1024

# Sizes whose pictures need turning anticlockwise by their album angle. The
# album gives 90 for these and for 13.3" frames alike, but stores them the
# opposite way round.
ANTICLOCKWISE_SIZES = {"7.3"}

# How long to leave SwitchBot alone after a failure, doubling up to the limit.
RETRY_DELAY = 5 * 60
MAX_RETRY_DELAY = 60 * 60

# Decoding takes several megabytes of memory, so it's done for one picture at a
# time, however many frames there are.
DATA_DECODING: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_decoding")


class PictureError(Exception):
    """There's no picture to show. The text is for the card."""


def cache_folder(hass: HomeAssistant, entry_id: str) -> Path:
    """Where a frame's pictures are kept."""
    return Path(hass.config.cache_path(DOMAIN, entry_id))


class FramePictures:
    """The pictures of one frame's images, as files named by image and version.

    The version is the album's own record number, as SwitchBot reuses image IDs
    (they only go up to 255), and how far the picture was turned, which changes
    if the frame's size setting is corrected. A saved picture's version is
    checked against the album once after each start, and again if the image has
    left the frame since.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        size: str,
        on_login_ended: Callable[[], None],
    ) -> None:
        self._hass = hass
        self._folder = cache_folder(hass, entry_id)
        self._anticlockwise = size in ANTICLOCKWISE_SIZES
        self._on_login_ended = on_login_ended
        self._lock = asyncio.Lock()
        # Image ID to version, for saved pictures known to be right.
        self._checked: dict[int, str] = {}
        self._login_ended = False
        self._retry_at = 0.0
        self._retry_delay = 0
        self._missing: dict[int, float] = {}  # image ID to when to look again

    async def async_get(
        self, account: SwitchBotAccount, image_id: int, image_ids: Collection[int]
    ) -> bytes:
        """Return an image's picture as a JPEG, fetching it if it isn't saved.

        `image_ids` are all the images on the frame.
        """
        async with self._lock:  # cards asking together share one download
            if (version := self._checked.get(image_id)) is not None:
                data = await self._async_run(_read, self._path(image_id, version))
                if data is not None:
                    return data
            try:
                return await self._async_fetch(account, image_id, image_ids)
            except PictureError:
                # Better than nothing, and very likely still right.
                data = await self._async_run(_read_any, self._folder, image_id)
                if data is None:
                    raise
                return data

    @callback
    def forget(self, image_ids: Collection[int]) -> None:
        """Delete the pictures of images that are no longer on the frame."""
        gone = {i: v for i, v in self._checked.items() if i not in image_ids}
        for image_id, version in gone.items():
            del self._checked[image_id]
            self._async_run(_delete, self._path(image_id, version))

    def _async_run(self, func: Callable, *args: Any) -> asyncio.Future[Any]:
        return self._hass.async_add_executor_job(func, *args)

    def _path(self, image_id: int, version: str) -> Path:
        return self._folder / f"{image_id}_{version}.jpg"

    def _turn(self, record: dict[str, Any]) -> int:
        """How far clockwise to turn a record's picture."""
        angle = record.get("angle")
        if not isinstance(angle, int):
            return 0
        return (-angle if self._anticlockwise else angle) % 360

    def _version(self, record: dict[str, Any]) -> str:
        return f"{record['id']}_{self._turn(record)}"

    async def _async_fetch(
        self, account: SwitchBotAccount, image_id: int, image_ids: Collection[int]
    ) -> bytes:
        """Read the album, check the saved pictures, and download this one."""
        now = time.monotonic()
        if self._login_ended:
            raise PictureError("SwitchBot ended the session; log in again")
        if now < self._retry_at:
            raise PictureError("SwitchBot couldn't supply it; trying again later")
        if now < self._missing.get(image_id, 0):
            raise PictureError("it isn't in the frame's SwitchBot album")
        try:
            album = _by_image_id(await account.async_list_images())
            checked = await self._async_run(
                _check_saved,
                self._folder,
                {i: self._version(record) for i, record in album.items()},
                set(image_ids),
            )
            self._checked.update(checked)
            if image_id not in album:
                self._missing[image_id] = now + RETRY_DELAY
                raise PictureError("it isn't in the frame's SwitchBot album")
            record = album[image_id]
            path = self._path(image_id, self._version(record))
            if image_id in checked:
                data = await self._async_run(_read, path)
                if data is not None:
                    return data
            data = await self._async_download(record)
        except AuthError as err:
            # Until the user logs in again, which reloads the entry.
            self._login_ended = True
            self._on_login_ended()
            raise PictureError("SwitchBot ended the session; log in again") from err
        except (AccountError, FetchError, ImageFormatError) as err:
            self._retry_delay = min(
                self._retry_delay * 2 or RETRY_DELAY, MAX_RETRY_DELAY
            )
            self._retry_at = now + self._retry_delay
            _LOGGER.debug("Couldn't get the picture of image %s: %s", image_id, err)
            raise PictureError(
                "SwitchBot couldn't supply it; trying again later"
            ) from err
        self._retry_delay = 0
        self._missing.pop(image_id, None)
        try:
            await self._async_run(_write, path, data)
        except (OSError, WriteError) as err:
            _LOGGER.warning("Couldn't save the picture of an image: %s", err)
        else:
            self._checked[image_id] = self._version(record)
        return data

    async def _async_download(self, record: dict[str, Any]) -> bytes:
        url = record.get("mainImageUrl")
        if not isinstance(url, str) or not url:
            raise FetchError("The album has no address for the picture")
        raw = await async_fetch(
            async_get_clientsession(self._hass), url, MAX_PICTURE_BYTES, encoded=True
        )
        async with self._hass.data.setdefault(DATA_DECODING, asyncio.Lock()):
            return await self._async_run(turn_upright, raw, self._turn(record))


def _by_image_id(album: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The album's records (newest first) by image ID.

    If records share an ID, the newest one that the frame has downloaded.
    """
    records: dict[int, dict[str, Any]] = {}
    for record in album:
        image_id = record.get("imageIndex")
        if not isinstance(image_id, int) or not isinstance(record.get("id"), int):
            continue
        known = records.get(image_id)
        if known is None or (
            known.get("status") != STATUS_SYNCED
            and record.get("status") == STATUS_SYNCED
        ):
            records[image_id] = record
    return records


# The rest use the disk, so run in the executor.


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _read_any(folder: Path, image_id: int) -> bytes | None:
    """The saved picture of an image, whichever version it is."""
    for path in folder.glob(f"{image_id}_*.jpg"):
        return _read(path)
    return None


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as err:
        _LOGGER.debug("Couldn't delete a saved picture: %s", err)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_utf8_file(str(path), data, mode="wb")


def _check_saved(
    folder: Path, album: dict[int, str], image_ids: set[int]
) -> dict[int, str]:
    """Delete outdated pictures; return the ones that match the album.

    One whose image is on the frame but not in the album is left: nothing says
    it's wrong.
    """
    matching: dict[int, str] = {}
    for path in folder.glob("*_*.jpg"):
        name, _, version = path.stem.partition("_")
        try:
            image_id = int(name)
        except ValueError:
            continue
        if image_id not in image_ids or album.get(image_id, version) != version:
            _delete(path)
        elif image_id in album:
            matching[image_id] = version
    return matching
