from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from .model import EMPTY_DATA, FIELDS, Audit, Entry


def description(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip(" \t\r\n")


def gps(value: Any) -> dict[str, float] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("invalid coordinates")
    lat, lon = value.get("latitude"), value.get("longitude")
    if lat is None and lon is None:
        return None
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
        or not -90 <= lat <= 90
        or not -180 <= lon <= 180
        or not math.isfinite(lat)
        or not math.isfinite(lon)
    ):
        raise ValueError("invalid coordinates")
    return {"latitude": float(lat), "longitude": float(lon)}


def nonzero(value: dict[str, float] | None) -> bool:
    return value is not None and (value["latitude"] != 0 or value["longitude"] != 0)


def equal(field: str, left: Any, right: Any) -> bool:
    if field == "gps" and isinstance(left, dict) and isinstance(right, dict):
        return all(abs(left[k] - right[k]) <= 0.00001 for k in ("latitude", "longitude"))
    return bool(left == right)


def capture(value: Any) -> int | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("invalid capture time")
    timestamp = value.get("timestamp")
    if timestamp is None:
        return None
    if not isinstance(timestamp, str) or re.fullmatch(r"[+-]?[0-9]+", timestamp) is None:
        raise ValueError("invalid capture time")
    return int(timestamp)


def source_metadata(audit: Audit, entry: Entry, profile: str) -> None:
    data = entry.data
    for field, key in (
        ("description", "description"),
        ("favorite", "favorited"),
        ("archived", "archived"),
        ("capture_time", "photoTakenTime"),
    ):
        value = data.get(key)
        if key not in data and profile == "immich-go" and field != "capture_time":
            value = "" if field == "description" else False
        if value is None:
            continue
        try:
            if field == "capture_time":
                value = capture(value)
                entry.association_timestamp = value
                if profile == "immich-go" and value == 0:
                    value = None
            elif field == "description":
                if not isinstance(value, str):
                    raise ValueError("invalid description")
                value = description(value)
            elif type(value) is not bool:
                raise ValueError("invalid flag")
            if value is not None:
                entry.expected[field] = value
        except ValueError:
            audit.invalid(entry, "invalid_field", field)
    try:
        primary, exif = gps(data.get("geoData")), gps(data.get("geoDataExif"))
        conflict = nonzero(primary) and nonzero(exif) and not equal("gps", primary, exif)
        if profile == "immich-go":
            chosen = exif if nonzero(exif) else primary if nonzero(primary) else None
            if conflict:
                entry.resolved |= {"gps"}
        else:
            chosen = primary if nonzero(primary) else exif if nonzero(exif) else None
            if conflict:
                entry.conflicts |= {"gps"}
        if chosen is not None:
            entry.expected["gps"] = chosen
    except ValueError:
        audit.invalid(entry, "invalid_field", "gps")
    # Only these two source values are needed by the remaining association rules.
    retained: dict[str, Any] = {}
    if isinstance(data.get("title"), str):
        retained["title"] = data["title"]
    if data.get("trashed") is True:
        retained["trashed"] = True
    entry.data = retained if retained else EMPTY_DATA


def actual_field(raw: dict[str, Any], field: str) -> Any:
    if field == "capture_time":
        created = raw.get("fileCreatedAt")
        if not isinstance(created, str):
            raise ValueError("invalid capture time")
        instant = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("capture time lacks timezone")
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        delta = instant.astimezone(UTC) - epoch
        return delta.days * 86400 + delta.seconds
    if field == "favorite":
        favorite = raw.get("isFavorite")
        if type(favorite) is not bool:
            raise ValueError("invalid favorite")
        return favorite
    if field == "archived":
        visibility = raw.get("visibility")
        if not isinstance(visibility, str) or visibility not in {
            "timeline",
            "archive",
            "hidden",
            "locked",
        }:
            raise ValueError("invalid visibility")
        return visibility == "archive"
    exif = raw.get("exifInfo")
    if exif is None:
        exif = {}
    if not isinstance(exif, dict):
        raise ValueError("invalid EXIF")
    if field == "gps":
        return gps(exif)
    text = exif.get("description")
    if text is None:
        text = ""
    if not isinstance(text, str):
        raise ValueError("invalid description")
    return description(text)


def actual_metadata(raw: dict[str, Any]) -> dict[str, Any]:
    return {field: actual_field(raw, field) for field in FIELDS}


def combine_expectations(media: list[Entry], audit: Audit) -> None:
    groups: dict[str, list[Entry]] = {}
    for entry in media:
        assert entry.source.sha1 is not None
        groups.setdefault(entry.source.sha1, []).append(entry)
        for sidecar in entry.sidecars:
            if sidecar.blocked:
                entry.blocked |= sidecar.blocked
            for field, value in sidecar.expected.items():
                entry.expected.setdefault(field, value)
    for group in groups.values():
        sidecars = {e.source.key(): e for m in group for e in m.sidecars}
        selected = [sidecars[k] for k in sorted(sidecars)]
        evidence = sorted([*group, *selected], key=lambda e: e.source.key())
        for field in FIELDS:
            supplied = [s.expected[field] for s in selected if field in s.expected]
            if field == "gps" and supplied:
                disagree = any(
                    max(v[k] for v in supplied) - min(v[k] for v in supplied) > 0.00001
                    for k in ("latitude", "longitude")
                )
            else:
                disagree = any(not equal(field, supplied[0], value) for value in supplied[1:])
            conflict = any(field in s.conflicts for s in selected) or disagree
            if conflict:
                for entry in group:
                    entry.blocked |= {field}
                audit.finding(
                    "ambiguous",
                    evidence,
                    confidence="ambiguous",
                    field_name=field,
                    reason="source_conflict",
                )
                audit.gap("source_conflict", "compare", evidence[0].source, field_name=field)
            elif any(field in s.resolved for s in selected):
                audit.finding(
                    "source_conflict",
                    evidence,
                    confidence="candidate",
                    field_name=field,
                    reason="gps_precedence",
                )
            if any(field in s.blocked for s in selected):
                for entry in group:
                    entry.blocked |= {field}
