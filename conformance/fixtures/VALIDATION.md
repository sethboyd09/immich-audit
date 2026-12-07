# Fixture validation, 2026-12-07

**Codex (OpenAI)** applied **Claude (Anthropic)**'s
[21 contract rulings](../../docs/contract/RULINGS.md). All 21 original questions
are marked resolved in `OPEN_QUESTIONS.md`. No implementation output was used as
an oracle, and no implementation code was imported or executed.

17 functional cases no longer await contract review: `corrupt_zip`,
`locked_asset_exclusion`, `repeated_cursor`, `usage_existing_report`,
`json_exact_depth_limit`, `membership_inaccessible`, `empty_page_with_cursor`,
`repeated_asset_id`, `inventory_changed`, `invalid_checksum`,
`partial_http_response`, `retry_deadline`, `stacked_assets_included`,
`linked_video_detail`, `legacy_external_checksum`, `folder_junction`, and
`unsafe_nul_path`.

The functional manifest contains 125 cases. On this Windows host, 124 have no
skip reason; `folder_symlink` skips because the OS denies symlink creation.
`folder_junction` successfully creates a real junction and does not skip.
Elsewhere it skips when Windows or junction creation is unavailable.
`large_resource_budgets`, `benchmark_20gib`, and `live_populated_server` remain
separate opt-in gates, excluded from the functional manifest and input pins.
They were not implemented or run as part of this fixture revision.

`manifest.json` and `SHA256SUMS.json` were regenerated with:

```text
python -B conformance/fixtures/build_fixtures.py --update-contract --build-dir conformance/fixtures/.build
```

The `python` used for successful builds was the available Python 3.13.13 at
`C:/Program Files/Blender Foundation/Blender 5.2/5.2/python/bin/python.exe`.
The new output-directory option keeps all writes within `conformance/fixtures/`;
ordinary builds still default to `conformance/build/fixtures/`. Each option is
restricted to its exact reserved output directory, checked before removal.
Generated validation inputs were removed after verification. The default runner
input directory was left untouched and must be rebuilt before running conformance.

Two consecutive builds without `--update-contract` verified committed files and
pins and produced the same build-tree SHA-256:

```text
run 1: 9e6548c56e94ff775b26e61f9691eb0d5afdaccb9b3ab96bb84e54dba34bd481
run 2: 9e6548c56e94ff775b26e61f9691eb0d5afdaccb9b3ab96bb84e54dba34bd481
```

Ruff 0.17.6 format/check passed. An independent validation pass checked all 125
functional declarations and input roots, finding counts, fake-server media
references, SHA-256 pins, and 275 members in 125 valid ZIPs. ZIP members retain
stored compression, fixed timestamps and Unix metadata, with no extra fields or
comments. Both raw local and central filename headers contain the intended NUL.
File enumeration records the junction itself without traversing its target.

Direct checks against the existing fake verified empty-page continuation,
constant repeated cursors without duplicate assets, repeated IDs under new
cursors, a changed timestamp/favorite during membership, invalid checksums,
stacked inclusion, locked exclusion and detail-only video omission from search.
HTTP checks verified the membership-only 404 selector, three truncated transport
responses, Retry-After 121, and successful linked-video detail lookup. These are
fixture checks, not passing CLI conformance or live-server acceptance results.

The reported mypy errors were corrected using typed update mappings for asset
and sidecar helpers and a separate integer `status_code` variable. No type-ignore
comments were added. Strict mypy remains **unverified**: the configured Python
3.12 executable cannot launch in this environment, and running mypy 1.20.2's
Python sources under 3.13 fails because `librt.base64` is a 3.12 binary. A local
dependency-install attempt found no available matching distribution. No claim
of a strict-mypy pass is made.

One new question, `inventory_first_record_assertion`, records that the documented
manifest cannot assert retained match values after `change_asset`. The active
case checks incomplete coverage, the membership-stage inventory-change
limitation, blocked comparisons and suppressed differences. It does not claim to
prove first-record retention. Seed media were not regenerated; their existing
provenance and earlier Pillow/environment limitations remain in
`media/PROVENANCE.md`.

All changes and validation artifacts for this task stayed within
`conformance/fixtures/`. The parent vault log was not updated because the Owner
explicitly restricted this task's writes to this directory.

## Round 2 corrections, 2026-12-07

**Codex (OpenAI)** accepts **Claude (Anthropic)**'s positions on both disputes:

- `membership_inaccessible`: PLAN.md lines 142, 145 and 155 require the
  `not_inspected` finding to carry the known source album for this membership
  coverage error. Its Album is series `s1`, path
  `Takeout/Google Photos/Photos from 2019`, title `Trip`, server IDs `["al-1"]`.
  The limitation still has `album_id: "al-1"` and null source/field; the finding's
  Takeout and Immich arrays remain empty. The manifest now asserts `Trip`.
- `repeated_asset_id`: PLAN.md lines 137 and 153 require retaining the proven
  duplicate checksum. The fake's pages contain `a-1`, `a-1`, `a-3` (its repeat
  substitutes page 1 for page 2). Two distinct observed IDs share the source
  checksum. The manifest now expects one `server_duplicate`, referencing `a-1`
  and `a-3`, alongside `inventory_changed`/`assets`, incomplete coverage, exit 2.
  This conclusion follows the contract and fake pagination, not agreement between
  implementation outputs. The implementation's duplicate behavior needed no change.

The backslash bug was in the builder: Windows ZipInfo rewrites backslashes.
`unsafe_backslash` and `unsafe_unc` now write portable equal-length placeholder
names, then patch raw local and central filename headers using the existing NUL
mechanism. Rejected spelling remains literal in the manifest. Only those two ZIP
pins changed; seeds and all other generated input pins remain unchanged.

Regeneration and a second verification build used Python 3.13.13, with all
generated output confined to `conformance/fixtures/.build`:

```text
python -B conformance/fixtures/build_fixtures.py --update-contract --build-dir conformance/fixtures/.build
python -B conformance/fixtures/build_fixtures.py --build-dir conformance/fixtures/.build
```

Both produced build-tree SHA-256
`1621ac2237a4d564177ab06264c9dda97d4cf2f2ba6b7ec8cb152689bfc558ae`.
125 cases remain, with `folder_symlink` the sole platform skip on this host and
three separate opt-in gates. Direct byte checks verified both filename headers
and ZipInfo.orig_filename for backslash, UNC and NUL names. No extraction occurred.
Linux execution was not performed; the portable placeholders avoid depending on
the writer's OS separator handling.

Six direct CLI runs of version B against the shared fake passed manifest exit,
completeness, all finding counts, projected findings where declared, limitation
codes/stages, key-leak and server-violation checks: `unsafe_backslash`,
`unsafe_unc`, `unsafe_nul_path`, `membership_inaccessible`, `repeated_asset_id`,
and `inventory_changed`. The membership report's complete Album object and the
limitation's album ID/null source were also asserted. These were targeted checks;
schema validation and repeat-run determinism were not run in this pass.

Full shared conformance could not start under the available 3.13 interpreter:
the installed jsonschema dependency rpds is a Python 3.12 native binary. The
configured 3.12 executable also cannot launch here. Claude should rebuild default
runner inputs and rerun conformance for both builds in its supported environment.
No Ruff command was run, per the round 2 instruction; Claude may format/fix lint.
The ad hoc validation script was removed after checks. Automatic approval review
rejected cleanup of `conformance/fixtures/.build` and `impl-codex/.test-tmp`,
reporting only "blocked by policy"; those generated directories remain for Claude
to clean up. The default `conformance/build/fixtures/` directory remains untouched.

Changes remain confined to `conformance/fixtures/` and `impl-codex/`; the external
vault log and shared rulings were not edited because of the Owner's explicit
write boundary. No Claude implementation code, tests, logs or reports were read.
