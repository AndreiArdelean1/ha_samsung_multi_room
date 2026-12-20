"""Polls the speaker."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import SamsungMultiRoomApi, SamsungMultiRoomError
from .const import _LOGGER, CONF_POWER_OPTIONS, CONF_WOOFER, DEFAULT_POWER_OPTIONS, DOMAIN, SCAN_INTERVAL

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
    woofer_level: int | None = None


OFF = SpeakerState(is_on=False)

# Switching power: how long to wait for the speaker to report the new state,
# how often to ask, how often to send the command again, and how long each
# request may take. A speaker in standby often lets the first requests go
# unanswered while its network wakes up.
POWER_TIMEOUT = 15.0
POWER_POLL_INTERVAL = 1.0
POWER_RESEND_INTERVAL = 4.0
POWER_REQUEST_TIMEOUT = 3.0

# How long each read of an update may take. An update holds the lock that
# switching power needs, so a speaker ignoring some reads mustn't stall it.
POLL_TIMEOUT = 3.0
# After this many failed reads in a row while the speaker is on, the subwoofer
# level and the firmware version are no longer asked for: the speaker
# doesn't have them. Reloading the entry asks again.
OPTIONAL_READ_ATTEMPTS = 5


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
        # Unknown (None) for a speaker that didn't answer GetFeature: ask anyway.
        self.has_woofer: bool = entry.data.get(CONF_WOOFER) is not False
        # Keeps updates from reading the speaker while its power is switched.
        self._lock = asyncio.Lock()
        self.sw_version: str | None = None
        self._woofer_failures = 0
        self._sw_version_failures = 0

    @property
    def device_identifier(self) -> tuple[str, str]:
        return (DOMAIN, self.config_entry.unique_id or self.config_entry.entry_id)

    async def async_set_power(self, on: bool) -> None:
        """Switch the speaker on or off, and wait until it reports the new state.

        Raises SamsungMultiRoomError if it doesn't within POWER_TIMEOUT.
        """
        async with self._lock:
            await self._async_switch_power(on)
        await self.async_refresh()

    async def _async_switch_power(self, on: bool) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + POWER_TIMEOUT
        next_send = loop.time()
        attempt = 0
        sent = False
        while True:
            if loop.time() >= next_send:
                # SetPowerStatus sets a state rather than toggling it, so sending it again is safe.
                # Turning on, every other attempt also asks the speaker to switch on first
                # (<pwron>), as some of the documented commands do.
                try:
                    await self.api.async_set_power(on, POWER_REQUEST_TIMEOUT, power_on=on and attempt % 2 == 1)
                except SamsungMultiRoomError as err:
                    _LOGGER.debug("%s", err)
                attempt += 1
                sent = True
                next_send = loop.time() + POWER_RESEND_INTERVAL
            try:
                if await self.api.async_get_power(POWER_REQUEST_TIMEOUT) == on:
                    return
            except SamsungMultiRoomError as err:
                _LOGGER.debug("%s", err)
                if not on and sent:
                    # Many speakers stop answering in standby. Updates count that as
                    # off, so turning off counts it as done.
                    return
            if loop.time() >= deadline:
                raise SamsungMultiRoomError(
                    f"{self.api.host} didn't turn {'on' if on else 'off'} within {POWER_TIMEOUT:.0f} s"
                )
            await asyncio.sleep(POWER_POLL_INTERVAL)

    async def _async_update_data(self) -> SpeakerState:
        async with self._lock:
            state = await self._async_read_state()
        if state.is_on and self.sw_version is None and self._sw_version_failures < OPTIONAL_READ_ATTEMPTS:
            await self._async_read_sw_version()
        return state

    async def _async_read_sw_version(self) -> None:
        """Show the firmware version on the device. A speaker in standby may not say, so it's read once it's on."""
        version = await _or_none(self.api.async_get_software_version(POLL_TIMEOUT))
        if version is None:
            self._sw_version_failures += 1
            return
        self.sw_version = version
        device_registry = dr.async_get(self.hass)
        device = device_registry.async_get_device_by_identifier(self.device_identifier, self.config_entry.entry_id)
        if device is not None and device.sw_version != version:
            device_registry.async_update_device(device.id, sw_version=version)

    async def _async_read_state(self) -> SpeakerState:
        previous = self.data
        if self.power_options:
            # A speaker in standby often stops answering, so no answer counts
            # as off: the entity stays usable, and turning it on wakes it. The
            # short timeout keeps a turn on from waiting long for this update.
            try:
                is_on = await self.api.async_get_power(POWER_REQUEST_TIMEOUT)
            except SamsungMultiRoomError as err:
                _LOGGER.debug("Counting %s as off: %s", self.api.host, err)
                return OFF
            if not is_on:
                return OFF
            source = await _or_none(self.api.async_get_source())
        else:
            # Without power commands the speaker counts as on while it reports its source.
            source = await _or_none(self.api.async_get_source())
            if source is None:
                return OFF

        volume = await _or_none(self.api.async_get_volume(POLL_TIMEOUT))
        muted = await _or_none(self.api.async_get_muted(POLL_TIMEOUT))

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

        if self.has_woofer and self._woofer_failures < OPTIONAL_READ_ATTEMPTS:
            woofer = await _or_none(self.api.async_get_woofer_level(POLL_TIMEOUT))
            if woofer is None:
                self._woofer_failures += 1
                if previous is not None:
                    woofer = previous.woofer_level
            else:
                self._woofer_failures = 0
            state = replace(state, woofer_level=woofer)

        if state.source == "wifi" and state.submode == "cp":
            # A streaming service (such as TuneIn) is playing.
            radio = await _or_none(self.api.async_get_radio_info(POLL_TIMEOUT))
            if radio is not None:
                title, image = radio
                state = replace(state, media_title=title, media_image_url=image)
        return state
