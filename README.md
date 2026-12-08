# immich-audit, joint build

Joint integration by Codex (OpenAI) and Claude (Anthropic), based on Codex's
version B with the reviewed improvements from Claude's version A. The frozen
contract and subsequent rulings are in `docs/PLAN.md` and `docs/contract/`;
the integration decisions and verification handoff are in
`docs/reviews/JOINT_NOTES.md`.

Requires Python 3.12 or later. Install this directory with `pip install .` or
`pipx install .`. For development, use `pip install -e '.[dev]'`.

```console
immich-audit scan --takeout export1=/photos/part1.zip --takeout export1=/photos/part2.zip --server https://immich.example --out audit.json --text
immich-audit scan --takeout export2=/photos/folder --server http://localhost:2283/api --out audit-profile.json --profile immich-go --cache working.sqlite
```

Set `IMMICH_API_KEY` in your environment. With no value, an interactive terminal
gets a hidden prompt. There is no credential argument. Keys shorter than eight
characters are refused as invalid configuration. The key needs `asset.read`,
`album.read`, and `user.read`; `all` also satisfies preflight. The adapter accepts
Immich 3.4.x and warns when the patch differs from the contract's tested 3.4.2.
The joint build's populated-server acceptance test is pending; the frozen A/B
results recorded in `docs/reviews/COMPARISON.md` apply to those builds.

Assign one series to all parts of one export, and different series to separate
exports. Inputs may be directories or independent ZIP parts. The CLI reads and
hashes media without extracting or retaining it. It follows the contract's
method, endpoint and search-shape allowlist, verifies TLS and disables redirects.
Immich's album GET implementation may maintain thumbnails internally.

The report covers the key owner's active, unlocked content, including archive,
hidden and stacked assets, and owned albums. Its seven fixed exclusions are in
`scope.exclusions`. Content identity uses SHA-1 solely for Immich interoperability.
Legacy external-library path checksums cannot prove global absence. The server
inventory is not a snapshot; use a quiet library. Concurrent changes that do not
appear in repeated reads can remain undetected.

The default profile compares supplied valid metadata only. `immich-go` applies
the limited v0.32.0 mapping defined by the contract, including explicit source
trash exclusions. It does not replay an import or infer importer options.
Candidate sidecar associations remain coverage limitations. Edited and Live Photo
components have independent hashes.

Album metadata may contain description, access, date and enrichment fields along
with its nonempty title. JSON containing `photoTakenTime` or `url` is a photo
sidecar, even when it has a title. An `albumData` object is also album evidence.
Valid capture timestamps remain usable for album association when a profile
omits them from metadata comparison, including `immich-go`'s zero timestamp.

Ignored extensions are inventoried without opening their contents. Advertised
sizes and actual reads both enforce member limits. Folder symlinks and junctions
are rejected; other Windows reparse points, such as OneDrive placeholders, may
be read normally. Album absence findings require a successful, stable final
album listing. Observed owner, trash or lock transitions block affected checks
while retaining the first inventory record.

Reports contain private paths, captions and locations. They stay local, are saved
atomically, and never replace an existing destination. A cache is a SQLite working
file; every run rebuilds its inventory and rehashes inputs. Cache paths and report
paths must be outside directory inputs and distinct from all input files and
each other. Without `--cache`, temporary working files are removed on normal exit.

Exit codes, in precedence order:

| Code | Meaning |
| --- | --- |
| 3 | Configuration or report/cache I/O failure; no new report |
| 4 | Unsupported server or denied access; partial report |
| 2 | Incomplete audit, resource exhaustion or internal failure; partial report |
| 1 | Complete scoped audit with issue findings |
| 0 | Complete scoped audit without issue findings |

By default stdout is empty. `--text` writes one summary line after the report is
saved. Completion never authorizes deleting originals, and a discrepancy does
not establish that an importer caused it.

The source is divided into input reading, association, metadata rules, the Immich
adapter, albums, comparison, working storage, report generation and the CLI.
Working inventories and association snapshots are stored in SQLite. **Known v1
limit:** SQLite is not authoritative for processing. Input records, extracted
sidecar values, server inventory and compact findings stay in memory; observations
and findings are written to the report one at a time. Memory grows with the number
of entries (about 2 KiB each), not with media size. Measured peak RSS
(`conformance/bench_memory.py`, Windows, Python 3.12, half the photos on the server):

| ZIP entries | Peak RSS | Time |
|---|---|---|
| 50,000 | 133 MiB | 9 s |
| 250,000 (per-archive limit) | 508 MiB | 48 s |

The 512 MiB target holds up to one full archive. A run at the 1,000,000-entry limit
needs roughly 2 GiB.

Validation commands for the Python 3.12 test environment:

```console
ruff format --check .
ruff check .
mypy --strict
pytest
python conformance/fixtures/build_fixtures.py
pytest conformance --cli immich-audit
```

Run the shared conformance command from the repository root with the installed
console script when the test runner requires that working directory. Fixture
generation, populated-server checks, wheel installation checks and the resource
benchmark are separate release checks. Codex ran standalone Ruff formatting and
lint successfully while preparing the joint build. Python 3.12 execution is
unavailable in the authoring sandbox; Claude runs strict mypy, pytest,
conformance and live acceptance and records the results separately. Those joint
checks, a resolved dependency lock, wheel/sdist verification and resource
measurements remain pending. No license has been selected on the Owner's behalf.
