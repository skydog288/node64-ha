"""Hilfsfunktionen: tolerantes Auslesen der Node64-Antworten."""
from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import math
import re
from typing import Any
from urllib.parse import quote

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import Node64ApiError, Node64AuthError, Node64Error, Node64NotFound, Node64ReadOnlyError, Node64TLSError
from .const import DOMAIN

SENSITIVE = ("token", "secret", "password", "passwort", "hash", "cookie", "private", "api_key", "apikey")

OK_WORDS = {"up", "ok", "healthy", "online", "running", "passing", "pass", "good",
            "success", "true", "active", "green", "operational", "available"}
BAD_WORDS = {"down", "fail", "failed", "failing", "critical", "error", "offline",
             "bad", "false", "red", "problem", "alarm", "unhealthy", "crit",
             "warn", "warning", "degraded", "partial", "unreachable"}


def is_sensitive(name: str) -> bool:
    n = name.lower()
    return any(s in n for s in SENSITIVE)


def first(d: Any, *keys: str, default: Any = None) -> Any:
    if isinstance(d, dict):
        for k in keys:
            if k in d and d[k] is not None:
                return d[k]
    return default


def as_list(data: Any, *keys: str) -> list[dict]:
    """Liste von Objekten aus einer Antwort holen (Liste, {"items": [...]}, {id: {...}})."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for k in (*keys, "items", "data", "results", "list"):
            v = data.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        vals = list(data.values())
        if vals and all(isinstance(v, dict) for v in vals):
            return [{"_key": k, **v} for k, v in data.items()]
    return []


def ident(item: dict) -> str | None:
    # "uid" nach "id": Zertifikate behalten ihre id, Monitor64-Hosts (ohne id) werden über die uid erkannt
    v = first(item, "token", "id", "uid", "_key", "slug", "name", "hostname", "host", "domain")
    return None if v is None else str(v)


def hash_check_id(value: str) -> str:
    """Keine Ping-/Push-Tokens in der Entity Registry speichern."""
    return "sha256_" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def check_ident(item: dict) -> str | None:
    raw = ident(item)
    return hash_check_id(raw) if raw else None


def find_check(data: dict | None, key: str) -> dict | None:
    return next((item for item in as_list((data or {}).get("checks"), "checks")
                 if check_ident(item) == key), None)


def can_run_check(item: dict) -> bool:
    return bool(ident(item)) and str(item.get("type", "")).strip().lower() != "push"


def check_secrets(item: dict) -> set[str]:
    """Token kann auch der Schlüssel einer nach Token indizierten Liste sein."""
    return {str(item[k]) for k in ("token", "_key") if item.get(k)}


def redact_check_secrets(value: Any, secrets: set[str]) -> Any:
    """Auch Token in URLs, Freitext, Listen und Mapping-Schlüsseln schwärzen."""
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            for form in {secret, quote(secret, safe="")}:
                value = value.replace(form, "**REDACTED**")
        return value
    if isinstance(value, dict):
        return {redact_check_secrets(k, secrets): redact_check_secrets(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_check_secrets(v, secrets) for v in value]
    return value


def check_label(item: dict) -> str:
    secrets = check_secrets(item)
    value = first(item, "name", "title", "label", "hostname", "host", "domain", "id")
    return redact_check_secrets(str(value), secrets) if value else "Healthcheck"


def module_name(mod: dict) -> str | None:
    """Kennung eines Node64-Moduls (Name zuerst) – für uids, Abfragen und das Aufräumen."""
    v = first(mod, "name", "id", "_key")
    return None if v is None else str(v)


def find_module(data: dict | None, name: str) -> dict | None:
    for mod in as_list((data or {}).get("modules"), "modules"):
        if module_name(mod) == name:
            return mod
    return None


def label(item: dict) -> str:
    v = first(item, "name", "title", "label", "hostname", "host", "domain", "domains", "names", "id", "token", "_key")
    if isinstance(v, list):
        v = v[0] if v else None
    return str(v) if v is not None else "?"


def find(data: dict | None, dataset: str, key: str, *list_keys: str) -> dict | None:
    if not data:
        return None
    for item in as_list(data.get(dataset), *list_keys):
        if ident(item) == key:
            return item
    return None


# Unterobjekte, in denen Node64 den Zustand verschachtelt liefert
# (Healthchecks: {"state": {"state": "up"}}, PROXY64-Hosts: {"reach": {"state": "up"}})
NESTED_STATE_KEYS = ("state", "reach")


def _with_nested_state(item: dict) -> dict:
    """Verschachtelten Zustand nach oben holen; Werte der obersten Ebene gewinnen nicht."""
    for k in NESTED_STATE_KEYS:
        v = item.get(k)
        if isinstance(v, dict):
            return {**{kk: vv for kk, vv in item.items() if kk != k}, **v}
    return item


def state_ok(item: dict) -> bool | None:
    """True = gesund, False = Problem, None = unbekannt (auch: pausiert)."""
    item = _with_nested_state(item)
    if item.get("paused") is True:
        return None
    for k in ("up", "ok", "healthy", "online", "is_up", "reachable", "alive"):
        v = item.get(k)
        if isinstance(v, bool):
            return v
    for k in ("status", "state", "health", "result", "last_status", "current_state"):
        v = item.get(k)
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            s = v.strip().lower()
            if s in OK_WORDS:
                return True
            if s in BAD_WORDS:
                return False
    return None


def state_text(item: dict) -> str | None:
    item = _with_nested_state(item)
    for k in ("status", "state", "health", "result", "last_status", "current_state"):
        v = item.get(k)
        if isinstance(v, str):
            return v
        if isinstance(v, bool):
            return "up" if v else "down"
    return None


def flatten(d: Any, prefix: str = "", depth: int = 2) -> dict[str, Any]:
    """Skalare Werte (Zahl, Bool, kurzer Text) aus verschachteltem Dict, Schlüssel mit Punkt."""
    out: dict[str, Any] = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        k = str(k)
        if is_sensitive(k):
            continue
        key = f"{prefix}{k}"
        is_number = isinstance(v, (int, float)) and math.isfinite(v)
        is_short_text = isinstance(v, str) and 0 < len(v) <= 60
        if isinstance(v, bool) or is_number or is_short_text:
            out[key] = v
        elif isinstance(v, dict) and depth > 1:
            out.update(flatten(v, f"{key}.", depth - 1))
    return out


def get_path(d: Any, path: str) -> Any:
    cur = d
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def humanize(path: str) -> str:
    s = path.replace(".", " ").replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def parse_dt(v: Any) -> datetime | None:
    if isinstance(v, (int, float)):
        ts = v / 1000 if v > 1e11 else v
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str):
        dt = dt_util.parse_datetime(v)
        if dt is None:
            try:
                return parse_dt(float(v))
            except ValueError:
                return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    return None


def unix_dt(v: Any) -> datetime | None:
    """Unix-Zeit (Prometheus) als datetime; 0 oder negativ = noch nie."""
    if not isinstance(v, (int, float)) or v <= 0:
        return None
    return parse_dt(v)


EXPIRY_KEYS = ("not_after", "expires", "expires_at", "expiry", "valid_until", "notAfter", "expire")


def days_left(item: dict) -> float | None:
    dt = parse_dt(first(item, *EXPIRY_KEYS))
    if dt is None:
        return None
    return round((dt - dt_util.utcnow()).total_seconds() / 86400, 1)


_SAMPLE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})?\s+(\S+)(?:\s+-?\d+)?$")
_LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


def parse_prometheus(text: str) -> list[dict]:
    helps: dict[str, str] = {}
    samples: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# HELP "):
            parts = line[7:].split(" ", 1)
            helps[parts[0]] = parts[1] if len(parts) > 1 else ""
            continue
        if line.startswith("#"):
            continue
        m = _SAMPLE.match(line)
        if not m:
            continue
        name, labels, val = m.groups()
        try:
            value = float(val)
        except ValueError:
            continue
        if not math.isfinite(value):
            continue
        lab = dict(_LABEL.findall(labels or ""))
        key = name + "|" + ",".join(f"{k}={v}" for k, v in sorted(lab.items()))
        samples.append({"key": key, "name": name, "labels": lab, "value": value, "help": helps.get(name, "")})
    return samples


def api_error(err: Node64Error) -> HomeAssistantError:
    """Übersetzter Fehler für Aktionen, Schalter und Buttons, ohne den rohen Text der Node."""
    if isinstance(err, Node64ReadOnlyError):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="read_only")
    if isinstance(err, Node64TLSError):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="tls_error")
    if isinstance(err, Node64AuthError):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="invalid_auth")
    if isinstance(err, Node64NotFound):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="not_found")
    if isinstance(err, Node64ApiError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="http_error",
            translation_placeholders={"status": str(err.status)},
        )
    return HomeAssistantError(translation_domain=DOMAIN, translation_key="cannot_connect")


def host_device_names(hosts: list[dict]) -> dict[str, str]:
    """Gerätename je Host-uid; doppelte Namen bekommen die Art angehängt."""
    names = [label(h) for h in hosts]
    out: dict[str, str] = {}
    for host, name in zip(hosts, names, strict=True):
        hid = ident(host)
        if not hid:
            continue
        if names.count(name) > 1 and host.get("kind"):
            name = f"{name} ({host['kind']})"
        out[hid] = f"Monitor64 {name}"
    return out
