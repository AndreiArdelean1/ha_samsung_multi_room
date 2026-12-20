"""Diagnostics: the entry, the state the integration read, and the speaker's own answers."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from . import SamsungMultiRoomConfigEntry
from .api import SamsungMultiRoomError

TO_REDACT = {CONF_HOST, "unique_id", "title"}

# What the integration asks the speaker. Their answers show how a model differs.
COMMANDS = [
    ("UIC", "GetMainInfo"),
    ("UIC", "GetFeature"),
    ("UIC", "GetSoftwareVersion"),
    ("UIC", "GetPowerStatus"),
    ("UIC", "GetFunc"),
    ("UIC", "GetVolume"),
    ("UIC", "GetMute"),
    ("UIC", "GetWooferLevel"),
    ("CPM", "GetRadioInfo"),
]

_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}\b")
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _redact_answer(text: str) -> str:
    return _IP.sub("**REDACTED**", _MAC.sub("**REDACTED**", text))


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: SamsungMultiRoomConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    answers: dict[str, str] = {}
    for service, name in COMMANDS:
        try:
            answers[name] = _redact_answer(await coordinator.api.async_get_raw(service, name))
        except SamsungMultiRoomError as err:
            answers[name] = f"no answer: {_redact_answer(str(err))}"
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "state": asdict(coordinator.data),
        "sw_version": coordinator.sw_version,
        "answers": answers,
    }
