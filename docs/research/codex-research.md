## 1. Safe, efficient, reliable code that maintainers can review

Research checked **December 7, 2026**. Recommendations below are project-specific engineering judgments; factual API and format claims are linked to their sources. No files were created or edited.

### What maintainers mean by “AI slop”

The strongest recurring complaints concern **unverified behavior and work shifted onto reviewers**:

| Signal reviewers report | Practice for this project |
|---|---|
| Large submissions without evidence that they work | Keep changes focused. Include a reproduction, expected result, actual CLI output, and a regression test. Simon Willison explicitly asks contributors to provide both manual verification and automated tests. [Willison, December 2025](https://simonwillison.net/2025/Dec/18/code-proven-to-work/) |
| Plausible fixes based on incorrect assumptions; speculative changes; inconsistent descriptions; unnecessary scope | Require an issue, fixture, source reference, or measured problem for each behavioral change. A November 2026 study documents these categories in maintainer-flagged PRs; it studies maintainer judgments, not a reliable detector of AI authorship. [Maintainer-identified AI slop study](https://arxiv.org/html/2611.15159v1) |
| Convincing reports that do not establish a real defect | Require a minimal reproduction before asserting a bug or security vulnerability. Daniel Stenberg describes the substantial reviewer time consumed by invalid curl reports. [Stenberg, July 2025](https://daniel.haxx.se/blog/2025/07/14/death-by-a-thousand-slops/) |
| Generated implementation without architectural understanding or meaningful QA | Write down invariants, comparison rules, failure behavior, and supported versions before implementation. Review boundary cases manually. [Willison, October 2025](https://simonwillison.net/2025/Oct/7/vibe-engineering/) |

**Suggested architecture:** archive readers → validated observations → matching → metadata comparison → reporting, with a separate Immich adapter. Keep matching and comparison as pure functions where practical. This is my proposed application of the sources’ emphasis on explicit specifications, constrained scope, and verifiable behavior. [Engineering guidance](https://simonwillison.net/2025/Oct/7/vibe-engineering/)

### Untrusted inputs

- **Read ZIP members directly; avoid extraction.** Use `ZipFile(..., mode="r")` and `open(ZipInfo)`. Preserve archive identity and entry identity, because duplicate member names are possible. Python supports ZIP64 but does **not** support multi-disk ZIP files; ordinary Takeout ZIP parts should be treated as separate archives. [Python 3.12 ZIP documentation](https://docs.python.org/3.12/library/zipfile.html)
- **Enforce resource budgets.** Check advertised entry count, sizes, compression methods, and compression ratios, then enforce actual decompressed-byte limits while reading. Configure per-sidecar, per-member, and total processing budgets; hitting a limit must produce an incomplete audit. Compression ratio alone is insufficient. Python documents decompression-bomb and resource-exhaustion hazards. [ZIP decompression pitfalls](https://docs.python.org/3.12/library/zipfile.html#decompression-pitfalls)
- **Reject dangerous paths and filesystem objects.** Reject absolute, drive-qualified, UNC, traversal, and NUL-containing member names. For extracted folders, avoid following symlinks or Windows junctions outside the selected root. Never use JSON `title` as an output path. Python specifically warns that `zipfile.Path` does not sanitize names. [ZIP path guidance](https://docs.python.org/3.12/library/zipfile.html#zipfile.Path)
- **Bound JSON before parsing.** Read at most the configured limit plus one byte. Validate object shape, field types, finite GPS values and ranges, timestamps, string lengths, and collection sizes. Reject duplicate keys and nonstandard `NaN`/infinity using decoder hooks; retain unknown fields without trusting them. Distinguish absent, null, false, and malformed values. Python warns that hostile JSON can consume substantial CPU and memory and exposes hooks for stricter decoding. [Python JSON documentation](https://docs.python.org/3.12/library/json.html)

A streaming media loop does not make the entire parser memory-bounded: ZIP directory records and catalog entries still consume memory. For a hard hostile-input guarantee, I recommend a worker process with memory/time limits; member-count checks occur after some archive parsing has already happened. [Python ZIP implementation](https://github.com/python/cpython/blob/3.12/Lib/zipfile/__init__.py)

### Secrets and HTTP reliability

| Area | Concrete review requirement |
|---|---|
| API keys | Prefer an environment variable, protected credential file, or hidden prompt over command-line arguments. Exclude keys from object representations, configuration dumps, request traces, exceptions, and reports. Test with a distinctive sentinel key and assert that captured logs contain none of it. OWASP advises excluding access tokens and other secrets from logs. [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) |
| Credential destination | Attach credentials only to the configured Immich origin. Disable automatic redirects or explicitly validate each destination. Never follow Takeout JSON URLs. This is a proposed safeguard for an API using a custom secret header. [Immich authentication definition](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json) |
| Connections | Reuse one context-managed HTTPX client with bounded connections and concurrency. HTTPX clients pool connections. [HTTPX clients](https://www.python-httpx.org/advanced/clients/) |
| Timeouts | Explicitly configure connect, read, write, and pool timeouts; add an overall retry deadline. A read timeout measures inactivity between chunks, not total request duration. [HTTPX timeouts](https://www.python-httpx.org/advanced/timeouts/) |
| Retries | Use capped exponential backoff with jitter, a finite attempt/time budget, and `Retry-After` handling for 429/503. Retry selected transient failures; fail promptly on authentication and schema errors. HTTPX transport retries only connection errors/timeouts; broader retry behavior needs another layer. [HTTPX transports](https://www.python-httpx.org/advanced/transports/), [urllib3 retry semantics](https://urllib3.readthedocs.io/en/stable/reference/urllib3.util.html#urllib3.util.Retry) |
| Read-only POSTs | Allowlist operations, not just HTTP methods: `POST /search/metadata` performs a search and is eligible for a deliberate read-operation retry policy. [Immich search controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/search.controller.ts) |
| Pagination failures | Follow server continuation tokens, detect repeated tokens, deduplicate by asset ID, and mark enumeration incomplete after an unrecoverable failure. Never interpret a failed page as an empty library. [Immich pagination implementation](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/search.service.ts) |

### Large archives, hashing, and deterministic results

**Recommended processing model:** index all ZIP parts and sidecars first; resolve associations across parts; stream media through hashing; join against a local SQLite inventory of Immich observations. Store compact records rather than media bytes or every decoded JSON object. SQLite is available in the standard library and supports incremental cursor iteration and parameterized queries. Cross-part indexing is necessary because media and JSON can occur in different archives. [Python SQLite](https://docs.python.org/3.12/library/sqlite3.html), [immich-go #1315](https://github.com/simulot/immich-go/issues/1315)

Hash **uncompressed media bytes**, in chunks, once per source entry. Compute SHA-1 for Immich interoperability and optionally SHA-256 in the same pass for stronger local duplicate evidence. Benchmark chunk sizes and bounded threading on HDD, SSD, and network storage; Python releases the GIL for hash updates larger than 2,047 bytes. `hashlib.file_digest` is useful for appropriate file objects, while an explicit chunk loop makes byte budgets straightforward. SHA-1 has known collision weaknesses, so do not present it as adversarial integrity proof. [Python hashlib](https://docs.python.org/3.12/library/hashlib.html)

Do not use filename, size, or ZIP CRC as proof of identical content. A reported immich-go failure involved distinct files with identical internal paths across Takeout series. Preserve export/series/archive provenance before considering deduplication. [immich-go #1473](https://github.com/simulot/immich-go/issues/1473)

For deterministic reports, define a stable record order, UTC timestamp representation, explicit numeric tolerances, and a versioned output schema. Sort arrays as well as JSON keys; keep run timestamps and performance measurements outside the deterministic findings payload. Python’s JSON encoder supports sorted keys and strict rejection of nonfinite output values. [Python JSON serialization](https://docs.python.org/3.12/library/json.html)

### Types, tests, packaging, and CI

- **Types:** run a pinned mypy version with `strict = true` against production code and tests. Validate external JSON at runtime, then construct typed domain objects; avoid allowing `Any` to spread through comparison code. Require explanations for ignores. Mypy recommends consistent configuration, versions, and CI execution. [Mypy adoption guidance](https://mypy.readthedocs.io/en/stable/existing_code.html), [strict mode](https://mypy.readthedocs.io/en/stable/command_line.html#cmdoption-mypy-strict)
- **Regression fixtures:** use pytest with small synthetic Takeouts covering split sidecars, duplicate paths, Unicode/truncation, duplicate suffixes, edited files, empty titles, malformed metadata, and media without sidecars. Test the installed package using a `src/` layout. [Pytest practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html), [concrete Takeout failure](https://github.com/simulot/immich-go/issues/1473)
- **Property tests:** use Hypothesis for invariants: reordered ZIP arguments preserve findings; distinct content is never merged solely by name/size; every media occurrence receives a disposition; ambiguous metadata never becomes a certain match. [Hypothesis introduction](https://hypothesis.readthedocs.io/en/latest/tutorial/introduction.html)
- **Golden reports:** check representative JSON/text reports against reviewed baselines. Require human inspection of golden-file updates. [pytest-regressions](https://pytest-regressions.readthedocs.io/en/latest/overview.html)
- **HTTP tests:** simulate multiple pages, repeated tokens, 429, 503, timeout exhaustion, bad JSON, missing fields, and unsupported server versions. Assert that only allowlisted read operations are sent. HTTPX provides a mock transport. [HTTPX mock transports](https://www.python-httpx.org/advanced/transports/#mock-transports)
- **Packaging:** declare the build backend, `requires-python = ">=3.12"`, dependencies, license, and console entry point in `pyproject.toml`; build a wheel and sdist. Document `uv tool install` and `pipx install`. [Packaging guide](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/), [uv tools](https://docs.astral.sh/uv/concepts/tools/), [pipx](https://pipx.pypa.io/stable/)
- **CI:** run formatting/linting, strict typing, tests, wheel installation, and dependency auditing. Use a committed development lock and `uv sync --locked`; test supported operating systems and pinned Immich releases. Give Actions minimal permissions, pin third-party actions to commit SHAs, and keep untrusted PR code away from release credentials. [uv locking](https://docs.astral.sh/uv/concepts/projects/sync/), [pip-audit](https://pypi.org/project/pip-audit/), [GitHub Actions security](https://docs.github.com/en/actions/reference/security/secure-use)
- **Security policy:** publish supported versions and a private vulnerability-reporting route in `SECURITY.md`. Ask reporters to use synthetic reproductions and redact API keys, GPS, captions, and private paths. [GitHub security-policy guidance](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/add-security-policy), [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)

### Ranked code-review checklist

1. **No false “complete” result:** all inputs and API pages have explicit outcomes; failures and inaccessible scope remain visible. [Failure motivating this requirement](https://github.com/simulot/immich-go/issues/1296)
2. **Read-only contract and secret isolation:** operation allowlist, least-privilege key, no credential leakage. [API permissions](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json), [logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)
3. **Identity before metadata:** preserve source provenance; distinguish hash matches, candidates, and ambiguity. [Cross-series collision evidence](https://github.com/simulot/immich-go/issues/1473)
4. **Bound resource consumption:** bounded reads, JSON limits, decompression budgets, finite retries, bounded concurrency. [Python input hazards](https://docs.python.org/3.12/library/zipfile.html#decompression-pitfalls), [HTTPX timeouts](https://www.python-httpx.org/advanced/timeouts/)
5. **Evidence accompanies changes:** reproduction, meaningful regression test, reviewed golden changes, and performance measurements for optimization claims. [Proof-of-work guidance](https://simonwillison.net/2025/Dec/18/code-proven-to-work/)
6. **Reproducible delivery:** strict typing, pinned checks, installed-wheel tests, supported-version matrix, and security policy. [Mypy CI guidance](https://mypy.readthedocs.io/en/stable/existing_code.html), [pytest practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html), [security policy](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/add-security-policy)

## 2. Immich integration and Google Takeout facts

### Version baseline and compatibility

The latest release links resolved to **Immich v3.4.2** and **immich-go v0.32.0** during this research. Released behavior below uses those tags where possible; `main` findings are identified separately. [Immich release](https://github.com/immich-app/immich/releases/tag/v3.4.2), [immich-go release](https://github.com/simulot/immich-go/releases/tag/v0.32.0)

Immich follows semantic versioning, intending breaking API changes to occur in major releases. However, v3.2 introduced another search request shape. Detect the server version, choose an explicitly tested adapter, and record server/tool versions in the report. [Versioning policy](https://docs.immich.app/install/upgrading/), [search DTO history](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/search.dto.ts)

### Authentication, permissions, and endpoints

The API base is normally **`/api`**, and API-key authentication uses **`x-api-key: <secret>`**. The official specification declares both. [v3.4.2 OpenAPI specification](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json)

| Operation | Endpoint and required permission |
|---|---|
| Detect version | `GET /api/server/version`; public; returns semantic-version information. `server.about` is for the separate `/server/about` endpoint. [Server controller](https://raw.githubusercontent.com/immich-app/immich/main/server/src/controllers/server.controller.ts) |
| Inspect current key | `GET /api/api-keys/me`; authenticated, without an additional permission requirement. [API-key controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/api-key.controller.ts) |
| Enumerate/search assets | `POST /api/search/metadata`; **`asset.read`**. [Search controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/search.controller.ts) |
| Retrieve detailed asset | `GET /api/assets/{id}`; **`asset.read`**. [Asset controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/asset.controller.ts) |
| List/read albums | `GET /api/albums`, `GET /api/albums/{id}`; **`album.read`**. [Album controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/album.controller.ts) |
| Optional count cross-check | `POST /api/search/statistics`; **`asset.statistics`**. [Search controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/search.controller.ts) |
| Optional Immich duplicate groups | `GET /api/duplicates`; **`duplicate.read`**. [Duplicate controller](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/controllers/duplicate.controller.ts) |

For the core audit, request **`asset.read` and `album.read`**. Statistics and duplicate-group permissions are optional. Importer permissions such as upload, update, delete, job management, or album creation are unnecessary for these operations. [Official permission annotations](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json)

**Read-only nuance:** v3.4.2 album-list/detail services invoke `updateThumbnails()`. The audit can guarantee that it sends no mutation operations, but an absolute promise of “no server database writes” would be stronger than these GET implementations support. [Album service](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/album.service.ts)

### Enumerating everything the key can access

For v3.2+, use structured metadata search with `filter`, `cursor`, and optionally `orderBy`; request `withExif: true` and `withStacked: true`. `size` defaults to 250 and is limited to 1–1,000. Read `assets.items` and continue using `assets.nextCursor` until null. Do not combine structured fields with deprecated flat fields such as `page` or `albumIds`. [Search request/response schemas](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/search.dto.ts)

Explicitly define trash scope—for example, `filter.trashedAt.eq = null` for active assets. The structured database builder applies supplied filters without the legacy builder’s automatic deleted-asset exclusion. Inventory trashed assets separately if needed. [Search database builders](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/database.ts)

For older supported versions, the legacy protocol uses integer `page` starting at 1 and an `assets.nextPage` string. Version-specific visibility handling matters: v3 changed omitted visibility from timeline-only to all permitted visibility states. [Search service](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/search.service.ts), [v3 migration guide](https://immich.app/blog/v3-migration)

Two completeness traps:

- **Locked assets:** API-key authentication does not supply an elevated session. Searches exclude locked assets; explicitly requesting them requires elevation. Report this coverage limitation. [Visibility policy](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/search-filter.ts), [elevation check](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/access.ts)
- **Concurrent changes:** v3.4.2’s structured cursor encodes an offset, so it is not a transactional snapshot guarantee. Deduplicate IDs and flag possible drift; record scan start/end times. [Cursor handling](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/search.service.ts)

Search scope can include partner assets, and favorites are returned as true only for the owning authenticated user. Preserve `ownerId` and define whose library is being audited. [Search scope](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/search.service.ts), [asset response mapping](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts)

### Metadata fields and checksums

| Audit concept | Immich representation |
|---|---|
| Capture instant | `fileCreatedAt`; also inspect `exifInfo.dateTimeOriginal` and `exifInfo.timeZone`. `createdAt` is the Immich upload timestamp; `localDateTime` represents local wall time and should not be blindly interpreted as a UTC instant. [Asset schema](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts), [EXIF schema](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/exif.dto.ts) |
| GPS | `exifInfo.latitude`, `exifInfo.longitude`; nullable. [EXIF schema](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/exif.dto.ts) |
| Caption/description | `exifInfo.description`. [EXIF schema](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/exif.dto.ts) |
| Favorite | `isFavorite`, subject to ownership behavior above. [Response mapping](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts) |
| Archived | `visibility == "archive"`; `isArchived` is derived from it. Other visibility values include `timeline`, `hidden`, and `locked`; hidden is used for Live/Motion Photo video components. [Response mapping](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts), [visibility enum](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/enum.ts) |
| Content identifier | `checksum` is documented as **base64-encoded SHA-1**. Compare decoded digest bytes or base64 of Python’s `digest()`, not base64 of the hexadecimal string. [Asset checksum schema/mapping](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts) |

**Checksum exception:** v3.4.2 also defines legacy `sha1-path`, hashing `"path:"` plus a path for external libraries. The normal asset response does not expose its internal checksum algorithm. A failed content-hash lookup is therefore insufficient to prove absence from every external-library configuration. [Checksum algorithms](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/enum.ts), [response schema](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/asset-response.dto.ts)

### Albums and duplicates

**Immich v3 removed `assets` from album responses.** List albums, then enumerate each album through metadata search, using structured `filter.albumIds.any = [album_id]` on v3.2+. Album listing itself returns an array without page/size parameters in v3.4.2. [v3 migration guide](https://immich.app/blog/v3-migration), [album DTO](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/dtos/album.dto.ts), [album-filter implementation](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/database.ts)

Match album identities cautiously: retain IDs, owners, titles, and ambiguity. A title is insufficient when several server albums have the same name; immich-go has a proposed change specifically addressing same-title albums. [immich-go PR #1532](https://github.com/simulot/immich-go/pull/1532)

Report at least three separate duplicate concepts: repeated Takeout occurrences with identical bytes, multiple server records sharing a content checksum, and visually similar Immich duplicate groups. Immich’s duplicate utility uses machine learning for visual similarity, so its groups are not proof of byte identity. [Immich duplicate utility](https://docs.immich.app/features/duplicates-utility/)

### Official OpenAPI and Python SDK choice

There is an **official OpenAPI specification**, including a release-tagged v3.4.2 file. Official developer documentation describes generated **TypeScript and Dart** SDKs; it does not document an official Python SDK. [Official API documentation](https://docs.immich.app/api/), [release specification](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/open-api/immich-openapi-specs.json)

Community Python clients exist: `immichpy` explicitly states that it is unaffiliated with Immich. My recommendation is either a small typed HTTPX adapter for the few required operations, contract-tested against pinned specifications, or a pinned community/generated client after checking version support and transport behavior. Avoid generating against moving `main` for a released compatibility target. [immichpy](https://pypi.org/project/immichpy/), [official generation process](https://docs.immich.app/api/)

### Google Takeout format and matching rules

Google confirms that additional Photos metadata is exported in secondary JSON files and that filesystem timestamps can change during download. Its help page does not define the detailed sidecar-matching schema below; those details are supported by importer source and observed exports. [Google export documentation](https://support.google.com/accounts/answer/3024190?hl=en)

| Case | Observed behavior and audit implication |
|---|---|
| Sidecar names | Support legacy `photo.jpg.json`, full `.supplemental-metadata.json`, and truncated suffixes such as `.supplementa.json`. The exact truncation rules are not an established Google contract. [Discussion #650](https://github.com/simulot/immich-go/discussions/650), [released matcher](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/matchers.go) |
| Duplicate suffixes | Media may be `IMG_3479(1).JPG`, with JSON `IMG_3479.JPG(1).json`; newer examples place `(1)` after `supplemental-metadata`. Keep duplicate indices when generating candidates. [Takeout notes](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md), [observed variants](https://github.com/simulot/immich-go/discussions/650) |
| Missing media extension | JSON may be `name.supplemental-metadata.json` for `name.jpg`. Repeatedly stripping extensions caused incorrect matches in an attempted fix. [Issue #674](https://github.com/simulot/immich-go/issues/674) |
| JSON `title` | It can represent the original uploaded name and differ from the exported filename; it can also be empty. Treat it as evidence, not a mandatory identity key. [Takeout notes](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md), [issue #1494](https://github.com/simulot/immich-go/issues/1494) |
| Edited files | `-edited` and localized equivalents can share the original’s sole JSON. Avoid unconstrained prefix matching: it has associated unrelated files with short names. [Takeout notes](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md), [issue #1492](https://github.com/simulot/immich-go/issues/1492) |
| Capture time | Prefer valid `photoTakenTime.timestamp` for the Takeout capture expectation. It is commonly second-resolution; `creationTime` is distinct and should not silently replace it. The exact Google-side meaning of `creationTime` lacks a formal schema found here. [Observed timestamps](https://github.com/simulot/immich-go/discussions/650), [subsecond issue #885](https://github.com/simulot/immich-go/issues/885) |
| GPS | Preserve both `geoData` and `geoDataExif`. Exports exist with useful `geoData` and absent/zero `geoDataExif`; conflicting values need provenance-aware reporting. [GPS issue #841](https://github.com/simulot/immich-go/issues/841) |
| Album metadata | English `metadata.json` has localized names. Shapes include an `albumData` wrapper and a minimal `{"title": ...}` object. Classify by content rather than one filename. [Takeout notes](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md), [issue #677](https://github.com/simulot/immich-go/issues/677), [JSON parser](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/json.go) |
| Year and album folders | `Photos from YYYY` and album folders may contain repeated media, or an album may contain only a sidecar while media is elsewhere. A year folder is not automatically a user album. [Takeout layout](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md), [membership issue #1014](https://github.com/simulot/immich-go/issues/1014) |
| Multiple ZIPs/series | Sidecars can cross ZIP-part boundaries; different series can reuse the same internal path for different content. Index all parts together while preserving series/archive identity. [Issue #1315](https://github.com/simulot/immich-go/issues/1315), [issue #1473](https://github.com/simulot/immich-go/issues/1473) |
| Live/Motion Photos | HEIC+MP4 and other still/video pairs occur; the video may lack its own JSON. Motion JPEGs may also contain embedded video. Do not equate one exported file with one timeline item. [Pairing evidence](https://github.com/simulot/immich-go/issues/1473), [Immich motion-photo issue](https://github.com/immich-app/immich/issues/11886) |

A relevant distinction: current immich-go **`main`** contains a dedicated Live Photo video-sidecar matcher that is absent from the **v0.32.0** matcher file. Do not describe that improvement as released v0.32.0 behavior. [Main matcher](https://raw.githubusercontent.com/simulot/immich-go/main/adapters/googlePhotos/matchers.go), [released matcher](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/matchers.go)

### Matching a correct immich-go import

The audit should offer an explicit **immich-go compatibility profile**, while retaining the original Takeout observations:

- v0.32.0 maps description, archived, and favorited fields; takes capture time from nonzero `photoTakenTime`; prefers `geoDataExif`, falling back to `geoData` when absent or both coordinates are zero. It does not use `creationTime` in that mapping. [Released JSON mapping](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/json.go)
- It catalogs inputs before association, uses ordered filename matchers, and can infer an asset location from album enrichment when photo GPS is absent. [Released Takeout processing](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/googlephotos.go)
- Documented defaults include album synchronization enabled, archived and partner assets included, and trashed/unmatched media excluded. Capture the importer version and options when available; intentional exclusions should have a separate report category. [immich-go configuration defaults](https://github.com/simulot/immich-go/blob/main/docs/environment.md)
- Generic date-priority documentation and Takeout-specific behavior should not be conflated: the maintainer explicitly stated that JSON dates take priority for Google imports. Compare at the source’s precision instead of declaring subsecond differences lost metadata. [Issue #885](https://github.com/simulot/immich-go/issues/885)

The motivating reports establish concrete audit cases:

| Issue | What the audit should expose |
|---|---|
| **#1331** | Named omitted files and the evidence behind “duplicate” decisions, with metadata available for review. [Issue #1331](https://github.com/simulot/immich-go/issues/1331) |
| **#1315** | Unmatched media caused by processing ZIP parts separately; incomplete source metadata associations. [Issue #1315](https://github.com/simulot/immich-go/issues/1315) |
| **#1296** | A reported 413 upload failure stopped later uploads, leaving thousands pending despite success-looking output. Report actual server observations independently of uploader logs. [Issue #1296](https://github.com/simulot/immich-go/issues/1296) |
| **#1473** | Missing distinct content and wrong metadata caused by cross-series path collisions. [Issue #1473](https://github.com/simulot/immich-go/issues/1473) |
| **#1494 / #1492** | Matched sidecars ignored because of empty titles; unrelated files misidentified as edits. [Issue #1494](https://github.com/simulot/immich-go/issues/1494), [issue #1492](https://github.com/simulot/immich-go/issues/1492) |

**Recommended report semantics:** distinguish `exact content match`, `candidate match`, `missing within inspected scope`, `metadata differs`, `ambiguous`, and `not inspected`. A discrepancy alone cannot establish that migration caused it: permissions, later edits, importer options, and source ambiguity can change the interpretation. These categories address the observed import and access limitations above. [Import ambiguity](https://github.com/simulot/immich-go/issues/1473), [access limitations](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/utils/search-filter.ts)

### Open questions we could not settle

- **Formal Takeout contract:** no authoritative Google specification was found for all filename truncation, suffix-placement, duplicate-index, and localization rules. [Importer’s documented uncertainty](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md)
- **Missing source metadata:** when do omitted `favorited`/`archived` fields mean false, versus unknown in a particular export variant? The importer defaults them to booleans, but that is not a Google schema guarantee. [Importer model](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/json.go)
- **Conflicting GPS:** which field should represent intended Google Photos location when nonzero `geoData` and `geoDataExif` disagree? Immich-go’s precedence is known; Google’s universal semantics were not established. [Mapping](https://raw.githubusercontent.com/simulot/immich-go/v0.32.0/adapters/googlePhotos/json.go)
- **External-library identity:** how can a minimal-permission client reliably distinguish content SHA-1 from legacy path SHA-1 when the ordinary response omits the algorithm? [Algorithm definitions](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/enum.ts)
- **Snapshot consistency and rate limits:** no transactional inventory guarantee or universal request-rate limit was established. Validate live-change behavior and reverse-proxy limits experimentally. [v3.4.2 search implementation](https://raw.githubusercontent.com/immich-app/immich/v3.4.2/server/src/services/search.service.ts)
- **Complete Live/Motion Photo equivalence:** representative fixtures are still needed across embedded-video JPEG, HEIC+MP4, MOV pairs, and importer/server versions. [Motion-photo history](https://github.com/immich-app/immich/issues/11886)
- **Recoverability of all albums:** shared-photo membership and merged untitled-album information may be absent from Takeout itself. The audit must identify unavailable evidence rather than promise reconstruction. [Shared-photo discussion](https://github.com/simulot/immich-go/discussions/875), [untitled-album limitation](https://github.com/simulot/immich-go/blob/main/docs/misc/google-takeout.md)