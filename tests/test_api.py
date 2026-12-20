"""The HTTP API client against the fake speaker."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.samsung_multi_room.api import (
    SamsungMultiRoomApi,
    SamsungMultiRoomError,
    Source,
    find_value,
    parse_features,
)

from .conftest import HOST, MAC, MODEL, NAME, PORT


@pytest.fixture
def api(hass: HomeAssistant, speaker) -> SamsungMultiRoomApi:
    return SamsungMultiRoomApi(async_get_clientsession(hass), HOST, PORT)


def test_find_value_strips_cdata_blanks_and_entities() -> None:
    xml = '<a><spkname>\n  <![CDATA[ Kitchen ]]>\n</spkname><b x="1">R&amp;B</b></a>'
    assert find_value(xml, "spkname") == "Kitchen"
    assert find_value(xml, "b") == "R&B"
    assert find_value(xml, "missing") is None


async def test_reads_state(api: SamsungMultiRoomApi, speaker) -> None:
    info = await api.async_get_info()
    assert (info.name, info.mac, info.model) == (NAME, MAC, MODEL)
    assert await api.async_get_power() is True
    assert await api.async_get_volume() == 10
    assert await api.async_get_muted() is False
    assert await api.async_get_source() == Source("hdmi1", "dlna")
    assert await api.async_get_radio_info() == ("Jazz & Blues", "http://example.com/station.png")

    speaker.mute = True
    speaker.power = False
    assert await api.async_get_muted() is True
    assert await api.async_get_power() is False


async def test_sends_commands(api: SamsungMultiRoomApi, speaker, aioclient_mock) -> None:
    await api.async_set_volume(17)
    await api.async_set_muted(True)
    await api.async_set_source("bt")
    await api.async_set_power(False)
    assert (speaker.volume, speaker.mute, speaker.function, speaker.power) == (17, True, "bt", False)
    # The command travels percent-encoded in the cmd parameter, as the speaker expects.
    url = aioclient_mock.mock_calls[0][1]
    assert url.path == "/UIC"
    assert "%3Cname%3ESetVolume%3C%2Fname%3E" in str(url) or "%3Cname%3ESetVolume%3C/name%3E" in str(url)


async def test_info_without_main_info(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.silent.add("GetMainInfo")
    info = await api.async_get_info()
    assert (info.name, info.mac, info.model) == (NAME, None, None)


async def test_unreachable_speaker_raises(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.reachable = False
    with pytest.raises(SamsungMultiRoomError):
        await api.async_get_info()
    with pytest.raises(SamsungMultiRoomError):
        await api.async_get_volume()


async def test_answer_to_another_command_is_asked_again(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.misdirected = 2
    assert await api.async_get_power() is True

    speaker.misdirected = 3
    with pytest.raises(SamsungMultiRoomError):
        await api.async_get_power()


def test_parse_features_of_documented_speaker() -> None:
    # The GetFeature answer in the API documentation, shortened.
    features = parse_features(
        "<arc>1</arc><audioprompt>0</audioprompt><aux>0</aux><bt>1</bt><din>1</din><dmr>1</dmr>"
        "<multiroommc>1</multiroommc><numofchannel>3</numofchannel><numofhdmi>2</numofhdmi>"
        "<stepofvolume>100</stepofvolume><usb>0</usb><wifidlna>1</wifidlna><wooferoption>2</wooferoption>"
        '<inputmode><input func="avsource"><notav>111</notav><av>111</av></input>'
        '<input func="coaxial"><notav>000</notav><av>000</av></input></inputmode>'
    )
    assert features.sources == ["bt", "hdmi1", "hdmi2", "optical", "wifi"]
    assert features.volume_steps == 100
    assert features.woofer is True


def test_parse_features_with_little_information() -> None:
    features = parse_features("<bt>1</bt>")
    assert features.sources == ["bt"]
    assert features.volume_steps is None
    assert features.woofer is None


async def test_playback_commands(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.power = False
    await api.async_pause()
    assert speaker.power is False
    await api.async_resume()
    assert speaker.power is True
    await api.async_next_track()
    await api.async_previous_track()
    assert speaker.playback == ["pause", "resume", "next", "previous"]
    assert speaker.powered_on_by == ["SetPlaybackControl", "SetTrickMode", "SetTrickMode"]

    await api.async_play_url("http://192.0.2.1:8123/api/tts_proxy/abc.mp3?a=1&b=2")
    assert speaker.played == ["http://192.0.2.1:8123/api/tts_proxy/abc.mp3?a=1&b=2"]
    with pytest.raises(SamsungMultiRoomError):
        await api.async_play_url("http://example.com/]]>")

    await api.async_set_sleep_timer(1800)
    assert speaker.sleep_timer == ("start", 1800)
    await api.async_set_sleep_timer(0)
    assert speaker.sleep_timer == ("off", 0)

    assert await api.async_get_woofer_level() == -3


async def test_refused_command_raises(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.refuse = {"SetFunc", "SetUrlPlayback", "GetVolume"}
    with pytest.raises(SamsungMultiRoomError, match="refused SetFunc: not supported"):
        await api.async_set_source("aux")
    with pytest.raises(SamsungMultiRoomError, match="refused SetUrlPlayback"):
        await api.async_play_url("http://example.com/a.mp3")
    with pytest.raises(SamsungMultiRoomError, match="refused GetVolume"):
        await api.async_get_volume()


async def test_info_asks_one_thing_at_a_time(api: SamsungMultiRoomApi, speaker) -> None:
    await api.async_get_info()
    assert speaker.max_in_flight == 1


async def test_info_asks_again_for_missing_mac(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.ignore = {"GetMainInfo": 1}
    info = await api.async_get_info()
    assert info.mac == MAC
    assert speaker.commands.count("GetMainInfo") == 1


async def test_info_without_name(api: SamsungMultiRoomApi, speaker) -> None:
    speaker.silent.add("GetSpkName")
    info = await api.async_get_info()
    assert (info.name, info.mac) == (None, MAC)
