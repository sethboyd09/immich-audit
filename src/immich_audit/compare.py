from __future__ import annotations

from .metadata import combine_expectations, equal
from .model import FIELDS, Asset, Audit, Entry


def compare(audit: Audit, media: list[Entry]) -> None:
    audit.stage = "compare"
    all_groups: dict[str, list[Entry]] = {}
    for entry in media:
        assert entry.source.sha1 is not None
        all_groups.setdefault(entry.source.sha1, []).append(entry)
    active = [m for m in media if m.status != "excluded"]
    combine_expectations(active, audit)
    server_by_hash: dict[str, list[Asset]] = {}
    for asset in audit.assets.values():
        server_by_hash.setdefault(asset.sha1, []).append(asset)
    by_hash: dict[str, list[Entry]] = {}
    for entry in active:
        assert entry.source.sha1 is not None
        by_hash.setdefault(entry.source.sha1, []).append(entry)
    for digest, group in sorted(all_groups.items()):
        if len(group) > 1:
            audit.finding("takeout_duplicate", group, reason="repeated_content")
        matches = sorted(server_by_hash.get(digest, []), key=lambda a: a.id)
        if len(matches) > 1:
            audit.finding(
                "server_duplicate", group, assets=matches, reason="multiple_server_records"
            )
        compared = by_hash.get(digest, [])
        if compared and not matches and audit.assets_complete:
            audit.finding("missing", compared, reason="no_content_checksum_match")
        for medium in compared:
            medium.matches = matches
            if (
                medium.blocked
                or any(a.changed or a.invalid_fields for a in matches)
                or (not matches and not audit.assets_complete)
            ):
                medium.status = "unresolved"
            for field in FIELDS:
                if field in medium.blocked:
                    medium.checks[field] = "blocked"
                elif field not in medium.expected:
                    medium.checks[field] = "unavailable"
                elif not matches:
                    medium.checks[field] = "blocked"
                else:
                    medium.checks[field] = "equal"
                    expected = medium.expected[field]
                    for asset in matches:
                        if asset.changed or field in asset.invalid_fields:
                            medium.checks[field] = "blocked"
                            continue
                        actual = asset.actual[field]
                        if not equal(field, expected, actual):
                            if medium.checks[field] != "blocked":
                                medium.checks[field] = "differs"
                            supplying = [s for s in medium.sidecars if field in s.expected]
                            audit.finding(
                                "metadata_differs",
                                [medium, *supplying],
                                assets=[asset],
                                field_name=field,
                                expected=expected,
                                actual=actual,
                                confidence="candidate"
                                if field in medium.candidate_fields
                                or any(s.candidate for s in supplying)
                                else "exact",
                            )
