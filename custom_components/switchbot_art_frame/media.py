"""Reading an image chosen in Home Assistant's media browser."""

from __future__ import annotations

from pathlib import Path

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)

# Media IDs of these are an entity ID after the prefix.
SNAPSHOT_DOMAINS = ("camera", "image")


async def async_read_media(
    hass: HomeAssistant, media_content_id: str, context: Context | None, max_bytes: int
) -> bytes | str:
    """Return the image, or the web address to fetch it from."""
    for domain in SNAPSHOT_DOMAINS:
        prefix = f"media-source://{domain}/"
        if media_content_id.startswith(prefix):
            return await _async_snapshot(
                hass, domain, media_content_id.removeprefix(prefix), context
            )

    # Imported when needed, as the integration works without it.
    from homeassistant.components import media_source  # noqa: PLC0415

    if not media_source.is_media_source_id(media_content_id):
        raise ServiceValidationError("media must be an item from the media browser")
    item = await media_source.async_resolve_media(hass, media_content_id, None)
    if item.path is not None:
        return await hass.async_add_executor_job(read_file, item.path, max_bytes)
    if item.url.startswith(("http://", "https://")):
        return item.url
    # A path on Home Assistant itself, which needs a signed request to it.
    raise ServiceValidationError(
        "Images from this media source aren't supported; copy the image to a "
        "media folder first"
    )


async def _async_snapshot(
    hass: HomeAssistant, domain: str, entity_id: str, context: Context | None
) -> bytes:
    """A camera or image entity's current picture.

    Resolving these as media gives a video stream instead.
    """
    # The helpers below don't check who is asking.
    if context is not None and context.user_id:
        user = await hass.auth.async_get_user(context.user_id)
        if user is None:
            raise UnknownUser(context=context, entity_id=entity_id)
        if not user.permissions.check_entity(entity_id, POLICY_READ):
            raise Unauthorized(
                context=context, entity_id=entity_id, permission=POLICY_READ
            )
    if domain not in hass.config.components:
        raise HomeAssistantError(f"{entity_id} not found")
    if domain == "camera":
        from homeassistant.components.camera import async_get_image  # noqa: PLC0415
    else:
        from homeassistant.components.image import async_get_image  # noqa: PLC0415
    return (await async_get_image(hass, entity_id)).content


def read_file(path: Path, max_bytes: int) -> bytes:
    """Read an image file, if it isn't too large (blocking)."""
    try:
        with path.open("rb") as file:
            raw = file.read(max_bytes + 1)
    except OSError as err:
        raise ServiceValidationError(f"Can't read {path}: {err}") from err
    if len(raw) > max_bytes:
        raise ServiceValidationError(
            f"{path} is too large (the limit is {max_bytes // 1024 // 1024} MB)"
        )
    return raw
