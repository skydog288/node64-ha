"""Tests für die Hilfsfunktionen (reine Logik, ohne Home Assistant)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from freezegun import freeze_time

from custom_components.node64.helpers import (
    as_list,
    days_left,
    find,
    flatten,
    get_path,
    humanize,
    ident,
    is_sensitive,
    label,
    parse_dt,
    parse_prometheus,
    state_ok,
    state_text,
)

from .conftest import load_metrics_fixture


def test_is_sensitive() -> None:
    assert is_sensitive("api_key")
    assert is_sensitive("PasswordHash")
    assert not is_sensitive("uptime_seconds")


def test_as_list_variants() -> None:
    assert as_list([{"a": 1}, "x", 3]) == [{"a": 1}]
    assert as_list({"checks": [{"a": 1}]}, "checks") == [{"a": 1}]
    assert as_list({"items": [{"a": 1}]}) == [{"a": 1}]
    assert as_list({"x": {"a": 1}, "y": {"a": 2}}) == [{"_key": "x", "a": 1}, {"_key": "y", "a": 2}]
    assert as_list(None) == []
    assert as_list({"a": 1}) == []


def test_ident_and_label() -> None:
    assert ident({"token": "t", "id": 1}) == "t"
    assert ident({"id": 5}) == "5"
    assert ident({}) is None
    assert label({"name": "NAS", "id": 1}) == "NAS"
    assert label({"domains": ["a.example", "b.example"]}) == "a.example"
    assert label({}) == "?"


def test_find() -> None:
    data = {"checks": [{"token": "a", "v": 1}, {"token": "b", "v": 2}]}
    assert find(data, "checks", "b", "checks") == {"token": "b", "v": 2}
    assert find(data, "checks", "zzz", "checks") is None
    assert find(None, "checks", "a") is None


def test_state_ok_and_text() -> None:
    assert state_ok({"up": True}) is True
    assert state_ok({"status": "DOWN"}) is False
    assert state_ok({"state": "running"}) is True
    assert state_ok({"state": "weird"}) is None
    assert state_text({"status": "warn"}) == "warn"
    assert state_text({"state": False}) == "down"
    assert state_text({}) is None


def test_flatten_skips_sensitive_long_and_nonfinite() -> None:
    src = {
        "a": 1,
        "b": {"c": 2.5, "d": {"too": "deep"}},
        "api_key": "secret",
        "long": "x" * 61,
        "empty": "",
        "nan": float("nan"),
        "flag": True,
    }
    assert flatten(src, depth=2) == {"a": 1, "b.c": 2.5, "flag": True}


def test_get_path_and_humanize() -> None:
    assert get_path({"a": {"b": 3}}, "a.b") == 3
    assert get_path({"a": 1}, "a.b") is None
    assert humanize("cache.staleEntries") == "Cache staleEntries"
    assert humanize("uptime_seconds") == "Uptime seconds"


def test_parse_dt() -> None:
    expected = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    assert parse_dt("2026-12-05T12:00:00Z") == expected
    assert parse_dt("2026-12-05T12:00:00") == expected  # ohne Zeitzone -> UTC
    assert parse_dt(expected.timestamp()) == expected
    assert parse_dt(expected.timestamp() * 1000) == expected  # Millisekunden
    assert parse_dt("kein datum") is None
    assert parse_dt(None) is None


@freeze_time("2026-12-05T12:00:00Z")
def test_days_left() -> None:
    in_ten_days = (datetime(2026, 12, 5, 12, 0, tzinfo=UTC) + timedelta(days=10)).isoformat()
    assert days_left({"not_after": in_ten_days}) == 10.0
    assert days_left({"expires": "2026-12-04T12:00:00Z"}) == -1.0
    assert days_left({}) is None


def test_parse_prometheus() -> None:
    samples = {s["key"]: s for s in parse_prometheus(load_metrics_fixture())}

    uptime = samples["node64_uptime_seconds|"]
    assert uptime["value"] == 104802.46
    assert uptime["help"] == "Laufzeit seit dem Start."
    assert uptime["labels"] == {}

    assert samples["node64_data_disk_free_bytes|"]["value"] == 558831841280.0

    labeled = samples["node64_cert_auto_renew|cert_id=5,name=*.example.org,source=upload"]
    assert labeled["labels"] == {"cert_id": "5", "name": "*.example.org", "source": "upload"}

    assert "node64_query_duration_seconds_bucket|le=0.1" in samples
    assert "go_goroutines|" in samples
    # NaN wird verworfen
    assert not any(k.startswith("node64_broken") for k in samples)
