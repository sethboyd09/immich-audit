# Open contract questions

Codex (OpenAI), updated 2026-12-07 after Claude (Anthropic)'s
[contract rulings](../../docs/contract/RULINGS.md). All 21 original questions
are resolved below; original questions/proposals are retained as history.
Functional cases now execute unless filesystem link creation is unavailable.
Resource, benchmark and live-server gates remain separate opt-in work and
are excluded from the functional manifest. New questions follow the resolutions.
No implementation output was used as an oracle.

## corrupt_zip

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `corrupt_zip` row. Structurally invalid ZIPs use unsupported_zip; OS read errors use unreadable.

Original question: Does an unreadable/truncated ZIP use invalid_input reason unsupported_zip or unreadable?

Original proposal: Use unsupported_zip for a structurally invalid archive, unreadable for OS read failures. The plan lists both without assigning this boundary.

## folder_symlink

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `folder_symlink` row. The runner loads the built manifest and honors OS-dependent skip_reason.

Original question: Will the runner load the generated build manifest and honor its OS-dependent skip_reason?

Original proposal: Use conformance/build/fixtures/manifest.json after building; preserve the portable committed manifest format. Honor skip_reason for OS restrictions and pending review cases.

## locked_asset_exclusion

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `locked_asset_exclusion` row. The fake omits locked assets and the runner checks all seven scope exclusions.

Original question: The manifest cannot assert scope.exclusions, and the documented fake may return visibility=locked. How should locked scope be modeled?

Original proposal: Fake search omits locked records; runner always asserts the seven fixed scope exclusions, including locked_assets. Missing remains scoped and complete.

## repeated_cursor

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `repeated_cursor` row. repeat_cursor serves one real page, then empty pages with a constant cursor.

Original question: Must repeat_cursor emit fresh asset IDs while repeating its token? Otherwise it simultaneously tests inventory_changed.

Original proposal: Return the photo once, then empty pages with a constant non-null cursor. This isolates repeated-token invalid_response from repeated-ID inventory_changed.

## usage_existing_report

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `usage_existing_report` row. Use precreate_out; exit 3 bypasses report assertions and preserves the output.

Original question: How does the runner select and pre-create the output for no-report usage tests? complete is undefined when no report exists.

Original proposal: Add runner setup for an existing output in the case directory, and skip all report/complete assertions for exit 3 while checking no file was changed or created. complete:false is a placeholder for no audit, not a report assertion.

## json_exact_depth_limit

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `json_exact_depth_limit` row. Count containers only, with root depth 1: 32 accepted, 33 rejected.

Original question: Does depth count containers only, or also scalar leaves below the deepest container?

Original proposal: Count containers with the root container at depth 1. This object plus 31 nested arrays reaches depth 32 and is accepted; a 33rd container is rejected.

## membership_inaccessible

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `membership_inaccessible` row. Select the membership status fault with album_id.

Original question: How can a status fault target membership search without intercepting the earlier asset traversal?

Original proposal: Add a documented membership-only search fault selector (album ID), return 404 for that traversal, and assert one request_failed limitation at membership with no album_membership_missing.

## empty_page_with_cursor

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `empty_page_with_cursor` row. Use empty_page; continue to the real first page and finish complete.

Original question: Which documented fault emits an empty first page followed by the matching asset?

Original proposal: Add an empty_page fault retaining its next cursor; expect complete true, exit 0, no findings.

## repeated_asset_id

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `repeated_asset_id` row. Use repeat_asset_id with page_size; expect inventory_changed/assets, exit 2.

Original question: How can the fake emit duplicate IDs without deduplicating its asset state first?

Original proposal: Add repeat_asset_id fault with distinct cursor tokens; expect inventory_changed/assets, exit 2.

## inventory_changed

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `inventory_changed` row. Use change_asset; keep the first record, block comparisons, exit 2.

Original question: How can the state change an asset between inventory and membership/detail traversal?

Original proposal: Add a scripted response/change fault and preserve first observation; expect inventory_changed, exit 2.

## invalid_checksum

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `invalid_checksum` row. Use the asset checksum_override field, not a raw_checksum fault.

Original question: The state computes checksums; what documented fault can replace one with invalid base64?

Original proposal: Add raw_checksum fault; invalid_response/assets, exit 2; suppress missing conclusions.

## partial_http_response

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `partial_http_response` row. Use partial_response for three failed transport attempts, then request_failed.

Original question: What fault can truncate the response stream after headers?

Original proposal: Add partial_response fault; retry at most three times for transport failure, then request_failed, exit 2.

## retry_deadline

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `retry_deadline` row. Use status.retry_after=121; fail without sleeping beyond the cap.

Original question: How can a status fault specify a larger Retry-After header?

Original proposal: Add retry_after:121 to a 503 fault; request_failed/assets, exit 2, bounded runtime.

## stacked_assets_included

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `stacked_assets_included` row. Use stacked=true; the fake verifies withStacked=true.

Original question: How should fake state distinguish stacked assets and verify withStacked:true?

Original proposal: Add documented stack state or request assertion; exact matching remains complete, exit 0.

## linked_video_detail

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `linked_video_detail` row. Use detail_only=true for a linked hidden video resolved by asset detail.

Original question: How can the fake retain a detail-only asset while omitting it from metadata search?

Original proposal: Add detail_only asset state; resolve owned active hidden video by ID and include its independent hash.

## legacy_external_checksum

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `legacy_external_checksum` row. Use an unrelated valid checksum and assert scoped missing and fixed exclusions.

Original question: How does the manifest assert declared legacy_path_checksums scope without inferring external paths?

Original proposal: Use an unrelated valid checksum and assert scoped missing plus the fixed legacy_path_checksums exclusion.

## folder_junction

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `folder_junction` row. Create a Windows junction; skip elsewhere or if creation is unavailable.

Original question: Which Windows-only builder setup and skip policy should represent a junction separately from symlinks?

Original proposal: Create a local junction when allowed; otherwise skip_reason. Reject the junction as unsafe_path.

## unsafe_nul_path

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `unsafe_nul_path` row. Patch matching local and central raw filename bytes to include NUL.

Original question: ZipInfo truncates NUL names; may the builder patch matching local/central raw filename bytes?

Original proposal: Patch safe placeholder names to contain NUL; preserve the raw name for invalid_input/unsafe_path.

## large_resource_budgets

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `large_resource_budgets` row. Keep the resource gate in a separate opt-in suite, outside the functional manifest.

Original question: Which opt-in suite exercises 128 GiB, 2 TiB, 1M entries and 24-hour limits without CI-scale reads?

Original proposal: Use real entry counts and fault-driven HTTP/page/time budgets; separately provision giant-input gates.

## benchmark_20gib

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `benchmark_20gib` row. Keep the benchmark separate; the functional suite makes no 512 MiB claim.

Original question: How are benchmark provisioning, RSS and timing recorded outside the functional manifest?

Original proposal: Keep benchmark opt-in with deterministic generated bytes; do not claim the 512 MiB measured target here.

## live_populated_server

Resolved: [RULINGS.md](../../docs/contract/RULINGS.md), `live_populated_server` row. Use a separate live loader after both implementations are built.

Original question: Which separate loader/runner records populated owner, partner, scope, album and key checks?

Original proposal: Use the separate write-credential loader from PLAN; synthetic fake tests cannot satisfy this gate.

## New open questions

### inventory_first_record_assertion

Status: open.

How should the runner assert that change_asset retained the first observed record? The documented manifest can check blocked observation fields and suppress differences, but cannot project observation.matches or an asset's updatedAt/isFavorite values.

Proposed: Extend the runner's documented assertions for retained match values, or cover first-record retention with a separate contract test. The active inventory_changed fixture checks the expressible exit, incomplete coverage, blocked fields and suppressed comparisons; it does not claim to prove first-record retention.

