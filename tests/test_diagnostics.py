"""Diagnostics hide the speaker's address and MAC address."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry

from .conftest import HOST, MAC, SW_VERSION, make_entry


async def test_diagnostics(hass: HomeAssistant, hass_client, speaker) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    speaker.silent.add("GetRadioInfo")
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    assert diagnostics["state"]["is_on"] is True
    assert diagnostics["state"]["source"] == "hdmi1"
    assert diagnostics["sw_version"] == SW_VERSION
    assert "<volume>10</volume>" in diagnostics["answers"]["GetVolume"]
    assert diagnostics["answers"]["GetRadioInfo"].startswith("no answer")
    text = json.dumps(diagnostics)
    assert HOST not in text
    assert MAC not in text
