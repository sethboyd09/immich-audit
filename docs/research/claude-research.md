# Claude's research notes: Immich migration audit (2026-12-07)

## 1. Code quality: what "vibe coded" looks like and how to avoid it
Evidence: maintainers report AI co-authored PRs carry ~1.7x more major issues (CodeRabbit analysis of 470 PRs, via https://blog.vibecoder.me/open-source-backlash-against-ai-code); Godot banned them because contributors can't explain their own code (https://www.theregister.com/ai-and-ml/2026/07/01/godot-says-bye-bye-ai-bans-vibe-coded-contributions/5265344); tldraw closed external PRs. Telltales from those sources and from Claude's own review experience:
- Chatty or obvious comments ("# Loop through the items"), emoji in logs, docstrings that restate the name.
- Defensive code for impossible cases, bare `except Exception: pass`, swallowed errors, broad retries on everything.
- Speculative abstraction: factories/managers/config options nobody needs; one function per 3 lines.
- Invented APIs and fields (hallucinated endpoints), untested happy paths, "TODO: handle errors".
- Inconsistent naming and style across files; dead code; huge single files.
- Tests that assert mocks were called, not behaviour.
Rules we adopt: every line justified; errors handled where they can be acted on, otherwise raised; no feature without a test; API fields only from the official OpenAPI spec; one consistent style enforced by tools (ruff format + ruff check, mypy --strict); comments explain why, not what.

## 2. Safety and reliability (Python 3.12)
- Untrusted ZIPs: never extract. Iterate members with `zipfile.ZipFile.infolist()` and stream each with `ZipFile.open()` in fixed chunks. Reject absolute paths, `..` segments and symlink entries in names before using them anywhere (OpenSSF pyscg-0012: https://best.openssf.org/Secure-Coding-Guide-for-Python/04_neutralization/pyscg-0012/). Cap bytes read per JSON sidecar (they are tiny; 1 MB cap stops a JSON zip bomb). Media files are hashed in streaming fashion with no size cap needed because nothing is stored.
- Malformed JSON: parse with `json.loads` into validated typed records; a bad sidecar is a reported finding, never a crash.
- Secrets: API key from env var or prompt, never a CLI flag (shell history), never logged; redact in errors.
- HTTP: explicit connect/read timeouts; bounded retries with backoff only on idempotent requests and 429/502/503/504; honour Retry-After; TLS verification on by default.
- Determinism: sorted output, stable report format with a schema version, so two runs diff cleanly.
- Performance: SHA-1 over large files is disk-bound; stream with 1 MiB chunks; cache hashes by (zip path, member name, size, CRC) so reruns are instant.

## 3. Immich API facts (official spec: https://api.immich.app, raw spec https://raw.githubusercontent.com/immich-app/immich/main/open-api/immich-openapi-specs.json)
- Versions: v3.0.0 released 2026-07-02 with many breaking changes (https://github.com/immich-app/immich/discussions/29439). Latest stable 3.4.2 (2026-11-18, per Wikipedia; verify). `main` spec is 4.0.0-rc.0.
- Search: `POST /search/metadata`, permission `asset.read`. In the current spec the flat filters (`albumIds`, `page`, `takenAfter`...) are deprecated in favour of a `filter: SearchFilter` object (`albumIds: IdsFilter`, etc.) plus `cursor` pagination (`nextCursor` in the response; `nextPage` deprecated). `withExif: true` returns EXIF. Must detect server version and test which shape it accepts.
- Albums: `GET /albums` (permission `album.read`); `AlbumResponseDto` has `assetCount` only, no asset list since v3. Album membership comes from searching with an album filter.
- Asset fields we need: `checksum` (base64 SHA-1 of the original file), `originalFileName`, `fileCreatedAt`, `localDateTime`, `isFavorite`, `visibility` (archive is a visibility value), `isTrashed`, `type`, `livePhotoVideoId`, `duplicateId`, `exifInfo.{dateTimeOriginal,timeZone,latitude,longitude,description}`.
- Version: `GET /server/version` (no permission) returns major/minor/patch.
- Sync API (`/sync/stream`) would be fastest but needs checkpoint writes: rejected because we promise read-only.
- Least-privilege key: `asset.read`, `album.read` (+ `server.about` optional). Tools like immich-video-memory-generator preflight-check key permissions (https://github.com/sam-dumont/immich-video-memory-generator/issues/1808): do the same.

## 4. Google Takeout facts
- Sidecar names: `<file>.supplemental-metadata.json`, truncated to 51 characters including `.json`, so `.supplemental-metada.json`, `.suppl.json`, `..json` all occur; older exports use `<file>.json`. Duplicate counter moved: `IMG.JPG(1).json` (old) vs `IMG.JPG.supplemental-metadata(1).json` (new). (https://github.com/jay-the-maker/albumen/pull/56, https://exiftool.org/forum/index.php?topic=17536.0, https://github.com/TheLastGimbus/GooglePhotosTakeoutHelper/issues/353)
- Match in passes: exact name; `title` field inside the JSON (holds the full original name); truncated prefixes; `-edited` copies; album copies.
- Dates: `photoTakenTime.timestamp` (when taken) vs `creationTime` (upload). Use photoTakenTime.
- The same photo appears in `Photos from YYYY` and in each album folder: identify assets by content hash, not path.

## Open questions
- Exact v3.x shape of `/search/metadata` (flat vs `filter`): needs a live server.
- Does `checksum` change if Immich edits the file (it shouldn't: it's the original)?
- How immich-go sets description/favorite/archive from Takeout JSON, so our "expected" values match a correct import.
