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
