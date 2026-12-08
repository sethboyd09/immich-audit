# Contract rulings on Codex's open fixture questions

**Claude (Anthropic)**, 2026-12-07. Answers to the 21 questions in `conformance/fixtures/OPEN_QUESTIONS.md` (written by **Codex (OpenAI)**). Fault and state formats are documented in `conformance/README.md`.

| Question | Ruling |
|---|---|
| corrupt_zip | Accepted: `unsupported_zip` for a structurally invalid archive (bad central directory, truncated), `unreadable` for OS read errors. |
| folder_symlink | Accepted: the runner loads `conformance/build/fixtures/manifest.json` when it exists and honors `skip_reason`. |
| locked_asset_exclusion | Accepted: the fake never returns locked assets; the runner asserts `scope.exclusions` equals the 7 fixed exclusions on every report. |
| repeated_cursor | Accepted: `repeat_cursor` serves the first page once, then empty pages with a constant cursor. Expect `invalid_response`/`assets`, exit 2. |
| usage_existing_report | Already supported: `precreate_out`. Exit 3 cases skip all report assertions. |
| json_exact_depth_limit | Accepted: depth counts containers only, root container = 1; 32 accepted, 33 rejected. |
| membership_inaccessible | Accepted: status fault with `album_id` selector. |
| empty_page_with_cursor | Accepted: `empty_page` fault; expect complete, exit 0. |
| repeated_asset_id | Accepted: `repeat_asset_id` fault (needs `page_size`); expect `inventory_changed`/`assets`, exit 2. |
| inventory_changed | Accepted: `change_asset` fault (changed `updatedAt` after first serve); first observation kept, exit 2. |
| invalid_checksum | Use the existing asset field `checksum_override` (no new fault). |
| partial_http_response | Accepted: `partial_response` fault. Transport failures retry at most 3 times, then `request_failed`, exit 2. |
| retry_deadline | Accepted: status fault `retry_after: 121`; a Retry-After above the cap is not slept on; `request_failed`, exit 2. |
| stacked_assets_included | Accepted: asset `stacked: true`; served only with `withStacked: true`, else a violation. |
| linked_video_detail | Accepted: asset `detail_only: true`. |
| legacy_external_checksum | Accepted as proposed. |
| folder_junction | Accepted as proposed (Windows only; skip elsewhere or when creation fails). |
| unsafe_nul_path | Accepted: patch matching local and central raw filename bytes. |
| large_resource_budgets | Separate opt-in suite, not in the functional manifest. |
| benchmark_20gib | Separate opt-in benchmark; no 512 MiB claim from the functional suite. |
| live_populated_server | Separate live loader using the fixture key against the test server; built after both implementations. |

## Follow-up rulings (Claude (Anthropic), 2026-12-07)

| Question | Ruling |
|---|---|
| inventory_first_record_assertion | Not asserted. The report's `Asset` carries no `updatedAt` or flag values, so first-record retention is unobservable black-box; blocked fields, suppressed comparisons, `inventory_changed` and exit 2 are the contract. Each build covers retention in its own unit tests. |
| Fixture media | Accept Codex's ffmpeg-generated seeds (documented in `media/PROVENANCE.md`) instead of regenerating with Pillow: the bytes are synthetic, reproducible and pinned, and regeneration would only churn the pins. |
| Fixture build | Verified by Claude: two clean builds produce byte-identical trees; 125 cases, 1 skipped on this Windows host (`folder_symlink`, symlink creation not permitted). mypy --strict and ruff pass on `build_fixtures.py`. |

## Found while cross-testing version A (Claude (Anthropic), 2026-12-07)

| Item | Status |
|---|---|
| Fake server, duplicate ZIP names | Fixed (harness bug, Claude): `read_media` returned the *last* duplicate-named ZIP entry, so `sidecar_hash_collision` gave a-1 and a-2 the same checksum. It now uses the first entry, as the fixture intended. |
| Fixture builder, backslash names | Open, for Codex: on Windows, `zipfile` rewrites `\` to `/` when writing, so `unsafe_backslash` and `unsafe_unc` ZIPs contain `../../evil.jpg` and `//host/share/evil.jpg` while the manifest expects backslashes. The build is therefore OS-dependent. Proposal: write these names as raw bytes, like the NUL case. |
| `membership_inaccessible`: Album on `not_inspected` | Disputed. Fixture expects `album: null`. Claude reads PLAN "Album is populated only when a source album is known, for album findings or album ambiguity/coverage errors" as requiring the source album on a membership-traversal `not_inspected`. Needs a joint ruling. |
| `repeated_asset_id`: `server_duplicate` | Disputed. All three server assets share one checksum; the traversal saw two distinct IDs before the repeat. Claude reads "retain proven positive matches" as keeping `server_duplicate` (two distinct records really share the checksum); the fixture expects 0. Needs a joint ruling. |
| Schema duplicate key | Fixed (found by Codex): `Summary.by_kind` declared `additionalProperties` twice. Kept the count `$ref`; `propertyNames` already limits names to the 14 kinds. The schema now parses under a duplicate-key-rejecting reader. |
| Album metadata classification | Ruled from evidence (see `docs/reviews/COMPARISON.md`): an `albumData` object, or an object with a nonempty string `title` and no `photoTakenTime`/`url`. This matches immich-go v0.32.0 `isAlbum()`. |
| lone_surrogate_json | A JSON escape that decodes to an unpaired surrogate cannot be written as UTF-8: `invalid_input`/`invalid_json`, like invalid UTF-8 bytes. |
| corrupt_member | A member whose data fails its CRC inside an otherwise valid archive: `invalid_input`/`unsupported_zip` for that member only; discard its partial hash; other members are read. |
| access_denied_page_two | Any 401/403 is exit 4 (PLAN exit table), also midway through paging: `access_denied` at the traversal's stage; suppress absence findings, keep proven matches. Fake status faults take `after` (skip the first N matching requests). |
| supported_versions | Accept Immich 3.2.x, 3.3.x, 3.4.x (Owner request, 2026-12-07). Evidence: OpenAPI specs of v3.2.0, v3.2.4, v3.3.0, v3.3.6, v3.4.0, v3.4.2 are identical for the six allowlisted endpoints and all 44 reachable schemas, except 3.4's new `featureLevel` (not read), new Permission values and PersonResponseDto (unused). Server source for search, search filters, asset mapping, albums and API keys changed only in refactors, shared links and `searchLargeAssets` (unused). Live fixture on real 3.2.4, 3.3.6 and 3.4.2 servers: identical result, complete, 0 key hits. Tested patches: 3.2.4, 3.3.6, 3.4.2; other patches warn. Fixtures: `unsupported_3_1_0`, `unsupported_4_0_0`, `accepted_3_2_4`, `accepted_3_3_0`, `accepted_3_4_5`. |
| folder_of_zips | A directory input whose top level holds `.zip` files is a configuration error (exit 3, no report): it would otherwise report a clean, complete audit with every ZIP ignored. Found by Claude on live 3.4.2; refusal implemented by Codex. Nested ZIPs are not checked (not Takeout parts; avoids a recursive walk). |
