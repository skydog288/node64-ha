"""Gemeinsame Test-Fixtures für die Node64-Integration."""

from __future__ import annotations

from collections.abc import Generator
import copy
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.node64.api import Node64AuthError, Node64ConnectionError, Node64NotFound
from custom_components.node64.const import CONF_API_KEY, CONF_SSL, CONF_VERIFY_SSL, DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"

ENTRY_DATA = {
    "host": "192.0.2.15",
    "port": 8080,
    CONF_API_KEY: "node64_testkey",
    CONF_SSL: False,
    CONF_VERIFY_SSL: False,
}


def load_api_fixture() -> dict[str, Any]:
    return json.loads((FIXTURES / "api.json").read_text(encoding="utf-8"))


def load_metrics_fixture() -> str:
    return (FIXTURES / "metrics.txt").read_text(encoding="utf-8")


class FakeNode64Api:
    """Ersatz für Node64Api: beantwortet GET-Anfragen aus den Fixture-Dateien.

    ``responses`` und ``metrics`` dürfen in Tests verändert werden; ``error``
    lässt jede Anfrage mit dieser Ausnahme scheitern. Alle Aufrufe landen in
    ``calls`` als (Methode, Pfad, JSON).
    """

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.responses: dict[str, Any] = load_api_fixture()
        self.metrics: str | None = load_metrics_fixture()
        self.error: Exception | None = None
        self.calls: list[tuple[str, str, Any]] = []
        self.base_url = "http://192.0.2.15:8080"

    async def request(self, method: str, path: str, json: Any = None, text: bool = False) -> Any:
        self.calls.append((method, path, json))
        if self.error is not None:
            raise self.error
        if method != "GET":
            return None
        if path == "/api/metrics":
            if self.metrics is None:
                raise Node64NotFound(path)
            return self.metrics
        if path not in self.responses:
            raise Node64NotFound(path)
        return copy.deepcopy(self.responses[path])

    async def get(self, path: str) -> Any:
        return await self.request("GET", path)

    async def get_text(self, path: str) -> str:
        return await self.request("GET", path, text=True)

    async def post(self, path: str, json: Any = None) -> Any:
        return await self.request("POST", path, json=json)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Custom Integrations in jedem Test erlauben."""


@pytest.fixture
def fake_api() -> Generator[FakeNode64Api]:
    """Eine einzige Fake-API, die Setup und Config-Flow gemeinsam nutzen."""
    api = FakeNode64Api()
    with (
        patch("custom_components.node64.Node64Api", return_value=api),
        patch("custom_components.node64.config_flow.Node64Api", return_value=api),
    ):
        yield api


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Node64 192.0.2.15",
        unique_id="192.0.2.15:8080",
        data=dict(ENTRY_DATA),
    )


__all__ = [
    "ENTRY_DATA",
    "FakeNode64Api",
    "Node64AuthError",
    "Node64ConnectionError",
]


def assert_api_key_hidden(result) -> None:
    """Der API-Key muss im Formular ein Passwortfeld sein (wird beim Tippen nicht angezeigt)."""
    from homeassistant.helpers.selector import TextSelector, TextSelectorType

    from custom_components.node64.const import CONF_API_KEY as _KEY

    field = next(v for k, v in result["data_schema"].schema.items() if str(k) == _KEY)
    assert isinstance(field, TextSelector)
    assert field.config["type"] == TextSelectorType.PASSWORD
