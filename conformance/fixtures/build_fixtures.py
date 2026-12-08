"""Build contract inputs, never import or run an immich-audit implementation.

Run normally to verify the committed manifest and pins and build inputs. Use
--update-contract after reviewing changes to the declarations in this file.
--generate-media is an explicit maintainer action, not part of ordinary builds.
Use --build-dir conformance/fixtures/.build to keep generated files here.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

type JSON = bool | int | float | str | list[JSON] | dict[str, JSON] | None
type Object = dict[str, JSON]
type Member = tuple[str, bytes]

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "build" / "fixtures"
MEDIA = HERE / "media"
YEAR = "Takeout/Google Photos/Photos from 2019"
PHOTO = f"{YEAR}/a.jpg"
SIDECAR = f"{PHOTO}.json"
FIELDS = ("capture_time", "gps", "description", "favorite", "archived")
KINDS = (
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
)

# Claude (Anthropic), docs/contract/RULINGS.md, 2026-12-07.
RESOLUTIONS = {
    "corrupt_zip": "Structurally invalid ZIPs use unsupported_zip; OS read errors use unreadable.",
    "folder_symlink": "The runner loads the built manifest and honors OS-dependent skip_reason.",
    "locked_asset_exclusion": "The fake omits locked assets and the runner checks all seven scope exclusions.",
    "repeated_cursor": "repeat_cursor serves one real page, then empty pages with a constant cursor.",
    "usage_existing_report": "Use precreate_out; exit 3 bypasses report assertions and preserves the output.",
    "json_exact_depth_limit": "Count containers only, with root depth 1: 32 accepted, 33 rejected.",
    "membership_inaccessible": "Select the membership status fault with album_id.",
    "empty_page_with_cursor": "Use empty_page; continue to the real first page and finish complete.",
    "repeated_asset_id": "Use repeat_asset_id with page_size; expect inventory_changed/assets, exit 2.",
    "inventory_changed": "Use change_asset; keep the first record, block comparisons, exit 2.",
    "invalid_checksum": "Use the asset checksum_override field, not a raw_checksum fault.",
    "partial_http_response": "Use partial_response for three failed transport attempts, then request_failed.",
    "retry_deadline": "Use status.retry_after=121; fail without sleeping beyond the cap.",
    "stacked_assets_included": "Use stacked=true; the fake verifies withStacked=true.",
    "linked_video_detail": "Use detail_only=true for a linked hidden video resolved by asset detail.",
    "legacy_external_checksum": "Use an unrelated valid checksum and assert scoped missing and fixed exclusions.",
    "folder_junction": "Create a Windows junction; skip elsewhere or if creation is unavailable.",
    "unsafe_nul_path": "Patch matching local and central raw filename bytes to include NUL.",
    "large_resource_budgets": "Keep the resource gate in a separate opt-in suite, outside the functional manifest.",
    "benchmark_20gib": "Keep the benchmark separate; the functional suite makes no 512 MiB claim.",
    "live_populated_server": "Use a separate live loader after both implementations are built.",
}

NEW_QUESTIONS = {
    "inventory_first_record_assertion": (
        "How should the runner assert that change_asset retained the first observed record? "
        "The documented manifest can check blocked observation fields and suppress differences, "
        "but cannot project observation.matches or an asset's updatedAt/isFavorite values.",
        "Extend the runner's documented assertions for retained match values, or cover first-record "
        "retention with a separate contract test. The active inventory_changed fixture checks the "
        "expressible exit, incomplete coverage, blocked fields and suppressed comparisons; it does "
        "not claim to prove first-record retention.",
    ),
}


def encoded(value: JSON) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def obj(value: JSON) -> Object:
    assert isinstance(value, dict)
    return value


def items(value: JSON) -> list[JSON]:
    assert isinstance(value, list)
    return value


def seed(name: str = "a.jpg") -> bytes:
    return (MEDIA / name).read_bytes()


def sidecar(title: str = "a.jpg", *, updates: Object | None = None, **fields: JSON) -> Object:
    result: Object = {
        "title": title,
        "photoTakenTime": {"timestamp": "1556965230"},
        "geoData": {"latitude": 40.5, "longitude": -3.25},
        "description": "hello",
        "favorited": False,
        "archived": False,
    }
    result.update(updates or {})
    result.update(fields)
    return result


def asset(path: str = PHOTO, asset_id: str = "a-1", *, updates: Object | None = None, **fields: JSON) -> Object:
    result: Object = {
        "id": asset_id,
        "owner_id": "u-owner",
        "media": path,
        "original_file_name": path.rsplit("/", 1)[-1],
        "file_created_at": "2019-05-04T10:20:30.000Z",
        "is_favorite": False,
        "visibility": "timeline",
        "is_trashed": False,
        "latitude": 40.5,
        "longitude": -3.25,
        "description": "hello",
        "live_photo_video_id": None,
    }
    result.update(updates or {})
    result.update(fields)
    return result


def state() -> Object:
    return {
        "version": {"major": 3, "minor": 4, "patch": 2},
        "user_id": "u-owner",
        "key_permissions": ["asset.read", "album.read", "user.read"],
        "assets": [asset()],
        "albums": [],
        "faults": [],
    }


def finding(
    kind: str,
    paths: list[str],
    reason: str | None,
    confidence: str = "exact",
    ids: list[str] | None = None,
    field_name: str | None = None,
    album: str | None = None,
) -> Object:
    return {
        "kind": kind,
        "takeout_paths": cast(list[JSON], sorted(paths)),
        "reason": reason,
        "confidence": confidence,
        "immich_ids": cast(list[JSON], sorted(ids or [])),
        "field": field_name,
        "album_title": album,
    }


def observation(
    path: str = PHOTO, *, checks: Object | None = None, role: str = "media", status: str = "processed"
) -> Object:
    return {
        "path": path,
        "role": role,
        "status": status,
        "checks": checks if checks is not None else {**{name: "equal" for name in FIELDS}, "albums": "unavailable"},
    }


def expectation(
    exit_code: int = 0,
    complete: bool = True,
    findings: list[JSON] | None = None,
    limitations: list[JSON] | None = None,
    observations: list[JSON] | None = None,
) -> Object:
    rows = findings if findings is not None else []
    counts: Object = {kind: 0 for kind in KINDS}
    for row in rows:
        kind = str(obj(row)["kind"])
        counts[kind] = int(cast(int, counts[kind])) + 1
    return {
        "exit": exit_code,
        "complete": complete,
        "stdout_text": None,
        "by_kind": counts,
        "findings": rows,
        "limitations": limitations if limitations is not None else [],
        "observations": observations if observations is not None else [],
    }


def limitation(code: str, stage: str) -> Object:
    return {"code": code, "stage": stage}


@dataclass
class Case:
    id: str
    description: str
    inputs: dict[str, list[Member]] = field(default_factory=dict)
    takeout: list[JSON] = field(default_factory=lambda: [{"series": "s1", "input": "part1.zip"}])
    args: list[JSON] = field(default_factory=list)
    server: Object = field(default_factory=state)
    expect: Object = field(default_factory=expectation)
    # Filesystem setup stays out of the portable manifest format.
    folder_inputs: set[str] = field(default_factory=set)
    symlinks: list[tuple[str, str]] = field(default_factory=list)
    junctions: list[tuple[str, str]] = field(default_factory=list)
    raw_name_patches: list[tuple[str, str]] = field(default_factory=list)
    raw_inputs: dict[str, bytes] = field(default_factory=dict)
    corrupt_members: list[str] = field(default_factory=list)
    setup_files: dict[str, bytes] = field(default_factory=dict)
    question: str | None = None
    proposed: str | None = None
    precreate_out: bool = False
    skip_reason: str | None = None
    separate_suite: bool = False

    def manifest(self) -> Object:
        result: Object = {
            "id": self.id,
            "description": self.description,
            "takeout": self.takeout,
            "args": self.args,
            "server": self.server,
            "expect": self.expect,
        }
        if self.precreate_out:
            result["precreate_out"] = True
            result["expect_no_requests"] = True
        if self.skip_reason:
            result["skip_reason"] = self.skip_reason
        return result


def basic(case_id: str, description: str) -> Case:
    return Case(
        case_id,
        description,
        inputs={"part1.zip": [(PHOTO, seed()), (SIDECAR, encoded(sidecar()))]},
        expect=expectation(observations=[observation()]),
    )


def replace_sidecar(case: Case, data: Object, name: str = SIDECAR) -> None:
    case.inputs["part1.zip"] = [(PHOTO, seed()), (name, encoded(data))]


def gap(
    case: Case,
    code: str,
    stage: str,
    *,
    paths: list[str] | None = None,
    additional: list[JSON] | None = None,
    exit_code: int = 2,
) -> None:
    case.expect = expectation(
        exit_code, False, [*(additional or []), finding("not_inspected", paths or [], code)], [limitation(code, stage)]
    )


def candidate(case: Case, paths: list[str], extra: list[JSON] | None = None) -> None:
    gap(case, "association_candidate", "compare", paths=paths, additional=extra)


def album(directory: str, title: str = "Trip") -> Member:
    return (f"{directory}/metadata.json", encoded({"albumData": {"title": title}}))


def server_album(title: str = "Trip", ids: list[str] | None = None, album_id: str = "al-1", **updates: JSON) -> Object:
    result: Object = {
        "id": album_id,
        "name": title,
        "owner_id": "u-owner",
        "asset_ids": cast(list[JSON], ids if ids is not None else ["a-1"]),
    }
    result.update(updates)
    return result


def cases() -> list[Case]:
    result: list[Case] = []
    rows: list[JSON]

    def add(case: Case) -> Case:
        result.append(case)
        return case

    add(basic("basic_exact_match", "Full-name pairing; every supplied metadata field equals Immich."))
    c = add(basic("folder_exact_match", "The same content and sidecars in a directory input."))
    c.inputs["folder"] = c.inputs.pop("part1.zip")
    c.folder_inputs.add("folder")
    c.takeout = [{"series": "s1", "input": "folder"}]

    c = add(basic("missing_photo", "An absent checksum is an issue after complete inventory."))
    c.server["assets"] = []
    c.expect = expectation(
        1,
        findings=[finding("missing", [PHOTO], "no_content_checksum_match")],
        observations=[observation(checks={**{f: "blocked" for f in FIELDS}, "albums": "unavailable"})],
    )
    changes: dict[str, Object] = {
        "capture_time": {"file_created_at": "2019-05-04T10:20:31.000Z"},
        "gps": {"latitude": 40.50002},
        "description": {"description": "changed"},
        "favorite": {"is_favorite": True},
        "archived": {"visibility": "archive"},
    }
    for field_name, updates in changes.items():
        c = add(basic(f"metadata_{field_name}", f"Only {field_name} differs on an exact content match."))
        c.server["assets"] = [asset(updates=updates)]
        c.expect = expectation(
            1,
            findings=[finding("metadata_differs", [PHOTO, SIDECAR], None, ids=["a-1"], field_name=field_name)],
            observations=[
                observation(checks={**{f: "equal" for f in FIELDS}, field_name: "differs", "albums": "unavailable"})
            ],
        )

    # Direct spelling forms and duplicate-index placement are independent cases.
    for case_id, media_name, json_name in [
        ("tier1_full_json", "a.jpg", "a.jpg.json"),
        ("tier1_supplemental", "a.jpg", "a.jpg.supplemental-metadata.json"),
        ("tier1_duplicate_before_extension", "a(02).jpg", "a(02).jpg.json"),
        ("tier1_duplicate_before_extension_supplemental", "a(02).jpg", "a(02).jpg.supplemental-metadata.json"),
        ("tier1_duplicate_after_extension", "a(02).jpg", "a.jpg(02).json"),
        ("tier1_duplicate_after_supplemental", "a(02).jpg", "a.jpg.supplemental-metadata(02).json"),
        ("empty_title", "a.jpg", "a.jpg.json"),
    ]:
        c = add(basic(case_id, "Tier 1 literal name pairing remains exact, including decimal index spelling."))
        path = f"{YEAR}/{media_name}"
        c.inputs["part1.zip"] = [
            (path, seed()),
            (f"{YEAR}/{json_name}", encoded(sidecar("" if case_id == "empty_title" else media_name))),
        ]
        c.server["assets"] = [asset(path)]
        c.expect = expectation(observations=[observation(path)])

    for case_id, media_name, json_name, title in [
        ("tier2_title", "a.jpg", "unrelated.json", "a.jpg"),
        ("tier2_truncated", "a-long-filename.jpg", "a-long-f.json", ""),
        ("tier2_extensionless", "a.jpg", "a.supplemental-metadata.json", ""),
    ]:
        c = add(basic(case_id, "A unique tier 2 association is candidate evidence and incomplete."))
        path, json_path = f"{YEAR}/{media_name}", f"{YEAR}/{json_name}"
        c.inputs["part1.zip"] = [(path, seed()), (json_path, encoded(sidecar(title)))]
        c.server["assets"] = [asset(path)]
        candidate(c, [json_path])
        c.expect["observations"] = [observation(path)]

    c = add(basic("tier3_edited", "An edited checksum must match independently; borrowed metadata is candidate."))
    edited = f"{YEAR}/a-edited.jpg"
    c.inputs["part1.zip"].append((edited, seed("b.jpg")))
    c.server["assets"] = [asset(), asset(edited, "a-2")]
    candidate(c, [edited], [finding("related_copy", [PHOTO, edited], "edited_copy", "candidate")])
    c = add(basic("edited_missing", "The original checksum cannot satisfy an edited file with different bytes."))
    c.inputs["part1.zip"].append((edited, seed("b.jpg")))
    candidate(
        c,
        [edited],
        [
            finding("related_copy", [PHOTO, edited], "edited_copy", "candidate"),
            finding("missing", [edited], "no_content_checksum_match"),
        ],
    )

    c = add(basic("tier1_precedes_title", "Full-name evidence wins over a competing tier 2 title."))
    other = f"{YEAR}/b.jpg"
    c.inputs["part1.zip"] = [
        (PHOTO, seed()),
        (other, seed("b.jpg")),
        (SIDECAR, encoded(sidecar("b.jpg"))),
        (f"{other}.json", encoded(sidecar("b.jpg"))),
    ]
    c.server["assets"] = [asset(), asset(other, "a-2")]

    c = add(basic("media_without_sidecar", "Hash a sidecar-less photo; metadata is unavailable."))
    c.inputs["part1.zip"] = [(PHOTO, seed())]
    c.expect = expectation(
        1,
        findings=[finding("media_without_sidecar", [PHOTO], "no_sidecar")],
        observations=[observation(checks={f: "unavailable" for f in (*FIELDS, "albums")})],
    )
    c = add(basic("sidecar_orphan", "A known photo sidecar without associated media is an issue, not a coverage gap."))
    c.inputs["part1.zip"] = [(SIDECAR, encoded(sidecar()))]
    c.server["assets"] = []
    c.expect = expectation(1, findings=[finding("sidecar_orphan", [SIDECAR], "no_media_association")])

    c = add(basic("takeout_duplicate", "Equal content occurrences retain provenance and emit one informational group."))
    other_path = f"{YEAR}/copy.jpg"
    c.inputs["part1.zip"] += [(other_path, seed()), (f"{other_path}.json", encoded(sidecar("copy.jpg")))]
    c.expect = expectation(findings=[finding("takeout_duplicate", [PHOTO, other_path], "repeated_content")])
    c = add(
        basic("duplicate_zip_names", "Distinct central-directory entries with equal names and bytes share a sidecar.")
    )
    c.inputs["part1.zip"].append((PHOTO, seed()))
    c.expect = expectation(findings=[finding("takeout_duplicate", [PHOTO, PHOTO], "repeated_content")])
    c = add(basic("server_duplicate", "Every in-scope server record matching a checksum is retained."))
    c.server["assets"] = [asset(), asset(asset_id="a-2")]
    c.expect = expectation(
        findings=[finding("server_duplicate", [PHOTO], "multiple_server_records", ids=["a-1", "a-2"])]
    )

    c = add(basic("split_zip_parts", "Index both independent ZIP parts before pairing within a series."))
    c.inputs = {"part1.zip": [(PHOTO, seed())], "part2.zip": [(SIDECAR, encoded(sidecar()))]}
    c.takeout.append({"series": "s1", "input": "part2.zip"})
    c = add(
        basic(
            "two_series_same_path", "Identical paths in different series must retain distinct content and expectations."
        )
    )
    c.inputs["part2.zip"] = [(PHOTO, seed("b.jpg")), (SIDECAR, encoded(sidecar(description="second")))]
    c.takeout.append({"series": "s2", "input": "part2.zip"})
    second = asset(asset_id="a-2", description="second")
    second.pop("media")
    second["sha1_hex"] = hashlib.sha1(seed("b.jpg"), usedforsecurity=False).hexdigest()
    c.server["assets"] = [asset(), second]
    c = add(basic("no_cross_series_pairing", "A sidecar in a different export cannot pair by a matching path."))
    c.inputs = {"part1.zip": [(PHOTO, seed())], "part2.zip": [(SIDECAR, encoded(sidecar()))]}
    c.takeout.append({"series": "s2", "input": "part2.zip"})
    c.expect = expectation(
        1,
        findings=[
            finding("media_without_sidecar", [PHOTO], "no_sidecar"),
            finding("sidecar_orphan", [SIDECAR], "no_media_association"),
        ],
    )

    trip = "Takeout/Google Photos/Trip"
    trip_photo, trip_json = f"{trip}/a.jpg", f"{trip}/a.jpg.json"
    for case_id, present in [
        ("album_missing", False),
        ("album_membership_missing", True),
        ("album_equal", True),
        ("localized_album_metadata", True),
    ]:
        c = add(basic(case_id, "Album recognition requires valid metadata and exact owned title matching."))
        meta = album(trip)
        if case_id == "localized_album_metadata":
            meta = (f"{trip}/Métadonnées.json", encoded({"title": "Trip"}))
        c.inputs["part1.zip"] = [(trip_photo, seed()), (trip_json, encoded(sidecar())), meta]
        c.server["assets"] = [asset(trip_photo)]
        c.server["albums"] = (
            [server_album(ids=[] if case_id == "album_membership_missing" else None)] if present else []
        )
        if case_id == "album_missing":
            rows = [finding("album_missing", [meta[0]], "no_title_match", album="Trip")]
        elif case_id == "album_membership_missing":
            rows = [
                finding(
                    "album_membership_missing",
                    [trip_photo, trip_json, meta[0]],
                    "not_in_album",
                    ids=["a-1"],
                    album="Trip",
                )
            ]
        else:
            rows = []
        c.expect = expectation(
            1 if rows else 0,
            findings=rows,
            observations=[
                observation(
                    trip_photo, checks={**{f: "equal" for f in FIELDS}, "albums": "differs" if rows else "equal"}
                )
            ],
        )

    c = add(basic("album_metadata_full_fields", "Real album metadata with extra fields is still album evidence."))
    full = encoded(
        {
            "title": "Trip",
            "description": "",
            "access": "protected",
            "date": {"timestamp": "1556965230", "formatted": "May 4, 2019, 10:20:30 AM UTC"},
        }
    )
    c.inputs["part1.zip"] = [(trip_photo, seed()), (trip_json, encoded(sidecar())), (f"{trip}/metadata.json", full)]
    c.server["assets"] = [asset(trip_photo)]
    c.expect = expectation(
        1,
        findings=[finding("album_missing", [f"{trip}/metadata.json"], "no_title_match", album="Trip")],
        observations=[observation(trip_photo, checks={**{f: "equal" for f in FIELDS}, "albums": "differs"})],
    )

    c = add(
        basic("year_plus_two_albums", "One hash in a year folder and two recognized albums retains three occurrences.")
    )
    paths = [PHOTO]
    for index, title in enumerate(("Trip", "Family"), 1):
        directory = f"Takeout/Google Photos/{title}"
        path = f"{directory}/a.jpg"
        paths.append(path)
        c.inputs["part1.zip"] += [(path, seed()), (f"{path}.json", encoded(sidecar())), album(directory, title)]
        items(c.server["albums"]).append(server_album(title, album_id=f"al-{index}"))
    c.expect = expectation(findings=[finding("takeout_duplicate", paths, "repeated_content")])
    c = add(
        basic(
            "album_sidecar_only_member",
            "A media-less album sidecar may resolve by unique paired title and capture timestamp.",
        )
    )
    c.inputs["part1.zip"] += [(trip_json, encoded(sidecar())), album(trip)]
    c.server["albums"] = [server_album()]
    candidate(c, [trip_json])

    for case_id, duplicate_source in [
        ("duplicate_source_album_titles", True),
        ("duplicate_server_album_titles", False),
    ]:
        c = add(basic(case_id, "Duplicate exact album titles are ambiguous before absence or membership checks."))
        c.inputs["part1.zip"] += [(trip_photo, seed()), (trip_json, encoded(sidecar())), album(trip)]
        c.server["albums"] = [server_album(), server_album(album_id="al-2")] if not duplicate_source else []
        if duplicate_source:
            c.inputs["part1.zip"].append(album("Takeout/Google Photos/Other", "Trip"))
        gap(c, "association_ambiguous", "compare")
        c.expect["findings"] = None
        c.expect["by_kind"] = {
            "ambiguous": 2 if duplicate_source else 1,
            "not_inspected": 2 if duplicate_source else 1,
            "album_missing": 0,
        }
        c.expect["limitations"] = [limitation("association_ambiguous", "compare")]

    for case_id, missing_video, hidden in [
        ("live_photo_pair", False, False),
        ("live_photo_missing_video", True, False),
        ("live_photo_hidden_link", False, True),
    ]:
        c = add(basic(case_id, "Live still and exported MOV have independent hashes and never borrow metadata."))
        video = f"{YEAR}/a.mov"
        c.inputs["part1.zip"].append((video, seed("motion.mov")))
        c.server["assets"] = [asset(live_photo_video_id="v-1" if hidden else None)]
        if not missing_video:
            items(c.server["assets"]).append(asset(video, "v-1", visibility="hidden" if hidden else "timeline"))
        rows = [
            finding("related_copy", [PHOTO, video], "live_photo_pair", "candidate"),
            finding("media_without_sidecar", [video], "no_sidecar"),
        ]
        if missing_video:
            rows.append(finding("missing", [video], "no_content_checksum_match"))
        c.expect = expectation(1, findings=rows)
    c = add(
        basic(
            "live_photo_duplicate_occurrence",
            "Equal-name equal-hash still duplicates count once for live relation resolution.",
        )
    )
    video = f"{YEAR}/a.mov"
    c.inputs["part1.zip"] += [(PHOTO, seed()), (video, seed("motion.mov"))]
    c.server["assets"] = [asset(), asset(video, "v-1")]
    c.expect = expectation(
        1,
        findings=[
            finding("takeout_duplicate", [PHOTO, PHOTO], "repeated_content"),
            finding("related_copy", [PHOTO, PHOTO, video], "live_photo_pair", "candidate"),
            finding("media_without_sidecar", [video], "no_sidecar"),
        ],
    )

    invalid_json: dict[str, bytes] = {
        "malformed_json": b'{"title":',
        "oversized_json": b'{"description":"' + b"x" * (1024 * 1024) + b'"}',
        "deep_json": b"[" * 33 + b"0" + b"]" * 33,
        "duplicate_json_keys": b'{"title":"a.jpg","title":"b.jpg","url":"x"}',
        "nan_json": b'{"url":"x","latitude":NaN}',
        "infinity_json": b'{"url":"x","longitude":Infinity}',
        "overflow_number_json": b'{"url":"x","latitude":1e400}',
        "lone_surrogate_json": b'{"url":"\\ud800"}',
        "invalid_utf8_json": b'{"url":"\xff"}',
    }
    for case_id, raw_json in invalid_json.items():
        c = add(basic(case_id, "Strict JSON input validation must produce an explicit input limitation."))
        c.inputs["part1.zip"] = [("bad.json", raw_json)]
        c.server["assets"] = []
        budget = case_id in {"oversized_json", "deep_json"}
        code = "limit_exceeded" if budget else "invalid_input"
        reason = "limit_exceeded" if budget else "invalid_json"
        gap(c, code, "input", paths=["bad.json"], additional=[finding("invalid_input", ["bad.json"], reason)])
        c.expect["observations"] = [
            observation(
                "bad.json", role="invalid", status="invalid", checks={f: "not_applicable" for f in (*FIELDS, "albums")}
            )
        ]

    for case_id, path in [
        ("unsafe_path", "../../evil.jpg"),
        ("unsafe_backslash", "..\\..\\evil.jpg"),
        ("unsafe_absolute", "/evil.jpg"),
        ("unsafe_drive", "C:evil.jpg"),
        ("unsafe_unc", "\\\\host\\share\\evil.jpg"),
    ]:
        c = add(basic(case_id, "Write a deliberately unsafe ZIP member; preserve raw names and never extract it."))
        # ZipInfo rewrites backslashes on Windows. Patch both filename headers
        # from an equal-length portable placeholder, as for the NUL fixture.
        placeholder = path.replace("\\", "_")
        c.inputs["part1.zip"] = [(placeholder, seed())]
        if placeholder != path:
            c.raw_name_patches = [(placeholder, path)]
        c.server["assets"] = []
        gap(c, "invalid_input", "input", paths=[path], additional=[finding("invalid_input", [path], "unsafe_path")])

    c = add(basic("corrupt_member", "A member whose CRC fails is rejected; other members are still read."))
    c.inputs["part1.zip"] = [(PHOTO, seed()), (SIDECAR, encoded(sidecar()))]
    c.corrupt_members = [PHOTO]
    # The fake server would read the corrupt member to compute the checksum.
    c.server["assets"] = [asset(sha1_hex=hashlib.sha1(seed(), usedforsecurity=False).hexdigest())]
    gap(
        c,
        "invalid_input",
        "input",
        paths=[PHOTO],
        additional=[
            finding("invalid_input", [PHOTO], "unsupported_zip"),
            finding("sidecar_orphan", [SIDECAR], "no_media_association"),
        ],
    )
    c.expect["observations"] = [
        observation(PHOTO, role="invalid", status="invalid", checks={f: "not_applicable" for f in (*FIELDS, "albums")})
    ]

    c = add(basic("corrupt_zip", "An unreadable ZIP container has one invalid empty-path observation."))
    c.inputs = {}
    c.raw_inputs["part1.zip"] = b"PK\x03\x04deliberately-truncated-not-a-zip\n"
    c.server["assets"] = []
    gap(c, "invalid_input", "input", paths=[""], additional=[finding("invalid_input", [""], "unsupported_zip")])
    c.question = "Does an unreadable/truncated ZIP use invalid_input reason unsupported_zip or unreadable?"
    c.proposed = (
        "Use unsupported_zip for a structurally invalid archive, unreadable for OS read failures. "
        "The plan lists both without assigning this boundary."
    )

    c = add(basic("zip_symlink", "Reject a Unix-mode symlink ZIP object without opening its target."))
    c.inputs["part1.zip"] = [("link.jpg", b"../../outside.jpg")]
    c.server["assets"] = []
    gap(
        c,
        "invalid_input",
        "input",
        paths=["link.jpg"],
        additional=[finding("invalid_input", ["link.jpg"], "unsafe_path")],
    )
    c = add(
        basic("folder_symlink", "Reject filesystem links before reading; skip only if OS privileges prohibit creation.")
    )
    c.inputs = {"folder": [("target.jpg", seed()), ("target.jpg.json", encoded(sidecar("target.jpg")))]}
    c.folder_inputs = {"folder"}
    c.takeout = [{"series": "s1", "input": "folder"}]
    c.symlinks = [("folder/link.jpg", "target.jpg")]
    c.question = "Will the runner load the generated build manifest and honor its OS-dependent skip_reason?"
    c.proposed = (
        "Use conformance/build/fixtures/manifest.json after building; preserve the portable committed "
        "manifest format. Honor skip_reason for OS restrictions and pending review cases."
    )
    c.server["assets"] = [asset("target.jpg")]
    gap(
        c,
        "invalid_input",
        "input",
        paths=["link.jpg"],
        additional=[finding("invalid_input", ["link.jpg"], "unsafe_path")],
    )

    for case_id, profile, source_value, supplied in [
        ("default_absent_favorite", False, None, False),
        ("default_null_favorite", False, None, True),
        ("default_false_favorite", False, False, True),
        ("immich_go_absent_favorite", True, None, False),
        ("immich_go_null_favorite", True, None, True),
    ]:
        c = add(basic(case_id, "Absent, null and false source booleans remain distinct; immich-go maps absence only."))
        data = sidecar()
        if supplied:
            data["favorited"] = source_value
        else:
            data.pop("favorited")
        replace_sidecar(c, data)
        if profile:
            c.args = ["--profile", "immich-go"]
        c.server["assets"] = [asset(is_favorite=True)]
        differs = source_value is False or (profile and not supplied)
        c.expect = expectation(
            1 if differs else 0,
            findings=[finding("metadata_differs", [PHOTO, SIDECAR], None, ids=["a-1"], field_name="favorite")]
            if differs
            else [],
            observations=[
                observation(
                    checks={
                        **{f: "equal" for f in FIELDS},
                        "favorite": "differs" if differs else "unavailable",
                        "albums": "unavailable",
                    }
                )
            ],
        )

    for case_id, profile in [("default_gps_conflict", False), ("immich_go_geodataexif_precedence", True)]:
        c = add(
            basic(
                case_id,
                "Conflicting nonzero GPS is blocked by default or resolved with informational profile evidence.",
            )
        )
        replace_sidecar(c, sidecar(geoDataExif={"latitude": 12.5, "longitude": 23.5}))
        if profile:
            c.args = ["--profile", "immich-go"]
            c.server["assets"] = [asset(latitude=12.5, longitude=23.5)]
            c.expect = expectation(
                findings=[finding("source_conflict", [PHOTO, SIDECAR], "gps_precedence", "candidate", field_name="gps")]
            )
        else:
            gap(
                c,
                "source_conflict",
                "compare",
                paths=[PHOTO],
                additional=[finding("ambiguous", [PHOTO, SIDECAR], "source_conflict", "ambiguous", field_name="gps")],
            )
            obj(items(c.expect["findings"])[-1])["field"] = "gps"

    c = add(basic("immich_go_source_trash", "A uniquely paired trashed source is explicitly excluded under immich-go."))
    replace_sidecar(c, sidecar(trashed=True))
    c.server["assets"] = []
    c.args = ["--profile", "immich-go"]
    c.expect = expectation(
        findings=[finding("intentional_exclusion", [PHOTO], "source_trash")],
        observations=[observation(status="excluded", checks={f: "not_applicable" for f in (*FIELDS, "albums")})],
    )
    c = add(basic("default_source_trash_included", "Default profile does not exclude source trash."))
    replace_sidecar(c, sidecar(trashed=True))

    for case_id, scope_updates in [
        ("other_owner_ignored", {"owner_id": "u-partner"}),
        ("server_trash_ignored", {"is_trashed": True}),
        ("locked_asset_exclusion", {"visibility": "locked"}),
    ]:
        c = add(
            basic(
                case_id,
                "Out-of-scope server records cannot satisfy a source checksum; fixed exclusions remain declared.",
            )
        )
        c.server["assets"] = [asset(updates=cast(Object, scope_updates))]
        c.expect = expectation(1, findings=[finding("missing", [PHOTO], "no_content_checksum_match")])
        if case_id == "locked_asset_exclusion":
            c.question = (
                "The manifest cannot assert scope.exclusions, and the documented fake may return visibility=locked. "
                "How should locked scope be modeled?"
            )
            c.proposed = (
                "Fake search omits locked records; runner always asserts the seven fixed scope exclusions, "
                "including locked_assets. Missing remains scoped and complete."
            )
    for visibility in ("archive", "hidden"):
        c = add(
            basic(
                f"visibility_{visibility}_included",
                "Owned active archive/hidden assets remain in hash and metadata comparisons.",
            )
        )
        replace_sidecar(c, sidecar(archived=visibility == "archive"))
        c.server["assets"] = [asset(visibility=visibility)]
    c = add(basic("shared_only_album_ignored", "A shared-only server title cannot satisfy an owned source album."))
    c.inputs["part1.zip"].append(album(YEAR))
    c.server["albums"] = [server_album(owner_id="u-other")]
    c.expect = expectation(
        1, findings=[finding("album_missing", [f"{YEAR}/metadata.json"], "no_title_match", album="Trip")]
    )

    c = add(basic("pagination_page_size", "Follow cursors across short pages; ignore nextPage and total."))
    c.server["assets"] = [asset(), asset(asset_id="a-2"), asset(asset_id="a-3")]
    c.server["faults"] = [{"type": "page_size", "size": 2}]
    c.expect = expectation(
        findings=[finding("server_duplicate", [PHOTO], "multiple_server_records", ids=["a-1", "a-2", "a-3"])]
    )
    c = add(basic("pagination_beyond_1000", "More than 1000 distinct assets require another cursor page."))
    extra_assets: list[JSON] = [asset()]
    for index in range(1001):
        extra = asset(asset_id=f"z-{index:04}")
        extra.pop("media")
        extra["sha1_hex"] = hashlib.sha1(f"synthetic-unmatched-{index}".encode(), usedforsecurity=False).hexdigest()
        extra_assets.append(extra)
    c.server["assets"] = extra_assets

    c = add(basic("retry_503_then_ok", "One 503 is retried and does not make the successful traversal incomplete."))
    c.server["faults"] = [{"type": "status", "path": "/api/search/metadata", "status": 503, "times": 1}]
    c = add(basic("retry_503_exhausted", "Three 503 attempts exhaust a traversal and suppress missing findings."))
    c.server["faults"] = [{"type": "status", "path": "/api/search/metadata", "status": 503, "times": 3}]
    gap(c, "request_failed", "assets")
    c = add(basic("repeated_cursor", "A repeated continuation token is an invalid response and incomplete traversal."))
    c.server["faults"] = [{"type": "repeat_cursor"}]
    gap(c, "invalid_response", "assets")
    c.question = (
        "Must repeat_cursor emit fresh asset IDs while repeating its token? "
        "Otherwise it simultaneously tests inventory_changed."
    )
    c.proposed = (
        "Return the photo once, then empty pages with a constant non-null cursor. "
        "This isolates repeated-token invalid_response from repeated-ID inventory_changed."
    )

    for status_code in (401, 403):
        c = add(
            basic(
                f"http_{status_code}",
                "Authorization responses stop all further network work and take exit-4 precedence.",
            )
        )
        c.server["faults"] = [{"type": "status", "path": "/api/users/me", "status": status_code, "times": 1}]
        gap(c, "access_denied", "preflight", exit_code=4)
    c = add(basic("missing_user_read", "Preflight rejects keys lacking required user.read before reading inputs."))
    c.server["key_permissions"] = ["asset.read", "album.read"]
    gap(c, "access_denied", "preflight", exit_code=4)
    for case_id, version in [
        ("unsupported_3_1_0", (3, 1, 0)),
        ("unsupported_4_0_0", (4, 0, 0)),
        ("accepted_3_2_4", (3, 2, 4)),
        ("accepted_3_3_0", (3, 3, 0)),
        ("accepted_3_4_5", (3, 4, 5)),
    ]:
        c = add(basic(case_id, "Immich 3.2.x, 3.3.x and 3.4.x are accepted; untested patches warn."))
        c.server["version"] = dict(zip(("major", "minor", "patch"), version, strict=True))
        if version[0] != 3 or version[1] not in (2, 3, 4):
            gap(c, "unsupported_version", "preflight", exit_code=4)
    c = add(
        basic(
            "redirect_not_followed", "Preflight redirect is not a 401/403: no retry/follow, incomplete report, exit 2."
        )
    )
    c.server["faults"] = [{"type": "redirect", "path": "/api/users/me", "to": "http://127.0.0.2:9/api/users/me"}]
    gap(c, "request_failed", "preflight")
    c = add(
        basic(
            "reflected_key_never_leaked",
            "An error body reflecting the sentinel must never reach reports, streams or caches.",
        )
    )
    c.server["faults"] = [{"type": "reflect_key", "path": "/api/users/me", "status": 500}]
    gap(c, "request_failed", "preflight")
    for case_id, bad in [
        ("server_gps_boolean", {"longitude": True}),
        ("server_gps_out_of_range", {"latitude": 91.0}),
        ("server_favorite_missing", {"is_favorite": None}),
    ]:
        c = add(basic(case_id, "A server field outside its declared type or range is an invalid response."))
        c.server["assets"] = [asset(updates=cast(Object, bad))]
        gap(c, "invalid_response", "assets")
    c = add(basic("access_denied_page_two", "A 403 after the first search page is access_denied, exit 4."))
    c.server["assets"] = [asset(), asset("Takeout/Google Photos/b.jpg", "a-2")]
    c.server["faults"] = [
        {"type": "page_size", "size": 1},
        {"type": "status", "path": "/api/search/metadata", "status": 403, "after": 1},
    ]
    gap(c, "access_denied", "assets", exit_code=4)
    c.expect["observations"] = []

    c = add(basic("malformed_server_json", "Malformed required server JSON is incomplete, without absence findings."))
    c.server["faults"] = [{"type": "malformed", "path": "/api/search/metadata"}]
    gap(c, "invalid_response", "assets")

    c = add(basic("usage_bad_series", "Reject a series outside [A-Za-z0-9_-]+ before network/input reads."))
    c.takeout = [{"series": "bad/name", "input": "part1.zip"}]
    c.expect = expectation(3, False)
    c = add(basic("usage_duplicate_input", "Repeated input roots are usage errors, even in the same series."))
    c.takeout.append(copy.deepcopy(c.takeout[0]))
    c.expect = expectation(3, False)
    c = add(basic("folder_of_zips", "A folder holding Takeout ZIPs is refused; each ZIP needs its own --takeout."))
    # An empty ZIP is enough: the refusal depends only on the top-level .zip name.
    c.inputs = {"folder": [("takeout-20190504T102030Z-001.zip", bytes([0x50, 0x4B, 0x05, 0x06]) + bytes(18))]}
    c.folder_inputs = {"folder"}
    c.takeout = [{"series": "s1", "input": "folder"}]
    c.expect = expectation(3, False)
    c = add(basic("usage_existing_report", "Never overwrite an existing report; no new report, exit 3."))
    c.precreate_out = True
    c.expect = expectation(3, False)
    c.question = (
        "How does the runner select and pre-create the output for no-report usage tests? "
        "complete is undefined when no report exists."
    )
    c.proposed = (
        "Add runner setup for an existing output in the case directory, and skip all report/complete "
        "assertions for exit 3 while checking no file was changed or created. "
        "complete:false is a placeholder for no audit, not a report assertion."
    )

    for case_id, issue in [("text_stdout_complete", False), ("text_stdout_issue", True)]:
        c = add(basic(case_id, "--text prints exactly the contracted one-line summary after saving JSON."))
        c.args = ["--text"]
        if issue:
            c.server["assets"] = []
            c.expect = expectation(1, findings=[finding("missing", [PHOTO], "no_content_checksum_match")])
        c.expect["stdout_text"] = f"complete=true issues={int(issue)} info=0 limitations=0\n"

    c = add(basic("tier1_equal_sidecars", "Both full-name sidecar spellings may supply equal expectations."))
    c.inputs["part1.zip"].append((f"{PHOTO}.supplemental-metadata.json", encoded(sidecar())))
    c = add(
        basic(
            "sidecar_hash_collision",
            "One literal sidecar cannot choose between duplicate ZIP names with distinct hashes.",
        )
    )
    c.inputs["part1.zip"].append((PHOTO, seed("b.jpg")))
    second = asset(asset_id="a-2")
    second.pop("media")
    second["sha1_hex"] = hashlib.sha1(seed("b.jpg"), usedforsecurity=False).hexdigest()
    c.server["assets"] = [asset(), second]
    gap(
        c,
        "association_ambiguous",
        "compare",
        paths=[PHOTO],
        additional=[finding("ambiguous", [PHOTO, PHOTO, SIDECAR], "sidecar_association", "ambiguous")],
    )

    c = add(
        basic(
            "conflicting_sidecars", "Conflicting supplied description blocks only that field for the source hash group."
        )
    )
    other = f"{YEAR}/copy.jpg"
    c.inputs["part1.zip"] += [(other, seed()), (f"{other}.json", encoded(sidecar("copy.jpg", description="conflict")))]
    gap(
        c,
        "source_conflict",
        "compare",
        paths=[PHOTO],
        additional=[
            finding(
                "ambiguous",
                [PHOTO, SIDECAR, other, f"{other}.json"],
                "source_conflict",
                "ambiguous",
                field_name="description",
            ),
            finding("takeout_duplicate", [PHOTO, other], "repeated_content"),
        ],
    )
    obj(items(c.expect["findings"])[-1])["field"] = "description"
    c.expect["observations"] = [
        observation(
            status="unresolved",
            checks={**{f: "equal" for f in FIELDS}, "description": "blocked", "albums": "unavailable"},
        )
    ]

    c = add(basic("truncation_too_short", "A seven-character prefix is not an eligible truncated tier-1 name."))
    long_path, short_json = f"{YEAR}/abcdefghijk.jpg", f"{YEAR}/abcdefg.json"
    c.inputs["part1.zip"] = [(long_path, seed()), (short_json, encoded(sidecar("")))]
    c.server["assets"] = [asset(long_path)]
    c.expect = expectation(
        1,
        findings=[
            finding("media_without_sidecar", [long_path], "no_sidecar"),
            finding("sidecar_orphan", [short_json], "no_media_association"),
        ],
    )
    c = add(
        basic("literal_edited_suffix_only", "Localized edit names are not inferred by unrestricted prefix matching.")
    )
    localized = f"{YEAR}/a-bearbeitet.jpg"
    c.inputs["part1.zip"].append((localized, seed("b.jpg")))
    c.server["assets"] = [asset(), asset(localized, "a-2")]
    c.expect = expectation(1, findings=[finding("media_without_sidecar", [localized], "no_sidecar")])

    c = add(basic("unknown_extensions", "Unknown regular files and valid unrecognized JSON are ignored observations."))
    c.inputs["part1.zip"] += [(f"{YEAR}/notes.txt", b"synthetic\n"), (f"{YEAR}/unknown.json", b'{"other":true}\n')]
    c.expect["observations"] = [
        observation(
            f"{YEAR}/notes.txt",
            role="ignored",
            status="ignored",
            checks={f: "not_applicable" for f in (*FIELDS, "albums")},
        )
    ]
    c = add(
        basic(
            "png_uppercase_extension", "Media extension recognition is case-insensitive; paths retain Unicode and case."
        )
    )
    png = f"{YEAR}/Étude.PNG"
    c.inputs["part1.zip"] = [(png, seed("c.png")), (f"{png}.json", encoded(sidecar("Étude.PNG")))]
    c.server["assets"] = [asset(png)]
    c.expect = expectation(observations=[observation(png)])
    c = add(basic("zip_directory_entry", "Directory entries count in the ZIP central index but have no observation."))
    c.inputs["part1.zip"].insert(0, (f"{YEAR}/", b""))

    for case_id, source_updates, server_updates in [
        ("capture_subsecond_equal", {}, {"file_created_at": "2019-05-04T10:20:30.999Z"}),
        ("description_normalization", {"description": " \thello\r\nworld\r "}, {"description": "hello\nworld"}),
        ("gps_within_tolerance", {}, {"latitude": 40.500009, "longitude": -3.250009}),
        (
            "gps_zero_falls_back",
            {"geoData": {"latitude": 0, "longitude": 0}, "geoDataExif": {"latitude": 40.5, "longitude": -3.25}},
            {},
        ),
    ]:
        c = add(basic(case_id, "Apply the plan's normalization/tolerance before comparing valid expectations."))
        replace_sidecar(c, sidecar(updates=cast(Object, source_updates)))
        c.server["assets"] = [asset(updates=cast(Object, server_updates))]
    c = add(basic("gps_actual_absent", "Absent actual GPS is null and differs from supplied valid source coordinates."))
    c.server["assets"] = [asset(latitude=None, longitude=None)]
    c.expect = expectation(
        1, findings=[finding("metadata_differs", [PHOTO, SIDECAR], None, ids=["a-1"], field_name="gps")]
    )

    for field_name, source_key, invalid in [
        ("capture_time", "photoTakenTime", {"timestamp": "not-an-integer"}),
        ("gps", "geoData", {"latitude": 91, "longitude": 0}),
        ("description", "description", 42),
        ("favorite", "favorited", "false"),
        ("archived", "archived", 0),
    ]:
        c = add(
            basic(
                f"invalid_field_{field_name}",
                "Invalid supplied metadata preserves the sidecar role and blocks only its field.",
            )
        )
        replace_sidecar(c, sidecar(updates={source_key: cast(JSON, invalid)}))
        gap(
            c,
            "invalid_input",
            "input",
            paths=[SIDECAR],
            additional=[finding("invalid_input", [SIDECAR], "invalid_field", field_name=field_name)],
        )
        obj(items(c.expect["findings"])[-1])["field"] = field_name
        c.expect["observations"] = [
            observation(
                SIDECAR,
                role="photo_sidecar",
                status="unresolved",
                checks={f: "not_applicable" for f in (*FIELDS, "albums")},
            )
        ]

    for case_id, boundary_data in [
        ("json_exact_size_limit", b'{"other":"' + b"x" * (1024 * 1024 - 12) + b'"}'),
        ("json_exact_depth_limit", b'{"other":' + b"[" * 31 + b"0" + b"]" * 31 + b"}"),
    ]:
        c = add(basic(case_id, "Input JSON limits are inclusive; valid unrecognized JSON at the boundary is ignored."))
        c.inputs["part1.zip"].append(("boundary.json", boundary_data))
        if case_id == "json_exact_depth_limit":
            c.question = "Does depth count containers only, or also scalar leaves below the deepest container?"
            c.proposed = (
                "Count containers with the root container at depth 1. This object plus 31 nested arrays "
                "reaches depth 32 and is accepted; a 33rd container is rejected."
            )

    for profile in (False, True):
        c = add(
            basic(
                "immich_go_absent_fields" if profile else "default_absent_fields",
                "Absent description and archived expectations map only under the immich-go profile.",
            )
        )
        data = sidecar()
        data.pop("description")
        data.pop("archived")
        replace_sidecar(c, data)
        c.server["assets"] = [asset(description="", visibility="timeline")]
        if profile:
            c.args = ["--profile", "immich-go"]
        c.expect = expectation(
            observations=[
                observation(
                    checks={
                        **{f: "equal" for f in FIELDS},
                        "description": "equal" if profile else "unavailable",
                        "archived": "equal" if profile else "unavailable",
                        "albums": "unavailable",
                    }
                )
            ]
        )
    c = add(
        basic(
            "immich_go_zero_capture_unavailable",
            "Profile zero capture timestamp is unavailable, without a discrepancy.",
        )
    )
    replace_sidecar(c, sidecar(photoTakenTime={"timestamp": "0"}))
    c.args = ["--profile", "immich-go"]
    c.expect = expectation(
        observations=[
            observation(checks={**{f: "equal" for f in FIELDS}, "capture_time": "unavailable", "albums": "unavailable"})
        ]
    )

    c = add(
        basic("membership_inaccessible", "Unknown/inaccessible album membership is an error, never an empty album.")
    )
    c.inputs["part1.zip"].append(album(YEAR))
    c.server["albums"] = [server_album()]
    c.server["faults"] = [
        {"type": "status", "path": "/api/search/metadata", "album_id": "al-1", "status": 404, "times": 1}
    ]
    gap(c, "request_failed", "membership")
    c.expect["findings"] = [finding("not_inspected", [], "request_failed", album="Trip")]
    c.question = "How can a status fault target membership search without intercepting the earlier asset traversal?"
    c.proposed = (
        "Add a documented membership-only search fault selector (album ID), return 404 for that traversal, "
        "and assert one request_failed limitation at membership with no album_membership_missing."
    )
    # Preserve the original questions as history alongside the accepted rulings.
    ruled_cases: list[tuple[str, str, str, str]] = [
        (
            "empty_page_with_cursor",
            "A short/empty page with a non-null cursor must continue.",
            "Which documented fault emits an empty first page followed by the matching asset?",
            "Add an empty_page fault retaining its next cursor; expect complete true, exit 0, no findings.",
        ),
        (
            "repeated_asset_id",
            "Repeated asset IDs make inventory incomplete even if unchanged.",
            "How can the fake emit duplicate IDs without deduplicating its asset state first?",
            "Add repeat_asset_id fault with distinct cursor tokens; expect inventory_changed/assets, exit 2.",
        ),
        (
            "inventory_changed",
            "Changed used asset fields block comparisons and make inventory incomplete.",
            "How can the state change an asset between inventory and membership/detail traversal?",
            "Add a scripted response/change fault and preserve first observation; expect inventory_changed, exit 2.",
        ),
        (
            "invalid_checksum",
            "A required checksum must be strict base64 encoding of exactly 20 bytes.",
            "The state computes checksums; what documented fault can replace one with invalid base64?",
            "Add raw_checksum fault; invalid_response/assets, exit 2; suppress missing conclusions.",
        ),
        (
            "partial_http_response",
            "Truncated HTTP JSON must not be treated as successful enumeration.",
            "What fault can truncate the response stream after headers?",
            "Add partial_response fault; retry at most three times for transport failure, then request_failed, exit 2.",
        ),
        (
            "retry_deadline",
            "A Retry-After outside the 120-second deadline must fail without waiting for it.",
            "How can a status fault specify a larger Retry-After header?",
            "Add retry_after:121 to a 503 fault; request_failed/assets, exit 2, bounded runtime.",
        ),
        (
            "stacked_assets_included",
            "Owned active stacked assets must be enumerated via withStacked:true.",
            "How should fake state distinguish stacked assets and verify withStacked:true?",
            "Add documented stack state or request assertion; exact matching remains complete, exit 0.",
        ),
        (
            "linked_video_detail",
            "A live video absent from inventory must be resolved through allowed asset detail.",
            "How can the fake retain a detail-only asset while omitting it from metadata search?",
            "Add detail_only asset state; resolve owned active hidden video by ID and include its independent hash.",
        ),
        (
            "legacy_external_checksum",
            "Legacy sha1-path external assets cannot establish content absence globally.",
            "How does the manifest assert declared legacy_path_checksums scope without inferring external paths?",
            "Use an unrelated valid checksum and assert scoped missing plus the fixed legacy_path_checksums exclusion.",
        ),
        (
            "folder_junction",
            "Reject Windows junctions without traversing their target.",
            "Which Windows-only builder setup and skip policy should represent a junction separately from symlinks?",
            "Create a local junction when allowed; otherwise skip_reason. Reject the junction as unsafe_path.",
        ),
        (
            "unsafe_nul_path",
            "A NUL-containing ZIP name must be preserved and rejected.",
            "ZipInfo truncates NUL names; may the builder patch matching local/central raw filename bytes?",
            "Patch safe placeholder names to contain NUL; preserve the raw name for invalid_input/unsafe_path.",
        ),
        (
            "large_resource_budgets",
            "Release gates include media/HTTP/entry/page/time/global byte budgets.",
            "Which opt-in suite exercises 128 GiB, 2 TiB, 1M entries and 24-hour limits without CI-scale reads?",
            "Use real entry counts and fault-driven HTTP/page/time budgets; separately provision giant-input gates.",
        ),
        (
            "benchmark_20gib",
            "Benchmark both builds on identical 20 GiB synthetic inputs with at least 50000 entries.",
            "How are benchmark provisioning, RSS and timing recorded outside the functional manifest?",
            "Keep benchmark opt-in with deterministic generated bytes; do not claim the 512 MiB measured target here.",
        ),
        (
            "live_populated_server",
            "Compatibility requires recorded populated 3.4.2 tests and installed-wheel checks.",
            "Which separate loader/runner records populated owner, partner, scope, album and key checks?",
            "Use the separate write-credential loader from PLAN; synthetic fake tests cannot satisfy this gate.",
        ),
    ]
    for case_id, description, question, proposed in ruled_cases:
        c = add(basic(case_id, description))
        c.question, c.proposed = question, proposed
        if case_id == "empty_page_with_cursor":
            c.server["faults"] = [{"type": "empty_page"}]
        elif case_id == "repeated_asset_id":
            # Three pages leave a new non-null cursor on the duplicated second page.
            c.server["assets"] = [asset(), asset(asset_id="a-2"), asset(asset_id="a-3")]
            c.server["faults"] = [{"type": "page_size", "size": 1}, {"type": "repeat_asset_id"}]
            # Pages contain a-1, a-1, a-3. The repeat prevents completeness,
            # but the two distinct observed IDs prove a duplicate checksum.
            gap(
                c,
                "inventory_changed",
                "assets",
                additional=[finding("server_duplicate", [PHOTO], "multiple_server_records", ids=["a-1", "a-3"])],
            )
        elif case_id == "inventory_changed":
            c.inputs["part1.zip"].append(album(YEAR))
            c.server["albums"] = [server_album()]
            c.server["faults"] = [
                {
                    "type": "change_asset",
                    "asset_id": "a-1",
                    "updated_at": "2026-12-08T00:00:00.000Z",
                    "fields": {"is_favorite": True},
                }
            ]
            # The second observation occurs in membership (PLAN.md, server failures).
            gap(c, "inventory_changed", "membership")
            # Entity references for this cross-traversal change are not projected
            # here; counts, code/stage and blocked comparisons are asserted.
            c.expect["findings"] = None
            c.expect["observations"] = [
                observation(status="unresolved", checks={f: "blocked" for f in (*FIELDS, "albums")})
            ]
        elif case_id == "invalid_checksum":
            c.server["assets"] = [asset(checksum_override="not-valid-base64!")]
            gap(c, "invalid_response", "assets")
        elif case_id == "partial_http_response":
            c.server["faults"] = [{"type": "partial_response", "path": "/api/search/metadata", "times": 3}]
            gap(c, "request_failed", "assets")
        elif case_id == "retry_deadline":
            c.server["faults"] = [
                {"type": "status", "path": "/api/search/metadata", "status": 503, "retry_after": 121, "times": 3}
            ]
            gap(c, "request_failed", "assets")
        elif case_id == "stacked_assets_included":
            c.server["assets"] = [asset(stacked=True)]
        elif case_id == "linked_video_detail":
            video = f"{YEAR}/a.mov"
            c.inputs["part1.zip"].append((video, seed("motion.mov")))
            c.server["assets"] = [
                asset(live_photo_video_id="v-1"),
                asset(video, "v-1", visibility="hidden", detail_only=True, type="VIDEO"),
            ]
            c.expect = expectation(
                1,
                findings=[
                    finding("related_copy", [PHOTO, video], "live_photo_pair", "candidate"),
                    finding("media_without_sidecar", [video], "no_sidecar"),
                ],
                observations=[observation()],
            )
        elif case_id == "legacy_external_checksum":
            legacy = asset()
            legacy.pop("media")
            legacy["sha1_hex"] = hashlib.sha1(b"/legacy/external/a.jpg", usedforsecurity=False).hexdigest()
            c.server["assets"] = [legacy]
            c.expect = expectation(1, findings=[finding("missing", [PHOTO], "no_content_checksum_match")])
        elif case_id == "folder_junction":
            c.inputs = {"folder": []}
            c.folder_inputs = {"folder"}
            c.takeout = [{"series": "s1", "input": "folder"}]
            c.setup_files = {"junction-target/target.jpg": seed()}
            c.junctions = [("folder/link", "junction-target")]
            c.server["assets"] = []
            gap(
                c,
                "invalid_input",
                "input",
                paths=["link"],
                additional=[finding("invalid_input", ["link"], "unsafe_path")],
            )
        elif case_id == "unsafe_nul_path":
            safe_name, raw_name = "nul_placeholder.jpg", "nul\0placeholder.jpg"
            c.inputs = {"part1.zip": [(safe_name, seed())]}
            c.raw_name_patches = [(safe_name, raw_name)]
            c.server["assets"] = []
            gap(
                c,
                "invalid_input",
                "input",
                paths=[raw_name],
                additional=[finding("invalid_input", [raw_name], "unsafe_path")],
            )
        elif case_id in {"large_resource_budgets", "benchmark_20gib", "live_populated_server"}:
            c.separate_suite = True
            c.skip_reason = "Separate opt-in suite; excluded from the functional manifest (see RULINGS.md)"
        else:
            raise ValueError(f"unconfigured ruled case: {case_id}")

    return result


def box(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data) + 8) + kind + data


def make_motion() -> bytes:
    """One 8x8 raw RGB sample in a QuickTime ISO-BMFF container.

    No encoder or clock is involved: fixed 1904 epoch timestamps, one track,
    timescale 1, duration 1, a raw 24-bit RGB video sample and explicit tables.
    """
    identity = struct.pack(">9I", 65536, 0, 0, 0, 65536, 0, 0, 0, 1073741824)
    ftyp = box(b"ftyp", b"qt  " + struct.pack(">I", 0) + b"qt  ")
    pixels = bytes((20, 60, 120)) * 64
    mdat = box(b"mdat", pixels)
    mvhd = box(
        b"mvhd",
        b"\0" * 4
        + struct.pack(">4I", 0, 0, 1, 1)
        + struct.pack(">I", 65536)
        + struct.pack(">H", 256)
        + b"\0" * 10
        + identity
        + b"\0" * 24
        + struct.pack(">I", 2),
    )
    tkhd = box(
        b"tkhd",
        b"\0\0\0\x03"
        + struct.pack(">5I", 0, 0, 1, 0, 1)
        + b"\0" * 16
        + identity
        + struct.pack(">2I", 8 << 16, 8 << 16),
    )
    mdhd = box(b"mdhd", b"\0" * 4 + struct.pack(">4I", 0, 0, 1, 1) + b"\0" * 4)
    hdlr = box(b"hdlr", b"\0" * 4 + b"mhlrvide" + b"\0" * 12 + b"\x09Synthetic")
    vmhd = box(b"vmhd", b"\0\0\0\x01" + b"\0" * 8)
    url = box(b"url ", b"\0\0\0\x01")
    dinf = box(b"dinf", box(b"dref", b"\0" * 4 + struct.pack(">I", 1) + url))
    compressor = b"\x09Synthetic" + b"\0" * 22
    raw = box(
        b"raw ",
        b"\0" * 6
        + struct.pack(">H", 1)
        + b"\0" * 16
        + struct.pack(">HHII", 8, 8, 72 << 16, 72 << 16)
        + b"\0" * 4
        + struct.pack(">H", 1)
        + compressor
        + struct.pack(">Hh", 24, -1),
    )
    stsd = box(b"stsd", b"\0" * 4 + struct.pack(">I", 1) + raw)
    stts = box(b"stts", b"\0" * 4 + struct.pack(">3I", 1, 1, 1))
    stsc = box(b"stsc", b"\0" * 4 + struct.pack(">4I", 1, 1, 1, 1))
    stsz = box(b"stsz", b"\0" * 4 + struct.pack(">2I", len(pixels), 1))
    stco = box(b"stco", b"\0" * 4 + struct.pack(">2I", 1, len(ftyp) + 8))
    stbl = box(b"stbl", stsd + stts + stsc + stsz + stco)
    minf = box(b"minf", vmhd + dinf + stbl)
    mdia = box(b"mdia", mdhd + hdlr + minf)
    return ftyp + mdat + box(b"moov", mvhd + box(b"trak", tkhd + mdia))


def generate_media() -> None:
    from PIL import Image

    MEDIA.mkdir(parents=True, exist_ok=True)
    for name, color in (("a.jpg", (20, 60, 120)), ("b.jpg", (180, 30, 50))):
        Image.new("RGB", (8, 8), color).save(
            MEDIA / name, format="JPEG", quality=80, subsampling=0, optimize=False, progressive=False, exif=b""
        )
    Image.new("RGB", (8, 8), (30, 160, 80)).save(MEDIA / "c.png", format="PNG", optimize=False, compress_level=9)
    (MEDIA / "motion.mov").write_bytes(make_motion())


def write_zip(path: Path, members: list[Member], *, symlink: bool = False) -> None:
    # ZIP_STORED avoids zlib-version drift. Explicit Unix metadata avoids host
    # permissions, mtimes, locale and platform-dependent ZipFile.write behavior.
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for index, (name, data) in enumerate(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.create_version = 20
            info.extract_version = 20
            info.flag_bits = 0
            info.internal_attr = 0
            mode = stat.S_IFLNK | 0o777 if symlink and index == 0 else stat.S_IFREG | 0o644
            if name.endswith("/"):
                mode = stat.S_IFDIR | 0o755
            info.external_attr = mode << 16
            info.extra = b""
            info.comment = b""
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                archive.writestr(info, data)


def file_records(root: Path, *, exclude: set[str] | None = None) -> Object:
    records: Object = {}

    def visit(directory: Path) -> None:
        for path in sorted(directory.iterdir()):
            logical = path.relative_to(root).as_posix()
            if logical in (exclude or set()):
                continue
            if path.is_junction():
                records[logical] = {"junction": os.path.relpath(path.resolve(), path.parent).replace("\\", "/")}
            elif path.is_symlink():
                records[logical] = {"symlink": os.readlink(path).replace("\\", "/")}
            elif path.is_dir():
                visit(path)
            elif path.is_file():
                records[logical] = hashlib.sha256(path.read_bytes()).hexdigest()

    visit(root)
    return records


def safe_folder_write(root: Path, name: str, data: bytes) -> None:
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"unsafe builder folder path: {name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def corrupt_zip_members(path: Path, names: list[str]) -> None:
    """Flip one stored data byte of each named member so only its CRC check fails."""
    raw = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.filename in names:
                name_len, extra_len = struct.unpack_from("<HH", raw, info.header_offset + 26)
                start = info.header_offset + 30 + name_len + extra_len
                assert info.compress_type == zipfile.ZIP_STORED and info.file_size > 0
                raw[start + info.file_size // 2] ^= 0xFF
    path.write_bytes(bytes(raw))
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() in names


def patch_zip_names(path: Path, replacements: list[tuple[str, str]]) -> None:
    """Patch equal-length filename bytes in local headers and the central index.

    ZipInfo truncates names at NUL and rewrites backslashes on Windows. Never
    extract this archive or pass its names to filesystem setup; assert each
    placeholder occurs in both headers.
    """
    raw = path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        # Builder ZIPs have neither archive comments nor ZIP64 records.
        central_offset = cast(int, struct.unpack_from("<I", raw, len(raw) - 6)[0])
        for info in archive.infolist():
            old, new = next((pair for pair in replacements if pair[0] == info.filename), ("", ""))
            if old:
                old_bytes, new_bytes = old.encode("utf-8"), new.encode("utf-8")
                if len(old_bytes) != len(new_bytes):
                    raise ValueError("raw ZIP name patches must preserve byte length")
                for offset in (info.header_offset + 30, central_offset + 46):
                    if raw[offset : offset + len(old_bytes)] != old_bytes:
                        raise ValueError("ZIP filename header differs from patch declaration")
                    raw = raw[:offset] + new_bytes + raw[offset + len(old_bytes) :]
            name_size, extra_size, comment_size = struct.unpack_from("<3H", raw, central_offset + 28)
            central_offset += 46 + name_size + extra_size + comment_size
    path.write_bytes(raw)


def make_junction(link: Path, target: Path) -> None:
    # PowerShell creates a directory junction without needing symlink privileges.
    # Quote paths as literal PowerShell strings, then encode the command itself.
    link_literal = str(link).replace("'", "''")
    target_literal = str(target).replace("'", "''")
    command = (
        f"New-Item -ItemType Junction -Path '{link_literal}' -Target '{target_literal}' -ErrorAction Stop | Out-Null"
    )
    powershell = shutil.which("powershell.exe")
    if powershell is None:
        raise OSError("PowerShell is unavailable for junction creation")
    subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            base64.b64encode(command.encode("utf-16-le")).decode("ascii"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    if not link.is_junction():
        raise OSError("junction creation did not produce a junction")


def build(all_cases: list[Case], root: Path = BUILD) -> tuple[Object, list[str]]:
    # Only these exact generated directories may be removed, including on Windows.
    permitted = (HERE.parent / "build" / "fixtures", HERE / ".build")
    if root.is_symlink() or root.is_junction():
        raise ValueError("build directory is a filesystem link")
    if root.absolute() not in permitted or root.resolve() != root.absolute():
        raise ValueError("build directory must be conformance/build/fixtures or conformance/fixtures/.build")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    output_cases: list[JSON] = []
    skipped: list[str] = []
    for case in all_cases:
        if case.separate_suite:
            skipped.append(f"{case.id}: {case.skip_reason}")
            continue
        directory = root / case.id
        directory.mkdir()
        manifest_case = copy.deepcopy(case.manifest())
        for name, members in case.inputs.items():
            destination = directory / name
            if name in case.folder_inputs:
                destination.mkdir()
                for member, data in members:
                    safe_folder_write(destination, member, data)
            else:
                write_zip(destination, members, symlink=case.id == "zip_symlink")
                if case.raw_name_patches:
                    patch_zip_names(destination, case.raw_name_patches)
                if case.corrupt_members:
                    corrupt_zip_members(destination, case.corrupt_members)
        for name, data in {**case.raw_inputs, **case.setup_files}.items():
            safe_folder_write(directory, name, data)
        for name, target in case.symlinks:
            try:
                os.symlink(target, directory / name)
            except (OSError, NotImplementedError):
                manifest_case["skip_reason"] = "OS does not permit creating filesystem symlinks"
        for name, target in case.junctions:
            if os.name != "nt":
                manifest_case["skip_reason"] = "Filesystem junction fixture requires Windows"
                continue
            try:
                make_junction(directory / name, directory / target)
            except (OSError, subprocess.SubprocessError):
                manifest_case["skip_reason"] = "OS does not permit creating filesystem junctions"
        if "skip_reason" in manifest_case:
            skipped.append(f"{case.id}: {manifest_case['skip_reason']}")
        output_cases.append(manifest_case)
    built_manifest: Object = {"manifest_version": 1, "cases": output_cases}
    (root / "manifest.json").write_bytes(encoded(built_manifest))
    return file_records(root), skipped


def questions(all_cases: list[Case]) -> bytes:
    lines = [
        "# Open contract questions",
        "",
        "Codex (OpenAI), updated 2026-12-07 after Claude (Anthropic)'s",
        "[contract rulings](../../docs/contract/RULINGS.md). All 21 original questions",
        "are resolved below; original questions/proposals are retained as history.",
        "Functional cases now execute unless filesystem link creation is unavailable.",
        "Resource, benchmark and live-server gates remain separate opt-in work and",
        "are excluded from the functional manifest. New questions follow the resolutions.",
        "No implementation output was used as an oracle.",
        "",
    ]
    for case in all_cases:
        if case.question:
            lines += [
                f"## {case.id}",
                "",
                f"Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `{case.id}` row. {RESOLUTIONS[case.id]}",
                "",
                f"Original question: {case.question}",
                "",
                f"Original proposal: {case.proposed}",
                "",
            ]
    lines += ["## New open questions", ""]
    for question_id, (question, proposed) in NEW_QUESTIONS.items():
        lines += [f"### {question_id}", "", "Status: open.", "", question, "", f"Proposed: {proposed}", ""]
    return ("\n".join(lines) + "\n").encode()


def contract_file(path: Path, expected: bytes, update: bool) -> None:
    if update:
        path.write_bytes(expected)
    elif not path.exists() or path.read_bytes() != expected:
        raise SystemExit(f"{path.name} differs from declarations; review and use --update-contract")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-contract", action="store_true")
    parser.add_argument("--generate-media", action="store_true")
    parser.add_argument(
        "--build-dir",
        type=Path,
        default=BUILD,
        help="Generated output: conformance/build/fixtures (default) or conformance/fixtures/.build",
    )
    args = parser.parse_args()
    if args.generate_media:
        generate_media()
    all_cases = cases()
    ids = [case.id for case in all_cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case IDs")
    manifest: Object = {
        "manifest_version": 1,
        "cases": [case.manifest() for case in all_cases if not case.separate_suite],
    }
    contract_file(HERE / "manifest.json", encoded(manifest), args.update_contract)
    contract_file(HERE / "OPEN_QUESTIONS.md", questions(all_cases), args.update_contract)
    records, skipped = build(all_cases, args.build_dir.absolute())
    # Pins cover every platform-independent generated input byte, excluding the
    # output manifest (platform skips) and actual OS links. Seeds are pinned too.
    pins: Object = {
        name: digest for name, digest in records.items() if name != "manifest.json" and isinstance(digest, str)
    }
    pins["@media"] = file_records(MEDIA)
    contract_file(HERE / "SHA256SUMS.json", encoded(pins), args.update_contract)
    tree_hash = hashlib.sha256(encoded(records)).hexdigest()
    for message in skipped:
        print(f"SKIP {message}")
    print(
        f"cases={sum(not c.separate_suite for c in all_cases)} "
        f"separate_gates={sum(c.separate_suite for c in all_cases)} open_questions={len(NEW_QUESTIONS)}"
    )
    print(f"build_tree_sha256={tree_hash}")


if __name__ == "__main__":
    main()
