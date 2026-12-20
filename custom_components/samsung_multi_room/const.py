"""Constants for the Samsung Multi Room integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Final

DOMAIN: Final = "samsung_multi_room"

_LOGGER = logging.getLogger(__package__)

CONF_MAX_VOLUME: Final = "max_volume"
CONF_MODEL: Final = "model"
CONF_POWER_OPTIONS: Final = "power_options"
CONF_SOURCES: Final = "sources"
CONF_VOLUME_STEPS: Final = "volume_steps"
CONF_WOOFER: Final = "woofer"

ATTR_MINUTES: Final = "minutes"
SERVICE_SET_SLEEP_TIMER: Final = "set_sleep_timer"
SERVICE_CLEAR_SLEEP_TIMER: Final = "clear_sleep_timer"

DEFAULT_NAME: Final = "Samsung Soundbar"
DEFAULT_PORT: Final = 55001
DEFAULT_MAX_VOLUME: Final = 40
DEFAULT_POWER_OPTIONS: Final = True

MIN_MAX_VOLUME: Final = 1
MAX_MAX_VOLUME: Final = 100

# Values the speaker's GetFunc/SetFunc commands use. Models differ in which
# they have: the source list starts with what GetFeature reports, and can be
# changed in the options.
ALL_SOURCES: Final = ["aux", "bt", "hdmi", "hdmi1", "hdmi2", "optical", "soundshare", "wifi"]
DEFAULT_SOURCES: Final = ["bt", "hdmi1", "hdmi2", "optical", "wifi"]

SCAN_INTERVAL: Final = timedelta(seconds=10)
