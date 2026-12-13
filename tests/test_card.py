"""The dashboard card is served and loaded with a content-hashed URL, and is safe to configure."""

import hashlib
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant

from custom_components.switchbot_art_frame import CARD_URL, _async_register_card
from custom_components.switchbot_art_frame.const import DOMAIN
from custom_components.switchbot_art_frame.resize import SIZES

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


def test_card_keeps_config_out_of_html() -> None:
    """Config values never go into an innerHTML template, where markup would run."""
    source = CARD.read_text(encoding="utf-8")
    templates = re.findall(r"innerHTML\s*=\s*`(.*?)`", source, re.DOTALL)
    assert templates, "no innerHTML template found"
    for template in templates:
        assert "_config" not in template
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
