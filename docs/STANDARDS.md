# Engineering standards

Claude (Anthropic) drafted these standards from both authors' [research](research/). Codex (OpenAI) amended them on 2026-12-07. [PLAN.md](PLAN.md) defines the version 1 contract; these standards govern its implementation.

## Review order

1. No false completeness. Account for every input entry and API continuation. Distinguish a completed audit within its declared scope from proof that a migration preserved everything. Failed reads, unresolved associations, inaccessible required data and exhausted limits remain visible. Never turn an error into an empty result or a missing-file claim.
2. Read operations and secret handling. Allowlist endpoint, method and request shape. The audit sends no mutation operations. Album GET handlers can maintain thumbnails internally, so do not promise zero server database writes. Read credentials from the environment or a hidden prompt. Disable redirects, verify TLS and send the key only to the configured origin. Never include secrets in logs, exceptions, object representations, caches or reports. Test with a sentinel key, including reflected error bodies.
3. Identity before metadata. Hash uncompressed media bytes with SHA-1 and compare raw digests with decoded Immich checksums. Names, sizes, paths and ZIP CRCs cannot establish content identity. SHA-1 is an interoperability identifier, not proof against deliberate collisions. Preserve series, input, path and ZIP entry index. Keep repeated source occurrences and multiple server records. Legacy external-library `sha1-path` checksums cannot prove content absence.
4. Explicit scope. Preserve owner IDs. Version 1 audits the key user's active, unlocked assets and owned albums; partner-owned, shared-only, trashed and locked records are outside that scope. Include archive, hidden and stacked assets within scope. Report these exclusions even on successful runs. A scoped absence is not evidence of migration loss.
5. Bounded work. Read ZIP members without extracting. Reject absolute, drive-qualified, UNC, traversal and NUL paths, ZIP symlinks, folder symlinks and junctions. Cap decompressed bytes, entry counts, JSON size/depth, HTTP response size, attempts and elapsed time. Check actual reads as well as advertised sizes. ZIP directory parsing itself consumes memory; streaming alone does not guarantee safe handling of arbitrary hostile archives.
6. Strict external data. Reject duplicate JSON keys, nonfinite numbers and invalid field types. Distinguish absent, null, false and invalid values. Preserve both Google GPS sources and association evidence. Do not silently substitute upload time for capture time or turn uncertain metadata into a definite discrepancy.
7. Evidence for behavior. Use fixtures and black-box CLI assertions for the shared contract. Use `httpx.MockTransport` for HTTP behavior. Add a failing regression test for a reproduced bug. Review golden changes against the contract; a second implementation's output is not an oracle. Performance claims require measurements.
8. Reproducible delivery. Pin development tools and supported API fixtures. Require `ruff format --check`, `ruff check`, `mypy --strict`, pytest, targeted Hypothesis properties and an installed-wheel check. Live compatibility claims require passing tests on that exact release.

## Code review rules

| Problem | Rule |
|---|---|
| Comments repeat code; output contains chat filler | Comments explain decisions. Public docstrings describe the contract. Keep CLI diagnostics short. |
| Swallowed exceptions or retries on every failure | Catch errors where recovery is possible. Use one sanitized top-level error boundary; preserve partial coverage. |
| Unused options, factories or plugin systems | Implement the agreed version 1 behavior with ordinary modules and functions. |
| Plausible but unverified API behavior | Check the release-tagged schema and source, then test semantics on a populated server. An accepted request body is insufficient. |
| Tests depend on private module names | Keep portable acceptance tests at the process/HTTP boundary. Keep implementation-specific unit tests local. |
| Optimizations change audit results | Cold, warm and cache-disabled runs must agree outside run diagnostics. Never trust path, size, mtime or CRC alone as content identity. |

## Architecture

```text
Takeout reader -> observations -> association/hash matcher -> comparer -> report
Immich adapter -> server inventory ---------------------------^
```

Matching and comparison use typed records and pure functions where practical. The Immich adapter owns all network I/O. SQLite holds inventories and associations so reports can be written incrementally. ZIP central directories still need an entry budget.

Version 1 caches working state only: rehash media and refetch the server on each run. Persistent hash reuse, resumable scans and incremental server sync need separate validity contracts and are deferred.

Runtime: Python 3.12+ standard library and `httpx`. Development: `pytest`, `hypothesis`, `mypy`, `ruff`, and a pinned build backend. Additional dependencies need a written reason. Keep implementation reviews and decisions under `docs/`; do not copy real photos, private paths, GPS or credentials into fixtures.
