"""The media player: state, commands, power modes and the YAML import."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_MEDIA_TITLE,
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    MediaPlayerEntityFeature,
)
from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.components.media_source import PlayMedia
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.samsung_multi_room import coordinator
from custom_components.samsung_multi_room.const import DOMAIN

from .conftest import HOST, MAC, MODEL, SW_VERSION, make_entry

ENTITY_ID = "media_player.living_room"
WOOFER_ID = "sensor.living_room_subwoofer_level"


async def _setup(hass: HomeAssistant, **options):
    entry = make_entry(**options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    # Scheduled updates run as background tasks.
    await hass.async_block_till_done(wait_background_tasks=True)


async def _call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(MEDIA_PLAYER_DOMAIN, service, {ATTR_ENTITY_ID: ENTITY_ID, **data}, blocking=True)


async def test_entity_and_device(hass: HomeAssistant, speaker) -> None:
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED

    state = hass.states.get(ENTITY_ID)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_INPUT_SOURCE] == "hdmi1"
    assert state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.25
    assert state.attributes[ATTR_MEDIA_VOLUME_MUTED] is False
    assert state.attributes[ATTR_SUPPORTED_FEATURES] & MediaPlayerEntityFeature.TURN_ON

    entity = er.async_get(hass).async_get(ENTITY_ID)
    assert entity.unique_id == MAC
    device = dr.async_get(hass).async_get(entity.device_id)
    assert (DOMAIN, MAC) in device.identifiers
    assert device.model == MODEL
    assert device.manufacturer == "Samsung"
    assert (dr.CONNECTION_NETWORK_MAC, MAC) in device.connections
    assert device.sw_version == SW_VERSION


async def test_firmware_version_read_once_speaker_is_on(hass: HomeAssistant, speaker) -> None:
    speaker.power = False
    entry = await _setup(hass)
    entity = er.async_get(hass).async_get(ENTITY_ID)
    assert dr.async_get(hass).async_get(entity.device_id).sw_version is None
    assert "GetSoftwareVersion" not in speaker.commands

    speaker.power = True
    await _tick(hass)
    assert dr.async_get(hass).async_get(entity.device_id).sw_version == SW_VERSION
    await _tick(hass)
    assert speaker.commands.count("GetSoftwareVersion") == 1
    assert entry.runtime_data.sw_version == SW_VERSION


async def test_commands(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)

    await _call(hass, "volume_set", volume_level=0.5)
    assert speaker.volume == 20
    assert hass.states.get(ENTITY_ID).attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.5

    await _call(hass, "volume_up")
    assert speaker.volume == 21

    await _call(hass, "volume_mute", is_volume_muted=True)
    assert speaker.mute is True
    assert hass.states.get(ENTITY_ID).attributes[ATTR_MEDIA_VOLUME_MUTED] is True

    await _call(hass, "select_source", source="bt")
    assert speaker.function == "bt"
    assert hass.states.get(ENTITY_ID).attributes[ATTR_INPUT_SOURCE] == "bt"

    with pytest.raises(ServiceValidationError):
        await _call(hass, "select_source", source="aux")

    await _call(hass, "turn_off")
    assert speaker.power is False
    assert hass.states.get(ENTITY_ID).state == STATE_OFF

    await _call(hass, "turn_on")
    assert speaker.power is True
    assert hass.states.get(ENTITY_ID).state == STATE_ON


async def test_playback_controls(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    await _call(hass, "media_pause")
    await _call(hass, "media_play_pause")
    await _call(hass, "media_play_pause")
    await _call(hass, "media_play")
    await _call(hass, "media_next_track")
    await _call(hass, "media_previous_track")
    assert speaker.playback == ["pause", "resume", "pause", "resume", "next", "previous"]


async def test_play_media_url(hass: HomeAssistant, speaker) -> None:
    speaker.power = False
    await _setup(hass)
    await _call(
        hass,
        "play_media",
        media_content_id="http://example.com/doorbell.mp3",
        media_content_type="music",
    )
    assert speaker.played == ["http://example.com/doorbell.mp3"]
    # The speaker switches itself on to play.
    assert speaker.power is True
    assert hass.states.get(ENTITY_ID).state == STATE_ON


async def test_play_media_relative_url_becomes_absolute(hass: HomeAssistant, speaker) -> None:
    await async_process_ha_core_config(hass, {"internal_url": "http://192.0.2.1:8123"})
    await _setup(hass)
    await _call(hass, "play_media", media_content_id="/local/chime.mp3", media_content_type="music")
    assert speaker.played == ["http://192.0.2.1:8123/local/chime.mp3"]


async def test_play_media_source(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    with patch(
        "homeassistant.components.media_source.async_resolve_media",
        return_value=PlayMedia(url="http://192.0.2.1:8123/api/tts_proxy/hello.mp3", mime_type="audio/mpeg"),
    ):
        await _call(
            hass,
            "play_media",
            media_content_id="media-source://tts/demo?message=hello",
            media_content_type="music",
        )
    assert speaker.played[0].startswith("http://192.0.2.1:8123/api/tts_proxy/hello.mp3")


async def test_browse_media(hass: HomeAssistant, speaker, hass_ws_client) -> None:
    hass.config.media_dirs = {}
    assert await async_setup_component(hass, "media_source", {})
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "media_player/browse_media", "entity_id": ENTITY_ID})
    response = await client.receive_json()
    assert response["success"], response
    assert response["result"]["title"]


async def test_sleep_timer_actions(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    await hass.services.async_call(DOMAIN, "set_sleep_timer", {ATTR_ENTITY_ID: ENTITY_ID, "minutes": 45}, blocking=True)
    assert speaker.sleep_timer == ("start", 2700)
    await hass.services.async_call(DOMAIN, "clear_sleep_timer", {ATTR_ENTITY_ID: ENTITY_ID}, blocking=True)
    assert speaker.sleep_timer == ("off", 0)


async def test_woofer_level_sensor(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    assert hass.states.get(WOOFER_ID).state == "-3"
    speaker.woofer = 2
    await _tick(hass)
    assert hass.states.get(WOOFER_ID).state == "2"

    # The speaker only reports the level while it's on.
    speaker.power = False
    await _tick(hass)
    assert hass.states.get(WOOFER_ID).state == STATE_UNAVAILABLE


async def test_no_woofer_sensor_without_subwoofer(hass: HomeAssistant, speaker) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "woofer": False})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(WOOFER_ID) is None
    assert "GetWooferLevel" not in speaker.commands


async def test_refused_command_keeps_state(hass: HomeAssistant, speaker) -> None:
    await _setup(hass, sources=["aux", "hdmi1"])
    speaker.refuse = {"SetFunc"}
    with pytest.raises(HomeAssistantError, match="not supported"):
        await _call(hass, "select_source", source="aux")
    assert hass.states.get(ENTITY_ID).attributes[ATTR_INPUT_SOURCE] == "hdmi1"


async def test_turn_off_speaker_that_goes_silent(hass: HomeAssistant, speaker, fast_power) -> None:
    speaker.silent_when_off = True
    await _setup(hass)
    await _call(hass, "turn_off")
    assert speaker.power is False
    assert hass.states.get(ENTITY_ID).state == STATE_OFF


async def test_unanswered_optional_reads_stop(hass: HomeAssistant, speaker) -> None:
    speaker.silent |= {"GetWooferLevel", "GetSoftwareVersion"}
    await _setup(hass)
    for _ in range(coordinator.OPTIONAL_READ_ATTEMPTS + 2):
        await _tick(hass)
    speaker.silent.clear()
    speaker.commands.clear()
    await _tick(hass)
    assert "GetWooferLevel" not in speaker.commands
    assert "GetSoftwareVersion" not in speaker.commands
    assert "GetVolume" in speaker.commands


async def test_poll_reads_use_short_timeout(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    with patch.object(
        coordinator.SamsungMultiRoomApi, "async_get_volume", autospec=True, return_value=10
    ) as get_volume:
        await _tick(hass)
    assert get_volume.call_args.args[1] == coordinator.POLL_TIMEOUT


async def test_command_error(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    speaker.reachable = False
    with pytest.raises(HomeAssistantError):
        await _call(hass, "volume_set", volume_level=0.5)


async def test_volume_above_max_shows_full(hass: HomeAssistant, speaker) -> None:
    speaker.volume = 60
    await _setup(hass)
    assert hass.states.get(ENTITY_ID).attributes[ATTR_MEDIA_VOLUME_LEVEL] == 1.0


async def test_power_off_and_unreachable(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    speaker.power = False
    await _tick(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_OFF

    # A speaker in standby often stops answering: it counts as off, so it can still be turned on.
    speaker.power = True
    speaker.reachable = False
    await _tick(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_OFF

    speaker.reachable = True
    speaker.power = True
    await _tick(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_ON


async def test_external_source_keeps_last_source(hass: HomeAssistant, speaker) -> None:
    await _setup(hass)
    speaker.silent.add("GetFunc")
    speaker.volume = 4
    await _tick(hass)
    state = hass.states.get(ENTITY_ID)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_INPUT_SOURCE] == "hdmi1"
    assert state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.1


async def test_radio_title(hass: HomeAssistant, speaker) -> None:
    speaker.function = "wifi"
    speaker.submode = "cp"
    await _setup(hass)
    state = hass.states.get(ENTITY_ID)
    assert state.attributes[ATTR_MEDIA_TITLE] == "Jazz & Blues"
    assert state.attributes["entity_picture"]


async def test_without_power_options(hass: HomeAssistant, speaker) -> None:
    await _setup(hass, power_options=False)
    state = hass.states.get(ENTITY_ID)
    assert state.state == STATE_ON
    assert not state.attributes[ATTR_SUPPORTED_FEATURES] & MediaPlayerEntityFeature.TURN_ON
    assert "GetPowerStatus" not in speaker.commands

    # No answer about the source: the speaker counts as off, not unavailable.
    speaker.reachable = False
    await _tick(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_OFF


async def test_setup_while_unreachable(hass: HomeAssistant, speaker) -> None:
    speaker.reachable = False
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(ENTITY_ID).state == STATE_OFF


@pytest.fixture
def fast_power(monkeypatch):
    monkeypatch.setattr(coordinator, "POWER_POLL_INTERVAL", 0)
    monkeypatch.setattr(coordinator, "POWER_RESEND_INTERVAL", 0)


async def test_turn_on_retries_until_speaker_wakes(hass: HomeAssistant, speaker, fast_power) -> None:
    speaker.power = False
    await _setup(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_OFF

    # Waking from standby, the speaker lets the first requests go unanswered.
    speaker.ignore = {"SetPowerStatus": 2, "GetPowerStatus": 1}
    speaker.commands.clear()
    await _call(hass, "turn_on")
    assert speaker.power is True
    assert speaker.commands.count("ignored SetPowerStatus") == 2
    # The first two attempts, the second with <pwron> in front, didn't arrive; the plain third did.
    assert speaker.powered_on_by == []
    assert speaker.commands.count("SetPowerStatus") == 1
    state = hass.states.get(ENTITY_ID)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_INPUT_SOURCE] == "hdmi1"


async def test_turn_on_falls_back_to_power_on_prefix(hass: HomeAssistant, speaker, fast_power) -> None:
    speaker.power = False
    speaker.needs_pwron = True
    await _setup(hass)
    await _call(hass, "turn_on")
    assert speaker.power is True
    assert speaker.powered_on_by == ["SetPowerStatus"]
    assert hass.states.get(ENTITY_ID).state == STATE_ON


async def test_turn_on_waits_for_speaker_to_report_on(hass: HomeAssistant, speaker, fast_power) -> None:
    speaker.power = False
    await _setup(hass)
    # The command is answered, but the speaker reports off twice more while it starts.
    original = speaker.handle
    reports = iter([False, False])

    def starting(command: str) -> str:
        if "GetPowerStatus" in command:
            powered = speaker.power
            speaker.power = next(reports, powered)
            answer = original(command)
            speaker.power = powered
            return answer
        return original(command)

    speaker.handle = starting
    await _call(hass, "turn_on")
    assert hass.states.get(ENTITY_ID).state == STATE_ON


async def test_turn_on_fails_when_speaker_stays_off(hass: HomeAssistant, speaker, fast_power, monkeypatch) -> None:
    monkeypatch.setattr(coordinator, "POWER_TIMEOUT", 0.05)
    speaker.power = False
    await _setup(hass)
    speaker.reachable = False
    with pytest.raises(HomeAssistantError, match="didn't turn on"):
        await _call(hass, "turn_on")
    assert hass.states.get(ENTITY_ID).state == STATE_OFF


async def test_unload(hass: HomeAssistant, speaker) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_yaml_is_imported(hass: HomeAssistant, speaker) -> None:
    config = {
        MEDIA_PLAYER_DOMAIN: [
            {"platform": DOMAIN, "host": HOST, "name": "Soundbar", "max_volume": "20", "power_options": True}
        ]
    }
    assert await async_setup_component(hass, MEDIA_PLAYER_DOMAIN, config)
    await hass.async_block_till_done()

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].title == "Soundbar"
    assert entries[0].options["max_volume"] == 20
    assert hass.states.get("media_player.soundbar").state == STATE_ON
    assert ir.async_get(hass).async_get_issue("homeassistant", f"deprecated_yaml_{DOMAIN}")


async def test_yaml_import_failure_raises_issue(hass: HomeAssistant, speaker) -> None:
    speaker.reachable = False
    config = {MEDIA_PLAYER_DOMAIN: [{"platform": DOMAIN, "host": HOST}]}
    assert await async_setup_component(hass, MEDIA_PLAYER_DOMAIN, config)
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries(DOMAIN)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "deprecated_yaml_import_issue_cannot_connect")
