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
# GetFunc gets no answer while an external device (such as the TV over
# HDMI-CEC) is the source, so it must not hold up every update for long.
SOURCE_TIMEOUT = 2

# How many times a read is asked again when the answer is for another command.
ATTEMPTS = 3

# The speaker sometimes hands a request the answer meant for another one (from
# another client, or a request that timed out). Each answer names its command
# in <method>, so reads with a known answer are checked against it.
METHODS = {
    "GetFunc": "CurrentFunc",
    "GetMute": "MuteStatus",
    "GetPowerStatus": "PowerStatus",
    "GetSpkName": "SpkName",
    "GetVolume": "VolumeLevel",
}

_RESPONSE_OK = re.compile(r'<response result="ok">(.*?)</response>', re.DOTALL)
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)


class SamsungMultiRoomError(Exception):
    """The speaker didn't answer, or its answer couldn't be read."""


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
        self, service: str, name: str, prop: str, value: str | int, timeout: float = DEFAULT_TIMEOUT
    ) -> None:
        value_type = "str" if isinstance(value, str) else "dec"
        val = html.escape(str(value), quote=True)
        await self._request(service, f'<name>{name}</name><p type="{value_type}" name="{prop}" val="{val}"/>', timeout)

    async def async_get_info(self) -> SpeakerInfo:
        """Return the speaker's name, MAC address and model. Raises if the speaker can't be reached."""
        name, main_info = await asyncio.gather(
            self._get_value("UIC", "GetSpkName", "spkname"),
            self._get("UIC", "GetMainInfo"),
            return_exceptions=True,
        )
        if isinstance(name, BaseException) and isinstance(main_info, BaseException):
            raise name
        if isinstance(main_info, BaseException):
            main_info = ""
        return SpeakerInfo(
            name=None if isinstance(name, BaseException) else name or None,
            mac=find_value(main_info, "spkmacaddr") or None,
            model=find_value(main_info, "spkmodelname") or None,
        )

    async def async_get_power(self, timeout: float = DEFAULT_TIMEOUT) -> bool:
        return await self._get_value("UIC", "GetPowerStatus", "powerStatus", timeout) == "1"

    async def async_set_power(self, on: bool, timeout: float = DEFAULT_TIMEOUT) -> None:
        await self._set("UIC", "SetPowerStatus", "powerStatus", 1 if on else 0, timeout)

    async def async_get_volume(self) -> int:
        value = await self._get_value("UIC", "GetVolume", "volume")
        try:
            return int(value)
        except ValueError as err:
            raise SamsungMultiRoomError(f"{self.host} reported the volume {value!r}") from err

    async def async_set_volume(self, volume: int) -> None:
        await self._set("UIC", "SetVolume", "volume", int(volume))

    async def async_get_muted(self) -> bool:
        return await self._get_value("UIC", "GetMute", "mute") == "on"

    async def async_set_muted(self, muted: bool) -> None:
        await self._set("UIC", "SetMute", "mute", "on" if muted else "off")

    async def async_get_source(self) -> Source:
        response = await self._get("UIC", "GetFunc", SOURCE_TIMEOUT)
        function = find_value(response, "function")
        if not function:
            raise SamsungMultiRoomError(f"{self.host} left <function> out of its answer to GetFunc")
        return Source(function, find_value(response, "submode") or None)

    async def async_set_source(self, source: str) -> None:
        await self._set("UIC", "SetFunc", "function", source)

    async def async_get_software_version(self) -> str:
        return await self._get_value("UIC", "GetSoftwareVersion", "displayversion")

    async def async_get_raw(self, service: str, name: str) -> str:
        """Return the speaker's answer to a command as it is, for diagnostics."""
        return await self._request(service, f"<name>{name}</name>")

    async def async_get_radio_info(self) -> tuple[str | None, str | None]:
        """Return the title and the picture URL of the internet radio station that is playing."""
        text = await self._request("CPM", "<name>GetRadioInfo</name>")
        return find_value(text, "title") or None, find_value(text, "thumbnail") or None
