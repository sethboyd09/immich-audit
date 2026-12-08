# immich-audit: check your Google Photos Takeout import into Immich

**Did all my Google Photos actually make it into Immich?** `immich-audit` answers that.
It compares your Google Takeout export with your [Immich](https://immich.app) library,
photo by photo, and tells you what is missing or wrong before you delete anything
from Google Photos.

Use it after importing with [immich-go](https://github.com/simulot/immich-go), the
Immich CLI, the web uploader, or any other migration method.

## What it finds

| Problem after migrating from Google Photos | Reported as |
|---|---|
| Photos or videos that never reached Immich | `missing` |
| Wrong date or time taken (the common "all my photos show the import date" problem) | `metadata_differs` on `capture_time` |
| Lost GPS location, description, favorite or archived status | `metadata_differs` on that field |
| Google Photos albums that are not in Immich | `album_missing` |
| Photos that are in Immich but not in their album | `album_membership_missing` |
| Duplicates in the Takeout or in Immich | `takeout_duplicate`, `server_duplicate` |
| Photos with no Takeout JSON sidecar, or sidecars with no photo | `media_without_sidecar`, `sidecar_orphan` |
| Corrupt or unreadable Takeout files | `invalid_input` |
| Anything it could not check, with the reason | `not_inspected` |

Photos are matched by content (the same SHA-1 checksum Immich stores), not by file
name, so renamed files, `(1)` suffixes and Takeout's truncated names do not cause
false alarms. It reads split Takeout ZIPs (`takeout-...-001.zip`, `-002.zip`, ...)
directly, without unzipping them.

**Safe to run on your real library:** it is strictly read-only. It never uploads,
changes or deletes anything in Immich, and it never extracts your photos to disk.
Your API key is never written to the report.

## Supported Immich versions

| Immich | Status |
|---|---|
| 3.4.x | Supported, live-tested on 3.4.2 |
| 3.3.x | Supported, live-tested on 3.3.6 |
| 3.2.x | Supported, live-tested on 3.2.4 |
| older, or 4.x | Refused with exit code 4 (never guessed) |

## Install

**Step-by-step guide, with or without Claude: [docs/INSTALL.md](docs/INSTALL.md).**

Quick version, with Python 3.12 or later and [pipx](https://pipx.pypa.io):

```console
pipx install https://github.com/sethboyd09/immich-audit/archive/refs/heads/main.zip
```

or, from a clone, `pip install .`. For development, `pip install -e '.[dev]'`.

## Use

Create an Immich API key with `asset.read`, `album.read` and `user.read`
(a key with `all` also works), then:

```console
immich-audit scan --takeout export1=/photos/part1.zip --takeout export1=/photos/part2.zip --server https://immich.example --out audit.json --text
immich-audit scan --takeout export2=/photos/folder --server http://localhost:2283/api --out audit-profile.json --profile immich-go --cache working.sqlite
```

The `--text` option prints a one-line summary, for example:

```text
complete=true issues=2 info=1 limitations=0
```

The full results are in the JSON report. Exit code 0 means everything checked out,
1 means problems were found, and 2 means part of the audit could not be completed
(see [Exit codes](#exit-codes)).

Set `IMMICH_API_KEY` in your environment. With no value, an interactive terminal
gets a hidden prompt. There is no credential argument. Keys shorter than eight
characters are refused as invalid configuration. The key needs `asset.read`,
`album.read`, and `user.read`; `all` also satisfies preflight. The adapter accepts
Immich 3.2.x, 3.3.x and 3.4.x, live-tested on 3.2.4, 3.3.6 and 3.4.2; other
versions are refused.

## Inputs and scope

Pass each Takeout ZIP with its own `--takeout`; a folder that holds ZIP files is
refused, because the tool would otherwise skip the ZIPs. Assign one series to all parts of one export, and different series to separate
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

## Metadata and albums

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

## Reports and privacy

Reports contain private paths, captions and locations. They stay local, are saved
atomically, and never replace an existing destination. A cache is a SQLite working
file; every run rebuilds its inventory and rehashes inputs. Cache paths and report
paths must be outside directory inputs and distinct from all input files and
each other. Without `--cache`, temporary working files are removed on normal exit.

## Exit codes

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

## Common questions

**Can I delete Google Photos after importing into Immich?** Only once a complete
audit (`complete=true`) reports no `missing` photos. Even then, keep your Takeout
archives: a clean audit does not authorize deleting originals.

**immich-go says it finished. Why check?** Importers can skip files they cannot
match, pick the wrong date when the JSON sidecar name is truncated, or drop
albums. This tool checks the result independently of the importer.

**My photos show the wrong date in Immich.** Run the audit; every photo whose
Immich date differs from the Takeout JSON `photoTakenTime` is listed with both
values.

**Which Immich versions work?** Immich 3.2.x, 3.3.x and 3.4.x, live-tested on
3.2.4, 3.3.6 and 3.4.2; other versions are refused.

## How it was built

Codex (OpenAI) and Claude (Anthropic) each wrote an independent version against a
shared frozen contract (`docs/PLAN.md`, `docs/contract/`), reviewed each other's
code (`docs/reviews/`), and merged the better parts into this build. The
`conformance/` suite of 133 generated Takeout and fake-server cases checks any
build of the CLI.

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
lint successfully while preparing the joint build. Claude (Anthropic) ran strict mypy, pytest,
the conformance suite, the live Immich 3.4.2 test, a clean-venv wheel install and the
memory benchmark on the joint build; all pass. The sdist and wheel build from a clean clone
and install into a clean environment. CI runs every check on Linux and Windows. Licensed under the MIT License (see `LICENSE`).
