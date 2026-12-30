"""Tests für Einrichtung, Re-Auth und Optionen."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64ApiError, Node64AuthError, Node64ConnectionError
from custom_components.node64.const import CONF_ALLOW_WRITE, CONF_API_KEY, CONF_SCAN_INTERVAL, DOMAIN

from .conftest import ENTRY_DATA, FakeNode64Api, assert_api_key_hidden


async def _start_manual(hass: HomeAssistant):
    """Einrichtung starten und im Menü "Manuell eingeben" wählen."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["scan", "manual"]
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual"})


async def test_user_flow_success(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    result = await _start_manual(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual"
    assert_api_key_hidden(result)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, "host": "  192.0.2.15 "}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Node64 192.0.2.15"
    assert result["data"]["host"] == "192.0.2.15"  # Leerzeichen entfernt
    assert result["result"].options["capability_mode"] == "auto"
    assert result["result"].unique_id == "NodeIdForTests000000000000000000"  # Kennung der Node
    assert ("GET", "/api/status", None) in fake_api.calls


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (Node64AuthError("nein"), "invalid_auth"),
        (Node64ConnectionError("weg"), "cannot_connect"),
        (Node64ApiError(500, "kaputt"), "unknown"),
        (RuntimeError("unerwartet"), "unknown"),
    ],
)
async def test_user_flow_errors_then_recover(
    hass: HomeAssistant, fake_api: FakeNode64Api, error: Exception, expected: str
) -> None:
    fake_api.error = error
    result = await _start_manual(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    fake_api.error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unexpected_error_is_logged(
    hass: HomeAssistant, fake_api: FakeNode64Api, caplog: pytest.LogCaptureFixture
) -> None:
    fake_api.error = RuntimeError("unerwartet")
    result = await _start_manual(hass)
    await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert "Unerwarteter Fehler" in caplog.text
    assert "RuntimeError" in caplog.text


async def test_user_flow_already_configured(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    result = await _start_manual(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert_api_key_hidden(result)

    fake_api.error = Node64AuthError("nein")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "falsch"})
    assert result["errors"] == {"base": "invalid_auth"}

    fake_api.error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "node64_neu"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_API_KEY] == "node64_neu"


async def test_options_flow(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120, CONF_ALLOW_WRITE: False}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_SCAN_INTERVAL] == 120
    # Optionen ändern lädt die Integration neu – mit neuem Intervall
    assert mock_config_entry.runtime_data.update_interval.total_seconds() == 120


async def test_user_flow_falls_back_to_host_port(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    """Liefert die Node keine Kennung, wird wie bisher Host:Port verwendet."""
    del fake_api.responses["/api/status"]["node"]["id"]
    result = await _start_manual(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    await hass.async_block_till_done()
    assert result["result"].unique_id == "192.0.2.15:8080"


async def test_user_flow_same_node_other_address(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    """Dieselbe Node unter anderer IP wird erkannt und nicht doppelt angelegt."""
    MockConfigEntry(
        domain=DOMAIN, unique_id="NodeIdForTests000000000000000000", data=dict(ENTRY_DATA), minor_version=3
    ).add_to_hass(hass)
    result = await _start_manual(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**ENTRY_DATA, "host": "node.local"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_setup_binds_legacy_entry_to_node(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    assert mock_config_entry.unique_id == "192.0.2.15:8080"  # wie bis 0.3.0
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.unique_id == "NodeIdForTests000000000000000000"


async def _start_reconfigure(hass: HomeAssistant, entry: MockConfigEntry):
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert_api_key_hidden(result)
    return result


async def test_reconfigure_new_address(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    result = await _start_reconfigure(hass, mock_config_entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": " 192.0.2.99 ", "port": 8443, "api_key": "", "ssl": True, "verify_ssl": False}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    data = mock_config_entry.data
    assert (data["host"], data["port"], data["ssl"]) == ("192.0.2.99", 8443, True)
    assert data[CONF_API_KEY] == "node64_testkey"  # leer gelassen = behalten
    assert mock_config_entry.title == "Node64 192.0.2.99"  # Standardtitel zieht mit
    assert mock_config_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_new_key_and_custom_title(hass: HomeAssistant, fake_api: FakeNode64Api) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Homelab-Node", unique_id="NodeIdForTests000000000000000000",
        data=dict(ENTRY_DATA), minor_version=3,
    )
    result = await _start_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**{k: v for k, v in ENTRY_DATA.items() if k != CONF_API_KEY}, "api_key": "node64_neu"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_API_KEY] == "node64_neu"
    assert entry.title == "Homelab-Node"  # eigener Titel bleibt


async def test_reconfigure_other_node_is_refused(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    result = await _start_reconfigure(hass, mock_config_entry)
    fake_api.responses["/api/status"]["node"]["id"] = "EineGanzAndereNode"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, "host": "192.0.2.50", "api_key": ""}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert mock_config_entry.data["host"] == "192.0.2.15"  # unverändert


async def test_reconfigure_errors(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    result = await _start_reconfigure(hass, mock_config_entry)
    fake_api.error = Node64ConnectionError("weg")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ENTRY_DATA, "host": "192.0.2.77", "api_key": ""}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_allow_write(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60, CONF_ALLOW_WRITE: True}
    )
    await hass.async_block_till_done()
    assert mock_config_entry.options[CONF_ALLOW_WRITE] is True
