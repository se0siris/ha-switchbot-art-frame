"""Fetching images from web addresses."""

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.switchbot_art_frame import fetch
from custom_components.switchbot_art_frame.fetch import (
    AddressNotAllowedError,
    FetchError,
    async_fetch,
)

URL = "http://camera.example/snap.jpg"


@pytest.fixture
def addresses(monkeypatch) -> dict[str, str]:
    """What names resolve to; anything else gets an ordinary local address."""
    names: dict[str, str] = {}

    async def resolve(session, host):
        return [fetch.ip_address(names.get(host, "192.0.2.1"))]

    monkeypatch.setattr(fetch, "_async_resolve", resolve)
    return names


async def test_fetch(hass: HomeAssistant, aioclient_mock, addresses) -> None:
    aioclient_mock.get(URL, content=b"image")
    assert await async_fetch(async_get_clientsession(hass), URL, 5) == b"image"


@pytest.mark.parametrize(
    "reply",
    [
        {"status": 404},
        {"content": b"123456"},  # over the limit
        {"exc": TimeoutError()},
        {"exc": aiohttp.ClientConnectionError("http://user:secret@camera.example")},
    ],
)
async def test_failures(hass: HomeAssistant, aioclient_mock, addresses, reply) -> None:
    aioclient_mock.get(URL, **reply)
    with pytest.raises(FetchError) as err:
        await async_fetch(async_get_clientsession(hass), URL, 5)
    assert not isinstance(err.value, AddressNotAllowedError)
    assert "secret" not in str(err.value)


@pytest.mark.parametrize(
    "address",
    [
        "http://localhost:8123/a.jpg",
        "http://LOCALHOST./a.jpg",
        "http://x.localhost/a.jpg",
        "http://127.0.0.1/a.jpg",
        "http://127.8.8.8/a.jpg",
        "http://0.0.0.0/a.jpg",
        "http://[::1]/a.jpg",
        "http://[::ffff:127.0.0.1]/a.jpg",
        "http://sneaky.example/a.jpg",
        "ftp://example.com/a.jpg",
        "file:///etc/passwd",
        "http://[bad/a.jpg",
    ],
)
async def test_addresses_not_allowed(
    hass: HomeAssistant, aioclient_mock, addresses, address
) -> None:
    addresses["sneaky.example"] = "127.0.0.1"
    with pytest.raises(AddressNotAllowedError):
        await async_fetch(async_get_clientsession(hass), address, 5)
    assert aioclient_mock.call_count == 0


async def test_resolves_with_the_session(hass: HomeAssistant, monkeypatch) -> None:
    """Against the real shared session, whose connector does the lookup."""
    session = async_get_clientsession(hass)

    async def resolve_host(host, port, traces=None):
        return [{"host": "fe80::1%eth0"}, {"host": "127.0.0.1"}]

    monkeypatch.setattr(session.connector, "_resolve_host", resolve_host)
    with pytest.raises(AddressNotAllowedError):
        await async_fetch(session, URL, 5)
