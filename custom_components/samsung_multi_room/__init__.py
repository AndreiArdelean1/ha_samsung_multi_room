"""The Samsung Multi Room integration: one config entry per speaker."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SamsungMultiRoomApi
from .coordinator import SamsungMultiRoomCoordinator

PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER]

type SamsungMultiRoomConfigEntry = ConfigEntry[SamsungMultiRoomCoordinator]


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
