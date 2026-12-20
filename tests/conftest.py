"""Shared fixtures: a fake speaker that answers the HTTP API."""

from __future__ import annotations

import asyncio
import re
import urllib.parse
from dataclasses import dataclass, field

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.samsung_multi_room.api import METHODS
from custom_components.samsung_multi_room.const import (
    CONF_MAX_VOLUME,
    CONF_MODEL,
    CONF_POWER_OPTIONS,
    CONF_SOURCES,
    DOMAIN,
)

HOST = "192.0.2.10"
PORT = 55001
MAC = "aa:bb:cc:dd:ee:ff"
MODEL = "HW-K650"
NAME = "Living room"
SW_VERSION = "T-HK650WWB-1012.3"


# GetFeature of a soundbar with two HDMI inputs, Bluetooth, optical, Wi-Fi and a subwoofer.
FEATURES = (
    "<arc>1</arc><aux>0</aux><bt>1</bt><din>1</din><dmr>1</dmr><numofhdmi>2</numofhdmi>"
    "<stepofvolume>100</stepofvolume><wifidlna>1</wifidlna><wooferoption>2</wooferoption>"
    '<inputmode><input func="optical"><notav>111</notav><av>111</av></input>'
    '<input func="usb"><notav>000</notav><av>000</av></input></inputmode>'
)


def _answer(method: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><UIC>'
        f"<method>{method}</method><version>1.0</version><speakerip>{HOST}</speakerip>"
        f'<user_identifier></user_identifier><response result="ok">{body}</response></UIC>'
    )


@dataclass
class FakeSpeaker:
    """State of the fake speaker."""

    name: str = NAME
    mac: str | None = MAC
    power: bool = True
    function: str = "hdmi1"
    submode: str = "dlna"
    volume: int = 10
    mute: bool = False
    radio_title: str = "Jazz &amp; Blues"
    radio_thumbnail: str = "http://example.com/station.png"
    woofer: int = -3
    features: str | None = FEATURES
    played: list[str] = field(default_factory=list)
    playback: list[str] = field(default_factory=list)
    sleep_timer: tuple[str, int] | None = None
    # Commands answered with result="ng", as the speaker does for what it refuses.
    refuse: set[str] = field(default_factory=set)
    # Stops answering once it's off, as many speakers do in standby.
    silent_when_off: bool = False
    # Requests in progress, and the most there were at once.
    in_flight: int = 0
    max_in_flight: int = 0
    # SetPowerStatus only switches it on with <pwron>on</pwron> in front.
    needs_pwron: bool = False
    # Commands sent with <pwron>on</pwron> in front.
    powered_on_by: list[str] = field(default_factory=list)
    reachable: bool = True
    # Commands that get no answer, such as GetFunc while an external device is the source.
    silent: set[str] = field(default_factory=set)
    # How many more times each command gets no answer, as while the speaker wakes from standby.
    ignore: dict[str, int] = field(default_factory=dict)
    # How many more answers belong to another command.
    misdirected: int = 0
    commands: list[str] = field(default_factory=list)

    def handle(self, command: str) -> str:
        name = re.search(r"<name>(.*?)</name>", command).group(1)
        params = dict(re.findall(r'name="(.*?)" val="(.*?)"', command))
        self.commands.append(name)
        if command.startswith("<pwron>on</pwron>"):
            self.powered_on_by.append(name)
            self.power = True
        match name:
            case "GetFeature":
                if self.features is None:
                    # How older models answer a command they don't know.
                    return _answer("Feature", "").replace('result="ok"', 'result="ng"')
                return _answer("Feature", self.features)
            case "GetWooferLevel":
                return _answer("WooferLevel", f"<level>{self.woofer}</level><connection>on</connection>")
            case "SetUrlPlayback":
                self.played.append(re.search(r"<!\[CDATA\[(.*?)\]\]>", command).group(1))
                return _answer("UrlPlayback", "")
            case "SetPlaybackControl":
                self.playback.append(params["playbackcontrol"])
                return _answer("PlaybackStatus", "")
            case "SetTrickMode":
                self.playback.append(params["trickmode"])
                return _answer("TrickMode", "")
            case "SetSleepTimer":
                self.sleep_timer = (params["option"], int(params["sleeptime"]))
                return _answer("SleepTimer", "")
            case "GetSpkName":
                return _answer("SpkName", f"<spkname><![CDATA[{self.name}]]></spkname>")
            case "GetMainInfo":
                mac = f"<spkmacaddr>{self.mac}</spkmacaddr>" if self.mac else ""
                return _answer("RequestDeviceInfo", f"{mac}<spkmodelname>{MODEL}</spkmodelname>")
            case "GetSoftwareVersion":
                return _answer(
                    "SoftwareVersion",
                    f"<version>{SW_VERSION}</version><displayversion>{SW_VERSION}</displayversion>",
                )
            case "GetPowerStatus":
                return _answer("PowerStatus", f"<powerStatus>{int(self.power)}</powerStatus>")
            case "SetPowerStatus":
                if not (self.needs_pwron and params["powerStatus"] == "1"):
                    self.power = params["powerStatus"] == "1"
                return _answer("PowerStatus", f"<powerStatus>{int(self.power)}</powerStatus>")
            case "GetFunc":
                return _answer(
                    "CurrentFunc",
                    f"<function>{self.function}</function><submode>{self.submode}</submode>"
                    "<connection></connection><devicename><![CDATA[]]></devicename>",
                )
            case "SetFunc":
                self.function = params["function"]
                return _answer("CurrentFunc", f"<function>{self.function}</function>")
            case "GetVolume" | "SetVolume":
                if name == "SetVolume":
                    self.volume = int(params["volume"])
                return _answer("VolumeLevel", f"<volume>{self.volume}</volume>")
            case "GetMute" | "SetMute":
                if name == "SetMute":
                    self.mute = params["mute"] == "on"
                return _answer("MuteStatus", f"<mute>{'on' if self.mute else 'off'}</mute>")
            case "GetRadioInfo":
                return (
                    '<?xml version="1.0" encoding="UTF-8"?><CPM><method>RadioInfo</method>'
                    f'<response result="ok"><cpname>TuneIn</cpname><title>{self.radio_title}</title>'
                    f"<thumbnail><![CDATA[{self.radio_thumbnail}]]></thumbnail></response></CPM>"
                )
        raise AssertionError(f"Unexpected command {command}")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load the integration from custom_components/."""
    return


@pytest.fixture
def speaker(aioclient_mock) -> FakeSpeaker:
    fake = FakeSpeaker()

    async def respond(method, url, data):
        fake.in_flight += 1
        fake.max_in_flight = max(fake.max_in_flight, fake.in_flight)
        try:
            # Let other requests start, so requests sent at once overlap.
            await asyncio.sleep(0)
            return await _respond(method, url)
        finally:
            fake.in_flight -= 1

    async def _respond(method, url):
        if not fake.reachable:
            raise TimeoutError
        command = urllib.parse.unquote(url.query_string.removeprefix("cmd="))
        name = re.search(r"<name>(.*?)</name>", command).group(1)
        if name in fake.silent:
            raise TimeoutError
        if fake.ignore.get(name):
            fake.ignore[name] -= 1
            fake.commands.append(f"ignored {name}")
            raise TimeoutError
        if fake.silent_when_off and not fake.power:
            raise TimeoutError
        if name in fake.refuse:
            fake.commands.append(f"refused {name}")
            return AiohttpClientMockResponse(
                method,
                url,
                text=_answer(METHODS.get(name, name), "<errCode>not supported</errCode>").replace(
                    'result="ok"', 'result="ng"'
                ),
            )
        if fake.misdirected:
            fake.misdirected -= 1
            return AiohttpClientMockResponse(method, url, text=fake.handle("<name>GetVolume</name>"))
        return AiohttpClientMockResponse(method, url, text=fake.handle(command))

    aioclient_mock.get(re.compile(rf"^http://{re.escape(HOST)}:{PORT}/"), side_effect=respond)
    return fake


def make_entry(**options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=NAME,
        unique_id=MAC,
        data={CONF_HOST: HOST, CONF_PORT: PORT, CONF_MODEL: MODEL},
        options={
            CONF_MAX_VOLUME: 40,
            CONF_POWER_OPTIONS: True,
            CONF_SOURCES: ["bt", "hdmi1", "hdmi2", "optical", "wifi"],
            **options,
        },
    )
