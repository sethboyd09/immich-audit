from __future__ import annotations

import base64
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import httpx
import pytest

from immich_audit import cli
from immich_audit.albums import compare_albums, memberships, resolve_albums, source_albums
from immich_audit.api import API
from immich_audit.compare import compare
from immich_audit.config import parse
from immich_audit.model import Asset, Audit, Entry, Source, SourceAlbum
from immich_audit.pairing import pair

KEY = "PRIVATE-SENTINEL-do-not-leak"
DIGEST = (b"a" * 20).hex()


def raw_asset(**updates: Any) -> dict[str, Any]:
    return {
        "id": "a",
        "ownerId": "owner",
        "originalFileName": "a.jpg",
        "checksum": base64.b64encode(b"a" * 20).decode(),
        "updatedAt": "2026-01-01T00:00:00Z",
        "fileCreatedAt": "1970-01-01T00:00:10Z",
        "isTrashed": False,
        "isFavorite": False,
        "visibility": "timeline",
        **updates,
    }


def medium(path: str, series: str = "s") -> Entry:
    entry = Entry(Source(series, "/p", path, sha1=DIGEST), "media", "processed")
    entry.checks = dict.fromkeys(entry.checks, "unavailable")
    return entry


def metadata(path: str, title: str) -> Entry:
    return Entry(
        Source("s", "/p", path + "/metadata.json"),
        "album_sidecar",
        "processed",
        data={"title": title},
    )


def album_row(album_id: str, title: str, count: int = 0) -> dict[str, Any]:
    return {
        "id": album_id,
        "albumName": title,
        "assetCount": count,
        "albumUsers": [{"role": "owner", "user": {"id": "owner"}}],
    }


def test_zero_timestamp_remains_album_association_evidence() -> None:
    media = medium("year/a.jpg")
    data = {"title": "a.jpg", "url": "", "photoTakenTime": {"timestamp": "0"}}
    paired = Entry(Source("s", "/p", "year/a.jpg.json"), "photo_sidecar", data=data)
    linked = Entry(Source("s", "/p", "album/a.jpg.json"), "photo_sidecar", data=data)
    audit = Audit(1, entries=[media, paired, linked, metadata("album", "Trip")])
    pair(audit, "immich-go")
    assert paired.association_timestamp == linked.association_timestamp == 0
    assert "capture_time" not in paired.expected and "capture_time" not in linked.expected
    assert linked.used and linked.candidate and linked.associated == [media]
    assert media.sidecars == [paired]
    assert source_albums(audit, [media])[0].members == {DIGEST: [linked]}
    assert not any(f["kind"] == "sidecar_orphan" for f in audit.findings)


def test_confidence_depends_on_suppliers_of_the_field() -> None:
    media = medium("a.jpg")
    exact = Entry(
        Source("s", "/p", "a.jpg.json"),
        "photo_sidecar",
        data={"url": "", "photoTakenTime": {"timestamp": "10"}},
    )
    candidate = Entry(
        Source("s", "/p", "localized.json"),
        "photo_sidecar",
        data={"url": "", "title": "a.jpg", "description": "source"},
    )
    asset = Asset(
        "a", "owner", "a.jpg", DIGEST, None, {}, {"capture_time": 11, "description": "server"}
    )
    audit = Audit(1, entries=[media, exact, candidate], assets={"a": asset})
    pair(audit, "default")
    compare(audit, [media])
    differences = {f["field"]: f for f in audit.findings if f["kind"] == "metadata_differs"}
    assert media.candidate
    assert differences["capture_time"]["confidence"] == "exact"
    assert differences["description"]["confidence"] == "candidate"
    assert [s["path"] for s in differences["capture_time"]["takeout"]] == ["a.jpg", "a.jpg.json"]


def test_borrowed_edited_metadata_keeps_candidate_confidence() -> None:
    original, edited = medium("a.jpg"), medium("a-edited.jpg")
    sidecar = Entry(
        Source("s", "/p", "a.jpg.json"), "photo_sidecar", data={"url": "", "favorited": True}
    )
    asset = Asset("a", "owner", "a.jpg", DIGEST, None, {}, {"favorite": False})
    audit = Audit(1, entries=[original, edited, sidecar], assets={"a": asset})
    pair(audit, "default")
    compare(audit, [original, edited])
    differences = [f for f in audit.findings if f["kind"] == "metadata_differs"]
    by_path = {f["takeout"][0]["path"]: f["confidence"] for f in differences}
    assert by_path == {"a.jpg": "exact", "a-edited.jpg": "candidate"}


@pytest.mark.parametrize(
    "members,complete,expected",
    [({"a"}, True, "equal"), (set(), True, "differs"), (set(), False, "blocked")],
)
def test_linked_album_checks_reach_associated_media_only(
    members: set[str], complete: bool, expected: str
) -> None:
    media, unrelated = medium("year/a.jpg"), medium("other/a.jpg", "other-series")
    linked = Entry(
        Source("s", "/p", "album/a.jpg.json"),
        "photo_sidecar",
        "processed",
        associated=[media],
        used=True,
        candidate=True,
    )
    asset = Asset("a", "owner", "a.jpg", DIGEST, None, {}, {})
    media.matches = unrelated.matches = [asset]
    audit = Audit(1, entries=[media, unrelated, linked, metadata("album", "Trip")])
    albums = source_albums(audit, [media, unrelated])
    resolve_albums(audit, albums, {"al": {"title": "Trip"}}, True)
    compare_albums(audit, albums, [media, unrelated], {"al": (members, complete)}, True, True)
    assert media.checks["albums"] == expected
    assert unrelated.checks["albums"] == "unavailable"
    assert (media.status == "unresolved") is (expected == "blocked")


@pytest.mark.parametrize("first", ["blocked", "differs"])
def test_album_checks_aggregate_across_linked_albums(first: str) -> None:
    media = medium("year/a.jpg")
    asset = Asset("a", "owner", "a.jpg", DIGEST, None, {}, {})
    media.matches = [asset]
    albums: list[SourceAlbum] = []
    for album_id in ("first", "second"):
        linked = Entry(
            Source("s", "/p", album_id + "/a.jpg.json"),
            "photo_sidecar",
            associated=[media],
        )
        albums.append(SourceAlbum("s", album_id, album_id, [], {DIGEST: [linked]}, [album_id]))
    results: dict[str, tuple[set[str], bool]] = {
        "first": (set(), first != "blocked"),
        "second": ({"a"}, True),
    }
    compare_albums(Audit(1), albums, [media], results, True, True)
    assert media.checks["albums"] == first


@pytest.mark.parametrize(
    "updates", [{"ownerId": "other"}, {"isTrashed": True}, {"visibility": "locked"}]
)
def test_scope_transition_during_membership_blocks_original(updates: dict[str, Any]) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raw = raw_asset() if calls == 1 else raw_asset(**updates)
        return httpx.Response(200, json={"assets": {"items": [raw], "nextCursor": None}})

    audit = Audit(1, owner="owner")
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        assert api.traverse() == ({"a"}, True)
        original = audit.assets["a"]
        signature = original.signature
        audit.assets_complete = True
        assert api.traverse("al") == (set(), False)
        assert audit.assets["a"] is original and original.changed
        assert original.owner == "owner" and original.signature == signature
        assert not audit.assets_complete
        media = medium("album/a.jpg")
        media.expected = {"favorite": True}
        compare(audit, [media])
        album = SourceAlbum("s", "album", "Trip", [], {DIGEST: [media]}, ["al"])
        compare_albums(audit, [album], [media], {"al": (set(), False)}, True, True)
        assert media.checks["favorite"] == media.checks["albums"] == "blocked"
        assert not any(
            f["kind"] in {"metadata_differs", "album_membership_missing"} for f in audit.findings
        )
        assert audit.limitations == [
            {
                "code": "inventory_changed",
                "stage": "membership",
                "source": None,
                "asset_id": None,
                "album_id": "al",
                "field": None,
            }
        ]
    finally:
        api.close()


@pytest.mark.parametrize("initially_missing", [False, True])
def test_late_album_list_change_suppresses_absence(initially_missing: bool) -> None:
    listings = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal listings
        if request.url.path.endswith("/albums"):
            listings += 1
            rows = (
                [] if initially_missing and listings == 1 else [album_row("al", "Trip", listings)]
            )
            return httpx.Response(200, json=rows)
        return httpx.Response(200, json={"assets": {"items": [], "nextCursor": None}})

    media, meta = medium("album/a.jpg"), metadata("album", "Trip")
    media.matches = [Asset("a", "owner", "a.jpg", DIGEST, None, {}, {})]
    audit = Audit(1, owner="owner", entries=[media, meta])
    source = source_albums(audit, [media])
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        server, complete = api.albums()
        results, stable = memberships(audit, api, source, server, complete)
        compare_albums(audit, source, [media], results, complete, stable)
        assert not stable
        assert media.status == "unresolved" and media.checks["albums"] == "blocked"
        assert not any(
            f["kind"] in {"album_missing", "album_membership_missing"} for f in audit.findings
        )
        assert any(
            g["code"] == "inventory_changed" and g["stage"] == "albums" for g in audit.limitations
        )
    finally:
        api.close()


def test_later_membership_change_invalidates_earlier_absence() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/albums"):
            return httpx.Response(200, json=[album_row("a", "First"), album_row("b", "Second")])
        import json

        album_id = json.loads(request.content)["filter"]["albumIds"]["any"][0]
        rows = [] if album_id == "a" else [raw_asset(isFavorite=True)]
        return httpx.Response(200, json={"assets": {"items": rows, "nextCursor": None}})

    media = [medium("first/a.jpg"), medium("second/a.jpg")]
    audit = Audit(
        1, owner="owner", entries=[*media, metadata("first", "First"), metadata("second", "Second")]
    )
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        original = api.accept_asset(raw_asset())
        assert original is not None
        api.remember(original)
        audit.assets_complete = True
        source = source_albums(audit, media)
        server, complete = api.albums()
        results, stable = memberships(audit, api, source, server, complete)
        assert results["a"] == (set(), True) and not results["b"][1]
        assert stable and original.changed
        compare(audit, media)
        compare_albums(audit, source, media, results, complete, stable)
        assert all(e.checks["albums"] == "blocked" and e.status == "unresolved" for e in media)
        assert not any(f["kind"] == "album_membership_missing" for f in audit.findings)
    finally:
        api.close()


@pytest.mark.parametrize("status", [403, 404])
def test_failed_album_relist_cannot_confirm_missing(status: int) -> None:
    api = API(
        "https://example.invalid",
        KEY,
        Audit(1, owner="owner"),
        httpx.MockTransport(lambda request: httpx.Response(status)),
    )
    source = [SourceAlbum("s", "album", "Trip", [metadata("album", "Trip")])]
    try:
        results, stable = memberships(api.audit, api, source, {}, True)
        compare_albums(api.audit, source, [], results, True, stable)
        assert not stable and not any(f["kind"] == "album_missing" for f in api.audit.findings)
    finally:
        api.close()


def test_missing_album_waits_for_stable_relist() -> None:
    media, meta = medium("album/a.jpg"), metadata("album", "Trip")
    audit = Audit(1, owner="owner", entries=[media, meta])
    source = source_albums(audit, [media])
    api = API(
        "https://example.invalid",
        KEY,
        audit,
        httpx.MockTransport(lambda request: httpx.Response(200, json=[])),
    )
    try:
        results, stable = memberships(audit, api, source, {}, True)
        assert stable and not audit.findings
        compare_albums(audit, source, [media], results, True, stable)
        assert [f["kind"] for f in audit.findings] == ["album_missing"]
        assert media.checks["albums"] == "differs"
    finally:
        api.close()


@pytest.mark.parametrize("key", ["x", "1234567"])
def test_short_key_refused_before_network_or_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    root = tmp_path / "input"
    root.mkdir()
    out = tmp_path / "report.json"
    monkeypatch.setenv("IMMICH_API_KEY", key)
    network = Mock(side_effect=AssertionError("network initialized"))
    monkeypatch.setattr(cli, "API", network)
    assert (
        cli.main(
            ["scan", "--takeout", f"s={root}", "--server", "http://localhost", "--out", str(out)]
        )
        == 3
    )
    network.assert_not_called()
    assert not out.exists()
    assert capsys.readouterr().err == "Invalid configuration or unavailable output/cache.\n"


def test_minimum_key_length_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "input"
    root.mkdir()
    monkeypatch.setenv("IMMICH_API_KEY", "12345678")
    config = parse(
        [
            "scan",
            "--takeout",
            f"s={root}",
            "--server",
            "http://localhost",
            "--out",
            str(tmp_path / "report.json"),
        ]
    )
    assert config.key == "12345678"
