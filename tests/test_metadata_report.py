from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from immich_audit.compare import compare
from immich_audit.config import Config
from immich_audit.metadata import actual_metadata, description, equal, source_metadata
from immich_audit.model import Asset, Audit, Entry, Source
from immich_audit.report import build, finding_key, save
from immich_audit.strict_json import canonical
from immich_audit.working import Working


@pytest.mark.parametrize(
    "profile,present,value,expected",
    [
        ("default", False, None, None),
        ("default", True, None, None),
        ("default", True, False, False),
        ("immich-go", False, None, False),
        ("immich-go", True, None, None),
    ],
)
def test_absent_null_false(profile: str, present: bool, value: Any, expected: Any) -> None:
    data = {"favorited": value} if present else {}
    entry = Entry(Source("s", "/p", "a.json"), "photo_sidecar", data=data)
    source_metadata(Audit(1), entry, profile)
    assert entry.expected.get("favorite") == expected
    assert ("favorite" in entry.expected) == (expected is not None)


def test_gps_conflict_and_profile_precedence() -> None:
    data = {
        "geoData": {"latitude": 1, "longitude": 2},
        "geoDataExif": {"latitude": 3, "longitude": 4},
    }
    default = Entry(Source("s", "/p", "a.json"), "photo_sidecar", data=data)
    profile = Entry(Source("s", "/p", "a.json"), "photo_sidecar", data=data)
    source_metadata(Audit(1), default, "default")
    source_metadata(Audit(1), profile, "immich-go")
    assert default.conflicts == {"gps"}
    assert profile.resolved == {"gps"}
    assert profile.expected["gps"] == data["geoDataExif"]


def test_normalization_preserves_internal_and_unicode_whitespace() -> None:
    assert description(" \t\r\nhi  there\rnext\r\n\t ") == "hi  there\nnext"
    assert description("\u00a0hi\u00a0") == "\u00a0hi\u00a0"
    assert equal(
        "gps", {"latitude": 0, "longitude": 0}, {"latitude": 0.00001, "longitude": -0.00001}
    )
    assert not equal(
        "gps", {"latitude": 0, "longitude": 0}, {"latitude": 0.000010001, "longitude": 0}
    )


def test_negative_capture_floor() -> None:
    actual = actual_metadata(
        {
            "fileCreatedAt": "1969-12-31T23:59:59.999999Z",
            "isFavorite": False,
            "visibility": "archive",
        }
    )
    assert actual["capture_time"] == -1
    assert actual["description"] == "" and actual["gps"] is None


def test_missing_is_suppressed_without_complete_inventory() -> None:
    entry = Entry(Source("s", "/p", "a.jpg", 0, "a" * 40), "media", "processed")
    audit = Audit(1, entries=[entry])
    compare(audit, [entry])
    assert not any(f["kind"] == "missing" for f in audit.findings)
    audit.assets_complete = True
    compare(audit, [entry])
    assert [f["kind"] for f in audit.findings] == ["missing"]


def test_each_matching_record_compared_and_aggregate_differs() -> None:
    entry = Entry(
        Source("s", "/p", "a.jpg", 0, "a" * 40), "media", "processed", expected={"favorite": True}
    )
    first = Asset("a", "owner", "a.jpg", "a" * 40, None, {}, {"favorite": True})
    second = Asset("b", "owner", "a.jpg", "a" * 40, None, {}, {"favorite": False})
    audit = Audit(1, assets={"b": second, "a": first})
    compare(audit, [entry])
    assert [a.id for a in entry.matches] == ["a", "b"]
    assert entry.checks["favorite"] == "differs"
    differences = [f for f in audit.findings if f["kind"] == "metadata_differs"]
    assert len(differences) == 1 and differences[0]["immich"][0]["asset_id"] == "b"


def test_changed_duplicate_does_not_hide_independent_difference() -> None:
    entry = Entry(
        Source("s", "/p", "a.jpg", 0, "a" * 40), "media", "processed", expected={"favorite": True}
    )
    changed = Asset("a", "owner", "a.jpg", "a" * 40, None, {}, {"favorite": True}, changed=True)
    valid = Asset("b", "owner", "a.jpg", "a" * 40, None, {}, {"favorite": False})
    audit = Audit(1, assets={"a": changed, "b": valid})
    compare(audit, [entry])
    assert entry.checks["favorite"] == "blocked"
    assert entry.status == "unresolved"
    differences = [f for f in audit.findings if f["kind"] == "metadata_differs"]
    assert [f["immich"][0]["asset_id"] for f in differences] == ["b"]


@given(st.permutations(["a", "b", "c"]))
def test_report_order_and_deduplication(order: list[str]) -> None:
    audit = Audit(1, preflight_ok=True)
    for name in order:
        entry = Entry(Source("s", "/p", name + ".jpg", 0, "a" * 40), "media", "processed")
        audit.entries.append(entry)
        audit.finding("media_without_sidecar", [entry], reason="no_sidecar")
        audit.finding("media_without_sidecar", [entry], reason="no_sidecar")
    config = Config(
        [], "https://example.invalid", Path("unused.json"), None, "default", False, "secret"
    )
    report = build(audit, config, "2026-01-01T00:00:00.000Z", [], requests=0, pages=0)
    assert [e["source"]["path"] for e in report["observations"]] == ["a.jpg", "b.jpg", "c.jpg"]
    assert report["summary"]["issues"] == 3
    assert report["findings"] == sorted(report["findings"], key=finding_key)
    assert len({canonical(f) for f in report["findings"]}) == 3


def test_atomic_save_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    save({"first": 1}, path)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        save({"second": 2}, path)
    assert path.read_bytes() == before == b'{\n  "first": 1\n}\n'
    assert list(tmp_path.iterdir()) == [path]


def test_limitations_generate_one_finding_and_incomplete_report() -> None:
    audit = Audit(1, preflight_ok=True)
    audit.gap("request_failed", "assets")
    audit.gap("request_failed", "assets")
    config = Config([], "https://example.invalid", Path("unused"), None, "default", False, "secret")
    report = build(audit, config, "2026-01-01T00:00:00.000Z", [], requests=0, pages=0)
    assert not report["coverage"]["complete"]
    assert report["summary"]["by_kind"]["not_inspected"] == 1
    assert report["findings"][0]["stage"] == "assets"


def test_cache_rebuilt_and_credentials_redacted(tmp_path: Path) -> None:
    path = tmp_path / "working.sqlite"
    key = "SENTINEL-PRIVATE"
    audit = Audit(1)
    audit.findings.append({"expected": key})
    cache = Working(path, key)
    try:
        cache.open()
        cache.snapshot(audit)
    finally:
        cache.close()
    assert key.encode() not in path.read_bytes()
    cache = Working(path, key)
    try:
        cache.open()
        cache.snapshot(Audit(1))
    finally:
        cache.close()
    import sqlite3

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM audit_findings").fetchone()[0] == 0
    assert json.loads(canonical({"ok": True})) == {"ok": True}
