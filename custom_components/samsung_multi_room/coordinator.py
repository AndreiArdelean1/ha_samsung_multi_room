"""Polls the speaker."""

from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SamsungMultiRoomApi, SamsungMultiRoomError
from .const import _LOGGER, CONF_POWER_OPTIONS, DEFAULT_POWER_OPTIONS, SCAN_INTERVAL

if TYPE_CHECKING:
    from . import SamsungMultiRoomConfigEntry


@dataclass(frozen=True, slots=True)
class SpeakerState:
    """What the speaker last reported."""

    is_on: bool
    source: str | None = None
    submode: str | None = None
    volume: int | None = None
    muted: bool | None = None
    media_title: str | None = None
    media_image_url: str | None = None


OFF = SpeakerState(is_on=False)


async def _or_none[T](request: Awaitable[T]) -> T | None:
    try:
        return await request
    except SamsungMultiRoomError as err:
        _LOGGER.debug("%s", err)
        return None


class SamsungMultiRoomCoordinator(DataUpdateCoordinator[SpeakerState]):
    """Asks the speaker for its state every few seconds."""

    config_entry: SamsungMultiRoomConfigEntry

    def __init__(self, hass: HomeAssistant, entry: SamsungMultiRoomConfigEntry, api: SamsungMultiRoomApi) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=entry.title, update_interval=SCAN_INTERVAL)
        self.api = api
        self.power_options: bool = entry.options.get(CONF_POWER_OPTIONS, DEFAULT_POWER_OPTIONS)

    async def _async_update_data(self) -> SpeakerState:
        previous = self.data
        if self.power_options:
            # A speaker with power commands answers in standby too, so no
            # answer means it's unavailable.
            try:
                is_on = await self.api.async_get_power()
            except SamsungMultiRoomError as err:
                raise UpdateFailed(str(err)) from err
            if not is_on:
                return OFF
            source = await _or_none(self.api.async_get_source())
        else:
            # Without power commands the speaker counts as on while it reports its source.
            source = await _or_none(self.api.async_get_source())
            if source is None:
                return OFF

        volume = await _or_none(self.api.async_get_volume())
        muted = await _or_none(self.api.async_get_muted())

        state = SpeakerState(is_on=True, volume=volume, muted=muted)
        if source is not None:
            state = replace(state, source=source.function, submode=source.submode)
        elif previous is not None and previous.is_on:
            # GetFunc gets no answer while an external device is the source:
            # keep showing the last source it reported.
            state = replace(state, source=previous.source, submode=previous.submode)
        if previous is not None and previous.is_on:
            if state.volume is None:
                state = replace(state, volume=previous.volume)
            if state.muted is None:
                state = replace(state, muted=previous.muted)

        if state.source == "wifi" and state.submode == "cp":
            # A streaming service (such as TuneIn) is playing.
            radio = await _or_none(self.api.async_get_radio_info())
            if radio is not None:
                title, image = radio
                state = replace(state, media_title=title, media_image_url=image)
        return state
