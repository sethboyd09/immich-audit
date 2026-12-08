from __future__ import annotations

import sqlite3
import sys
from typing import Any

from .albums import compare_albums, memberships, source_albums
from .api import API
from .compare import compare
from .config import Config, UsageError, parse
from .model import Audit, SourceAlbum
from .pairing import pair
from .reader import index_inputs
from .report import build, exit_code, save, timestamp
from .working import Working, redact


def scan(config: Config, audit: Audit, api: API, cache: Working) -> list[SourceAlbum]:
    if not api.preflight():
        return []
    index_inputs(audit, config.inputs)
    if audit.global_stop:
        for entry in audit.entries:
            if entry.role in {"media", "photo_sidecar", "album_sidecar"}:
                entry.status = "unresolved"
        cache.snapshot(audit)
        return []
    media = pair(audit, config.profile)
    source = source_albums(audit, media)
    cache.snapshot(audit)
    if not audit.time_ok():
        return source
    _, inventory_complete = api.traverse()
    details_complete = False
    if not audit.denied and not audit.global_stop:
        details_complete = api.linked_details()
    audit.assets_complete = inventory_complete and details_complete
    server: dict[str, dict[str, Any]] = {}
    listing_complete = False
    if not audit.denied and not audit.global_stop:
        server, listing_complete = api.albums()
    results: dict[str, tuple[set[str], bool]] = {}
    stable = False
    if not audit.denied and not audit.global_stop:
        results, stable = memberships(audit, api, source, server, listing_complete)
    compare(audit, media)
    compare_albums(audit, source, media, results, listing_complete, stable)
    audit.time_ok()
    cache.snapshot(audit)
    return source


def main(argv: list[str] | None = None) -> int:
    try:
        config = parse(argv)
    except UsageError as exc:
        print(exc.guidance or "Invalid configuration or unavailable output/cache.", file=sys.stderr)
        return 3
    except (OSError, EOFError):
        print("Invalid configuration or unavailable output/cache.", file=sys.stderr)
        return 3
    audit = Audit(len(config.inputs))
    started = timestamp()
    api = API(config.server, config.key, audit)
    cache = Working(config.cache, config.key)
    source: list[SourceAlbum] = []
    try:
        try:
            cache.open()
            source = scan(config, audit, api, cache)
        finally:
            try:
                api.close()
            finally:
                cache.close()
    except (OSError, sqlite3.Error):
        print("Report/cache I/O failed.", file=sys.stderr)
        return 3
    except Exception:
        # The sole broad boundary preserves partial coverage and never prints exception text.
        audit.gap("internal_error", audit.stage)
    audit.time_ok()
    report: dict[str, Any] = redact(
        build(
            audit,
            config,
            started,
            source,
            requests=api.requests,
            pages=api.pages,
            stream_observations=True,
        ),
        config.key,
    )
    try:
        save(report, config.out)
    except OSError:
        print("Report/cache I/O failed.", file=sys.stderr)
        return 3
    if config.text:
        summary = report["summary"]
        coverage = report["coverage"]
        print(
            f"complete={str(coverage['complete']).lower()} issues={summary['issues']} "
            f"info={summary['info']} limitations={len(coverage['limitations'])}"
        )
    return exit_code(audit, report)
