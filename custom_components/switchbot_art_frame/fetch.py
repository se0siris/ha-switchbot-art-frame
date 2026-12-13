"""Fetching an image from a web address, for resizing.

Anyone who may call show_image chooses the address, so this limits what that
can be used for: http and https only, never the Home Assistant machine itself
(services there may trust local connections), with limits on time, redirects
and size. Why a fetch failed (FetchError's text) is for the debug log, not the
caller: the difference between "refused" and "not found" would tell them about
the network.
"""

from __future__ import annotations

from ipaddress import ip_address

import aiohttp
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=30)
MAX_REDIRECTS = 5


class FetchError(Exception):
    """The image couldn't be fetched."""


class AddressNotAllowedError(FetchError):
    """The address is one this won't fetch from. The caller may be told so."""


async def async_fetch(
    session: aiohttp.ClientSession, address: str, max_bytes: int, encoded: bool = False
) -> bytes:
    """Return what's at a web address.

    With `encoded`, the address is requested exactly as given. Otherwise it is
    tidied first, which can change the query of a signed address.

    `session` must be Home Assistant's shared session: it refuses redirects
    from elsewhere to the Home Assistant machine, so only the first address is
    checked here.
    """
    try:
        url = URL(address, encoded=encoded)
    except ValueError as err:
        raise AddressNotAllowedError("The image's web address isn't valid") from err
    if url.scheme not in ("http", "https") or not url.host:
        raise AddressNotAllowedError("The image's web address must be http or https")
    try:
        if await _async_is_this_machine(session, url.host):
            raise AddressNotAllowedError(
                "The image's web address is the Home Assistant machine itself; "
                "use image_path or media for an image stored there"
            )
        async with session.get(
            url, timeout=TIMEOUT, max_redirects=MAX_REDIRECTS
        ) as response:
            if response.status != 200:
                raise FetchError(f"{url.host} answered HTTP {response.status}")
            data = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                data += chunk
                if len(data) > max_bytes:
                    raise FetchError(f"{url.host} sent more than {max_bytes} bytes")
            return bytes(data)
    except (aiohttp.ClientError, OSError, ValueError) as err:  # incl. timeouts
        # Not the error's text: it can include the URL, and any password in it.
        raise FetchError(f"{url.host}: {type(err).__name__}") from None


async def _async_is_this_machine(session: aiohttp.ClientSession, host: str) -> bool:
    """Whether a host is, or resolves to, a loopback or unspecified address."""
    name = host.rstrip(".").lower()
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        addresses = [ip_address(host)]
    except ValueError:
        addresses = await _async_resolve(session, host)
    return any(ip.is_loopback or ip.is_unspecified for ip in addresses)


async def _async_resolve(session: aiohttp.ClientSession, host: str) -> list:
    """Resolve a name as the session itself will (the connector caches it)."""
    results = await session.connector.async_resolve_host(host)
    return [ip_address(result["host"].partition("%")[0]) for result in results]
