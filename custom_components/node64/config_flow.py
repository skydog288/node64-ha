"""Einrichtung, neuer API-Key, Neu-Konfigurieren und Optionen über die Oberfläche."""

from __future__ import annotations

from collections.abc import Mapping
import ipaddress
import logging
from typing import Any

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import voluptuous as vol

from .api import Node64Api, Node64AuthError, Node64ConnectionError, Node64Error
from .const import (
    CAPABILITY_AUTO,
    CAPABILITY_LEGACY,
    CAPABILITY_STRICT,
    CONF_ALLOW_WRITE,
    CONF_API_KEY,
    CONF_CAPABILITY_MODE,
    CONF_INHERIT_AREA,
    CONF_MONITOR_CONTAINERS,
    CONF_MONITOR_GUESTS,
    CONF_MONITOR_STORAGE,
    CONF_SCAN_INTERVAL,
    CONF_SSL,
    CONF_VERIFY_SSL,
    DEFAULT_INHERIT_AREA,
    DEFAULT_MONITOR_CONTAINERS,
    DEFAULT_MONITOR_GUESTS,
    DEFAULT_MONITOR_STORAGE,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .discovery import FoundNode, async_scan
from .helpers import first
from .validation import validate_response

_LOGGER = logging.getLogger(__name__)

# Der API-Key wird beim Tippen nie im Klartext angezeigt (auch nicht auf Screenshots in Issues)
API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def validate_connection(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Verbindung prüfen. Gibt (Fehlerschlüssel, Node-Kennung) zurück; Fehler None = Erfolg."""
    session = async_get_clientsession(hass, verify_ssl=data.get(CONF_VERIFY_SSL, False))
    api = Node64Api(session, data[CONF_HOST], data[CONF_PORT], data[CONF_API_KEY], data.get(CONF_SSL, False))
    try:
        status = validate_response("status", await api.get("/api/status"))
    except Node64AuthError:
        return "invalid_auth", None
    except Node64ConnectionError:
        return "cannot_connect", None
    except Node64Error:
        return "unknown", None
    except Exception:
        _LOGGER.exception("Unerwarteter Fehler beim Prüfen der Verbindung zu %s", data[CONF_HOST])
        return "unknown", None
    node_id = first(first(status, "node"), "id")
    return None, (str(node_id) if node_id else None)


def _is_ip(host: Any) -> bool:
    try:
        ipaddress.ip_address(str(host))
    except ValueError:
        return False
    return True


def _connection_schema(defaults: Mapping[str, Any], *, api_key_required: bool) -> vol.Schema:
    key = vol.Required(CONF_API_KEY, default=defaults.get(CONF_API_KEY, "")) if api_key_required else vol.Optional(
        CONF_API_KEY
    )
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): int,
            key: API_KEY_SELECTOR,
            vol.Required(CONF_SSL, default=defaults.get(CONF_SSL, False)): bool,
            vol.Required(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, False)): bool,
        }
    )


class Node64ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 4  # siehe migration.py

    def __init__(self) -> None:
        self._found: list[FoundNode] = []
        self._target: dict[str, Any] = {}  # Host/Port/SSL der gewählten oder gemeldeten Node

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Start: Node im Netz suchen oder Adresse selbst eingeben."""
        return self.async_show_menu(step_id="user", menu_options=["scan", "manual"])

    async def async_step_manual(self, user_input: dict[str, Any] | None = None, errors: dict[str, str] | None = None):
        errors = dict(errors or {})
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST], CONF_PORT: user_input[CONF_PORT]})
            result = await self._async_try_create(user_input)
            if isinstance(result, str):
                errors["base"] = result
            else:
                return result
        return self.async_show_form(
            step_id="manual", data_schema=_connection_schema(user_input or {}, api_key_required=True), errors=errors
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None):
        """Gefundene Nodes zur Auswahl anbieten (ohne bereits eingerichtete)."""
        if user_input is None:
            entries = self._async_current_entries(include_ignore=False)
            configured = {(e.data.get(CONF_HOST), e.data.get(CONF_PORT)) for e in entries}
            self._found = [n for n in await async_scan(self.hass) if (n.host, n.port) not in configured]
            if not self._found:
                return await self.async_step_manual(errors={"base": "no_nodes_found"})
            options = {
                f"{n.host}:{n.port}": f"{n.host}:{n.port} ({'HTTPS' if n.ssl else 'HTTP'}, Node64 {n.version})"
                for n in self._found
            }
            return self.async_show_form(step_id="scan", data_schema=vol.Schema({vol.Required("node"): vol.In(options)}))
        node = next(n for n in self._found if f"{n.host}:{n.port}" == user_input["node"])
        self._target = {CONF_HOST: node.host, CONF_PORT: node.port, CONF_SSL: node.ssl, CONF_VERIFY_SSL: False}
        return await self.async_step_credentials()

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo):
        """Node64 kündigt sich als _node64._tcp an (TXT: id, version, https)."""
        if discovery_info.ip_address.version != 4:
            return self.async_abort(reason="not_ipv4")
        props = discovery_info.properties
        host, port = discovery_info.host, discovery_info.port or DEFAULT_PORT
        if node_id := props.get("id"):
            await self.async_set_unique_id(node_id)
            # Bekannte Node unter neuer Adresse: Adresse still aktualisieren – einen
            # eingetragenen Hostnamen (z. B. node64.lan) aber nicht durch die IP ersetzen
            updates: dict[str, Any] = {CONF_PORT: port}
            known = next((e for e in self._async_current_entries() if e.unique_id == node_id), None)
            if known is None or _is_ip(known.data.get(CONF_HOST)):
                updates[CONF_HOST] = host
            self._abort_if_unique_id_configured(updates=updates)
        else:
            self._async_abort_entries_match({CONF_HOST: host, CONF_PORT: port})
        ssl = str(props.get("https", "1")).lower() in ("1", "true", "yes")
        self._target = {CONF_HOST: host, CONF_PORT: port, CONF_SSL: ssl, CONF_VERIFY_SSL: False}
        self.context["title_placeholders"] = {"name": props.get("name") or host}
        return await self.async_step_credentials()

    async def async_step_credentials(self, user_input: dict[str, Any] | None = None):
        """API-Key für eine gefundene Node."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._async_try_create({**self._target, CONF_API_KEY: user_input[CONF_API_KEY]})
            if isinstance(result, str):
                errors["base"] = result
            else:
                return result
        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): API_KEY_SELECTOR}),
            description_placeholders={"host": f"{self._target[CONF_HOST]}:{self._target[CONF_PORT]}"},
            errors=errors,
        )

    async def _async_try_create(self, data: dict[str, Any]):
        """Verbindung prüfen und Eintrag anlegen; bei Fehler den Fehlerschlüssel zurückgeben."""
        err, node_id = await validate_connection(self.hass, data)
        if err is not None:
            return err
        # An die Node binden, nicht an die Adresse – fällt auf Host:Port zurück, wenn die Node keine id liefert
        await self.async_set_unique_id(node_id or f"{data[CONF_HOST]}:{data[CONF_PORT]}", raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"Node64 {data[CONF_HOST]}", data=data, options={CONF_CAPABILITY_MODE: CAPABILITY_AUTO}
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """Host, Port, HTTPS und optional den API-Key ändern – nur für dieselbe Node."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            if not user_input.get(CONF_API_KEY):
                user_input.pop(CONF_API_KEY, None)  # leer = bisherigen Key behalten
            data = {**entry.data, **user_input}
            err, node_id = await validate_connection(self.hass, data)
            if err is None:
                if node_id:
                    await self.async_set_unique_id(node_id)
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                title = entry.title
                if title == f"Node64 {entry.data[CONF_HOST]}":  # Standardtitel mitziehen
                    title = f"Node64 {data[CONF_HOST]}"
                return self.async_update_reload_and_abort(entry, data=data, title=title)
            errors["base"] = err
        defaults = {**entry.data, **(user_input or {})}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(defaults, api_key_required=False),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None):
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_API_KEY: user_input[CONF_API_KEY]}
            err, _node_id = await validate_connection(self.hass, data)
            if err is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = err
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): API_KEY_SELECTOR}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return Node64OptionsFlow()


class Node64OptionsFlow(config_entries.OptionsFlowWithReload):
    """Optionen; HA lädt den Eintrag nach dem Speichern selbst neu."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ): vol.All(int, vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)),
                vol.Required(
                    CONF_CAPABILITY_MODE, default=opts.get(CONF_CAPABILITY_MODE, CAPABILITY_LEGACY)
                ): SelectSelector(SelectSelectorConfig(
                    options=[CAPABILITY_LEGACY, CAPABILITY_AUTO, CAPABILITY_STRICT],
                    translation_key=CONF_CAPABILITY_MODE,
                )),
                vol.Required(CONF_ALLOW_WRITE, default=opts.get(CONF_ALLOW_WRITE, False)): bool,
                vol.Required(
                    CONF_MONITOR_GUESTS, default=opts.get(CONF_MONITOR_GUESTS, DEFAULT_MONITOR_GUESTS)
                ): bool,
                vol.Required(
                    CONF_MONITOR_CONTAINERS, default=opts.get(CONF_MONITOR_CONTAINERS, DEFAULT_MONITOR_CONTAINERS)
                ): bool,
                vol.Required(
                    CONF_MONITOR_STORAGE, default=opts.get(CONF_MONITOR_STORAGE, DEFAULT_MONITOR_STORAGE)
                ): bool,
                vol.Required(CONF_INHERIT_AREA, default=opts.get(CONF_INHERIT_AREA, DEFAULT_INHERIT_AREA)): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
