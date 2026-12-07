# Contract fixtures

The declarations in `build_fixtures.py` are contract material. They create
synthetic Takeout inputs and the committed manifest, without importing an audit
implementation. Normal builds verify the committed manifest and SHA-256 pins;
they do not update either file.

```text
python conformance/fixtures/build_fixtures.py
```

Inputs go under `conformance/build/fixtures/<case id>/`. The generated
`conformance/build/fixtures/manifest.json` also records `skip_reason` for OS
symlink restrictions and pending contract questions. A runner must honor these
skips; the committed manifest retains the exact case shape in the parent
README. Pending expectations are proposals for review, not frozen goldens.
`OPEN_QUESTIONS.md` identifies their case IDs and proposed resolutions. In
particular, pending release/live/benchmark cases are declarations of coverage
still needed; their ordinary input is only a baseline and does not exercise
their proposed fault. They must not count as passing release coverage.

After reviewing declaration changes:

```text
python conformance/fixtures/build_fixtures.py --update-contract
```

This updates `manifest.json`, `OPEN_QUESTIONS.md`, and `SHA256SUMS.json`. The
last file pins every platform-independent built file and committed seed file.
Do not accept pin or expectation changes just because an implementation emits
something different. Regenerating seed images is a separate maintainer action:

```text
python conformance/fixtures/build_fixtures.py --generate-media --update-contract
```

Ordinary builds use the committed seeds, so Pillow/encoder versions do not
affect their bytes. ZIPs use stored members, a fixed 1980 timestamp, fixed Unix
permissions, explicitly ordered members, no extra fields and no archive/member
comments. Unsafe names are written directly with `ZipInfo`; no archive is
extracted. Duplicate names intentionally retain separate central indices.
Only filesystem cases construct folder inputs, from safe declared names.

The printed build-tree SHA-256 hashes canonical JSON mapping every regular
file's POSIX relative path to its SHA-256, and each symlink path to its relative
target. It includes the generated manifest, ignores filesystem timestamps and
permissions, and does not follow symlinks. Thus different OS skip outcomes can
change the tree hash while all portable input pins remain equal. Two builds on
the same host must produce the same hash.

Expected outcomes follow PLAN.md's CLI exit precedence, input association tiers,
findings/confidence table, metadata normalization and completeness rules.
Candidate sidecar associations add `association_candidate` and `not_inspected`:
they expect incomplete coverage and exit 2. A live-pair relation by itself adds
no limitation. Scope exclusions alone add no coverage limitation. Missing media
and metadata differences can have complete coverage. The redirect fixture
expects exit 2 under the request-failure rule: a redirect is neither an
unsupported version nor a missing permission nor HTTP 401/403.

`expect.findings` checks the exact projected finding set when specified.
`null` is used only where a case deliberately checks counts rather than full
evidence projections. `expect.limitations` checks the exact set of projected
`(code, stage)` pairs, as specified by the parent README. Finding-kind counts
check multiplicity when several limitations share a projected pair. Most cases
check every finding-kind count, including zeros, to detect extra findings;
the album collision cases check the counts relevant to their ambiguity.

The parent manifest format cannot assert normalized finding expected/actual
values, match IDs, source series/input/entry, scope exclusions, coverage
counters, request bodies/counts, warning content, timings, or report absence.
Those remain runner/schema responsibilities. `two_series_same_path` and
duplicate-name cases require those generic provenance checks in addition to
the projected expectations. Argument order, cold/warm cache equality, endpoint
allowlisting and sentinel scanning should be generic runner checks on all
eligible cases. None of the synthetic fixtures replace the separate populated
3.4.2 release gate or the 20 GiB benchmark.
