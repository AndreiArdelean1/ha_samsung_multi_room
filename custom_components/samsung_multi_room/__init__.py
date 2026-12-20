"""The Samsung Multi Room integration: one config entry per speaker."""

from __future__ import annotations

import probatio
from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import SamsungMultiRoomApi
from .const import ATTR_MINUTES, DOMAIN, SERVICE_CLEAR_SLEEP_TIMER, SERVICE_SET_SLEEP_TIMER
from .coordinator import SamsungMultiRoomCoordinator

PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER, Platform.SENSOR]

# Speakers are set up from the UI; the old YAML lives under media_player:.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type SamsungMultiRoomConfigEntry = ConfigEntry[SamsungMultiRoomCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SLEEP_TIMER,
        entity_domain=MEDIA_PLAYER_DOMAIN,
        schema={probatio.Required(ATTR_MINUTES): probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=1440))},
        func="async_set_sleep_timer",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_CLEAR_SLEEP_TIMER,
        entity_domain=MEDIA_PLAYER_DOMAIN,
        schema=None,
        func="async_clear_sleep_timer",
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SamsungMultiRoomConfigEntry) -> bool:
    """Set up a speaker."""
    api = SamsungMultiRoomApi(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = SamsungMultiRoomCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SamsungMultiRoomConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
