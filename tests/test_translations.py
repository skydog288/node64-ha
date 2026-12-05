"""Übersetzungen: vollständig, in beiden Sprachen gleich aufgebaut und wirklich verwendet."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.const import DOMAIN
from custom_components.node64.descriptions import BINARY_SENSORS, SENSORS

from .conftest import FakeNode64Api

BASE = Path(__file__).parents[1] / "custom_components" / "node64"
STRINGS = json.loads((BASE / "strings.json").read_text(encoding="utf-8"))
EN = json.loads((BASE / "translations" / "en.json").read_text(encoding="utf-8"))
DE = json.loads((BASE / "translations" / "de.json").read_text(encoding="utf-8"))
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _leaves(tree: Any, prefix: str = "") -> dict[str, str]:
    if isinstance(tree, dict):
        out: dict[str, str] = {}
        for k, v in tree.items():
            out.update(_leaves(v, f"{prefix}.{k}" if prefix else k))
        return out
    return {prefix: tree}


def test_en_equals_strings() -> None:
    assert EN == STRINGS


def test_de_has_same_keys_and_placeholders() -> None:
    en, de = _leaves(STRINGS), _leaves(DE)
    assert set(en) == set(de)
    for key, text in en.items():
        assert set(PLACEHOLDER.findall(text)) == set(PLACEHOLDER.findall(de[key])), key
        assert de[key].strip(), f"leere Übersetzung: {key}"


def test_every_fixed_description_is_translated() -> None:
    for desc in SENSORS:
        assert desc.key in STRINGS["entity"]["sensor"], desc.uid
    for desc in BINARY_SENSORS:
        assert desc.key in STRINGS["entity"]["binary_sensor"], desc.uid


def test_every_exception_key_in_code_is_translated() -> None:
    used = set()
    for path in BASE.glob("*.py"):
        used |= set(re.findall(r'translation_key="(\w+)"', path.read_text(encoding="utf-8")))
    missing = {k for k in used if k not in STRINGS["exceptions"] and k not in STRINGS["entity"].get("sensor", {})}
    assert not missing


def test_no_hardcoded_entity_names() -> None:
    """Kein _attr_name im Code: Namen kommen nur aus den Übersetzungen."""
    for path in BASE.glob("*.py"):
        assert "_attr_name =" not in path.read_text(encoding="utf-8"), path.name


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_all_entities_have_translated_names(
    hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    for ent in er.async_entries_for_config_entry(er.async_get(hass), mock_config_entry.entry_id):
        assert ent.translation_key in STRINGS["entity"][ent.domain], ent.entity_id
        state = hass.states.get(ent.entity_id)
        if state is not None:
            assert "None" not in state.name and "{" not in state.name, state.name


async def test_german(hass: HomeAssistant, fake_api: FakeNode64Api, mock_config_entry: MockConfigEntry) -> None:
    hass.config.language = "de"
    await _setup(hass, mock_config_entry)
    reg = er.async_get(hass)
    eid = mock_config_entry.entry_id

    def name(domain: str, uid: str) -> str:
        return hass.states.get(reg.async_get_entity_id(domain, DOMAIN, f"{eid}_{uid}")).name

    assert name("sensor", "cert_5_days") == "Node64 192.0.2.15 Zertifikate *.example.org Restlaufzeit"
    assert name("sensor", "dns64_summary:summary.total") == "Node64 192.0.2.15 DNS64 Anfragen"
    assert name("binary_sensor", "module_dns64_running") == "Node64 192.0.2.15 Modul dns64 läuft"
    assert name("button", "refresh") == "Node64 192.0.2.15 Daten aktualisieren"
    assert name("sensor", "host_uid-srv_cpu") == "Monitor64 Server CPU"
    devices = {d.name for d in dr.async_entries_for_config_entry(dr.async_get(hass), eid)}
    assert "Node64 192.0.2.15 Zertifikate" in devices
