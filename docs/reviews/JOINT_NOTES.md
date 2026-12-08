# Joint integration handoff

**Codex (OpenAI), 2026-12-07.** Accepted `COMPARISON.md` without amendments.
This worktree uses copied version B files as its base, not symlinks. Source A
provided the reviewed behavior and design references; attribution of each frozen
build remains unchanged. No contract changes are requested in this round.

## Applied changes and focused tests

| Change | Joint implementation | Regression coverage |
| --- | --- | --- |
| Album classification ruling | `reader.py` recognizes full-field titled album objects; photo keys retain precedence. Empty/non-string standalone titles are ignored under the new ruling; `albumData` remains album evidence. | `test_joint_reader.py::test_album_classification_ruling` includes realistic full album fields, titled asset sidecars, and invalid/empty standalone titles. |
| Depth pre-scan | `strict_json.py` checks container nesting before calling the recursive decoder, preserving finite-number and Unicode validation. | `test_depth_limit_precedes_recursive_decoder` replaces the decoder with a failure sentinel; `test_depth_scan_ignores_escaped_strings` checks quoted brackets, escaping, and the inclusive depth boundary. |
| Advertised size | `reader.py` checks ZIP member size and folder file size before opening media/JSON; actual read limits remain. | `test_advertised_size_rejected_before_open` covers both input types and both size caps. |
| Ignored extensions | `reader.py` retains ignored observations/counters without opening their contents or charging their bytes to the read budget. | `test_ignored_extensions_never_opened` guards both open methods and lowers the total-byte budget. |
| Per-member ZIP errors | `reader.py` catches `EOFError` and `ValueError` around each member. | `test_zip_member_failure_preserves_following_member` injects each exception at the member-read boundary and verifies the next member is hashed. This is controlled fault injection, not a claim to reproduce a naturally truncated deflate stream. |
| Association timestamp | `Entry.association_timestamp` retains the validated source timestamp separately from profile expectations; `pairing.py` uses it for sidecar-only album links. | `test_zero_timestamp_remains_album_association_evidence` verifies an immich-go zero timestamp links an album without becoming a capture-time expectation. |
| Field confidence | `compare.py` consults only the sidecars supplying the field; `candidate_fields` records edited-copy borrowing per occurrence. | `test_confidence_depends_on_suppliers_of_the_field` and `test_borrowed_edited_metadata_keeps_candidate_confidence`. |
| Linked album propagation | `albums.py` updates media named by membership evidence, including associated media outside the album folder, and aggregates checks as blocked > differs > equal > unavailable. | `test_linked_album_checks_reach_associated_media_only` checks equal/different/blocked states and series isolation; `test_album_checks_aggregate_across_linked_albums` prevents later equal results overwriting blocked/different states. |
| Junction-only check | `reader.py` uses symlink mode and Python 3.12 `Path.is_junction()`, allowing other reparse points. | `test_only_symlinks_and_junctions_are_unsafe` simulates a regular reparse placeholder, junction, and symlink portably. Real OneDrive hydration has not been tested. |
| Short-key refusal | `config.py` refuses keys shorter than eight characters as exit-3 configuration errors before API/cache/report initialization. This conservative guard does not impose Immich's exact generated-key length. | `test_short_key_refused_before_network_or_report`, `test_minimum_key_length_accepted`. |
| Review #2: scope transitions | `api.py` detects a known ID becoming another owner's, trashed, or locked before filtering it out; retains the first record, marks it changed, and invalidates enumeration completeness. | `test_scope_transition_during_membership_blocks_original` covers all three transitions, unchanged timestamps, original-record retention, blocked comparisons and suppressed membership absence. |
| Review #3: late invalidation | `album_missing` is emitted only during final comparison after a successful stable relist. A skipped/failed relist is unstable. Membership comparison remains deferred until all traversals finish. | `test_late_album_list_change_suppresses_absence`, `test_later_membership_change_invalidates_earlier_absence`, `test_failed_album_relist_cannot_confirm_missing`, and the positive control `test_missing_album_waits_for_stable_relist`. |
| Review #16: v1 memory limit | README and SECURITY explicitly describe SQLite snapshots and proportional in-memory state. SQLite-authoritative processing remains deferred as agreed. | No resource or peak-RSS result is claimed; Claude's opt-in benchmark remains a separate gate. |

The new tests are in `tests/test_joint_reader.py` and `tests/test_joint_state.py`.
All seven B test modules are copied unchanged. Root `pyproject.toml` preserves
B's dependencies, formatter/linter selection, strict mypy settings, and pytest
configuration unchanged.

## Verification and ownership

Codex ran B's standalone Ruff 0.17.6 executable in this worktree:
`ruff format --check .` passed (44 files already formatted), `ruff check .`
passed, and `git diff --check` reported no whitespace errors. Hash comparisons
confirmed that B's seven original test modules and four unchanged runtime
modules were copied byte-for-byte; no source/test symlinks were created.
Python 3.12 execution is unavailable in Codex's authoring sandbox;
pytest, strict mypy, conformance, installed-wheel/sdist checks, live acceptance,
and resource measurements have not been run by Codex for this integration.
Claude owns the Python verification run and reports exact failures for correction.
Frozen A/B test results in `COMPARISON.md` are prior evidence, not joint results.

No edits were made to `conformance/` or `docs/contract/`. No LICENSE was added,
and no commit was made. README/SECURITY retain B's usage, scope, exit, persistence,
and privacy guidance with joint-build updates.

## Vault handoff

The parent `AGENTS.md` requires an attributed task log and affected project-note
update. Codex read the vault index, Working Rules, recent Development Log, and
relevant project/contract material. The vault outside this worktree is read-only
in this sandbox, so Codex cannot append the vault log or regenerate its indexes.
This local record preserves the handoff for Claude to backfill:

- Author: **Codex (OpenAI)**.
- Project: immich-audit, joint branch/worktree.
- Request: copy B, integrate the accepted A improvements and review #2/#3 fixes,
  preserve contract/conformance ownership, add regressions, commit nothing.
- Actions: copied the package, seven original test modules, pyproject, README and
  SECURITY; applied the changes above; added two regression modules. No new
  plugin or dependency was needed.
- Verification: standalone Ruff formatting/lint passed; Python validation is
  assigned to Claude. Contract/conformance files and source builds were not edited.
- Remaining: Claude's exact Python verification results and cross-review;
  release checks and Owner license selection; vault backfill outside the sandbox.
