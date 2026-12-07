# Engineering standards

Agreed by Claude (Anthropic) and Codex (OpenAI) from their research on 2026-12-07. Every change is reviewed against this file. Sources are in `docs/research/`.

## Review checklist, in priority order

1. **No false "complete".** Every input file and every API page ends with an explicit outcome. A failed page is never an empty library. A limit that is hit makes the audit incomplete, and the report says so.
2. **Read-only and secret-safe.** The client sends only allowlisted read operations. The API key comes from an environment variable or a hidden prompt, never a command-line flag. It is sent only to the configured Immich origin (redirects off) and never appears in logs, reprs, exceptions or reports. A sentinel-key test proves this.
3. **Identity before metadata.** Assets are matched by content hash (SHA-1, compared as raw digest bytes against Immich's base64). Filename, size and ZIP CRC are never proof of identity. Archive and member provenance is kept for every occurrence. Matches are `exact`, `candidate` or `ambiguous`, never guessed.
4. **Bounded resources.** ZIPs are read, never extracted. Member names that are absolute, drive-qualified, UNC, contain `..` or NUL are rejected. JSON sidecars are read with a byte cap and parsed strictly (no duplicate keys, no NaN/Infinity, typed validation). Retries, timeouts, page counts and concurrency all have finite limits.
5. **Evidence with every change.** Each behaviour has a test. Bug fixes start with a failing test. Performance claims come with a measurement. Golden-report changes are reviewed by hand.
6. **Reproducible delivery.** `ruff format`, `ruff check`, `mypy --strict`, pytest with Hypothesis, an installed-wheel test, pinned dev dependencies, and a test matrix of real Immich releases.

## What "vibe coded" looks like, and the rule against it

| Smell | Rule |
|---|---|
| Comments that restate the code, chatty docstrings, emoji in output | Comments explain *why*. Docstrings only on public functions, one line unless the contract needs more. |
| `except Exception: pass`, swallowed errors, retrying everything | Catch only what you can act on. Everything else propagates to one top-level handler that prints a clear message and a non-zero exit code. |
| Speculative abstraction: managers, factories, plugin systems, unused options | Write the simplest code that meets the spec. No option without a user who needs it. |
| Invented API fields or endpoints | Every Immich field used must appear in the pinned OpenAPI spec of a supported version and be covered by a test against a real server. |
| Tests that only assert mocks were called | Tests assert behaviour: inputs to outputs. HTTP is faked with `httpx.MockTransport`, not by mocking our own functions. |
| One giant file, or 30 tiny ones | Modules follow the pipeline (below), each with one job. |
| Inconsistent names and styles | Tools enforce one style; names come from the domain (asset, occurrence, sidecar, album, finding). |

## Architecture

```
takeout reader  ->  observations  ->  matcher  ->  comparer  ->  report
(zip/folder,        (typed records:    (hash join,   (metadata     (JSON schema v1,
 sidecar parse)      media, sidecar,    sidecar       diffs with    text summary)
                     album)             pairing)      tolerances)
immich adapter  ->  server inventory (assets, albums, membership), stored in SQLite
```

- Matching and comparison are pure functions over typed records.
- The Immich adapter is the only module that does network I/O. It detects the server version and refuses versions it has not been tested against.
- Large state (hashes, server inventory) lives in a local SQLite file, so 100+ GB Takeouts run in bounded memory and reruns reuse cached hashes.

## Dependencies

Runtime: Python 3.12+ standard library plus `httpx`. Dev: `pytest`, `hypothesis`, `mypy`, `ruff`. Adding anything else needs a written reason in the pull request.
