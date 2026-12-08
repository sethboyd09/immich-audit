from __future__ import annotations

import re
from bisect import bisect_left
from pathlib import PurePosixPath

from .metadata import source_metadata
from .model import Audit, Entry


def full_names(name: str) -> set[str]:
    result = {name + ".json", name + ".supplemental-metadata.json"}
    duplicate = re.fullmatch(r"(.*)\(([0-9]+)\)(\.[^.]+)", name)
    if duplicate:
        stem, index, extension = duplicate.groups()
        result.add(f"{stem}{extension}({index}).json")
        result.add(f"{stem}{extension}.supplemental-metadata({index}).json")
    return result


def _select(audit: Audit, sidecar: Entry, candidates: list[Entry], candidate: bool) -> None:
    hashes = {m.source.sha1 for m in candidates}
    if len(hashes) != 1:
        sidecar.ambiguous = True
        for medium in candidates:
            medium.ambiguous = True
        evidence = sorted([sidecar, *candidates], key=lambda e: e.source.key())
        audit.finding("ambiguous", evidence, confidence="ambiguous", reason="sidecar_association")
        audit.gap("association_ambiguous", "compare", evidence[0].source)
        return
    sidecar.used = True
    sidecar.candidate = candidate
    sidecar.associated = candidates
    if not sidecar.blocked:
        sidecar.status = "processed"
    for medium in candidates:
        medium.sidecars.append(sidecar)
        medium.candidate |= candidate
    if candidate:
        audit.gap("association_candidate", "compare", sidecar.source)


def pair(audit: Audit, profile: str) -> list[Entry]:
    media = [e for e in audit.entries if e.role == "media"]
    sidecars = [e for e in audit.entries if e.role == "photo_sidecar"]
    directories: dict[tuple[str, str], list[Entry]] = {}
    literal: dict[tuple[str, str], dict[str, list[Entry]]] = {}
    basenames: dict[tuple[str, str], dict[str, list[Entry]]] = {}
    extensionless: dict[tuple[str, str], dict[str, list[Entry]]] = {}
    prefixes: dict[tuple[str, str], dict[str, list[Entry]]] = {}
    for medium in media:
        directories.setdefault(medium.directory, []).append(medium)
        basenames.setdefault(medium.directory, {}).setdefault(medium.name, []).append(medium)
        short = PurePosixPath(medium.name).stem + ".supplemental-metadata.json"
        extensionless.setdefault(medium.directory, {}).setdefault(short, []).append(medium)
        for spelling in full_names(medium.name):
            literal.setdefault(medium.directory, {}).setdefault(spelling, []).append(medium)
            prefixes.setdefault(medium.directory, {}).setdefault(spelling[:-5], []).append(medium)
    sorted_prefixes = {directory: sorted(names) for directory, names in prefixes.items()}
    for sidecar in sidecars:
        source_metadata(audit, sidecar, profile)
        direct = literal.get(sidecar.directory, {}).get(sidecar.name, [])
        if direct:
            _select(audit, sidecar, direct, False)
            continue
        candidates: list[Entry] = []
        title = sidecar.data.get("title")
        if isinstance(title, str) and title:
            candidates.extend(basenames.get(sidecar.directory, {}).get(title, []))
        candidates.extend(extensionless.get(sidecar.directory, {}).get(sidecar.name, []))
        prefix = sidecar.name[:-5] if sidecar.name.endswith(".json") else ""
        if len(prefix) >= 8:
            keys = sorted_prefixes.get(sidecar.directory, [])
            index = bisect_left(keys, prefix)
            while index < len(keys) and keys[index].startswith(prefix):
                if len(keys[index]) > len(prefix):
                    candidates.extend(prefixes[sidecar.directory][keys[index]])
                index += 1
        if candidates:
            unique = {m.source.key(): m for m in candidates}
            _select(audit, sidecar, [unique[k] for k in sorted(unique)], True)
    edited_groups: dict[tuple[str, str, str, str | None], list[Entry]] = {}
    for medium in media:
        name = PurePosixPath(medium.name)
        if not name.stem.endswith("-edited"):
            continue
        edited_groups.setdefault((*medium.directory, medium.name, medium.source.sha1), []).append(
            medium
        )
    for edited in edited_groups.values():
        medium = edited[0]
        name = PurePosixPath(medium.name)
        original = name.stem[:-7] + name.suffix
        originals = basenames[medium.directory].get(original, [])
        if len({m.source.sha1 for m in originals}) == 1:
            audit.finding(
                "related_copy", [*edited, *originals], confidence="candidate", reason="edited_copy"
            )
            evidence = {s.source.key(): s for m in originals if not m.ambiguous for s in m.sidecars}
            for medium in edited:
                if evidence and not medium.sidecars and not medium.ambiguous:
                    medium.sidecars = [evidence[k] for k in sorted(evidence)]
                    medium.candidate = True
                    medium.candidate_fields.update(
                        field for sidecar in medium.sidecars for field in sidecar.expected
                    )
                    audit.gap("association_candidate", "compare", medium.source)
    album_dirs = {e.directory for e in audit.entries if e.role == "album_sidecar"}
    identities: dict[tuple[str, str, int], list[Entry]] = {}
    for other in sidecars:
        title, timestamp = other.data.get("title"), other.association_timestamp
        if (
            other.used
            and not other.ambiguous
            and isinstance(title, str)
            and title
            and isinstance(timestamp, int)
            and "capture_time" not in other.blocked
        ):
            identities.setdefault((other.source.series, title, timestamp), []).extend(
                other.associated
            )
    for sidecar in sidecars:
        if sidecar.used or sidecar.ambiguous or sidecar.directory not in album_dirs:
            continue
        title, timestamp = sidecar.data.get("title"), sidecar.association_timestamp
        if not isinstance(title, str) or not title or timestamp is None:
            continue
        choices = identities.get((sidecar.source.series, title, timestamp), [])
        if choices:
            unique = {m.source.key(): m for m in choices}
            candidates = [unique[k] for k in sorted(unique)]
            if len({m.source.sha1 for m in candidates}) == 1:
                sidecar.used, sidecar.candidate = True, True
                sidecar.associated = candidates
                if not sidecar.blocked:
                    sidecar.status = "processed"
                audit.gap("association_candidate", "compare", sidecar.source)
            else:
                _select(audit, sidecar, candidates, True)
    for sidecar in sidecars:
        if not sidecar.used and not sidecar.ambiguous:
            audit.finding("sidecar_orphan", [sidecar], reason="no_media_association")
    for medium in media:
        medium.sidecars.sort(key=lambda s: s.source.key())
        if medium.ambiguous:
            medium.status = "unresolved"
            medium.blocked.update(medium.checks.keys() - {"albums"})
        elif not medium.sidecars:
            audit.finding("media_without_sidecar", [medium], reason="no_sidecar")
        if profile == "immich-go" and len(medium.sidecars) == 1:
            if medium.sidecars[0].data.get("trashed") is True:
                medium.status = "excluded"
                medium.checks = dict.fromkeys(medium.checks, "not_applicable")
                audit.finding("intentional_exclusion", [medium], reason="source_trash")
    _live_relations(audit, directories)
    return media


def _live_relations(audit: Audit, directories: dict[tuple[str, str], list[Entry]]) -> None:
    for entries in directories.values():
        stems: dict[str, list[Entry]] = {}
        for entry in entries:
            stems.setdefault(PurePosixPath(entry.name).stem, []).append(entry)
        for group in stems.values():
            stills = [
                e
                for e in group
                if PurePosixPath(e.name).suffix.lower() in {".jpg", ".jpeg", ".heic", ".heif"}
            ]
            videos = [e for e in group if PurePosixPath(e.name).suffix.lower() in {".mov", ".mp4"}]
            if (
                len({(e.name, e.source.sha1) for e in stills}) == 1
                and len({(e.name, e.source.sha1) for e in videos}) == 1
            ):
                audit.finding(
                    "related_copy",
                    [*stills, *videos],
                    confidence="candidate",
                    reason="live_photo_pair",
                )
