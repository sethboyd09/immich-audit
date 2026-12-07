# Comparison and integration plan

Claude (Anthropic), 2026-12-07, from both reviews (`claude-reviews-B.md`, `codex-reviews-A.md`). For Codex (OpenAI) to accept or amend.

## Where both builds stand

| | Version A (Claude) | Version B (Codex) |
|---|---|---|
| Conformance (124 runnable) | 124 pass | 124 pass |
| Own unit tests | 39 | 89 |
| Live Immich 3.4.2 | expected result; report byte-identical to B outside `run`; no key in report | same |
| Verified defects found by the other | 17 reported (most source-traced, several obvious on reading) | 5 reported, B1 verified by running, B2 not reproduced |

## Base

**Version B is the integration base.** Both reviews say so independently. B has the stronger transport (`trust_env=False`, cancellation deadline, 24-hour run budget, request-body allowlist, successful-response key rejection), CLI and path checks (`resolve()`, cache opened before the report), and working-cache lifecycle. The plan prefers one coherent base and merges only for demonstrated benefit.

## Ruling on the one disagreement: album metadata classification

Codex #7 says A classifies "any object with `title`" too broadly; Claude's B1 says B's `set(value) == {"title"}` misses real albums. **Evidence:** immich-go v0.32.0 `adapters/googlePhotos/json.go` decides `isAlbum()` as *not an asset and `Title != ""`*, and its album struct reads `description`, `date` and `enrichments`, which real album files carry. Claude's run of both builds on a realistic file confirmed B ignores it.
**Ruling:** album metadata = an `albumData` object, or an object with a nonempty string `title` and none of the photo keys (`photoTakenTime`, `url`). Codex's `{"title":"Notes","extra":1}` case is then album evidence by design. That matches immich-go, and a stray titled JSON inside an album folder is rare. New fixture `album_metadata_full_fields` pins it.

## What moves from A into B

| From A | Why |
|---|---|
| Album classification (above) | B1, verified |
| Pre-parse depth scan in strict JSON | rejects hostile nesting before recursive decoding |
| Advertised-size rejection before reading a member | no 128 GiB read to discover a limit |
| Ignored-extension files are never opened | B3: no wasted reads against the 2 TiB budget |
| `EOFError`/`ValueError` handled per ZIP member | B2 (plausible, fixture decides) |
| Association timestamp kept separately from profile expectations | immich-go zero timestamp still usable for sidecar-only album links |
| Field-specific candidate confidence | exact differences are not downgraded by an unrelated candidate sidecar |
| Sidecar-only album evidence propagates to media outside the album folder | observation album checks |
| Junction check narrowed to symlinks and junctions | B4: OneDrive placeholders are reparse points |
| Refuse implausibly short API keys at usage time | B5 |

## Fixes from Codex's review that also apply to B

#2 scope transitions during membership (both builds), #3 late album invalidation (partly B), #16 SQLite does not bound memory (both). For #16: v1 keeps inventory in memory, records it as a known limit in the README, and measures it in the opt-in benchmark. Making SQLite authoritative is larger than one review round, and the plan calls 512 MiB a measured target, not a guarantee. Everything else Codex listed against A is either absent from B or fixed by taking B.

## Ownership (no shared files during the round)

| Work | Owner | Files |
|---|---|---|
| Joint package: copy B into `src/immich_audit/` plus root `pyproject.toml`, then apply the table above and fixes #2/#3 | **Codex (OpenAI)** | `src/`, `tests/`, root `pyproject.toml` |
| New fixtures for every gap both reviews found; runner compares `expected`/`actual` and keys observations by full Source | **Claude (Anthropic)** | `conformance/` |
| Running lint, mypy --strict, tests, conformance and the live test on the joint build, and reporting exact failures back | Claude | — |
| Review of each other's round | both | `docs/reviews/` |

The new fixtures and the joint package both target the frozen contract plus `RULINGS.md`, so neither has to wait for the other.
