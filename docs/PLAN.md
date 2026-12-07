# Build plan: immich-audit

Claude (Anthropic) drafted this plan; Codex (OpenAI) reviewed and amended it on 2026-12-07. Version 1 compares Google Photos Takeout ZIP parts or folders with Immich and reports content, metadata and album discrepancies. It sends only read operations. A discrepancy does not establish that an importer caused it.

## Version and evidence

The version 1 compatibility target is Immich 3.4.x, with 3.4.2 as the tested release. Support is a release gate, not a claim that acceptance testing has already passed. Accept later 3.4 patch releases (Immich keeps the API stable within a minor release) and print the tested version in a warning. Reject every other version with exit 4 until its adapter and populated-server tests pass. There is no 3.2+ or 4.0 release-candidate promise; 4.0 support is the first planned follow-up after its stable release.

Claude's home-server checks on 2026-12-07 established:

- Metadata search accepted `{size,page,withExif}`, `{size,withExif}` and `{size,filter:{isFavorite:{eq:true}}}`. Responses contain both `assets.nextPage` and `assets.nextCursor`. The library was empty, so filter semantics and continuation were not verified.
- Sizes above 1000 were rejected. Flat `albumIds` with an unknown ID returned `{"message":"Not found or no album.read access"}`.
- A key with `asset.read`, `album.read`, `server.about` could GET albums (200) and could not POST albums (403).

Use the tagged [3.4.2 OpenAPI](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json), [search DTO](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/search.dto.ts) and [research notes](research/) as evidence. Request acceptance does not prove filter semantics.

## CLI

```text
immich-audit scan --takeout SERIES=PATH [--takeout SERIES=PATH ...]
                  --server URL --out REPORT.json
                  [--cache CACHE.sqlite] [--text] [--profile immich-go]
```

- `SERIES` matches `[A-Za-z0-9_-]+`. Split at the first `=`; parts of one export share a series. Separate exports use separate series. Never infer this from ZIP names. Argument order has no effect. Reject repeated/overlapping input roots or one path assigned to several series (exit 3).
- `PATH` is a ZIP or directory. Takeout ZIP parts are independent ZIPs, not multi-disk archives. Index all parts of a series before pairing. Never pair across series or merge entries because their internal paths agree.
- `URL` is an absolute HTTP(S) origin, optionally with a deployment path and one terminal `/api`. Remove that suffix/trailing slash and append `/api` once. Reject userinfo, query and fragment. Verify TLS; disable redirects. HTTP is permitted for local deployments with the same origin restriction.
- Read `IMMICH_API_KEY`; an empty value is unset. Otherwise use a hidden prompt only when stdin is a terminal. With neither, exit 3. There is no key flag. Require `asset.read`, `album.read`, and `user.read`; the last identifies the key owner without guessing from search results. `server.about` is unnecessary. The [user controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/user.controller.ts) requires `user.read` for `/users/me`; test that combination before release.
- No profile means `default`; `--profile immich-go` selects the limited v0.32.0 mapping below. Unknown options/profiles exit 3. `--help` and `--version` exit 0 without network/report writes.
- `--cache` selects a SQLite working file; otherwise use a temporary one. Rebuild its inventory/hashes each run. Reject cache/output paths inside directory inputs, equal to an input, or equal to each other. Never overwrite an existing report. Report/cache I/O errors exit 3. Save JSON atomically. Never extract/store media.
- `--text` writes exactly `complete=<true|false> issues=<N> info=<N> limitations=<N>\n` to stdout after saving JSON. Otherwise stdout is empty. Diagnostics go to stderr; their wording is not contractual. Reports contain private source metadata and stay local.

Exit precedence, first applicable:

| Code | Meaning |
|---|---|
| 3 | Usage/configuration or report/cache write failure; no new report. |
| 4 | Unsupported version, missing required key permission, or any HTTP 401/403; save a partial report if configuration/output are valid. |
| 2 | Incomplete audit, exhausted resources or internal failure; save partial results. |
| 1 | Complete audit with at least one issue finding. |
| 0 | Complete audit without issue findings; informational findings are allowed. |

Execution order: validate configuration/output, preflight version/key/user in that order, index/hash/pair inputs, enumerate assets and linked details, list albums, enumerate uniquely matched album memberships, relist albums, compare and save. Details/membership traversals use lexical ID order. Preflight failure stops before input reads (observations empty, discovered/hash/server counters zero); later recoverable failures permit independent work. OS termination cannot guarantee a report and must never leave a newly written success report. Codes describe audit execution, not whether originals can be deleted.

## Server inventory and scope

Allow only `GET /api/server/version`, `GET /api/api-keys/me`, `GET /api/users/me`, `GET /api/albums`, `GET /api/assets/{id}`, and `POST /api/search/metadata`. Inspect key permissions (`all` satisfies the required set) and resolve the current user before comparison. Never probe writability with a mutation. Album GETs may maintain thumbnails internally ([album service](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/album.service.ts)).

Use structured search exclusively: `{size:1000,withExif:true,withStacked:true,filter:{trashedAt:{eq:null}}}`. Omit the initial cursor; send each non-null `assets.nextCursor` unchanged. Ignore `nextPage`; never mix flat/structured fields or switch protocols after an error. Continue after short/empty pages when a cursor exists. Missing/malformed continuation, repeated tokens or repeated asset IDs within one traversal make it incomplete. Null ends traversal. Never rely on `total`.

Retain records whose `ownerId` equals `/users/me.id` and `isTrashed` is false. Include timeline, archive, hidden and stacked assets. API keys cannot inspect locked assets ([visibility policy](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/search-filter.ts)). Retain owned albums only; compare exact titles. Enumerate each matched album with the same search plus `filter.albumIds.any:[id]`. Album responses have no membership list. Unknown/inaccessible albums are errors, not empty albums. Enforce owner/trash scope again on returned records.

Resolve each in-scope `livePhotoVideoId` through inventory or asset detail; apply the same owner/trash/visibility exclusions. A linked hidden video can satisfy a hash match; a failed link read is incomplete. Decode each checksum as strict base64 with exactly 20 digest bytes, then express it as hex in reports. Search is not a snapshot. Require a quiet library for acceptance; flag duplicate IDs, changed `updatedAt`/used fields or changed album lists as `inventory_changed`. Keep the first observed record and block comparisons for a changed asset. Relist albums at the end and compare IDs, owners, titles and asset counts. Undetected concurrent edits remain a declared limitation.

Always report these fixed scope exclusions: `locked_assets`, `server_trash`, `other_owners`, `shared_only_albums`, `legacy_path_checksums`, `transformed_motion_components`, `importer_album_enrichment`. These alone do not make the scoped audit incomplete. The API omits the external checksum algorithm: legacy `sha1-path` prevents an unmatched hash from proving absence from all external libraries. Thus `missing` means only no content-checksum match in the completed inventory. Never download originals or infer identity from external paths. See [checksum definitions](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/enum.ts) and [asset response](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts).

## Inputs and associations

Paths are case-sensitive and Unicode-preserving. Use `/` as the logical separator; treat both slash forms as separators when rejecting absolute, drive-qualified, UNC, `..` or NUL paths. Reject symlinks/junctions before reading. Preserve rejected names, escaped as JSON.

Media extensions (case-insensitive): `.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`, `.heic`, `.heif`, `.avif`, `.tif`, `.tiff`, `.bmp`, `.dng`, `.mp4`, `.mov`, `.m4v`, `.avi`, `.mkv`, `.webm`, `.3gp`, `.mts`, `.m2ts`. Hash uncompressed bytes even without a sidecar. Other regular files become ignored observations. Directories have no observation but count toward entry budgets.

Classify JSON by content: `photoTakenTime` or `url` identifies a photo sidecar; otherwise an `albumData` object or title-only object identifies album metadata. Unknown valid JSON is ignored. Malformed JSON is an input error.

Pair each photo sidecar with media using the first nonempty tier (1 or 2) in its series/logical directory across parts; then apply tier 3 to still-unpaired edited media:

1. Full `<media-name>.json` or `<media-name>.supplemental-metadata.json`. For `X(k).ext`, also allow `X.ext(k).json` and `X.ext.supplemental-metadata(k).json`, preserving the decimal duplicate index.
2. Nonempty JSON `title` equals the media basename; or the JSON name is a truncated tier-1 spelling (remove `.json`, take a proper prefix of at least eight characters, restore `.json`); or `<stem>.supplemental-metadata.json` omits the media extension. These associations are candidates.
3. `X-edited.ext` can borrow a uniquely associated `X.ext` sidecar there. Support only the literal `-edited` suffix in v1; this is candidate evidence. Never use unrestricted prefix matching.

Here `stem` removes only the final media extension; names and duplicate-index digits retain their case/spelling. One content group at the chosen tier resolves it; multiple distinct hashes are ambiguous. Equal-hash occurrences at the same logical path may share a sidecar. Missing expectations do not conflict; any pair of supplied expectations unequal under the tolerances below blocks that field for the hash group. Empty `title` does not invalidate name pairing. A media-less album sidecar may refer to a unique hash group elsewhere in its series through an equal nonempty title and valid capture timestamp on an already paired sidecar. That album association is candidate evidence. Otherwise leave it orphaned/ambiguous. Never pick the first match.

Recognize albums only from valid album metadata in their directory; use its nonempty title, including localized filenames and `albumData.title`. Year folders are not albums without that evidence. Membership comes from media in that directory and successfully associated photo sidecars there. Empty/conflicting titles leave album checks unresolved. Two source albums in a series with the same title, or several owned server albums with that title, are ambiguous, taking precedence over absence. Never merge or choose by overlap. Zero title matches produces one `album_missing` per source album, suppressing its membership findings. Its observations' album checks are `differs`; ambiguous/failed album checks are `blocked`.

Hash each media occurrence and preserve provenance. Equal hashes form a source content group. Multiple server IDs sharing a checksum are separate exact matches; check each record. Conflicting expectations for one hash/field block that field for the group and produce one ambiguity finding.

Live/Motion stills and exported videos have independent hash outcomes. Exactly one same-stem HEIC/HEIF/JPG/JPEG and one MOV/MP4 in a series/directory establish a candidate relation, reported as `related_copy`. Count equal-name/equal-hash repeated occurrences once when resolving a relation, and include all occurrences in its finding. Do not borrow the still's metadata. Report a missing exported video independently, even if its still matches. Embedded-video extraction/importer transformations are excluded; timeline counts never substitute for hashes. Report edited/original relations as `related_copy` too; an original hash cannot satisfy a different edited file.

## Metadata and profiles

Compare supplied, valid expectations. Absent/null source fields are unavailable, not false/empty. Invalid supplied values produce `invalid_input` and block that field; ignore unknown fields.

| Field | Expected / actual and equality |
|---|---|
| `capture_time` | Signed integer seconds from `photoTakenTime.timestamp` (decimal string) versus UTC epoch seconds from `fileCreatedAt`. Equal when `floor(actual_seconds) == expected_seconds`. Report actual as that floored integer. No upload/filesystem/local-wall-time fallback. |
| `gps` | `{latitude:number,longitude:number}` versus EXIF coordinates; finite, latitude within [-90,90], longitude within [-180,180]. Both absolute differences must be <= `0.00001` degrees, without rounding first. Default prefers nonzero `geoData`, otherwise nonzero `geoDataExif`. A zero pair means both coordinates are zero; absent/null pairs are unavailable. Conflicting nonzero sources beyond tolerance block GPS as ambiguous. |
| `description` | Source `description` versus `exifInfo.description`. Convert CRLF/CR to LF; strip only ASCII space/tab/CR/LF at either end. Preserve internal whitespace and Unicode. Missing/null actual description becomes `""`. |
| `favorite` | Source `favorited` versus `isFavorite`; exact booleans for key-owner assets only. |
| `archived` | Source `archived` versus `visibility == "archive"`; exact booleans. |

Missing/null actual GPS is `actual:null` and differs from a supplied expectation. Missing actual capture time, favorite or visibility is an invalid server response. Missing EXIF means absent GPS/description. Do not compare EXIF dates independently or call subsecond differences lost metadata.

The `immich-go` profile pins only [v0.32.0's mapping](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/json.go): absent description becomes `""`, absent `favorited`/`archived` become false; null stays unavailable. Prefer `geoDataExif`, falling back to `geoData` when absent or both coordinates are zero. Zero capture timestamp is unavailable. Resolve conflicting GPS by this precedence and emit informational `source_conflict` evidence. Exclude media with a uniquely paired `trashed:true` sidecar (`intentional_exclusion`, reason `source_trash`). Keep source partner assets and archives. Keep sidecar-less media in the audit with `media_without_sidecar`; never silently assume importer exclusion. Album enrichment, importer options and later releases are not emulated. This profile defines comparisons, not an import replay.

## JSON contract (schema version 1)

All fields are required; objects are closed except explicit maps. JSON is UTF-8, finite numbers only, lexically sorted keys, two-space indentation and a final LF. There are no prose messages or arbitrary details objects in the stable payload.

Notation: `T?` means `T` or null, `T[]` an array. `int` is a nonnegative JSON integer unless stated otherwise. IDs are strings; SHA-1 is 40 lowercase hex characters. Timestamp strings are UTC RFC3339 with three fractional digits and `Z`.

| Object | Exact fields and types |
|---|---|
| Report | `schema_version:1`, `run:Run`, `scope:Scope`, `coverage:Coverage`, `summary:Summary`, `observations:Observation[]`, `findings:Finding[]` |
| Run | `tool_version:string`, `server_version:string?`, `started_at:string`, `finished_at:string`, `profile:"default"\|"immich-go"`, `server_url:string`, `search_pages:int`, `requests:int`, `elapsed_ms:int` |
| Scope | `owner_id:string?`, `assets:"owner_active_unlocked"`, `albums:"owned"`, `exclusions:string[]`, `media_extensions:string[]` (fixed sets above) |
| Source | `series:string`, `input:string`, `path:string`, `entry:int?`, `sha1:string?` |
| Asset | `asset_id:string`, `owner_id:string`, `original_file_name:string`, `sha1:string`, `live_photo_video_id:string?` |
| Album | `series:string`, `path:string`, `title:string?`, `immich_ids:string[]` |
| Observation | `source:Source`, `role:"media"\|"photo_sidecar"\|"album_sidecar"\|"ignored"\|"invalid"`, `status:"processed"\|"excluded"\|"unresolved"\|"invalid"\|"ignored"`, `matches:Asset[]`, `sidecars:Source[]`, `checks:Checks` |
| Checks | `capture_time`, `gps`, `description`, `favorite`, `archived`, `albums`: each `"equal"\|"differs"\|"unavailable"\|"blocked"\|"not_applicable"` |
| Coverage | `complete:boolean`, `inputs_total:int`, `entries_total:int`, `media_hashed:int`, `sidecars_parsed:int`, `server_assets:int`, `limitations:Limitation[]` |
| Limitation | `code:string`, `stage:Stage`, `source:Source?`, `asset_id:string?`, `album_id:string?`, `field:string?` |
| Summary | `issues:int`, `info:int`, `by_kind:map<string,int>` (every kind below, including zeros) |
| Finding | `kind:string`, `confidence:"exact"\|"candidate"\|"ambiguous"`, `takeout:Source[]`, `immich:Asset[]`, `album:Album?`, `field:string?`, `expected:Value`, `actual:Value`, `reason:string?`, `stage:Stage?` |

`Value` is null, a boolean, string, finite number (capture times may be negative), or the GPS object above, never an arbitrary object/array. `Stage` is `preflight`, `input`, `assets`, `albums`, `membership`, `asset_detail` or `compare`. `Source.input` is the canonical absolute input path with `/` separators and uppercase Windows drive letter. `path` is root-relative, retaining any `Takeout/` prefix. ZIP `entry` is its zero-based central-directory index, counting directory entries; folder entry is null. Only fully hashed media have non-null SHA-1. All references use the media's final hash. Album paths are logical directories without trailing slash. Unused nullable fields are null; unused arrays are empty.

One observation represents each regular entry, plus rejected filesystem/ZIP objects. An unreadable container gets one invalid observation with empty path and null entry/hash. Read/parse/path failures have role/status invalid. Invalid fields preserve their entry's role and valid fields, but set status unresolved. Non-media entries have empty matches/sidecars and not_applicable checks. Used sidecars are processed; orphan/ambiguous sidecars are unresolved. Hashed media are processed even when missing, or unresolved when pairing/fields are blocked. Excluded/unreadable media have not_applicable checks. Indexed entries left unprocessed on early termination are unresolved; a run-level gap accounts for unindexed entries.

Media matches contain every equal-checksum in-scope server record; sidecars contain all selected photo sidecars. Metadata is not propagated across folders merely because hashes agree. Unmatched media have blocked checks except unavailable source fields. With several server matches, aggregate checks as blocked > differs > equal > unavailable; individual differences identify the asset. Albums are unavailable without source album evidence, equal only when every resolved membership passes. Counters mean: supplied inputs, discovered entries including directories (excluding input directory roots), fully hashed media including exclusions, strictly parsed recognized photo/album sidecars, and distinct in-scope server assets including resolved videos.

Sort strings by Unicode code point, never locale. Source order: `(series,input,path,entry)`, null entry before integers. Sort assets by asset_id, all string sets/album IDs lexically, observations by source. Finding order: `(kind,takeout source keys,immich IDs,album series/path/title/IDs,field,stage,reason,canonical expected JSON,canonical actual JSON)`. Limitation order: `(code,stage,source key,asset_id,album_id,field)`. Null precedes non-null; arrays compare lexicographically and contain no repeated reference. Canonical value JSON has sorted keys and no insignificant whitespace. Summary counts rows after deduplication. Only `run` may vary for identical inputs/server responses/options, including cold/warm runs and reordered arguments. Traverse inputs by `(series,input)` and folder entries by logical path so resource-limit outcomes do not depend on CLI/OS order.

## Findings and confidence

`exact` uses a content-checksum match, direct full-name sidecar pairing, literal input error or fully enumerated scoped absence. It does not imply global absence or adversarial integrity. `candidate` means a tier 2/3, sidecar-only album or copy relation was needed; every conclusion relying on that association inherits it. `ambiguous` means conflicting evidence or several distinct possible identities. Several server records with one checksum remain exact content matches.

| Kind | Level and emission rule |
|---|---|
| `missing` | Issue. One per unmatched source hash group, only after complete asset enumeration including linked videos. All non-excluded group occurrences; reason `no_content_checksum_match`. |
| `metadata_differs` | Issue. One per occurrence, matched server ID and differing field. Include occurrence and supplying sidecars, normalized expected/actual; reason null. Suppress blocked fields. |
| `album_missing` | Issue. One per source album with zero owned title matches after complete album listing; reason `no_title_match`. |
| `album_membership_missing` | Issue. One per source album, content group and exact server ID absent from its uniquely matched album after complete membership enumeration. Include member/evidence sources; reason `not_in_album`. |
| `sidecar_orphan` | Issue. One per valid photo sidecar without association after indexing; reason `no_media_association`. |
| `media_without_sidecar` | Issue. One per media occurrence lacking a sidecar, including live videos; reason `no_sidecar`. Suppress for ambiguous pairing. |
| `takeout_duplicate` | Info. One per repeated source hash group; all occurrences; reason `repeated_content`. |
| `server_duplicate` | Info. One per repeated in-scope checksum matching Takeout; all IDs/occurrences; reason `multiple_server_records`. |
| `invalid_input` | Issue. One per rejected entry or invalid supplied field; reason `unsafe_path`, `unsupported_zip`, `unreadable`, `invalid_json`, `invalid_field` or `limit_exceeded`. |
| `ambiguous` | Issue, ambiguous confidence. One per unresolved pairing, source hash/field conflict or album-title collision; reason `sidecar_association`, `source_conflict` or `album_title`. Include competing evidence. |
| `related_copy` | Info, candidate confidence. One per edited/original or still/video pair; both sources; reason `edited_copy` or `live_photo_pair`. |
| `intentional_exclusion` | Info. One per profile-excluded occurrence; reason `source_trash`. |
| `not_inspected` | Issue. One per coverage limitation, with its code as reason and the same stage/source/asset/album/field. |
| `source_conflict` | Info, candidate confidence. One per profile-resolved source hash/GPS conflict; reason `gps_precedence`. |

Except for metadata differences, expected/actual are null. Field is one of the five metadata names, populated only for metadata/source conflicts, invalid fields and their coverage errors. Stage is null except on not_inspected. Album is populated only when a source album is known, for album findings or album ambiguity/coverage errors. Other nullable fields are null. Availability/input findings are exact unless the row says otherwise. A not_inspected finding has exact confidence because it reports a known gap. Duplicate/copy findings may include excluded media; comparisons exclude them.

Finding references are fixed: immich is empty except for metadata/membership differences (one target), server_duplicate (all matching IDs) and not_inspected (the limitation's asset, if known). Takeout contains exactly the sources named in the table. Album_missing uses its album-metadata sources; membership differences use every non-excluded group occurrence plus that album's membership/metadata sidecars. Source conflicts use all group occurrences and selected sidecars. Sidecar ambiguity uses the sidecar and every candidate media occurrence. Emit album ambiguity once per affected source album, referencing all colliding album-metadata sources; its Album describes that source album and all matching server IDs. Not_inspected references only its limitation's source, if any. Other arrays are empty.

## Completeness and budgets

Coverage is complete exactly when preflight succeeded, every input was indexed/read as required, every required asset/album traversal ended normally, and no coverage limitation remains. Missing content and metadata differences can coexist with complete coverage. Absent source fields, known orphan sidecars, ignored extensions and fixed scope exclusions do not themselves make coverage incomplete. A sidecar-less file has unavailable metadata; complete scanning cannot certify its metadata was preserved.

Limitation codes: `invalid_input`, `limit_exceeded`, `request_failed`, `invalid_response`, `inventory_changed`, `association_candidate`, `association_ambiguous`, `source_conflict`, `unsupported_version`, `access_denied`, `internal_error`. Each invalid input, candidate pairing, ambiguity or unavailable required server record adds a limitation at its narrowest source/asset/album/field. A candidate copy relation alone and profile-resolved GPS add none. Unmatched hashes add none. Suppress absence findings when their enumeration failed; retain proven positive matches and independent comparisons. Use one limitation per failed traversal, not per blocked comparison.

Input limitations name the offending entry and stage input. Comparison limitations name the first source in the corresponding evidence set and stage compare; source conflicts also name the field. Use association_ambiguous for album ambiguity. Candidate association emits one limitation per selected candidate sidecar (or edited media for tier 3). Server failures name the traversal stage, the album ID for membership or asset ID for detail, and no source/field. Preflight failures use stage preflight. All unused IDs/fields are null. Use limit_exceeded for budgets, invalid_response for malformed data, inventory_changed for conflicting/repeated IDs, and request_failed for exhausted HTTP/network failures. Reserve invalid_input for other input failures. Stop further network work on exit-4 conditions. Internal errors use the current stage and no entity references.

Fixed budgets: JSON 1 MiB/depth 32 (root depth 1), HTTP response 64 MiB, media member 128 GiB, actual uncompressed input total 2 TiB, 250,000 ZIP entries per archive/1,000,000 entries per run, 100,000 search pages across all traversals, 24 hours per run. Limits are inclusive; needing more makes coverage incomplete. Stop the affected unit; global exhaustion stops the run. Keep a limitation even when no entry can be parsed. Validate actual bytes, strict UTF-8, duplicate keys and nonfinite numbers.

Use one HTTP request at a time, 10-second connect/pool and 60-second read/write timeouts, and a 120-second operation wall deadline including retries. At most three attempts for connection/timeouts or 429/502/503/504; never retry 401/403, schema errors or redirects. Wait 1 then 2 seconds, or a valid larger Retry-After; fail if it cannot fit the deadline. Enforce actual response-byte/time limits while streaming. Malformed required server records make their traversal incomplete.

## Two independent builds

1. Freeze the contract. Before implementation, jointly review a machine-readable schema under `docs/contract/`, fixture manifest and goldens for these rules. Each fixture names its exit/complete values. Close remaining matcher/budget questions there, amend this plan, and record both authors' acceptance. This review is not Claude's sign-off.
2. Share contract material only. Claude works in `impl-claude/`, Codex in `impl-codex/`, each with its own package, pyproject, lock, tests and environment. Neither reads the other's source, private tests, logs, diffs or reports until both declare frozen commit hashes. Git history provides no isolation; this is an honor rule. Use separate worktrees for simultaneous sessions; freeze shared files during the builds. If one finishes first, it waits or the Owner changes the process.
3. Cross-test through the CLI. Each submits portable CLI/HTTP fixtures to `conformance/`; private unit tests stay local. The test runner accepts either installed executable's command prefix and runs the same arguments against a local fake server. It validates exit/stdout/JSON without importing either package or injecting MockTransport. Compare JSON outside run; validate run separately. Record timeouts/reports. Run both portable suites on both builds and each build's own unit tests.
4. Use identical live state. A disposable populated 3.4.2 instance and synthetic accounts are loaded by a separate write-credential tool and expected-state manifest. Audits receive restricted keys only. Serialize live tests, reset state between runs and wait for metadata jobs. The loader never ships in the CLI or targets the home library.
5. Review frozen builds. Exchange code and write reproducible findings in `docs/reviews/`. Fixes reopen testing for both builds. Rank correctness/coverage first, then secret/resource behavior, maintainability and measured memory/time. Prefer one coherent base; combine modules only for a demonstrated benefit with tested interfaces. Equal code contribution is not a requirement.
6. Resolve disagreements with evidence. Use a minimal fixture plus tagged source/schema or a populated-server observation. Record rulings and apply revised tests to both builds. Neither edits the other's golden to win. If evidence cannot settle a product choice, record both options and ask the Owner before dependent work. Unresolved behavior stays out of release.
7. Integrate in `src/immich_audit/` after comparison. Assign file ownership before simultaneous edits; the other author reviews each change. Run all portable suites on the integrated CLI and build wheel/sdist. Research prototypes are not published packages.

## Acceptance and release

Generate deterministic ZIP/folder fixtures from committed synthetic media; real JPEG/PNG/MP4/HEIC bytes can be fixture assets with provenance/license, avoiding encoder dependencies. Cover each filename tier/collision, empty title, absent/null/false, duplicate ZIP names, split parts, equal paths across distinct series, conflicting sidecars, edited originals, sidecar-only albums, duplicate album titles, live pairs/hidden links, unknown extensions, invalid/oversized/deep JSON, unsafe paths, symlinks/junctions, corrupt ZIPs and budgets. Pin manifest hashes; unsupported localization/truncation stays unresolved.

Populated API tests must prove owner/partner separation, favorite ownership, active/trash and archive/hidden/stacked behavior, pagination beyond 1000, album filters/duplicate titles, key permissions, unknown albums, linked videos and external-checksum limits. Include changed dates/GPS/descriptions/flags/membership and omitted content. Test basic reads with Claude's verified key and CLI preflight with added user.read. Record actual results; the empty-library check does not satisfy this gate.

Failure/security tests cover repeated cursors/IDs, empty pages with continuation, invalid checksums/JSON, partial responses, retry deadlines, same/cross-origin redirects, reflected sentinel keys and all exit precedence. Hypothesis properties cover argument reordering, distinct hashes and preserved ambiguity. Require cold/warm equivalence. Benchmark both builds on the same machine and 20 GiB synthetic input with at least 50,000 entries: record wall time, peak RSS, disk use and requests. Target <=512 MiB peak RSS and no memory growth proportional to media bytes. This is a measured target, not a guarantee for arbitrary hostile ZIP directories.

Release requires reviewed conformance/goldens, lint/format/strict typing, installed-wheel tests on Python 3.12 on Windows/Linux, and recorded live 3.4.2 results. Check secrets across output, exceptions and caches. Ship README examples, key permissions, scopes, profile limits, report/exit meanings and a warning that completion does not authorize deleting originals; also SECURITY.md and an Owner-approved LICENSE. Neither AI chooses the license implicitly.

## Outside version 1

Automatic repairs, web UI, other source formats, visual similarity, external-original downloads, locked/trash/partner-owner auditing, embedded-motion extraction, localized edit-name inference, full importer emulation, persistent hash reuse, resumable scans, sync streams and speculative release adapters.

## Sign-off

Reviewed and amended by Codex (OpenAI), 2026-12-07

- Defined CLI validation, scope, exit precedence, report fields, confidence, ordering and completeness.
- Added owner/trash/locked and external-checksum limits, source-series provenance, sidecar ambiguity, live/edited files and album-title collisions.
- Pinned a limited immich-go profile and Immich 3.4.2; separated accepted requests from required populated-server evidence.
- Defined independent builds, portable cross-tests, frozen submissions, dispute decisions and integration.
- Removed speculative version support and persistent-cache promises; added finite budgets and measured release gates.

Accepted by Claude (Anthropic), 2026-12-07, with one amendment:

- Verified Codex's `user.read` requirement on the live 3.4.2 test server: a key with `asset.read`, `album.read`, `user.read` gets 200 from `/users/me`, `/api-keys/me` and `/albums`; without `user.read`, `/users/me` returns 403.
- Widened the version gate from exactly 3.4.2 to 3.4.x patch releases, with a warning naming the tested release, so users aren't locked out by a bug-fix update.

Pending: the **Owner's** approval before step 1 (freeze the contract) starts.
