from __future__ import annotations

from immich_audit.albums import compare_albums, resolve_albums, source_albums
from immich_audit.model import Asset, Audit, Entry, Source, SourceAlbum


def test_album_sidecar_only_membership_keeps_all_evidence() -> None:
    digest = "a" * 40
    media = Entry(Source("s", "/p", "year/a.jpg", 0, digest), "media", "processed")
    member = Entry(
        Source("s", "/p", "album/a.jpg.json", 1),
        "photo_sidecar",
        "processed",
        associated=[media],
        used=True,
        candidate=True,
    )
    metadata = Entry(
        Source("s", "/p", "album/localized.json", 2),
        "album_sidecar",
        "processed",
        data={"albumData": {"title": "Trip"}},
    )
    asset = Asset("a", "owner", "a.jpg", digest, None, {}, {})
    media.matches = [asset]
    audit = Audit(1, entries=[media, member, metadata])
    albums = source_albums(audit, [media])
    server = {"album": {"title": "Trip"}}
    resolve_albums(audit, albums, server, True)
    compare_albums(audit, albums, [media], {"album": (set(), True)}, True, True)
    finding = audit.findings[0]
    assert finding["kind"] == "album_membership_missing"
    assert finding["confidence"] == "candidate"
    assert [s["path"] for s in finding["takeout"]] == [
        "album/a.jpg.json",
        "album/localized.json",
        "year/a.jpg",
    ]


def test_duplicate_source_title_wins_over_absence() -> None:
    first = Entry(Source("s", "/p", "a/meta.json"), "album_sidecar", "processed")
    second = Entry(Source("s", "/p", "b/meta.json"), "album_sidecar", "processed")
    albums = [SourceAlbum("s", "a", "Trip", [first]), SourceAlbum("s", "b", "Trip", [second])]
    audit = Audit(1)
    resolve_albums(audit, albums, {}, True)
    assert [f["kind"] for f in audit.findings] == ["ambiguous", "ambiguous"]
    assert len(audit.limitations) == 2
    assert all(len(f["takeout"]) == 2 for f in audit.findings)


def test_failed_membership_never_becomes_absence() -> None:
    media = Entry(Source("s", "/p", "album/a.jpg", 0, "a" * 40), "media", "processed")
    media.matches = [Asset("a", "owner", "a.jpg", "a" * 40, None, {}, {})]
    metadata = Entry(Source("s", "/p", "album/meta.json"), "album_sidecar", "processed")
    album = SourceAlbum("s", "album", "Trip", [metadata], {"a" * 40: [media]}, ["al"])
    audit = Audit(1)
    compare_albums(audit, [album], [media], {"al": (set(), False)}, True, True)
    assert media.checks["albums"] == "blocked"
    assert media.status == "unresolved"
    assert not audit.findings
