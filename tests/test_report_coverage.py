from __future__ import annotations

from pathlib import Path

import pytest

from immich_audit.config import Config
from immich_audit.model import Audit, Entry, Source, SourceAlbum
from immich_audit.report import build


@pytest.mark.parametrize("album_id", ["al-1", "unknown"])
def test_membership_limitation_preserves_known_source_album(album_id: str) -> None:
    metadata = Entry(Source("s", "/p", "album/meta.json"), "album_sidecar", "processed")
    album = SourceAlbum("s", "album", "Trip", [metadata], ids=["al-1"])
    audit = Audit(1, preflight_ok=True)
    audit.gap("request_failed", "membership", album_id=album_id)
    config = Config([], "https://example.invalid", Path("unused"), None, "default", False, "secret")
    report = build(audit, config, "2026-01-01T00:00:00.000Z", [album], requests=0, pages=0)
    finding = report["findings"][0]
    assert finding["album"] == (album.json() if album_id == "al-1" else None)
    assert finding["takeout"] == finding["immich"] == []
    assert finding["stage"] == "membership"
    limitation = report["coverage"]["limitations"][0]
    assert limitation["album_id"] == album_id
    assert limitation["source"] is None
    assert not report["coverage"]["complete"]
