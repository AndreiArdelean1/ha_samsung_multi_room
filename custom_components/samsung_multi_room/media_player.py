"""The speaker as a media player."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import probatio
from homeassistant.components.media_player import (
    PLATFORM_SCHEMA as MEDIA_PLAYER_PLATFORM_SCHEMA,
)
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback, AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SamsungMultiRoomConfigEntry
from .api import SamsungMultiRoomError
from .const import (
    CONF_MAX_VOLUME,
    CONF_MODEL,
    CONF_POWER_OPTIONS,
    CONF_SOURCES,
    DEFAULT_MAX_VOLUME,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_POWER_OPTIONS,
    DEFAULT_SOURCES,
    DOMAIN,
    MAX_MAX_VOLUME,
    MIN_MAX_VOLUME,
)
from .coordinator import SamsungMultiRoomCoordinator

# The YAML configuration of version 1, still read once to import it.
PLATFORM_SCHEMA = MEDIA_PLAYER_PLATFORM_SCHEMA.extend(
    {
        probatio.Required(CONF_HOST): cv.string,
        probatio.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        probatio.Optional(CONF_PORT, default=DEFAULT_PORT): cv.port,
        probatio.Optional(CONF_MAX_VOLUME, default=DEFAULT_MAX_VOLUME): probatio.All(
            probatio.Coerce(int), probatio.Range(min=MIN_MAX_VOLUME, max=MAX_MAX_VOLUME)
        ),
        probatio.Optional(CONF_POWER_OPTIONS, default=DEFAULT_POWER_OPTIONS): cv.boolean,
    }
)

# The coordinator does the polling, and commands may run side by side.
PARALLEL_UPDATES = 0

BASE_FEATURES = (
    MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.SELECT_SOURCE
)
POWER_FEATURES = MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import a speaker set up in configuration.yaml into a config entry."""
    import_data = {key: config[key] for key in (CONF_HOST, CONF_NAME, CONF_PORT, CONF_MAX_VOLUME, CONF_POWER_OPTIONS)}
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_IMPORT}, data=import_data)
    if result["type"] is FlowResultType.ABORT and result["reason"] != "already_configured":
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"deprecated_yaml_import_issue_{result['reason']}",
            is_fixable=False,
            issue_domain=DOMAIN,
            severity=ir.IssueSeverity.WARNING,
            translation_key=f"deprecated_yaml_import_issue_{result['reason']}",
            translation_placeholders={"host": config[CONF_HOST]},
        )
        return
    ir.async_create_issue(
        hass,
        HOMEASSISTANT_DOMAIN,
        f"deprecated_yaml_{DOMAIN}",
        is_fixable=False,
        issue_domain=DOMAIN,
        severity=ir.IssueSeverity.WARNING,
        translation_key="deprecated_yaml",
        translation_placeholders={"domain": DOMAIN, "integration_title": "Samsung Multi Room"},
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungMultiRoomConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the speaker's media player."""
    async_add_entities([SamsungMultiRoomMediaPlayer(entry.runtime_data)])


class SamsungMultiRoomMediaPlayer(CoordinatorEntity[SamsungMultiRoomCoordinator], MediaPlayerEntity):
    """A Samsung multiroom speaker or soundbar."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER

    def __init__(self, coordinator: SamsungMultiRoomCoordinator) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._max_volume: int = entry.options.get(CONF_MAX_VOLUME, DEFAULT_MAX_VOLUME)
        self._attr_volume_step = 1 / self._max_volume
        self._attr_source_list = sorted(entry.options.get(CONF_SOURCES, DEFAULT_SOURCES))
        self._attr_supported_features = BASE_FEATURES | (POWER_FEATURES if coordinator.power_options else 0)

        unique_id = coordinator.device_identifier[1]
        self._attr_unique_id = unique_id
        self._attr_device_info = DeviceInfo(
            identifiers={coordinator.device_identifier},
            connections={(CONNECTION_NETWORK_MAC, unique_id)} if ":" in unique_id else set(),
            manufacturer="Samsung",
            model=entry.data.get(CONF_MODEL),
            name=entry.title,
            sw_version=coordinator.sw_version,
        )

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.data.is_on else MediaPlayerState.OFF

    @property
    def volume_level(self) -> float | None:
        volume = self.coordinator.data.volume
        if volume is None:
            return None
        return min(volume / self._max_volume, 1.0)

    @property
    def is_volume_muted(self) -> bool | None:
        return self.coordinator.data.muted

    @property
    def source(self) -> str | None:
        return self.coordinator.data.source if self.coordinator.data.is_on else None

    @property
    def media_content_type(self) -> MediaType | None:
        return MediaType.MUSIC if self.coordinator.data.media_title else None

    @property
    def media_title(self) -> str | None:
        return self.coordinator.data.media_title

    @property
    def media_image_url(self) -> str | None:
        return self.coordinator.data.media_image_url

    async def _async_send(self, command, *args: Any, **changes: Any) -> None:
        """Send a command, then show its effect until the next update confirms it."""
        try:
            await command(*args)
        except SamsungMultiRoomError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self.coordinator.async_set_updated_data(replace(self.coordinator.data, **changes))

    async def async_turn_on(self) -> None:
        await self._async_set_power(True)

    async def async_turn_off(self) -> None:
        await self._async_set_power(False)

    async def _async_set_power(self, on: bool) -> None:
        try:
            await self.coordinator.async_set_power(on)
        except SamsungMultiRoomError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="turn_on_failed" if on else "turn_off_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_set_volume_level(self, volume: float) -> None:
        level = round(volume * self._max_volume)
        await self._async_send(self.coordinator.api.async_set_volume, level, volume=level)

    async def async_mute_volume(self, mute: bool) -> None:
        await self._async_send(self.coordinator.api.async_set_muted, mute, muted=mute)

    async def async_select_source(self, source: str) -> None:
        if source not in (self.source_list or []):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_source",
                translation_placeholders={"source": source, "sources": ", ".join(self.source_list or [])},
            )
        await self._async_send(self.coordinator.api.async_set_source, source, source=source, submode=None)
