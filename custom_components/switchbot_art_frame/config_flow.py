"""Config flow: pick an Art Frame already set up in SwitchBot Bluetooth, and
optionally a SwitchBot account for uploading images without the app. The frame's
size and orientation are options, so they can be changed later."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .account import AccountError, AuthError, SwitchBotAccount
from .const import (
    CONF_ORIENTATION,
    CONF_SIZE,
    CONF_SWITCHBOT_ENTRY_ID,
    DOMAIN,
    SWITCHBOT_ART_FRAME,
    SWITCHBOT_DOMAIN,
    SWITCHBOT_SENSOR_TYPE,
)
from .resize import DEFAULT_SIZE, ORIENTATIONS, PORTRAIT, SIZES

FRAME_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SIZE, default=DEFAULT_SIZE): SelectSelector(
            SelectSelectorConfig(
                # Labelled here, as translation keys can't contain a full stop.
                options=[
                    SelectOptionDict(value=size, label=f'{size}" ({short}×{long})')
                    for size, (long, short) in SIZES.items()
                ]
            )
        ),
        vol.Required(CONF_ORIENTATION, default=PORTRAIT): SelectSelector(
            SelectSelectorConfig(
                options=list(ORIENTATIONS), translation_key="orientation"
            )
        ),
    }
)

ACCOUNT_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_EMAIL, default=""): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL)
        ),
        vol.Optional(CONF_PASSWORD, default=""): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)

REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


class ArtFrameToolsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise."""
        self._core_id: str | None = None
        self._frame_options: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ArtFrameToolsOptionsFlow:
        """Change the frame's size and orientation."""
        return ArtFrameToolsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose which Art Frame to manage."""
        frames = {
            core.entry_id: core.title
            for core in self.hass.config_entries.async_entries(SWITCHBOT_DOMAIN)
            if core.data.get(SWITCHBOT_SENSOR_TYPE) == SWITCHBOT_ART_FRAME
        }
        if not frames:
            return self.async_abort(reason="no_art_frames")

        configured = {
            entry.data[CONF_SWITCHBOT_ENTRY_ID]
            for entry in self._async_current_entries()
        }
        available = {k: v for k, v in frames.items() if k not in configured}
        if not available:
            return self.async_abort(reason="already_configured")

        if user_input is not None:
            self._core_id = user_input[CONF_SWITCHBOT_ENTRY_ID]
            core = self.hass.config_entries.async_get_known_entry(self._core_id)
            await self.async_set_unique_id(core.unique_id or self._core_id)
            self._abort_if_unique_id_configured()
            return await self.async_step_frame()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_SWITCHBOT_ENTRY_ID): vol.In(available)}
            ),
        )

    async def async_step_frame(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the frame's size and orientation, which it doesn't report."""
        if user_input is not None:
            self._frame_options = user_input
            return await self.async_step_account()
        return self.async_show_form(step_id="frame", data_schema=FRAME_SCHEMA)

    async def _async_login(
        self, core_id: str, user_input: dict[str, Any]
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Log in; return form errors and the entry's account data.

        Both are empty if the account was left blank.
        """
        email = user_input.get(CONF_EMAIL, "").strip()
        password = user_input.get(CONF_PASSWORD, "")
        if not email and not password:
            return {}, {}
        if not email or not password:
            return {"base": "account_incomplete"}, {}
        core = self.hass.config_entries.async_get_known_entry(core_id)
        account = SwitchBotAccount(
            async_get_clientsession(self.hass), core.data.get("address", "")
        )
        try:
            await account.async_login(email, password)
        except AuthError:
            return {"base": "invalid_auth"}, {}
        except AccountError:
            return {"base": "frame_not_in_account"}, {}
        # The password isn't stored: the refresh token keeps the session going.
        return {}, {CONF_EMAIL: email, CONF_TOKEN: account.tokens}

    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optionally add a SwitchBot account."""
        assert self._core_id is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, account = await self._async_login(self._core_id, user_input)
            if not errors:
                core = self.hass.config_entries.async_get_known_entry(self._core_id)
                return self.async_create_entry(
                    title=core.title,
                    data={CONF_SWITCHBOT_ENTRY_ID: self._core_id, **account},
                    options=self._frame_options,
                )
        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(
                ACCOUNT_SCHEMA, user_input or {}
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add, change or remove the SwitchBot account."""
        entry = self._get_reconfigure_entry()
        core_id = entry.data[CONF_SWITCHBOT_ENTRY_ID]
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, account = await self._async_login(core_id, user_input)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data={CONF_SWITCHBOT_ENTRY_ID: core_id, **account}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                ACCOUNT_SCHEMA,
                user_input or {CONF_EMAIL: entry.data.get(CONF_EMAIL, "")},
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """SwitchBot no longer accepts the stored session."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        entry = self._get_reauth_entry()
        email = entry.data.get(CONF_EMAIL, "")
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, account = await self._async_login(
                entry.data[CONF_SWITCHBOT_ENTRY_ID],
                {CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]},
            )
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=account)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"email": email},
            errors=errors,
        )


class ArtFrameToolsOptionsFlow(OptionsFlowWithReload):
    """Change the frame's size and orientation."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the same form as setup, with the current settings."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                FRAME_SCHEMA, self.config_entry.options
            ),
        )
