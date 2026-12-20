"""Config flow: adding a speaker, YAML import, reconfigure and options."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_multi_room.const import (
    CONF_MAX_VOLUME,
    CONF_MODEL,
    CONF_POWER_OPTIONS,
    CONF_SOURCES,
    CONF_VOLUME_STEPS,
    CONF_WOOFER,
    DEFAULT_SOURCES,
    DOMAIN,
)

from .conftest import HOST, MAC, MODEL, NAME, PORT, make_entry


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def test_user_flow_creates_entry(hass: HomeAssistant, speaker) -> None:
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: f" {HOST} ", CONF_PORT: PORT}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == NAME
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_PORT: PORT,
        CONF_MODEL: MODEL,
        CONF_VOLUME_STEPS: 100,
        CONF_WOOFER: True,
    }
    assert result["options"] == {
        CONF_MAX_VOLUME: 40,
        CONF_POWER_OPTIONS: True,
        CONF_SOURCES: ["bt", "hdmi1", "hdmi2", "optical", "wifi"],
    }
    assert result["result"].unique_id == MAC


async def test_user_flow_uses_speaker_features(hass: HomeAssistant, speaker) -> None:
    # One HDMI input, AUX, no Bluetooth, optical only under <inputmode>, 30 volume steps, no subwoofer.
    speaker.features = (
        "<aux>1</aux><bt>0</bt><din>0</din><numofhdmi>1</numofhdmi><stepofvolume>30</stepofvolume>"
        '<wooferoption>0</wooferoption><inputmode><input func="optical"><notav>111</notav><av>111</av></input>'
        '<input func="usb"><notav>000</notav><av>000</av></input></inputmode>'
    )
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["data"][CONF_VOLUME_STEPS] == 30
    assert result["data"][CONF_WOOFER] is False
    assert result["options"][CONF_MAX_VOLUME] == 30
    assert result["options"][CONF_SOURCES] == ["aux", "hdmi", "optical"]


async def test_user_flow_without_features_uses_defaults(hass: HomeAssistant, speaker) -> None:
    speaker.features = None
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["data"][CONF_VOLUME_STEPS] is None
    assert result["data"][CONF_WOOFER] is None
    assert result["options"] == {CONF_MAX_VOLUME: 40, CONF_POWER_OPTIONS: True, CONF_SOURCES: DEFAULT_SOURCES}


async def test_user_flow_without_mac_uses_host(hass: HomeAssistant, speaker) -> None:
    speaker.mac = None
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == HOST


async def test_user_flow_cannot_connect_stays_on_form(hass: HomeAssistant, speaker) -> None:
    speaker.reachable = False
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    speaker.reachable = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_updates_address_of_known_speaker(hass: HomeAssistant, speaker) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


async def test_import_keeps_yaml_settings(hass: HomeAssistant, speaker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_IMPORT},
        data={CONF_HOST: HOST, CONF_PORT: PORT, CONF_NAME: "Soundbar", CONF_MAX_VOLUME: 20, CONF_POWER_OPTIONS: False},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Soundbar"
    assert result["options"] == {CONF_MAX_VOLUME: 20, CONF_POWER_OPTIONS: False, CONF_SOURCES: DEFAULT_SOURCES}


async def test_import_aborts_when_unreachable(hass: HomeAssistant, speaker) -> None:
    speaker.reachable = False
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data={CONF_HOST: HOST, CONF_PORT: PORT}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_reconfigure_changes_address(hass: HomeAssistant, speaker) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == HOST
    # Let the reload the new address causes finish.
    await hass.async_block_till_done()


async def test_reconfigure_refuses_other_speaker(hass: HomeAssistant, speaker) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="11:22:33:44:55:66", data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT}
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_HOST] == "192.0.2.99"


async def test_options_flow(hass: HomeAssistant, speaker) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MAX_VOLUME: 25.0, CONF_POWER_OPTIONS: False, CONF_SOURCES: []}
    )
    assert result["errors"] == {CONF_SOURCES: "no_sources"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MAX_VOLUME: 25.0, CONF_POWER_OPTIONS: False, CONF_SOURCES: ["aux", "bt"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_MAX_VOLUME: 25, CONF_POWER_OPTIONS: False, CONF_SOURCES: ["aux", "bt"]}
    await hass.async_block_till_done()
    assert hass.states.get("media_player.living_room").attributes["source_list"] == ["aux", "bt"]


async def test_dhcp_updates_address_of_known_speaker(hass: HomeAssistant, speaker) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        # DHCP reports MAC addresses without separators.
        data=DhcpServiceInfo(ip=HOST, hostname="soundbar", macaddress=MAC.replace(":", "")),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == HOST


async def test_dhcp_ignores_unknown_device(hass: HomeAssistant, speaker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip=HOST, hostname="soundbar", macaddress="112233445566"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_reconfigure_keeps_host_based_unique_id(hass: HomeAssistant, speaker) -> None:
    # A speaker added without a MAC address: its entity and device ids come from its first host.
    speaker.mac = None
    entry = MockConfigEntry(domain=DOMAIN, unique_id="192.0.2.99", data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: HOST, CONF_PORT: PORT})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == HOST
    assert entry.unique_id == "192.0.2.99"
    await hass.async_block_till_done()
