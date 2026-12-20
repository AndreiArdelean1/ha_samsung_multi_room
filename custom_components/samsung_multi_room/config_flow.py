"""Config flow for Samsung Multi Room: one entry per speaker."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .api import SamsungMultiRoomApi, SamsungMultiRoomError, SpeakerInfo
from .const import (
    _LOGGER,
    ALL_SOURCES,
    CONF_MAX_VOLUME,
    CONF_MODEL,
    CONF_POWER_OPTIONS,
    CONF_SOURCES,
    CONF_VOLUME_STEPS,
    CONF_WOOFER,
    DEFAULT_MAX_VOLUME,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_POWER_OPTIONS,
    DEFAULT_SOURCES,
    DOMAIN,
    MAX_MAX_VOLUME,
    MIN_MAX_VOLUME,
)

CONNECTION_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
    }
)

DEFAULT_OPTIONS = {
    CONF_MAX_VOLUME: DEFAULT_MAX_VOLUME,
    CONF_POWER_OPTIONS: DEFAULT_POWER_OPTIONS,
    CONF_SOURCES: DEFAULT_SOURCES,
}


def _speaker_data(info: SpeakerInfo) -> dict[str, Any]:
    """What the entry keeps about the speaker's model."""
    features = info.features
    return {
        CONF_MODEL: info.model,
        CONF_VOLUME_STEPS: features.volume_steps if features else None,
        CONF_WOOFER: features.woofer if features else None,
    }


def _default_options(info: SpeakerInfo) -> dict[str, Any]:
    """Options for a new speaker: its own sources, and a maximum volume within its scale."""
    features = info.features
    steps = features.volume_steps if features else None
    return {
        CONF_MAX_VOLUME: min(DEFAULT_MAX_VOLUME, steps) if steps else DEFAULT_MAX_VOLUME,
        CONF_POWER_OPTIONS: DEFAULT_POWER_OPTIONS,
        CONF_SOURCES: (features.sources if features else None) or DEFAULT_SOURCES,
    }


async def _async_get_info(hass: HomeAssistant, host: str, port: int) -> SpeakerInfo:
    return await SamsungMultiRoomApi(async_get_clientsession(hass), host, port).async_get_info()


def _unique_id(info: SpeakerInfo, host: str) -> str:
    """The speaker's MAC address, or its host for a speaker that doesn't report one."""
    return format_mac(info.mac) if info.mac else host


def _is_mac(unique_id: str | None) -> bool:
    return unique_id is not None and ":" in unique_id


class SamsungMultiRoomConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a speaker."""

    VERSION = 1

    async def _async_connect(self, user_input: dict[str, Any]) -> tuple[dict[str, str], SpeakerInfo | None]:
        try:
            info = await _async_get_info(self.hass, user_input[CONF_HOST], user_input[CONF_PORT])
        except SamsungMultiRoomError as err:
            _LOGGER.debug("Can't reach the speaker: %s", err)
            return {"base": "cannot_connect"}, None
        except Exception:
            _LOGGER.exception("Unexpected error while connecting to the speaker")
            return {"base": "unknown"}, None
        return {}, info

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            errors, info = await self._async_connect(user_input)
            if info is not None:
                await self.async_set_unique_id(_unique_id(info, user_input[CONF_HOST]))
                self._abort_if_unique_id_configured(updates=user_input)
                return self.async_create_entry(
                    title=info.name or DEFAULT_NAME,
                    data={**user_input, **_speaker_data(info)},
                    options=_default_options(info),
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(CONNECTION_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Import a speaker from configuration.yaml."""
        connection = {CONF_HOST: import_data[CONF_HOST], CONF_PORT: import_data.get(CONF_PORT, DEFAULT_PORT)}
        self._async_abort_entries_match({CONF_HOST: connection[CONF_HOST]})
        errors, info = await self._async_connect(connection)
        if info is None:
            return self.async_abort(reason=errors["base"])
        await self.async_set_unique_id(_unique_id(info, connection[CONF_HOST]))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            # The YAML name keeps the entity id the YAML platform gave the speaker.
            title=import_data.get(CONF_NAME) or info.name or DEFAULT_NAME,
            data={**connection, **_speaker_data(info)},
            options={
                **_default_options(info),
                CONF_MAX_VOLUME: import_data.get(CONF_MAX_VOLUME, DEFAULT_MAX_VOLUME),
                CONF_POWER_OPTIONS: import_data.get(CONF_POWER_OPTIONS, DEFAULT_POWER_OPTIONS),
            },
        )

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """Follow a set-up speaker to its new address when DHCP gives it one."""
        await self.async_set_unique_id(format_mac(discovery_info.macaddress))
        self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.ip})
        # The manifest only matches speakers that are set up already.
        return self.async_abort(reason="not_supported")

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the speaker's address."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            errors, info = await self._async_connect(user_input)
            if info is not None:
                if _is_mac(entry.unique_id):
                    await self.async_set_unique_id(_unique_id(info, user_input[CONF_HOST]))
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                # A speaker added without a MAC address keeps its first host as
                # unique id: the entity and device ids come from it.
                return self.async_update_reload_and_abort(entry, data_updates={**user_input, **_speaker_data(info)})

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(CONNECTION_SCHEMA, user_input or entry.data),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return SamsungMultiRoomOptionsFlow()


class SamsungMultiRoomOptionsFlow(OptionsFlowWithReload):
    """Options: volume scale, power commands and sources. Saving them reloads the entry."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = {**user_input, CONF_MAX_VOLUME: int(user_input[CONF_MAX_VOLUME])}
            if not user_input[CONF_SOURCES]:
                errors[CONF_SOURCES] = "no_sources"
            else:
                return self.async_create_entry(data=user_input)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_MAX_VOLUME): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_MAX_VOLUME,
                        max=self.config_entry.data.get(CONF_VOLUME_STEPS) or MAX_MAX_VOLUME,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(CONF_POWER_OPTIONS): bool,
                probatio.Required(CONF_SOURCES): SelectSelector(
                    SelectSelectorConfig(options=ALL_SOURCES, multiple=True, translation_key=CONF_SOURCES)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or {**DEFAULT_OPTIONS, **self.config_entry.options}
            ),
            errors=errors,
        )
