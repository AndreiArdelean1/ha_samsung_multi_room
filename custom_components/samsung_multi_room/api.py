"""Client for the speaker's HTTP API on port 55001.

Samsung multiroom speakers and soundbars answer GET requests whose ``cmd``
query parameter holds a small XML command, such as
``/UIC?cmd=<name>GetVolume</name>``, with an XML document. The commands are
described in https://github.com/bacl/WAM_API_DOC.
"""

from __future__ import annotations

import asyncio
import html
import re
import urllib.parse
from dataclasses import dataclass

import aiohttp

from .const import _LOGGER

DEFAULT_TIMEOUT = 10
# For each request while adding a speaker, so an unreachable one is reported quickly.
INFO_TIMEOUT = 5
# GetFunc gets no answer while an external device (such as the TV over
# HDMI-CEC) is the source, so it must not hold up every update for long.
SOURCE_TIMEOUT = 2

# How many times a read is asked again when the answer is for another command.
ATTEMPTS = 3

# The speaker sometimes hands a request the answer meant for another one (from
# another client, or a request that timed out). Each answer names its command
# in <method>, so reads with a known answer are checked against it.
METHODS = {
    "GetFeature": "Feature",
    "GetFunc": "CurrentFunc",
    "GetMute": "MuteStatus",
    "GetPowerStatus": "PowerStatus",
    "GetSpkName": "SpkName",
    "GetVolume": "VolumeLevel",
    "GetWooferLevel": "WooferLevel",
}

# Put before a command, this makes the speaker switch on first.
POWER_ON_PREFIX = "<pwron>on</pwron>"

_RESPONSE_OK = re.compile(r'<response result="ok">(.*?)</response>', re.DOTALL)
_RESPONSE_NG = re.compile(r'<response result="ng">(.*?)</response>', re.DOTALL)
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)


class SamsungMultiRoomError(Exception):
    """The speaker didn't answer, or its answer couldn't be read."""


def _raise_if_refused(host: str, name: str, text: str) -> None:
    """Raise if the speaker answered ``<response result="ng">``, as it does for a command it refuses."""
    refused = _RESPONSE_NG.search(text)
    if refused is not None:
        reason = find_value(refused.group(1), "errCode") or "no reason given"
        raise SamsungMultiRoomError(f"{host} refused {name}: {reason}")


def find_value(xml: str, tag: str) -> str | None:
    """Return the text of the first ``<tag>`` element, without CDATA markers and surrounding blanks."""
    match = re.search(rf"<{tag}(?:\s[^>]*)?>(.*?)</{tag}>", xml, re.DOTALL)
    if match is None:
        return None
    value = _CDATA.sub(lambda cdata: cdata.group(1), match.group(1))
    return html.unescape(value.strip())


@dataclass(frozen=True, slots=True)
class SpeakerInfo:
    """What the speaker says about itself."""

    name: str | None
    mac: str | None
    model: str | None
    features: SpeakerFeatures | None = None


@dataclass(frozen=True, slots=True)
class SpeakerFeatures:
    """What GetFeature says the speaker has. Older models don't answer GetFeature."""

    sources: list[str]
    volume_steps: int | None
    woofer: bool | None


def parse_features(response: str) -> SpeakerFeatures:
    """Read the answer to GetFeature."""

    def flag(tag: str) -> bool:
        return find_value(response, tag) == "1"

    def number(tag: str) -> int | None:
        value = find_value(response, tag)
        return int(value) if value is not None and value.isdigit() else None

    # Inputs listed under <inputmode> with "000" are ones the speaker doesn't have.
    inputs = {
        func
        for func, modes in re.findall(r'<input func="([^"]+)">(.*?)</input>', response, re.DOTALL)
        if re.search(r">(?!0+<)\d+<", modes)
    }
    sources = []
    hdmi = number("numofhdmi") or 0
    if hdmi == 1:
        sources.append("hdmi")
    elif hdmi >= 2:
        sources += ["hdmi1", "hdmi2"]
    if flag("bt"):
        sources.append("bt")
    if flag("aux"):
        sources.append("aux")
    if flag("din") or "optical" in inputs:
        sources.append("optical")
    if flag("wifidlna") or flag("musiccontentsprovider") or flag("dmr"):
        sources.append("wifi")
    woofer = number("wooferoption")
    return SpeakerFeatures(
        sources=sorted(sources),
        volume_steps=number("stepofvolume") or None,
        woofer=None if woofer is None else woofer > 0,
    )


@dataclass(frozen=True, slots=True)
class Source:
    """The speaker's current source: ``function`` such as ``hdmi1``, and for ``wifi`` its ``submode``."""

    function: str
    submode: str | None = None


class SamsungMultiRoomApi:
    """Talks to one speaker."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int) -> None:
        self._session = session
        self.host = host
        self.port = port

    async def _request(self, service: str, command: str, timeout: float = DEFAULT_TIMEOUT) -> str:
        query = urllib.parse.urlencode({"cmd": command}, quote_via=urllib.parse.quote)
        url = f"http://{self.host}:{self.port}/{service}?{query}"
        try:
            async with asyncio.timeout(timeout):
                async with self._session.get(url) as response:
                    response.raise_for_status()
                    return await response.text()
        except TimeoutError as err:
            raise SamsungMultiRoomError(f"{self.host} didn't answer {command} within {timeout} s") from err
        except aiohttp.ClientError as err:
            raise SamsungMultiRoomError(f"{self.host} couldn't run {command}: {err}") from err

    async def _get(self, service: str, name: str, timeout: float = DEFAULT_TIMEOUT) -> str:
        """Run a Get command and return the content of its ``<response result="ok">`` element."""
        expected = METHODS.get(name)
        for _ in range(ATTEMPTS):
            text = await self._request(service, f"<name>{name}</name>", timeout)
            method = find_value(text, "method")
            if expected is None or method is None or method == expected:
                break
            _LOGGER.debug("Asking %s for %s again: got the answer to %s", self.host, name, method)
        else:
            raise SamsungMultiRoomError(f"{self.host} kept answering {name} with the answer to another command")
        _raise_if_refused(self.host, name, text)
        match = _RESPONSE_OK.search(text)
        if match is None:
            raise SamsungMultiRoomError(f"{self.host} gave no usable answer to {name}")
        return match.group(1)

    async def _get_value(self, service: str, name: str, tag: str, timeout: float = DEFAULT_TIMEOUT) -> str:
        value = find_value(await self._get(service, name, timeout), tag)
        if value is None:
            raise SamsungMultiRoomError(f"{self.host} left <{tag}> out of its answer to {name}")
        return value

    async def _set(
        self,
        service: str,
        name: str,
        *params: tuple[str, str | int],
        power_on: bool = False,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Run a Set command with ``(name, value)`` parameters; ``power_on`` switches the speaker on first."""
        command = POWER_ON_PREFIX if power_on else ""
        command += f"<name>{name}</name>"
        for prop, value in params:
            value_type = "str" if isinstance(value, str) else "dec"
            command += f'<p type="{value_type}" name="{prop}" val="{html.escape(str(value), quote=True)}"/>'
        _raise_if_refused(self.host, name, await self._request(service, command, timeout))

    async def async_get_info(self) -> SpeakerInfo:
        """Return what the speaker says about itself. Raises if the speaker can't be reached.

        The requests go one at a time: asked several things at once, the speaker
        may drop one or hand it the answer to another.
        """
        name_error: SamsungMultiRoomError | None = None
        try:
            name: str | None = await self._get_value("UIC", "GetSpkName", "spkname", INFO_TIMEOUT)
        except SamsungMultiRoomError as err:
            name, name_error = None, err
        main_info = await self._get_or_none("UIC", "GetMainInfo")
        if main_info is None and name_error is not None:
            raise name_error
        if not find_value(main_info or "", "spkmacaddr"):
            # The MAC address identifies the speaker, so ask once more before going without.
            main_info = await self._get_or_none("UIC", "GetMainInfo") or main_info
        features = await self._get_or_none("UIC", "GetFeature")
        return SpeakerInfo(
            name=name or None,
            mac=find_value(main_info or "", "spkmacaddr") or None,
            model=find_value(main_info or "", "spkmodelname") or None,
            features=None if features is None else parse_features(features),
        )

    async def _get_or_none(self, service: str, name: str) -> str | None:
        try:
            return await self._get(service, name, INFO_TIMEOUT)
        except SamsungMultiRoomError as err:
            _LOGGER.debug("%s", err)
            return None

    async def async_get_power(self, timeout: float = DEFAULT_TIMEOUT) -> bool:
        return await self._get_value("UIC", "GetPowerStatus", "powerStatus", timeout) == "1"

    async def async_set_power(self, on: bool, timeout: float = DEFAULT_TIMEOUT, *, power_on: bool = False) -> None:
        await self._set("UIC", "SetPowerStatus", ("powerStatus", 1 if on else 0), power_on=power_on, timeout=timeout)

    async def async_get_volume(self, timeout: float = DEFAULT_TIMEOUT) -> int:
        value = await self._get_value("UIC", "GetVolume", "volume", timeout)
        try:
            return int(value)
        except ValueError as err:
            raise SamsungMultiRoomError(f"{self.host} reported the volume {value!r}") from err

    async def async_set_volume(self, volume: int) -> None:
        await self._set("UIC", "SetVolume", ("volume", int(volume)))

    async def async_get_muted(self, timeout: float = DEFAULT_TIMEOUT) -> bool:
        return await self._get_value("UIC", "GetMute", "mute", timeout) == "on"

    async def async_set_muted(self, muted: bool) -> None:
        await self._set("UIC", "SetMute", ("mute", "on" if muted else "off"))

    async def async_get_source(self) -> Source:
        response = await self._get("UIC", "GetFunc", SOURCE_TIMEOUT)
        function = find_value(response, "function")
        if not function:
            raise SamsungMultiRoomError(f"{self.host} left <function> out of its answer to GetFunc")
        return Source(function, find_value(response, "submode") or None)

    async def async_set_source(self, source: str) -> None:
        await self._set("UIC", "SetFunc", ("function", source))

    async def async_play_url(self, url: str) -> None:
        """Play an audio file or stream. The speaker switches on for it."""
        if "]]>" in url:
            raise SamsungMultiRoomError(f"Can't send this URL to the speaker: {url}")
        answer = await self._request(
            "UIC",
            f"{POWER_ON_PREFIX}<name>SetUrlPlayback</name>"
            f'<p type="cdata" name="url" val="empty"><![CDATA[{url}]]></p>'
            '<p type="dec" name="buffersize" val="0"/><p type="dec" name="seektime" val="0"/>'
            '<p type="dec" name="resume" val="1"/>',
        )
        _raise_if_refused(self.host, "SetUrlPlayback", answer)

    async def async_pause(self) -> None:
        await self._set("UIC", "SetPlaybackControl", ("playbackcontrol", "pause"))

    async def async_resume(self) -> None:
        await self._set("UIC", "SetPlaybackControl", ("playbackcontrol", "resume"), power_on=True)

    async def async_next_track(self) -> None:
        await self._set("UIC", "SetTrickMode", ("trickmode", "next"), power_on=True)

    async def async_previous_track(self) -> None:
        await self._set("UIC", "SetTrickMode", ("trickmode", "previous"), power_on=True)

    async def async_set_sleep_timer(self, seconds: int) -> None:
        """Switch the speaker off after ``seconds``; 0 cancels the timer."""
        option = "start" if seconds > 0 else "off"
        await self._set("UIC", "SetSleepTimer", ("option", option), ("sleeptime", max(seconds, 0)))

    async def async_get_woofer_level(self, timeout: float = DEFAULT_TIMEOUT) -> int:
        value = await self._get_value("UIC", "GetWooferLevel", "level", timeout)
        try:
            return int(value)
        except ValueError as err:
            raise SamsungMultiRoomError(f"{self.host} reported the subwoofer level {value!r}") from err

    async def async_get_software_version(self, timeout: float = DEFAULT_TIMEOUT) -> str:
        return await self._get_value("UIC", "GetSoftwareVersion", "displayversion", timeout)

    async def async_get_raw(self, service: str, name: str) -> str:
        """Return the speaker's answer to a command as it is, for diagnostics."""
        return await self._request(service, f"<name>{name}</name>")

    async def async_get_radio_info(self, timeout: float = DEFAULT_TIMEOUT) -> tuple[str | None, str | None]:
        """Return the title and the picture URL of the internet radio station that is playing."""
        text = await self._request("CPM", "<name>GetRadioInfo</name>", timeout)
        return find_value(text, "title") or None, find_value(text, "thumbnail") or None
