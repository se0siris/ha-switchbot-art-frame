"""Actions for SwitchBot Art Frame Tools."""

import probatio as vol

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.helpers import config_validation as cv, service
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.selector import MediaSelector

from .const import (
    ATTR_BACKGROUND,
    ATTR_FIT,
    ATTR_IMAGE,
    ATTR_IMAGE_DATA,
    ATTR_IMAGE_ID,
    ATTR_IMAGE_PATH,
    ATTR_IMAGE_URL,
    ATTR_MAKE_ROOM,
    ATTR_MEDIA,
    ATTR_ORIENTATION,
    ATTR_SHOW,
    ATTR_SIZE,
    DOMAIN,
    IMAGE_KEYWORDS,
    SERVICE_DELETE_IMAGE,
    SERVICE_DOWNLOAD_IMAGE,
    SERVICE_SHOW_IMAGE,
    SERVICE_UPLOAD_IMAGE,
)
from .resize import BACKGROUNDS, FITS, ORIENTATIONS, SIZES

IMAGE_ID_SCHEMA = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
IMAGE_SCHEMA = vol.Any(vol.In(IMAGE_KEYWORDS), IMAGE_ID_SCHEMA)
BACKGROUND_SCHEMA = vol.Any(
    vol.In(BACKGROUNDS), vol.All(cv.string, vol.Match(r"#[0-9a-fA-F]{6}\Z"))
)


async def _async_show_image(entity: Entity, call: ServiceCall) -> ServiceResponse:
    """Call the sensor's show_image with the call's own context.

    The entity's stored context can't be used: a later call waiting its turn
    replaces it, and it decides which user's permissions are checked.
    """
    return await entity.async_show_image(
        **service.remove_entity_service_fields(call), context=call.context
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_DELETE_IMAGE,
        entity_domain=SENSOR_DOMAIN,
        schema={vol.Required(ATTR_IMAGE): IMAGE_SCHEMA},
        func="async_delete_image",
        supports_response=SupportsResponse.OPTIONAL,
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_DOWNLOAD_IMAGE,
        entity_domain=SENSOR_DOMAIN,
        schema={
            vol.Required(ATTR_IMAGE_ID): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=255)
            ),
            vol.Optional(ATTR_SHOW, default=True): cv.boolean,
        },
        func="async_download_image",
        supports_response=SupportsResponse.OPTIONAL,
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_UPLOAD_IMAGE,
        entity_domain=SENSOR_DOMAIN,
        schema={vol.Required(ATTR_IMAGE_URL): cv.url},
        func="async_upload_image",
        supports_response=SupportsResponse.ONLY,
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SHOW_IMAGE,
        entity_domain=SENSOR_DOMAIN,
        schema={
            vol.Exclusive(ATTR_IMAGE_URL, "image"): cv.url,
            vol.Exclusive(ATTR_IMAGE_PATH, "image"): cv.string,
            vol.Exclusive(ATTR_IMAGE_DATA, "image"): cv.string,
            vol.Exclusive(ATTR_MEDIA, "image"): MediaSelector({"accept": ["image/*"]}),
            vol.Optional(ATTR_FIT): vol.In(FITS),
            # YAML reads `size: 13.3` as a number.
            vol.Optional(ATTR_SIZE): vol.All(vol.Coerce(str), vol.In(tuple(SIZES))),
            vol.Optional(ATTR_ORIENTATION): vol.In(ORIENTATIONS),
            vol.Optional(ATTR_BACKGROUND): BACKGROUND_SCHEMA,
            vol.Optional(ATTR_MAKE_ROOM, default=True): cv.boolean,
            vol.Optional(ATTR_SHOW, default=True): cv.boolean,
        },
        func=_async_show_image,
        supports_response=SupportsResponse.OPTIONAL,
    )
