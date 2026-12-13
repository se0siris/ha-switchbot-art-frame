"""The dashboard card is served and loaded with a content-hashed URL, and is safe to configure."""

import hashlib
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant

from custom_components.switchbot_art_frame import CARD_URL, _async_register_card
from custom_components.switchbot_art_frame.const import DOMAIN
from custom_components.switchbot_art_frame.resize import SIZES
from custom_components.switchbot_art_frame.upload import PICTURE_URL

from .test_integration import ENTITY_ID, setup_entry  # noqa: F401

CARD = (
    Path(__file__).parents[1]
    / "custom_components/switchbot_art_frame/frontend/art-frame-card.js"
)


async def test_card_registered_with_content_hash(hass: HomeAssistant) -> None:
    hass.config.components.update({"http", "frontend"})
    hass.http = MagicMock(async_register_static_paths=AsyncMock())
    with patch("homeassistant.components.frontend.add_extra_js_url") as add:
        await _async_register_card(hass)

    (config,) = hass.http.async_register_static_paths.call_args.args[0]
    assert config.url_path == CARD_URL
    assert Path(config.path) == CARD
    digest = hashlib.sha256(CARD.read_bytes()).hexdigest()[:12]
    add.assert_called_once_with(hass, f"{CARD_URL}?v={digest}")


def test_card_only_parses_its_own_constants_as_html() -> None:
    """Nothing from outside the card is parsed as HTML, where markup would run.

    HTML is set in two places, both from constants. Set any other text with
    textContent instead of adding a third.
    """
    source = CARD.read_text(encoding="utf-8")
    html_apis = (
        r"innerHTML|outerHTML|insertAdjacentHTML|setHTML|srcdoc"
        r"|createContextualFragment|DOMParser|document\.write"
    )
    assert re.findall(html_apis, source) == ["innerHTML", "innerHTML"]

    # The card's layout: a template with nothing but HINT put into it.
    layout = re.search(r"this\._root\.innerHTML = `(.*?)`;", source, re.DOTALL)
    assert layout
    assert re.findall(r"\$\{(.*?)\}", layout[1]) == ["HINT"]
    # HINT itself: a plain string.
    assert "this._els.pick.innerHTML = HINT;" in source
    assert re.search(r"^const HINT =\s+'[^']*';$", source, re.MULTILINE)

    assert '$(".title").textContent = this._config.title' in source


def test_card_sizes_match_the_action() -> None:
    source = CARD.read_text(encoding="utf-8")
    sizes = re.findall(r'"([\d.]+)": \[(\d+), (\d+)\]', source)
    assert {size: (int(w), int(h)) for size, w, h in sizes} == SIZES


def test_card_has_preview_and_visual_editor() -> None:
    source = CARD.read_text(encoding="utf-8")
    assert "preview: true" in source
    assert "static getConfigForm()" in source
    assert "getEntitySuggestion:" in source
    assert f'const PICTURE_URL = "{PICTURE_URL}";' in source
    assert f'const INTEGRATION = "{DOMAIN}";' in source


async def test_card_reads_the_sensors_attributes(
    hass: HomeAssistant,
    setup_entry,  # noqa: F811
) -> None:
    """The card takes the frame's size and orientation from these."""
    source = CARD.read_text(encoding="utf-8")
    attributes = hass.states.get(ENTITY_ID).attributes
    for name in ("frame_size", "orientation"):
        assert f"frame.{name}" in source
        assert name in attributes


async def test_card_skipped_without_frontend(hass: HomeAssistant) -> None:
    with patch("homeassistant.components.frontend.add_extra_js_url") as add:
        await _async_register_card(hass)
    add.assert_not_called()
