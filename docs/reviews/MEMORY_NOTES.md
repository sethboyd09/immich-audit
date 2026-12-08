# Joint-build memory reduction handoff

**Codex (OpenAI), 2026-12-07.** The Owner requested a peak-memory reduction
without changing report bytes or exit codes, with Python verification and
resource measurements assigned to Claude (Anthropic). Nothing was committed.

The Owner supplied Claude's baseline measurements from the real interpreter:

| ZIP entries | Peak working set | Elapsed |
| --- | --- | --- |
| 10,000 | 90 MiB | 2 s |
| 50,000 | 293 MiB | 10 s |
| 250,000 | 1,299 MiB | 51 s |

The entry counts are ZIP members, including both media and sidecars. The
benchmark's `--entries` argument counts photo/sidecar pairs; use `--entries
125000` for the 250,000-member per-archive limit. A larger run must use multiple
archives or a directory to remain inside the unchanged input budgets.

## Implementation

- Lever 1: slotted dataclasses in `model.py` and `config.py`. `Source` continues
  to reference the input's existing series and canonical-path strings; the API
  reuses the audit owner's string. Empty field sets and unused entry data share
  immutable defaults. Field-set updates replace the value rather than mutating
  a shared default; empty blocked sets are not copied during combination.
- Lever 2: `reader.py` projects recognized photo JSON to fields used by metadata
  and association, and album JSON to its effective title. `metadata.py` releases
  extracted photo JSON, keeping only a string title and true trash flag needed
  by pairing. `Asset` accepts raw fields only as an `InitVar`; it retains typed
  metadata plus the exact canonical string formerly used by `remember()`. This
  preserves inventory-change detection even when raw changes normalize to the
  same metadata. There is no fingerprint hash or collision assumption.
- Lever 3: `Checks` stores six states in one integer. Its mapping interface
  supports existing comparison and album code; `Entry.json()` expands all six
  fields into an ordinary dict. Reading and source-trash exclusion initialize
  the appropriate packed default states.
- Lever 4: saving already streamed encoder chunks, but building observations
  and redacting the whole report created two observation trees. The CLI now
  requests repeatable lazy observation rows; redaction and JSON conversion
  happen per row. Other callers of `build()` retain its eager default. The
  writer uses the standard JSON encoder for values and adds the surrounding
  array/object indentation, matching sorted keys, two-space indentation,
  Unicode/error handling, finite-number validation and the final LF. Atomic
  publication remains a flushed/fsynced temporary file in the destination
  directory, followed by a no-overwrite hard link and temporary-file cleanup.
- Lever 5 was not used. SQLite remains working snapshots; the entry budgets
  and algorithms still support up to 1,000,000 entries with more memory.

`tests/test_memory.py` adds checks for packed-state isolation, retained metadata,
album title precedence, exact server-change detection, byte equality against
`json.dumps`, redaction (including a key equal to a report property), repeatable
lazy output, empty arrays, Unicode/surrogate filenames, and failure cleanup.
`test_joint_state.py` now inspects the canonical signature instead of the
deliberately removed raw dictionary. README records the baseline and leaves
`<!-- measured -->` for Claude's optimized measurements.

## Verification

Codex can run the standalone Rust Ruff executable; Python execution is
unavailable in this authoring sandbox. `ruff format --check src tests` passed
(24 files already formatted), `ruff check src tests` passed, and
`git diff --check` passed. No pytest, mypy, conformance or memory result
for this change is claimed by Codex. The <=512 MiB target needs Claude's actual
measurement before it can be called achieved.

Claude's next checks: strict mypy, unit tests, portable conformance and exact
report comparisons with fixed run diagnostics, then the resource benchmark at
the supplied sizes. Replace the README placeholder with the measured optimized
numbers and report whether a further reduction is required. The benchmark and
conformance files were not edited.

## Vault log handoff

The parent `AGENTS.md` requires an attributed Development Log entry and affected
project notes. Codex consulted the vault index, Working Rules, recent log, idea
research, project standards/plan and joint integration notes. The parent vault
is read-only in this sandbox; this local handoff records the task for Claude to
backfill there. No plugin or dependency was added, and Python-based vault index
regeneration was unavailable. This work is implemented pending Claude's Python
validation and measurements; the baseline above is attributed to Claude as
supplied by the Owner.

## Follow-up after Claude's measurements

**Codex (OpenAI), 2026-12-07.** The Owner supplied Claude's first-round results:
Ruff lint/format passed; pytest 155 passed / 1 skipped; conformance 129/129
runnable passed; reports were byte-identical outside `run` at 50,000 and 250,000
ZIP entries. Peak RSS was 143 and 568 MiB respectively, so the 512 MiB target
was not met. Strict mypy reported an indexed assignment through `object` at
`tests/test_memory.py:108`.

The Owner requested the mypy correction first, then inexpensive reductions aimed
at roughly 450 MiB, preserving report bytes and all uncommitted work. Nothing
was committed. This follow-up supersedes the initial implementation details
above where noted:

- `tests/test_memory.py`: explicitly types the nested raw fixture as
  `dict[str, Any]`, fixing the reported inference error. Signature tests now
  check fixed size, key-order invariance, raw-tree independence and detection
  of a nested raw-field change. Tests also check compact evidence snapshots,
  SQLite serialization, legacy finding sort/dedup bytes, repeatable streamed
  findings and redaction.
- `model.py`: the retained JSON encoder strings were `Asset.signature`, not
  SQLite rows. Replaced each full canonical string with its 32-byte SHA-256
  digest. All raw fields still participate, including changes hidden by
  normalization; comparison now relies on SHA-256 collision resistance rather
  than exact string equality. The digest never appears in report/cache output.
  `Finding` is a slotted mapping retaining immutable `Source` references;
  source dictionaries expand only per report/cache row. Asset and album evidence
  still snapshot their JSON fields at finding creation. Empty asset evidence
  shares the empty tuple. Existing field lookup and eager report output remain
  supported.
- `report.py`: sort compact findings, then deduplicate by exact canonical string
  within each equal-sort-key group. Equal canonical findings necessarily have
  equal sort keys, so this preserves legacy deduplication and stable order
  without keeping all encoded findings alive. No digest is used for finding
  deduplication. CLI streaming mode now defers findings as well as observations,
  avoiding a second complete finding tree during redaction. Default `build()`
  still returns ordinary lists of dictionaries.
- `working.py`: convert each compact finding to a dictionary at the SQLite
  serialization boundary; payload format and redaction stay unchanged.
- `tests/test_joint_state.py`: verify the original signature is retained across
  scope transitions without decoding the now-binary digest.
- `README.md`: record Claude's measured first-round values and describe the
  follow-up without claiming an unmeasured result.

The ZIP name allocations are also the source observation paths; releasing those
strings would remove required evidence. `_read_zip()` already exits its context
and releases its local `ZipFile`/`ZipInfo` lists on return. No speculative ZIP
or mutable-Source changes were made.

Codex verification: `ruff check src tests`, `ruff format --check src tests`
(24 files), and `git diff --check` pass. The venv Python redirector cannot create
the base interpreter, and direct base-interpreter execution is denied by this
sandbox. Therefore this follow-up has **not** run mypy, pytest, conformance,
large-report comparisons or a new RSS benchmark. The prior passing results
belong to the first round. The ~450 MiB aim and <=512 MiB target are unverified.

Next verification in Claude's runnable environment: strict mypy and pytest;
conformance; byte comparisons outside `run` against the first round at 50,000
and 250,000 entries; then the same isolated-process RSS benchmark. The benchmark
arguments count pairs: `--entries 25000` and `--entries 125000`. Keep the fake
server out of the measured process. The new tests cover byte compatibility at
the changed boundaries but do not replace these whole-run measurements.

Vault handoff: Codex re-read the parent instructions, vault index/Working Rules,
latest Development Log, idea research and project standards/plan/integration
notes. The parent vault remains outside the writable workspace; this attributed
record and updated README preserve the Development Log/project-note backfill.
No plugin or dependency was added. Python-based vault index regeneration remains
unavailable. Preserve the first-round attribution and measurements when
backfilling the shared notes.
