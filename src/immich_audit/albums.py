from __future__ import annotations

from typing import Any

from .api import API
from .model import Audit, Entry, SourceAlbum


def source_albums(audit: Audit, media: list[Entry]) -> list[SourceAlbum]:
    directories: dict[tuple[str, str], list[Entry]] = {}
    media_dirs: dict[tuple[str, str], list[Entry]] = {}
    photo_dirs: dict[tuple[str, str], list[Entry]] = {}
    for medium in media:
        media_dirs.setdefault(medium.directory, []).append(medium)
    for entry in audit.entries:
        if entry.role == "album_sidecar":
            directories.setdefault(entry.directory, []).append(entry)
        elif entry.role == "photo_sidecar" and entry.used:
            photo_dirs.setdefault(entry.directory, []).append(entry)
    albums: list[SourceAlbum] = []
    for (series, path), metadata in sorted(directories.items()):
        titles: set[str] = set()
        invalid = False
        for entry in metadata:
            data = entry.data.get("albumData", entry.data)
            title = data.get("title") if isinstance(data, dict) else None
            if not isinstance(title, str) or not title:
                invalid = True
                entry.status = "unresolved"
            else:
                titles.add(title)
        title = next(iter(titles)) if len(titles) == 1 and not invalid else None
        album = SourceAlbum(series, path, title, metadata, ambiguous=title is None)
        for medium in media_dirs.get((series, path), []):
            if medium.status != "excluded":
                assert medium.source.sha1 is not None
                album.members.setdefault(medium.source.sha1, []).append(medium)
        for entry in photo_dirs.get((series, path), []):
            for medium in entry.associated:
                if medium.status != "excluded" and medium.source.sha1 is not None:
                    refs = album.members.setdefault(medium.source.sha1, [])
                    if all(e.source.key() != entry.source.key() for e in refs):
                        refs.append(entry)
        albums.append(album)
    return albums


def resolve_albums(
    audit: Audit,
    source: list[SourceAlbum],
    server: dict[str, dict[str, Any]],
    complete: bool,
) -> None:
    by_title: dict[tuple[str, str | None], list[SourceAlbum]] = {}
    server_titles: dict[str, list[str]] = {}
    for album in source:
        by_title.setdefault((album.series, album.title), []).append(album)
    for album_id, record in server.items():
        server_titles.setdefault(record["title"], []).append(album_id)
    for album in source:
        album.ids = sorted(server_titles.get(album.title, [])) if album.title is not None else []
        collisions = by_title[(album.series, album.title)]
        if album.ambiguous or len(collisions) > 1 or len(album.ids) > 1:
            album.ambiguous = True
            for metadata in album.metadata:
                metadata.status = "unresolved"
            evidence = [m for a in collisions for m in a.metadata]
            audit.finding(
                "ambiguous", evidence, confidence="ambiguous", album=album, reason="album_title"
            )
            first = min(album.metadata, key=lambda e: e.source.key())
            audit.gap("association_ambiguous", "compare", first.source)


def memberships(
    audit: Audit,
    api: API,
    source: list[SourceAlbum],
    server: dict[str, dict[str, Any]],
    listing_complete: bool,
) -> tuple[dict[str, tuple[set[str], bool]], bool]:
    resolve_albums(audit, source, server, listing_complete)
    results: dict[str, tuple[set[str], bool]] = {}
    ids = sorted(
        {a.ids[0] for a in source if not a.ambiguous and len(a.ids) == 1 and listing_complete}
    )
    for album_id in ids:
        if audit.denied or audit.global_stop:
            break
        results[album_id] = api.traverse(album_id)
    stable = False
    if listing_complete and not audit.denied and not audit.global_stop:
        later, complete = api.albums()
        stable = complete and later == server
        if complete and not stable:
            audit.gap("inventory_changed", "albums")
    return results, stable


def compare_albums(
    audit: Audit,
    source: list[SourceAlbum],
    media: list[Entry],
    results: dict[str, tuple[set[str], bool]],
    listing_complete: bool,
    stable: bool,
) -> None:
    groups: dict[str, list[Entry]] = {}
    for medium in media:
        if medium.status != "excluded" and medium.source.sha1 is not None:
            groups.setdefault(medium.source.sha1, []).append(medium)
    for album in source:
        state = "blocked"
        if not album.ambiguous and listing_complete and stable:
            if not album.ids:
                state = "differs"
                audit.finding("album_missing", album.metadata, album=album, reason="no_title_match")
            elif len(album.ids) == 1:
                _, complete = results.get(album.ids[0], (set(), False))
                if complete:
                    state = "equal"
        for digest, member_refs in sorted(album.members.items()):
            group = groups.get(digest, [])
            matches = {a.id: a for e in group for a in e.matches}
            member_state = state
            if state == "equal":
                members, _ = results[album.ids[0]]
                if not matches:
                    member_state = "blocked"
                for asset in sorted(matches.values(), key=lambda a: a.id):
                    if asset.changed:
                        member_state = "blocked"
                    elif asset.id not in members:
                        member_state = "differs" if member_state != "blocked" else member_state
                        audit.finding(
                            "album_membership_missing",
                            [*group, *member_refs, *album.metadata],
                            assets=[asset],
                            album=album,
                            reason="not_in_album",
                            confidence="candidate"
                            if any(e.candidate for e in member_refs)
                            else "exact",
                        )
            affected = {
                e.source.key()
                for ref in member_refs
                for e in ([ref] if ref.role == "media" else ref.associated)
                if e.source.series == album.series
            }
            priority = {"unavailable": 0, "equal": 1, "differs": 2, "blocked": 3}
            for medium in group:
                if medium.source.key() in affected:
                    previous = medium.checks["albums"]
                    if priority.get(previous, 0) < priority[member_state]:
                        medium.checks["albums"] = member_state
                    if member_state == "blocked":
                        medium.status = "unresolved"

    for medium in media:
        if medium.status != "excluded" and any(a.changed for a in medium.matches):
            if medium.checks["albums"] != "unavailable":
                medium.checks["albums"] = "blocked"
            medium.status = "unresolved"
