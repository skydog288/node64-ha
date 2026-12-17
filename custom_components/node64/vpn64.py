"""VPN64: WireGuard-Server, ihre Geräte und Client-Verbindungen der Node (ab Node64 1.7.25).

Quellen (alle lesend, 404 = Modul aus):

* ``/api/vpn64/status``: Voraussetzungen und VPN-Server mit ihren Geräten
  (Zustand, letzter Handshake, Datenverkehr)
* ``/api/vpn64/clients``: Client-Verbindungen (Site-to-Site, ab 1.7.26)
* ``/api/vpn64/uplink``: Cloud-Verbindung zum CloudRouter64

Jeder VPN-Server wird ein Gerät unter "VPN64", jedes VPN-Gerät (Handy, Laptop …)
ein eigenes Gerät unter seinem Server, jede Client-Verbindung ein Gerät unter
"VPN64". Schlüssel und Adressen der Gegenstellen landen nie in Attributen.

Gesteuert wird über ``PUT`` mit nur dem geänderten Feld; die Node lässt alles andere,
wie es ist (siehe OpenAPI-Beschreibung der Node, Tag VPN64).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfInformation
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .helpers import as_list, parse_dt

if TYPE_CHECKING:
    from .coordinator import Node64Coordinator
    from .entity import Node64Entity

GROUP = "vpn64"
STATUS = "vpn64_status"
CLIENTS = "vpn64_clients"
UPLINK = "vpn64_uplink"

# Darf erreichen (Feld ``access`` am Gerät); Reihenfolge wie in der Oberfläche der Node
ACCESS_OPTIONS = ["home", "sites", "all", "vpn_inet", "inet", "vpn"]  # vpn_inet ab Node64 1.7.30
WAY_OPTIONS = ["direct", "cloud", "both"]
# Prüfungen der Voraussetzungen, die kein Problem sind ("warn" z. B. bei fehlendem IPv6-Forwarding)
CHECK_OK = {"ok", "info", "warn"}

# Präfixe und Endungen der uids (für das Aufräumen)
SRV, DEV, CLI = "vpnsrv_", "vpndev_", "vpncli_"
SRV_SUFFIXES = ("_running", "_connected", "_switch")
DEV_SUFFIXES = ("_connected", "_handshake", "_rx", "_tx", "_expires", "_way", "_switch", "_access")
CLI_SUFFIXES = ("_connected", "_handshake", "_rx", "_tx", "_switch")
FIXED = ("vpn64_ready", "vpn64_problem", "vpn64_connected", "vpn64_devices", "vpn64_uplink")

DIAG = EntityCategory.DIAGNOSTIC


# ---------------------------------------------------------------- Daten lesen


def servers(data: dict | None) -> list[dict]:
    return as_list((data or {}).get(STATUS), "servers")


def devices(data: dict | None) -> list[dict]:
    return [dev for srv in servers(data) for dev in as_list(srv.get("devices"))]


def clients(data: dict | None) -> list[dict]:
    return as_list((data or {}).get(CLIENTS), "clients")


def _by_uid(items: list[dict], uid: str) -> dict | None:
    return next((x for x in items if str(x.get("uid")) == uid), None)


def find_server(data: dict | None, uid: str) -> dict | None:
    return _by_uid(servers(data), uid)


def find_device(data: dict | None, uid: str) -> dict | None:
    return _by_uid(devices(data), uid)


def find_client(data: dict | None, uid: str) -> dict | None:
    return _by_uid(clients(data), uid)


def _ids(items: list[dict]) -> set[str]:
    return {str(x["uid"]) for x in items if x.get("uid")}


def _current(dataset: str, items: Callable[[dict | None], list[dict]]):
    """ids im aktuellen Abruf für das Aufräumen; None = nicht frisch oder leer (nichts löschen)."""

    def read(data: dict | None, errors: dict[str, str]) -> set[str] | None:
        if (data or {}).get(dataset) is None or dataset in errors:
            return None
        return _ids(items(data)) or None

    return read


current_server_ids = _current(STATUS, servers)
current_device_ids = _current(STATUS, devices)
current_client_ids = _current(CLIENTS, clients)


def is_vpn_ident(entry_id: str, value: str) -> bool:
    """Geräte-Kennung eines VPN-Servers, -Geräts oder einer Client-Verbindung."""
    return value.startswith((f"{entry_id}_{GROUP}_", f"{entry_id}_vpndev_"))


def _num(v: Any) -> int | float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _bool(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


def _name(item: dict) -> str:
    return str(item.get("name") or item.get("uid"))


def device_name(item: dict) -> str:
    """Gerätename in HA, z. B. "VPN64 iPhone": nicht mit dem echten Gerät (Companion-App) zu verwechseln."""
    return f"VPN64 {_name(item)}"


def problems(data: dict | None) -> list[str]:
    """Was gerade nicht stimmt: Voraussetzungen, Server, die laufen sollen und nicht laufen."""
    status = (data or {}).get(STATUS)
    if not isinstance(status, dict):
        return []
    out = []
    if status.get("ready") is False:
        out.append("not_ready")
    for chk in as_list(status.get("checks")):
        if chk.get("state") not in CHECK_OK:
            out.append(f"check:{chk.get('key')}")
    for srv in servers(data):
        if srv.get("enabled") is True and srv.get("running") is False:
            out.append(f"server:{_name(srv)}")
    for cli in clients(data):
        if cli.get("enabled") is True and cli.get("error"):
            out.append(f"client:{_name(cli)}")
    return out


def _status_attrs(data: dict) -> dict | None:
    status = data.get(STATUS)
    if not isinstance(status, dict):
        return None
    return {
        "supported": status.get("supported"),
        "checks": {str(c.get("key")): c.get("state") for c in as_list(status.get("checks"))},
        "servers": len(servers(data)),
        "home_nets": [str(n) for n in status.get("home_nets") or [] if isinstance(n, str)],
    }


def _server_attrs(srv: dict | None) -> dict | None:
    if not srv:
        return None
    keys = ("net4", "net6", "port", "interface", "access", "enabled", "nat", "local", "error")
    return {k: srv[k] for k in keys if srv.get(k) not in (None, "")}


def _device_attrs(data: dict, dev: dict | None) -> dict | None:
    if not dev:
        return None
    keys = ("address4", "address6", "access", "way", "enabled", "expired", "direct_connected", "has_private_key")
    out: dict[str, Any] = {k: dev[k] for k in keys if dev.get(k) not in (None, "")}
    if srv := find_server(data, str(dev.get("server"))):
        out["server"] = _name(srv)
    from .vpnmap import device_networks  # spät: vpnmap importiert vpn64

    if nets := device_networks(data, str(dev.get("uid"))):
        out["networks"] = nets
    cloud = dev.get("cloud")
    if isinstance(cloud, dict):
        out["cloud_connected"] = cloud.get("connected")
        if cloud.get("pending") or cloud.get("lost"):
            out["cloud_state"] = "lost" if cloud.get("lost") else "pending"
    return out


def _client_attrs(cli: dict | None) -> dict | None:
    if not cli:
        return None
    out: dict[str, Any] = {k: cli[k] for k in ("enabled", "nat", "error") if cli.get(k) not in (None, "")}
    nets = as_list(cli.get("networks"))
    if nets:
        out["networks"] = {str(n.get("network")): n.get("state") for n in nets}
    return out


def _uplink_attrs(up: Any) -> dict | None:
    if not isinstance(up, dict):
        return None
    keys = ("configured", "running", "lost", "nat", "portmap", "error")
    out: dict[str, Any] = {k: up[k] for k in keys if up.get(k) not in (None, "")}
    if up.get("missing"):
        out["missing"] = up["missing"]
    return out


# ---------------------------------------------------------------- Geräte


def server_device(c: Node64Coordinator, srv: dict) -> DeviceInfo:
    return c.device_info(GROUP, f"srv_{srv['uid']}", device_name(srv))


def client_device(c: Node64Coordinator, cli: dict) -> DeviceInfo:
    return c.device_info(GROUP, f"cli_{cli['uid']}", device_name(cli))


def vpn_device_info(c: Node64Coordinator, dev: dict, server_device_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{c.entry.entry_id}_vpndev_{dev['uid']}")},
        name=device_name(dev),
        manufacturer="ipv64.net",
        model="VPN64 Gerät",
        configuration_url=c.module_url(GROUP),
        via_device_id=server_device_id,
    )


def _devices_with_info(c: Node64Coordinator) -> Iterable[tuple[str, DeviceInfo]]:
    """(uid, Gerät) für alle VPN-Geräte; legt das Server-Gerät vorher an."""
    for srv in servers(c.data):
        if not srv.get("uid"):
            continue
        srv_dev = None
        for dev in as_list(srv.get("devices")):
            if not dev.get("uid"):
                continue
            if srv_dev is None:  # Server-Gerät muss existieren, bevor ein Gerät darauf verweist
                srv_dev = c.register_device(GROUP, f"srv_{srv['uid']}", device_name(srv))
            yield str(dev["uid"]), vpn_device_info(c, dev, srv_dev.id)


# ---------------------------------------------------------------- Entitäten


def _bytes(c, uid, key, read, dev, enabled: bool = True):
    from .entity import N64Sensor

    return N64Sensor(
        c, uid, key, GROUP, read,
        unit=UnitOfInformation.BYTES, device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_unit=UnitOfInformation.MEGABYTES, precision=1, enabled=enabled, device=dev,
    )


def build_vpn_sensors(c: Node64Coordinator) -> Iterable[Node64Entity]:
    from .entity import N64Sensor

    d = c.data or {}
    if isinstance(d.get(STATUS), dict):
        yield N64Sensor(
            c, "vpn64_connected", "vpn64_connected", GROUP,
            lambda data: sum(1 for x in devices(data) if x.get("connected") is True),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:vpn",
        )
        yield N64Sensor(
            c, "vpn64_devices", "vpn64_devices", GROUP,
            lambda data: len(devices(data)),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:cellphone-link",
        )

    for srv in servers(d):
        if not (sid := srv.get("uid")):
            continue
        sid = str(sid)
        yield N64Sensor(
            c, f"{SRV}{sid}_connected", "vpn_server_connected", GROUP,
            lambda data, s=sid: _num((find_server(data, s) or {}).get("connected")),
            state_class=SensorStateClass.MEASUREMENT, icon="mdi:account-network", device=server_device(c, srv),
        )

    for uid, dev in _devices_with_info(c):

        def _d(data: dict, u: str = uid) -> dict:
            return find_device(data, u) or {}

        yield N64Sensor(
            c, f"{DEV}{uid}_handshake", "vpn_device_handshake", GROUP,
            lambda data, f=_d: parse_dt(f(data).get("last_handshake") or None),
            device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:handshake", device=dev,
        )
        yield _bytes(c, f"{DEV}{uid}_rx", "vpn_device_rx", lambda data, f=_d: _num(f(data).get("rx_bytes")), dev)
        yield _bytes(c, f"{DEV}{uid}_tx", "vpn_device_tx", lambda data, f=_d: _num(f(data).get("tx_bytes")), dev)
        way = N64Sensor(
            c, f"{DEV}{uid}_way", "vpn_device_way", GROUP,
            lambda data, f=_d: f(data).get("way") if f(data).get("way") in WAY_OPTIONS else None,
            device_class=SensorDeviceClass.ENUM, category=DIAG, icon="mdi:routes", device=dev,
        )
        way._attr_options = WAY_OPTIONS  # Pflicht bei device_class "enum"
        yield way
        if (find_device(d, uid) or {}).get("expires"):
            yield N64Sensor(
                c, f"{DEV}{uid}_expires", "vpn_device_expires", GROUP,
                lambda data, f=_d: parse_dt(f(data).get("expires") or None),
                device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:calendar-clock", device=dev,
            )

    for cli in clients(d):
        if not (cid := cli.get("uid")):
            continue
        cid = str(cid)
        dev = client_device(c, cli)

        def _c(data: dict, u: str = cid) -> dict:
            return find_client(data, u) or {}

        yield N64Sensor(
            c, f"{CLI}{cid}_handshake", "vpn_client_handshake", GROUP,
            lambda data, f=_c: parse_dt(f(data).get("last_handshake") or None),
            device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:handshake", device=dev,
        )
        yield _bytes(c, f"{CLI}{cid}_rx", "vpn_client_rx", lambda data, f=_c: _num(f(data).get("rx_bytes")), dev)
        yield _bytes(c, f"{CLI}{cid}_tx", "vpn_client_tx", lambda data, f=_c: _num(f(data).get("tx_bytes")), dev)


def build_vpn_binary_sensors(c: Node64Coordinator) -> Iterable[Node64Entity]:
    from .entity import N64Binary

    d = c.data or {}
    if isinstance(d.get(STATUS), dict):
        yield N64Binary(
            c, "vpn64_ready", "vpn64_ready", GROUP,
            lambda data: _bool((data.get(STATUS) or {}).get("ready")),
            attrs_fn=_status_attrs, icon="mdi:check-network", category=DIAG,
        )
        yield N64Binary(
            c, "vpn64_problem", "vpn64_problem", GROUP,
            lambda data: bool(problems(data)),
            attrs_fn=lambda data: {"problems": problems(data)},
            device_class=BinarySensorDeviceClass.PROBLEM,
        )
    up = d.get(UPLINK)
    if isinstance(up, dict) and up.get("configured") is True:
        yield N64Binary(
            c, "vpn64_uplink", "vpn64_uplink", GROUP,
            lambda data: _bool((data.get(UPLINK) or {}).get("connected")),
            attrs_fn=lambda data: _uplink_attrs(data.get(UPLINK)),
            device_class=BinarySensorDeviceClass.CONNECTIVITY,
        )

    for srv in servers(d):
        if not (sid := srv.get("uid")):
            continue
        sid = str(sid)
        yield N64Binary(
            c, f"{SRV}{sid}_running", "vpn_server_running", GROUP,
            lambda data, s=sid: _bool((find_server(data, s) or {}).get("running")),
            attrs_fn=lambda data, s=sid: _server_attrs(find_server(data, s)),
            device_class=BinarySensorDeviceClass.RUNNING, device=server_device(c, srv),
        )

    for uid, dev in _devices_with_info(c):
        yield N64Binary(
            c, f"{DEV}{uid}_connected", "vpn_device_connected", GROUP,
            lambda data, u=uid: _bool((find_device(data, u) or {}).get("connected")),
            attrs_fn=lambda data, u=uid: _device_attrs(data, find_device(data, u)),
            device_class=BinarySensorDeviceClass.CONNECTIVITY, device=dev,
        )

    for cli in clients(d):
        if not (cid := cli.get("uid")):
            continue
        cid = str(cid)
        yield N64Binary(
            c, f"{CLI}{cid}_connected", "vpn_client_connected", GROUP,
            lambda data, u=cid: _bool((find_client(data, u) or {}).get("connected")),
            attrs_fn=lambda data, u=cid: _client_attrs(find_client(data, u)),
            device_class=BinarySensorDeviceClass.CONNECTIVITY, device=client_device(c, cli),
        )


# (uid-Präfix, Pfad zum Ändern, Lese-Funktion, Übersetzungsschlüssel)
SWITCH_KINDS: tuple[tuple[str, str, Callable[[dict | None, str], dict | None], str], ...] = (
    (SRV, "/api/vpn64/servers/{uid}", find_server, "vpn_server_enabled"),
    (DEV, "/api/vpn64/devices/{uid}", find_device, "vpn_device_enabled"),
    (CLI, "/api/vpn64/clients/{uid}", find_client, "vpn_client_enabled"),
)


def change_path(template: str, uid: str) -> str:
    return template.format(uid=quote(uid, safe=""))


def build_vpn_switches(c: Node64Coordinator) -> Iterable[Node64Entity]:
    from .switch import VpnEnableSwitch

    d = c.data or {}
    for srv in servers(d):
        if srv.get("uid") and isinstance(srv.get("enabled"), bool):
            yield VpnEnableSwitch(c, SWITCH_KINDS[0], str(srv["uid"]), server_device(c, srv))
    for uid, dev in _devices_with_info(c):
        if isinstance((find_device(d, uid) or {}).get("enabled"), bool):
            yield VpnEnableSwitch(c, SWITCH_KINDS[1], uid, dev)
    for cli in clients(d):
        if cli.get("uid") and isinstance(cli.get("enabled"), bool):
            yield VpnEnableSwitch(c, SWITCH_KINDS[2], str(cli["uid"]), client_device(c, cli))


def build_vpn_selects(c: Node64Coordinator) -> Iterable[Node64Entity]:
    from .select import VpnAccessSelect

    for uid, dev in _devices_with_info(c):
        if (find_device(c.data, uid) or {}).get("access") in ACCESS_OPTIONS:
            yield VpnAccessSelect(c, uid, dev)
