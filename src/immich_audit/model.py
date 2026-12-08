from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

FIELDS = ("capture_time", "gps", "description", "favorite", "archived")
EXTENSIONS = tuple(
    sorted(
        ".jpg .jpeg .png .gif .webp .heic .heif .avif .tif .tiff .bmp .dng "
        ".mp4 .mov .m4v .avi .mkv .webm .3gp .mts .m2ts".split()
    )
)
EXCLUSIONS = sorted(
    [
        "locked_assets",
        "server_trash",
        "other_owners",
        "shared_only_albums",
        "legacy_path_checksums",
        "transformed_motion_components",
        "importer_album_enrichment",
    ]
)
KINDS = tuple(
    sorted(
        [
            "missing",
            "metadata_differs",
            "album_missing",
            "album_membership_missing",
            "sidecar_orphan",
            "media_without_sidecar",
            "takeout_duplicate",
            "server_duplicate",
            "invalid_input",
            "ambiguous",
            "related_copy",
            "intentional_exclusion",
            "not_inspected",
            "source_conflict",
        ]
    )
)
INFO = {
    "takeout_duplicate",
    "server_duplicate",
    "related_copy",
    "intentional_exclusion",
    "source_conflict",
}


@dataclass(frozen=True)
class Source:
    series: str
    input: str
    path: str
    entry: int | None = None
    sha1: str | None = None

    def key(self) -> tuple[str, str, str, int]:
        return self.series, self.input, self.path, -1 if self.entry is None else self.entry

    def json(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "input": self.input,
            "path": self.path,
            "entry": self.entry,
            "sha1": self.sha1,
        }


@dataclass
class Entry:
    source: Source
    role: str = "ignored"
    status: str = "ignored"
    data: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)
    association_timestamp: int | None = None
    candidate_fields: set[str] = field(default_factory=set)
    blocked: set[str] = field(default_factory=set)
    sidecars: list[Entry] = field(default_factory=list)
    associated: list[Entry] = field(default_factory=list)
    candidate: bool = False
    ambiguous: bool = False
    used: bool = False
    conflicts: set[str] = field(default_factory=set)
    resolved: set[str] = field(default_factory=set)
    matches: list[Asset] = field(default_factory=list)
    checks: dict[str, str] = field(
        default_factory=lambda: {
            **dict.fromkeys(FIELDS, "not_applicable"),
            "albums": "not_applicable",
        }
    )

    @property
    def directory(self) -> tuple[str, str]:
        return self.source.series, self.source.path.rpartition("/")[0]

    @property
    def name(self) -> str:
        return self.source.path.rsplit("/", 1)[-1]

    def json(self) -> dict[str, Any]:
        return {
            "source": self.source.json(),
            "role": self.role,
            "status": self.status,
            "matches": [a.json() for a in sorted(self.matches, key=lambda a: a.id)],
            "sidecars": sources(s.source for s in self.sidecars),
            "checks": self.checks,
        }


@dataclass
class Asset:
    id: str
    owner: str
    name: str
    sha1: str
    live: str | None
    raw: dict[str, Any]
    actual: dict[str, Any]
    changed: bool = False
    invalid_fields: set[str] = field(default_factory=set)

    def json(self) -> dict[str, Any]:
        return {
            "asset_id": self.id,
            "owner_id": self.owner,
            "original_file_name": self.name,
            "sha1": self.sha1,
            "live_photo_video_id": self.live,
        }


@dataclass
class SourceAlbum:
    series: str
    path: str
    title: str | None
    metadata: list[Entry]
    members: dict[str, list[Entry]] = field(default_factory=dict)
    ids: list[str] = field(default_factory=list)
    ambiguous: bool = False

    def json(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "path": self.path,
            "title": self.title,
            "immich_ids": sorted(set(self.ids)),
        }


def sources(values: Iterable[Source]) -> list[dict[str, Any]]:
    unique: dict[tuple[str, str, str, int], Source] = {s.key(): s for s in values}
    return [unique[k].json() for k in sorted(unique)]


@dataclass
class Audit:
    inputs_total: int
    started: float = field(default_factory=time.monotonic)
    stage: str = "preflight"
    entries: list[Entry] = field(default_factory=list)
    assets: dict[str, Asset] = field(default_factory=dict)
    findings: list[dict[str, Any]] = field(default_factory=list)
    limitations: list[dict[str, Any]] = field(default_factory=list)
    entries_total: int = 0
    media_hashed: int = 0
    sidecars_parsed: int = 0
    input_bytes: int = 0
    owner: str | None = None
    version: str | None = None
    denied: bool = False
    global_stop: bool = False
    assets_complete: bool = False
    preflight_ok: bool = False

    def finding(
        self,
        kind: str,
        refs: list[Entry] | None = None,
        *,
        confidence: str = "exact",
        assets: list[Asset] | None = None,
        album: SourceAlbum | None = None,
        field_name: str | None = None,
        expected: Any = None,
        actual: Any = None,
        reason: str | None = None,
        stage: str | None = None,
    ) -> None:
        self.findings.append(
            {
                "kind": kind,
                "confidence": confidence,
                "takeout": sources(e.source for e in refs or []),
                "immich": [a.json() for a in sorted(assets or [], key=lambda a: a.id)],
                "album": album.json() if album else None,
                "field": field_name,
                "expected": expected,
                "actual": actual,
                "reason": reason,
                "stage": stage,
            }
        )

    def gap(
        self,
        code: str,
        stage: str,
        source: Source | None = None,
        asset_id: str | None = None,
        album_id: str | None = None,
        field_name: str | None = None,
    ) -> None:
        self.limitations.append(
            {
                "code": code,
                "stage": stage,
                "source": source.json() if source else None,
                "asset_id": asset_id,
                "album_id": album_id,
                "field": field_name,
            }
        )

    def invalid(self, entry: Entry, reason: str, field_name: str | None = None) -> None:
        if field_name is None:
            entry.role = "invalid"
            entry.status = "invalid"
        else:
            entry.status = "unresolved"
            entry.blocked.add(field_name)
        self.finding("invalid_input", [entry], reason=reason, field_name=field_name)
        code = "limit_exceeded" if reason == "limit_exceeded" else "invalid_input"
        self.gap(code, "input", source=entry.source, field_name=field_name)

    def time_ok(self) -> bool:
        if self.global_stop:
            return False
        if time.monotonic() - self.started > 86400:
            self.gap("limit_exceeded", self.stage)
            self.global_stop = True
            return False
        return True
