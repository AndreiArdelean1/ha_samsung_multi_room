"""The subwoofer level, for speakers with a subwoofer."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SamsungMultiRoomConfigEntry
from .coordinator import SamsungMultiRoomCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamsungMultiRoomConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the subwoofer level, unless GetFeature said the speaker has no subwoofer."""
    if entry.runtime_data.has_woofer:
        async_add_entities([WooferLevelSensor(entry.runtime_data)])


class WooferLevelSensor(CoordinatorEntity[SamsungMultiRoomCoordinator], SensorEntity):
    """The subwoofer level the speaker reports. It can only be read: the API has no documented way to set it."""

    _attr_has_entity_name = True
    _attr_translation_key = "woofer_level"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: SamsungMultiRoomCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_identifier[1]}_woofer_level"
        self._attr_device_info = DeviceInfo(identifiers={coordinator.device_identifier})

    @property
    def available(self) -> bool:
        # The speaker only reports the level while it's on.
        return super().available and self.coordinator.data.woofer_level is not None

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.woofer_level
