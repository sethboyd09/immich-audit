from __future__ import annotations

import io
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from immich_audit.albums import source_albums
from immich_audit.api import API
from immich_audit.config import Config
from immich_audit.metadata import source_metadata
from immich_audit.model import (
    CHECK_FIELDS,
    CHECK_STATES,
    Asset,
    Audit,
    Checks,
    Entry,
    Finding,
    Source,
    SourceAlbum,
)
from immich_audit.reader import read_entry
from immich_audit.report import build, chunks, finding_key, save
from immich_audit.strict_json import canonical
from immich_audit.working import JsonRows, Working, redact


@pytest.mark.parametrize("initial", CHECK_STATES)
def test_compact_checks_preserve_every_field_and_state(initial: str) -> None:
    checks = Checks(initial)
    reference = dict.fromkeys(CHECK_FIELDS, initial)
    for field in CHECK_FIELDS:
        for state in CHECK_STATES:
            checks[field] = state
            reference[field] = state
            assert dict(checks) == reference
    with pytest.raises(KeyError):
        checks["unknown"] = "equal"
    with pytest.raises(KeyError):
        _ = checks["unknown"]
    with pytest.raises(ValueError):
        checks["favorite"] = "unknown"
    assert dict(checks) == reference


def test_shared_empty_fields_do_not_leak_between_entries() -> None:
    first, second = Entry(Source("s", "/p", "a")), Entry(Source("s", "/p", "b"))
    assert first.blocked is second.blocked
    assert first.data is second.data
    first.blocked |= {"favorite"}
    first.conflicts |= {"gps"}
    first.resolved |= {"gps"}
    first.candidate_fields |= {"description"}
    first.checks["favorite"] = "equal"
    assert not (second.blocked or second.conflicts or second.resolved or second.candidate_fields)
    assert second.checks["favorite"] == "not_applicable"


@pytest.mark.parametrize("profile", ["default", "immich-go"])
def test_sidecar_retains_extracted_values_and_pairing_evidence(profile: str) -> None:
    raw = {
        "title": "a.jpg",
        "url": "unused",
        "trashed": True,
        "photoTakenTime": {"timestamp": "10", "formatted": "unused"},
        "description": " first\r\nsecond ",
        "favorited": True,
        "archived": False,
        "geoData": {"latitude": 1, "longitude": 2, "altitude": 30},
        "unneeded": {"large": ["unused"] * 100},
    }
    entry = Entry(Source("s", "/p", "a.jpg.json"))
    audit = Audit(1)
    read_entry(audit, entry, io.BytesIO(json.dumps(raw).encode()))
    assert "unneeded" not in entry.data and "url" not in entry.data
    source_metadata(audit, entry, profile)
    assert entry.data == {"title": "a.jpg", "trashed": True}
    assert entry.expected == {
        "capture_time": 10,
        "description": "first\nsecond",
        "favorite": True,
        "archived": False,
        "gps": {"latitude": 1.0, "longitude": 2.0},
    }
    assert entry.association_timestamp == 10
    assert not audit.findings


@pytest.mark.parametrize(
    "raw,title",
    [
        ({"title": "Trip", "unused": ["large"]}, "Trip"),
        ({"title": "Outer", "albumData": {"title": "Inner"}}, "Inner"),
        ({"title": "Outer", "albumData": None}, None),
        ({"title": "Outer", "albumData": {"title": 123}}, None),
    ],
)
def test_album_projection_preserves_nested_title_precedence(
    raw: dict[str, Any],
    title: str | None,
) -> None:
    entry = Entry(Source("s", "/p", "album/metadata.json"))
    audit = Audit(1, entries=[entry])
    read_entry(audit, entry, io.BytesIO(json.dumps(raw).encode()))
    album = source_albums(audit, [])[0]
    assert album.title == title
    assert album.ambiguous == (title is None)
    assert entry.data == {"title": title}


def test_asset_signature_is_fixed_size_and_does_not_retain_raw_tree() -> None:
    raw: dict[str, Any] = {"exifInfo": {"latitude": 1}, "actual": {"favorite": True}}
    asset = Asset("a", "owner", "a.jpg", "a" * 40, None, raw, {"favorite": True})
    before = asset.signature
    reordered = {"actual": {"favorite": True}, "exifInfo": {"latitude": 1}}
    assert Asset("a", "owner", "a.jpg", "a" * 40, None, reordered, {}).signature == before
    raw["exifInfo"]["latitude"] = 2
    assert asset.signature == before
    assert Asset("a", "owner", "a.jpg", "a" * 40, None, raw, {}).signature != before
    assert len(before) == 32
    assert not hasattr(asset, "raw") and not hasattr(asset, "__dict__")


def test_compact_finding_preserves_evidence_at_creation(tmp_path: Path) -> None:
    audit = Audit(1)
    entry = Entry(Source("s", "/p", "a.jpg"))
    asset = Asset("a", "owner", "a.jpg", "a" * 40, None, {}, {})
    album = SourceAlbum("s", "trip", "Trip", [], ids=["first"])
    audit.finding("missing", [entry, entry], assets=[asset], album=album)
    finding = audit.findings[0]
    assert isinstance(finding, Finding)
    assert finding.takeout[0] is entry.source
    before = dict(finding)
    entry.source = replace(entry.source, sha1="b" * 40)
    asset.name = "changed.jpg"
    album.ids.append("second")
    assert dict(finding) == before
    assert finding["takeout"] == [Source("s", "/p", "a.jpg").json()]
    assert finding["immich"][0]["original_file_name"] == "a.jpg"
    assert finding["album"]["immich_ids"] == ["first"]
    cache_path = tmp_path / "working.sqlite"
    cache = Working(cache_path, "PRIVATE-SENTINEL")
    try:
        cache.open()
        cache.snapshot(audit)
    finally:
        cache.close()
    with sqlite3.connect(cache_path) as connection:
        payload = connection.execute("SELECT payload FROM audit_findings").fetchone()[0]
    assert json.loads(payload) == before


def test_inventory_change_detected_even_when_normalized_metadata_is_equal() -> None:
    audit = Audit(1, owner="owner")
    api = API("https://example.invalid", "PRIVATE-SENTINEL", audit)
    raw: dict[str, Any] = {
        "id": "a",
        "ownerId": "owner",
        "originalFileName": "a.jpg",
        "checksum": "YWFhYWFhYWFhYWFhYWFhYWFhYWE=",
        "updatedAt": "same",
        "isTrashed": False,
        "isFavorite": False,
        "visibility": "timeline",
        "fileCreatedAt": "1970-01-01T00:00:10Z",
        "exifInfo": {"description": " first\r\nsecond "},
    }
    try:
        first = api.accept_asset(raw)
        raw["exifInfo"] = {"description": "first\nsecond"}
        second = api.accept_asset(raw)
        assert first is not None and second is not None
        assert first.owner is audit.owner and second.owner is audit.owner
        assert first.actual == second.actual
        assert api.remember(first)
        assert not api.remember(second) and first.changed
    finally:
        api.close()


@pytest.mark.parametrize(
    "report",
    [
        {},
        {"z": [], "a": {}, "nested": [{"empty": [], "object": {}}]},
        {
            "unicode": "\u00e9\U0001f4f7\udcff",
            "escape": 'line\n\t"\\',
            "numbers": [None, True, False, -1, 1.0, -0.0, 1e100],
        },
    ],
)
def test_streaming_bytes_equal_json_dumps(tmp_path: Path, report: dict[str, Any]) -> None:
    expected = (
        json.dumps(
            report,
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )
    assert "".join(chunks(report)) == expected
    destination = tmp_path / "report.json"
    save(report, destination)
    assert destination.read_bytes() == expected.encode("utf-8", errors="backslashreplace")


@pytest.mark.parametrize("count", [0, 1, 3])
@pytest.mark.parametrize("key", ["PRIVATE-SENTINEL", "observations"])
def test_lazy_report_matches_eager_redaction_and_bytes(
    tmp_path: Path,
    count: int,
    key: str,
) -> None:
    audit = Audit(1, preflight_ok=True)
    for i in reversed(range(count)):
        source = Source(key, "/p", f"{i}-\u00e9\udcff.jpg", i, "a" * 40)
        sidecar = Entry(Source("s", "/p", "a.json"), "photo_sidecar", "processed")
        asset = Asset("a", "owner", key + ".jpg", "a" * 40, None, {}, {})
        entry = Entry(source, "media", "processed", sidecars=[sidecar], matches=[asset])
        entry.checks["favorite"] = "differs"
        audit.entries.append(entry)
        audit.finding("missing", [entry], reason=key)
    config = Config([], "https://example.invalid", Path("unused"), None, "default", False, key)
    lazy = build(audit, config, "fixed", [], requests=0, pages=0, stream_observations=True)
    assert isinstance(lazy["observations"], JsonRows)
    assert isinstance(lazy["findings"], JsonRows)
    eager = {
        **lazy,
        "observations": [e.json() for e in sorted(audit.entries, key=lambda e: e.source.key())],
        "findings": list(lazy["findings"]),
    }
    expected = (
        json.dumps(
            redact(eager, key),
            sort_keys=True,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )
    redacted = redact(lazy, key)
    for i in range(2):
        destination = tmp_path / f"report-{i}.json"
        save(redacted, destination)
        assert destination.read_bytes() == expected.encode("utf-8", errors="backslashreplace")


@pytest.mark.parametrize("stream", [False, True])
def test_finding_sort_and_dedup_bytes_match_canonical_inventory(stream: bool) -> None:
    audit = Audit(1, preflight_ok=True)
    for path, confidence in [("b", "exact"), ("a", "candidate"), ("a", "exact"), ("b", "exact")]:
        entry = Entry(Source("s", "/p", path))
        audit.finding("missing", [entry], confidence=confidence, reason="same")
    original = [dict(f) for f in audit.findings]
    expected = sorted({canonical(f): f for f in original}.values(), key=finding_key)
    config = Config([], "https://example.invalid", Path("unused"), None, "default", False, "key")
    report = build(audit, config, "fixed", [], requests=0, pages=0, stream_observations=stream)
    eager = {**report, "observations": [], "findings": expected}
    assert "".join(chunks(report)) == (
        json.dumps(eager, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    )
    assert report["summary"]["by_kind"]["missing"] == 3


def test_stream_failure_cleans_temp_and_leaves_destination_unpublished(tmp_path: Path) -> None:
    def rows() -> Iterator[dict[str, Any]]:
        yield {"first": "complete"}
        raise OSError("row read failed")

    with pytest.raises(OSError, match="row read failed"):
        save({"observations": JsonRows(rows)}, tmp_path / "report.json")
    assert list(tmp_path.iterdir()) == []


def test_nonfinite_stream_value_still_rejected_and_temp_removed(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save(
            {"observations": JsonRows(lambda: iter([{"number": float("nan")}]))},
            tmp_path / "report.json",
        )
    assert list(tmp_path.iterdir()) == []
