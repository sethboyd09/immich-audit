from __future__ import annotations

import json
import os
import tempfile
import time
from collections import Counter
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .model import EXCLUSIONS, EXTENSIONS, INFO, KINDS, Audit, SourceAlbum
from .strict_json import canonical
from .working import JsonRows


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def optional(value: Any) -> tuple[int, Any]:
    return (0, "") if value is None else (1, value)


def source_key(value: dict[str, Any]) -> tuple[Any, ...]:
    return value["series"], value["input"], value["path"], optional(value["entry"])


def finding_key(value: Mapping[str, Any]) -> tuple[Any, ...]:
    album = value["album"]
    album_key = (
        (0,)
        if album is None
        else (
            1,
            album["series"],
            album["path"],
            optional(album["title"]),
            tuple(album["immich_ids"]),
        )
    )
    return (
        value["kind"],
        tuple(source_key(s) for s in value["takeout"]),
        tuple(a["asset_id"] for a in value["immich"]),
        album_key,
        optional(value["field"]),
        optional(value["stage"]),
        optional(value["reason"]),
        canonical(value["expected"]),
        canonical(value["actual"]),
    )


def limitation_key(value: dict[str, Any]) -> tuple[Any, ...]:
    source = (0,) if value["source"] is None else (1, *source_key(value["source"]))
    return (
        value["code"],
        value["stage"],
        source,
        optional(value["asset_id"]),
        optional(value["album_id"]),
        optional(value["field"]),
    )


def build(
    audit: Audit,
    config: Config,
    started: str,
    albums: list[SourceAlbum],
    *,
    requests: int,
    pages: int,
    stream_observations: bool = False,
) -> dict[str, Any]:
    """Build an eager report by default; streaming mode defers both large row arrays."""
    limitations = sorted({canonical(g): g for g in audit.limitations}.values(), key=limitation_key)
    album_sources = {e.source.key(): a for a in albums for e in a.metadata}
    album_ids = {album_id: a for a in albums for album_id in a.ids}
    for gap in limitations:
        source = gap["source"]
        asset = audit.assets.get(gap["asset_id"])
        album = album_ids.get(gap["album_id"])
        if source is not None and gap["stage"] == "compare":
            key = (
                source["series"],
                source["input"],
                source["path"],
                -1 if source["entry"] is None else source["entry"],
            )
            album = album_sources.get(key)
        audit.findings.append(
            {
                "kind": "not_inspected",
                "confidence": "exact",
                "takeout": [source] if source is not None else [],
                "immich": [asset.json()] if asset else [],
                "album": album.json() if album else None,
                "field": gap["field"],
                "expected": None,
                "actual": None,
                "reason": gap["code"],
                "stage": gap["stage"],
            }
        )
    # Equal findings have equal sort keys. Deduplicate within each group so canonical
    # strings live for only one group, rather than for the entire finding inventory.
    findings: list[Mapping[str, Any]] = []
    for _, group in groupby(sorted(audit.findings, key=finding_key), key=finding_key):
        seen: set[str] = set()
        for finding in group:
            signature = canonical(dict(finding))
            if signature not in seen:
                seen.add(signature)
                findings.append(finding)
    counted = Counter(f["kind"] for f in findings)
    summary = {
        "by_kind": {k: counted[k] for k in KINDS},
        "issues": sum(counted[k] for k in KINDS if k not in INFO),
        "info": sum(counted[k] for k in INFO),
    }
    observations = JsonRows(
        lambda: (e.json() for e in sorted(audit.entries, key=lambda e: e.source.key()))
    )
    finding_rows = JsonRows(lambda: (dict(f) for f in findings))
    return {
        "schema_version": 1,
        "run": {
            "tool_version": __version__,
            "server_version": audit.version,
            "started_at": started,
            "finished_at": timestamp(),
            "profile": config.profile,
            "server_url": config.server,
            "search_pages": pages,
            "requests": requests,
            "elapsed_ms": max(0, int((time.monotonic() - audit.started) * 1000)),
        },
        "scope": {
            "owner_id": audit.owner,
            "assets": "owner_active_unlocked",
            "albums": "owned",
            "exclusions": EXCLUSIONS,
            "media_extensions": list(EXTENSIONS),
        },
        "coverage": {
            "complete": audit.preflight_ok and not limitations,
            "inputs_total": audit.inputs_total,
            "entries_total": audit.entries_total,
            "media_hashed": audit.media_hashed,
            "sidecars_parsed": audit.sidecars_parsed,
            "server_assets": len(audit.assets),
            "limitations": limitations,
        },
        "summary": summary,
        "observations": observations if stream_observations else list(observations),
        "findings": finding_rows if stream_observations else list(finding_rows),
    }


def chunks(report: dict[str, Any]) -> Iterator[str]:
    """Match json.dumps(indent=2) while allowing lazy top-level row arrays."""
    encoder = json.JSONEncoder(sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
    if not report:
        yield "{}\n"
        return
    yield "{\n"
    for index, (key, value) in enumerate(sorted(report.items())):
        if index:
            yield ",\n"
        yield "  " + encoder.encode(key) + ": "
        if isinstance(value, JsonRows):
            yield "["
            populated = False
            for row in value:
                yield ",\n    " if populated else "\n    "
                populated = True
                for chunk in encoder.iterencode(row):
                    yield chunk.replace("\n", "\n    ")
            yield "\n  ]" if populated else "]"
        else:
            for chunk in encoder.iterencode(value):
                yield chunk.replace("\n", "\n  ")
    yield "\n}\n"


def save(report: dict[str, Any], destination: Path) -> None:
    # Linking a complete same-directory file publishes atomically and fails if the name exists.
    name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            errors="backslashreplace",
            newline="\n",
            dir=destination.parent,
            prefix=".immich-audit-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            name = stream.name
            stream.writelines(chunks(report))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(name, destination)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def exit_code(audit: Audit, report: dict[str, Any]) -> int:
    if audit.denied:
        return 4
    if not report["coverage"]["complete"]:
        return 2
    return 1 if report["summary"]["issues"] else 0
