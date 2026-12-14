"""The dashboard card is served and loaded with a content-hashed URL, and is safe to configure."""

import hashlib
import json
import math
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock, patch

import voluptuous as vol

from homeassistant.core import HomeAssistant

from custom_components.switchbot_art_frame import CARD_URL, _async_register_card
from custom_components.switchbot_art_frame.art_frame import DOWNLOAD_TIMEOUT
from custom_components.switchbot_art_frame.const import DOMAIN
from custom_components.switchbot_art_frame.resize import BACKGROUNDS, SIZES
from custom_components.switchbot_art_frame.services import BACKGROUND_SCHEMA
from custom_components.switchbot_art_frame.upload import PICTURE_URL
from custom_components.switchbot_art_frame.workflow import LIST_TIMEOUT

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
    assert config.cache_headers is True  # safe, as the URL changes with the file
    digest = hashlib.sha256(CARD.read_bytes()).hexdigest()[:12]
    add.assert_called_once_with(hass, f"{CARD_URL}?v={digest}")


def test_card_only_parses_its_own_constants_as_html() -> None:
    """Nothing from outside the card is parsed as HTML, where markup would run.

    HTML is set in one place, from a constant. Set any other text with
    textContent instead of adding a second.
    """
    source = CARD.read_text(encoding="utf-8")
    html_apis = (
        r"innerHTML|outerHTML|insertAdjacentHTML|setHTML|srcdoc"
        r"|createContextualFragment|DOMParser|document\.write"
    )
    assert re.findall(html_apis, source) == ["innerHTML"]

    # The card's layout: a template with nothing put into it.
    layout = re.search(r"this\._root\.innerHTML = `(.*?)`;", source, re.DOTALL)
    assert layout
    assert "${" not in layout[1]

    assert '$(".title").textContent = this._config.title' in source


def test_card_sizes_match_the_action() -> None:
    source = CARD.read_text(encoding="utf-8")
    sizes = re.findall(r'"([\d.]+)": \[(\d+), (\d+)\]', source)
    assert {size: (int(w), int(h)) for size, w, h in sizes} == SIZES


def test_card_knows_every_frames_real_size() -> None:
    """The Framed style's picture and borders fit inside the frame, at every size."""
    source = CARD.read_text(encoding="utf-8")
    mounts = re.findall(
        r'"([\d.]+)": \{ outside: \[(\d+), (\d+)\], border: ([\d.]+) \}', source
    )
    assert {size for size, *_ in mounts} == set(SIZES)
    for size, *sides, border in mounts:
        cm = float(size) * 2.54 / math.hypot(*SIZES[size])  # per pixel
        for outside, pixels in zip(sides, SIZES[size], strict=True):
            assert pixels * cm + 2 * float(border) < float(outside)


def test_card_styles() -> None:
    """Each style can be chosen in the visual editor and has CSS of its own."""
    source = CARD.read_text(encoding="utf-8")
    names = re.search(r"^const STYLES = (\[.*\]);$", source, re.MULTILINE)
    assert names
    styles = json.loads(names[1])
    assert 'const DEFAULT_STYLE = "framed";' in source
    assert "framed" in styles
    for style in styles:
        assert f'{{ value: "{style}", label:' in source
        assert f'[data-style="{style}"]' in source


def test_card_backgrounds_match_the_action() -> None:
    source = CARD.read_text(encoding="utf-8")
    names = re.search(r"^const BACKGROUNDS = (\[.*\]);$", source, re.MULTILINE)
    assert names
    assert tuple(json.loads(names[1])) == BACKGROUNDS
    for name in BACKGROUNDS:
        assert f'{{ value: "{name}", label:' in source  # in the visual editor
        assert f'data-background="{name}"' in source  # on the card

    colour = re.search(r"^const COLOUR = /\^(.*)\$/;$", source, re.MULTILINE)
    assert colour
    for value in ("#0a1a2f", "#FFFFFF", "#fff", "0a1a2f", "#0a1a2f0", "red"):
        try:
            BACKGROUND_SCHEMA(value)
            accepted = True
        except vol.Invalid:
            accepted = False
        assert bool(re.fullmatch(colour[1], value)) == accepted


def test_card_countdown_matches_the_limits() -> None:
    source = CARD.read_text(encoding="utf-8")
    assert f"const SEND_TIMEOUT = {LIST_TIMEOUT + DOWNLOAD_TIMEOUT:.0f};" in source


def test_card_has_preview_and_visual_editor() -> None:
    source = CARD.read_text(encoding="utf-8")
    assert "preview: true" in source
    assert "static getConfigForm()" in source
    assert "getEntitySuggestion:" in source
    assert "getGridOptions()" in source  # the Layout tab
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
