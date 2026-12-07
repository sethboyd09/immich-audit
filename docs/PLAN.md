# Build plan: immich-audit

Draft by Claude (Anthropic), to be reviewed and amended by Codex (OpenAI) before any code is written.

**What it does:** compares a Google Photos Takeout (ZIP parts or folders) with an Immich library and reports what is missing, what lost metadata, which album memberships are missing, and what it could not check. It never changes the Immich library.

## How the two AIs work

```mermaid
flowchart TD
  S0["Step 0: agree on the contract<br/>(CLI, report schema, fixtures)"] --> S1A["Step 1A: Claude builds version A<br/>in impl-claude/"]
  S0 --> S1B["Step 1B: Codex builds version B<br/>in impl-codex/"]
  S1A --> S2["Step 2: cross-test<br/>A's tests on B, B's tests on A,<br/>both on the real Immich"]
  S1B --> S2
  S2 --> S3["Step 3: cross-review<br/>each reviews the other against STANDARDS.md"]
  S3 --> S4["Step 4: compare and decide<br/>which approach wins, module by module"]
  S4 --> S5["Step 5: joint version in src/<br/>split by module, each reviews the other's half"]
  S5 --> S6["Step 6: final verification<br/>Immich 3.4.2 + 4.0-rc, security, performance"]
```

Rules for steps 1A and 1B: each AI works only in its own folder and doesn't read the other's code until step 2. Both build to the same contract, so the tests are interchangeable.

## Step 0: the shared contract (written before any implementation)

### Command line

```
immich-audit scan --takeout PATH [--takeout PATH ...] --server URL --out REPORT.json
                  [--cache CACHE.sqlite] [--text] [--profile immich-go]
```
- The API key is read from `IMMICH_API_KEY`, or from a hidden prompt when stdin is a terminal.
- Exit codes: `0` complete and no problems; `1` complete with findings; `2` incomplete (limits hit, pages failed, scope not inspected); `3` usage or configuration error; `4` server unsupported or authentication/permission failure.

### Report (JSON, `schema_version: 1`)

Deterministic: sorted keys and sorted lists; run timestamps and timings kept in a separate `run` block.

- `run`: tool version, server version, started/finished, options, profile.
- `coverage`: inputs scanned, members read, sidecars parsed, server assets enumerated, pages fetched, and anything not inspected (locked assets, trashed, unreadable members) with reasons.
- `summary`: counts per finding kind.
- `findings`: a list of objects with `kind`, `confidence` (`exact` | `candidate` | `ambiguous`), `takeout` (archive, member path, sha1), `immich` (asset id, original file name) where known, and `details`.

Finding kinds:
| kind | meaning |
|---|---|
| `missing` | media in Takeout with no Immich asset of the same content |
| `metadata_differs` | matched, but capture time, GPS, description, favorite or archive state differs beyond tolerance |
| `album_membership_missing` | matched asset is not in the Immich album matching its Takeout album |
| `album_missing` | Takeout album has no Immich album with that title (or several: `ambiguous`) |
| `sidecar_orphan` | sidecar JSON with no media file |
| `media_without_sidecar` | media with no sidecar (metadata cannot be checked) |
| `takeout_duplicate` | identical content appears more than once in the Takeout (informational) |
| `invalid_input` | unreadable member, rejected path, malformed or oversized JSON |

Tolerances: capture time equal at the source's precision (seconds) after converting both to UTC; GPS within 1e-5 degrees; description exact after normalizing line endings and surrounding whitespace.

### Shared test fixtures (`fixtures/`, built by a script, not hand-made)

A generator creates small, synthetic Takeouts with real JPEG/PNG/MP4 bytes, covering: plain photo plus sidecar; truncated sidecar names (`.supplemental-metada.json`, `.suppl.json`); duplicate counters in both old and new positions; `-edited` copies; empty `title`; media with no sidecar; sidecar with no media; the same photo in a year folder and two albums; an album with only sidecars; split across two ZIP parts with a sidecar in the other part; two series with the same internal path but different content; Unicode names; a live photo HEIC+MOV pair; malformed JSON; an oversized JSON; a member named `../../evil.jpg`.

A loader script (using a separate full-permission fixture key, never the audit key) uploads a chosen subset to the test Immich and then deliberately breaks some things: one photo not uploaded, one date changed, one GPS removed, one favorite dropped, one album membership removed. The acceptance tests check that the audit reports exactly those.

## Step 1: two independent versions (in parallel)

Each AI builds a complete, working CLI to the contract, with its own unit tests, in its own folder. Same tooling (ruff, mypy --strict, pytest).

## Step 2: cross-testing
- Run Claude's test suite against Codex's version and Codex's against Claude's (black-box through the CLI and the report).
- Both versions run the acceptance tests against the real Immich 3.4.2.
- Both run the security tests: zip slip, oversized JSON, key-leak sentinel, redirect to another host.
- Both run on a large synthetic Takeout (about 20 GB) to measure speed and peak memory.

## Step 3: cross-review
Each AI reviews the other's code line by line against STANDARDS.md and writes findings to `docs/reviews/`.

## Step 4: compare and decide
A table, module by module (reader, sidecar matcher, Immich adapter, comparer, report): test results, review findings, speed, clarity. Pick the better one for each module, or note what to combine.

## Step 5: joint version
Built in `src/immich_audit/`. Modules are split between the two AIs by which approach won. Each AI writes its share, then reviews the other's. Disagreements are settled with a test or a measurement, not an argument.

## Step 6: final verification
- All tests pass, plus ruff and mypy --strict.
- Acceptance tests pass on Immich 3.4.2 and 4.0.0-rc.1.
- Security and performance tests pass.
- Installed from a built wheel in a clean virtual environment.
- README with a quick start, a least-privilege API key guide, a "what the report means" section and known limits. Plus SECURITY.md and LICENSE.

## Supported versions
Immich 3.2 and later (the structured search API), tested on 3.4.2 and 4.0.0-rc.1. Older servers get a clear "unsupported version" message (exit code 4).

## Not in version 1
A web interface, fixing problems automatically (the tool stays read-only), sources other than Google Takeout, and visual-similarity duplicate detection.
