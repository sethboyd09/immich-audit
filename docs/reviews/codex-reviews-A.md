# Codex (OpenAI) reviews version A (Claude, commit 9d0921f)

2026-12-07. Codex wrote this review in a read-only sandbox; Claude (Anthropic) saved it here unchanged.

I recommend **B’s orchestration as the integration base**, merging several parts of A. A has contract violations that the passing fixtures do not expose; B also shares some weaknesses.

I reviewed frozen A `9d0921f` and B `167741e` against the plan, standards, and conformance assertions. These findings are source-traced: Python execution is denied in this sandbox, so I could not run new reproducers or measure performance. Read-only access also prevented saving the review under `docs/reviews/` or updating the vault.

All finding locations below refer to `impl-claude/src/immich_audit/`.

1. **High — Unresolved source album titles can produce `complete=true`.**  
   `audit.py:329`, `audit.py:495`, `audit.py:642`: empty/conflicting titles enter `unresolved_dirs`, but no ambiguity finding or limitation is added. Completeness depends only on limitations.

   **Failing input:** an otherwise empty input containing `Album/metadata.json` with `{"title":""}`. The album observation becomes unresolved, yet the run exits 0 with complete coverage. Two metadata files supplying different titles have the same gap.

   **Conformance misses it.** Add `empty_album_title` and `conflicting_album_metadata`; require `association_ambiguous`, exit 2, blocked album checks. B handles this better.

2. **High — Scope changes during membership enumeration evade change detection.**  
   `audit.py:249`: membership records are filtered out before comparison with their first inventory observation.

   **Failing scenario:** asset `a-1` initially belongs to the key owner; a membership response returns that same ID with another owner and changed `updatedAt`. A skips it, leaves the original record usable, and can report a definite membership absence with complete coverage.

   **Conformance misses it.** Extend `inventory_changed` so the later response changes `ownerId`; assert changed-asset blocking and no membership absence. **B shares this ordering weakness.**

3. **High — Later changes do not invalidate previously emitted album findings.**  
   `audit.py:379`, `audit.py:391`, `audit.py:280`: membership differences are emitted while traversals are still running. The final album relist merely adds a limitation.

   **Failing scenarios:** an empty album produces `album_membership_missing`, then the relist shows its count changed; or a second album traversal marks an asset changed after the first album emitted an absence for it. Earlier findings/checks remain definite.

   **Conformance misses both sequences.** Add a two-album fixture with a late asset change, and an album-list-change fault. Require affected checks to become blocked and unsupported absence findings to disappear. B delays membership comparison and handles these cases better, although its early `album_missing` emission also needs review.

4. **High — Malformed server metadata is silently accepted.**  
   `immich.py:192`, `immich.py:195`, `immich.py:206`: longitude booleans pass; coordinate ranges are unchecked; non-string descriptions become empty strings; arbitrary visibility strings become “not archived.”

   **Failing input:** a matching asset has EXIF `{latitude:10, longitude:true}` and the source expects `(10,1)`. A considers GPS equal and can report complete coverage. Similarly, `description:17` becomes `""`.

   **Conformance misses these server-side types.** Add malformed actual GPS, description, and visibility cases. Require `invalid_response`, blocked affected fields, and preservation of independent valid comparisons. B’s validation and per-field error handling are stronger.

5. **High — Malformed album ownership becomes an ordinary absence.**  
   `immich.py:287`, `immich.py:297`: zero or multiple recognized owners produce `owner_id=None`; the album is then silently excluded.

   **Failing input:** a server album named `Trip` has an empty `albumUsers` array. A can emit `album_missing` for source album `Trip` with complete coverage instead of marking the album traversal malformed. Duplicate album IDs are also accepted.

   **Conformance misses these malformed lists.** Add missing-owner and duplicate-ID album responses; require `invalid_response` or `inventory_changed`, respectively, and suppress absence claims. B already validates these conditions.

6. **Medium — Invalid capture-time containers become unavailable without an error.**  
   `sidecar.py:109`: a non-object `photoTakenTime` becomes `stamp=None`, which bypasses the invalid-field branch.

   **Failing input:** `{"photoTakenTime":false}` paired by full filename. A silently accepts unavailable capture time and can report complete coverage.

   **Conformance misses this shape.** Add boolean/string/list capture-time containers; require `invalid_input` for `capture_time`, unresolved status, and blocked capture checks. B rejects these containers.

7. **Medium — JSON containing a title is classified too broadly.**  
   `sidecar.py:50`: any object containing `title` becomes album metadata, whereas the contract specifies a title-only object or an `albumData` object.

   **Failing input:** an unrelated JSON file containing `{"title":"Notes","extra":1}` produces source album evidence and potentially `album_missing`.

   **Conformance misses it.** Add that object as an ignored observation with no album findings. B uses the narrower classification.

8. **Medium — Access denial discards proven positive matches.**  
   `audit.py:197`, `audit.py:211`, `audit.py:223`: the search result is assigned only after traversal returns, and the checksum lookup is populated only after linked-detail reads finish.

   **Failing scenario:** inventory successfully returns a still image, then its linked-video detail returns 403. The still remains in `in_scope`, but its checksum never enters `by_sha`; its observation loses a proven match. A 403 on a later inventory page loses earlier pages similarly.

   **Conformance misses late authorization failures.** Add `linked_detail_403_preserves_still` and a second-page 403 fixture. Require exit 4, no further requests, and retention of earlier matches. B preserves these records better.

9. **High — Root links and aliased destinations bypass path protection.**  
   `cli.py:69`, `cli.py:105`, `inputs.py:94`: validation uses lexical absolute paths, and input roots are followed without rejecting symlinks/junctions.

   **Failing scenarios:** supply a directory symlink as the input root; or point an external `--cache` symlink into an input directory. A follows the former and can write through the latter. On Linux, folder child names containing backslash traversal components also bypass `unsafe_name()`.

   **Conformance misses these variants.** Existing link cases cover children. Add root-link inputs, an aliased cache destination, and a POSIX backslash-name case. B’s existing root/path checks are a better starting point.

10. **High — Cache failure leaves a newly published report despite exit 3.**  
    `cli.py:189`: A publishes the report before attempting the cache write.

    **Failing input:** use an existing directory as `--cache`. Validation accepts it; the report is saved; SQLite fails; A exits 3 while leaving the new report behind. This directly violates the exit-3 contract.

    **Conformance misses cache write failures.** Add `cache_is_directory`; require exit 3 and no new report. B opens/writes its cache before publishing the report.

11. **Medium — Strict JSON misses overflowing numbers and unsafe Unicode scalars.**  
    `strictjson.py:62`, `cli.py:132`: `parse_constant` rejects literal Infinity/NaN, but does not reject `1e400`, which Python parses as infinity. Escaped lone surrogates are also accepted.

    **Failing inputs:** `{"unknown":1e400}` can be ignored with complete coverage; a server `originalFileName` containing escaped `\ud800` reaches report encoding and raises an uncaught `UnicodeEncodeError`.

    **Conformance misses these forms.** Add exponent overflow and escaped-surrogate cases. Reject malformed JSON values and verify report serialization remains bounded and recoverable. B’s JSON validation is stronger.

12. **Medium — Blocked fields can leave media marked processed.**  
    `audit.py:560`: the no-server-match branch sets blocked checks without setting `unresolved`.

    **Failing input:** a full-name sidecar supplies an invalid favorite value, with an empty server inventory. The media has a blocked favorite check but status `processed`.

    **Conformance misses this combination.** Existing invalid-field fixtures assert the sidecar status. Add the unmatched variant and assert the media status is unresolved. B handles this more consistently.

13. **High — Secret protection covers error bodies but not successful data or representations.**  
    `immich.py:50`, `immich.py:82`, `cli.py:132`, `cli.py:149`: `Client`’s generated representation includes the key. Successful server strings and source paths are serialized without credential checks.

    **Failing scenario:** a 200 asset response sets `originalFileName` to the sentinel key. A writes it into the report. An input filename containing the sentinel also reaches the report and optional cache.

    **Conformance misses successful reflection.** Its reflection fixture uses an error response. Add 200-response and source-name reflection cases, plus a representation assertion. B explicitly checks successful responses and redacts persisted output.

14. **High — Operation and run deadlines are not enforced as specified.**  
    `immich.py:102`, `immich.py:115`, `audit.py:669`: the operation deadline is checked only after decoded body chunks arrive. No 24-hour run limit is enforced.

    **Failing scenario:** a server trickles incomplete response headers frequently enough to avoid HTTPX’s inactivity timeout. A never reaches its wall-deadline check. Separately, input hashing/pairing can continue beyond 24 hours.

    **Conformance misses these timing paths.** Add a slow-header fault to the opt-in HTTP suite and clock-controlled deadline regressions. B’s cancellation-based HTTP deadline is the stronger implementation; CPU work still needs cooperative run checks.

15. **High — Global exhaustion loses discovered observations and does not stop the run.**  
    `inputs.py:137`, `inputs.py:149`, `inputs.py:168`, `inputs.py:99`, `audit.py:275`: folder files are accumulated before being read. Entry-budget exhaustion abandons that list, and the audit subsequently starts network enumeration.

    **Failing scenario:** a folder exceeds one million entries. Many already discovered files have no observations, the counter increments beyond the limit, and network work continues. A 2-TiB exhaustion similarly loses the current entry’s observation. Search-page exhaustion also permits later network work.

    **Conformance misses global exhaustion.** A small regression can reduce budgets internally and use three files; the portable opt-in suite should exercise the fixed limits. Require unresolved observations for discovered entries, a gap for undiscovered work, and no subsequent network requests. B’s stop/state handling is better.

16. **High — SQLite does not bound working memory.**  
    `inputs.py:214`, `audit.py:651`, `cli.py:132`, `cli.py:145`: all decoded documents, inventory, observations, and findings stay in memory. SQLite receives a final hash export. Report publication additionally builds a complete JSON string and encoded byte buffer.

    **Failing workload:** 600 valid, unrecognized JSON files near 1 MiB each retain roughly 600 MiB of string payload alone until indexing finishes. One million entries also accumulate multiple in-memory representations.

    **Conformance misses resource scaling.** Add the 600-document case and the planned million-entry/20-GiB measurements. **B also retains its working inventory in memory:** its SQLite snapshots do not satisfy the intended database-backed architecture.

17. **Medium — Pairing and conflict detection have avoidable quadratic work.**  
    `pairing.py:80`, `pairing.py:83`, `audit.py:530`: every sidecar scans every medium in its directory, repeatedly rebuilding filename sets. Hash-group conflicts compare every supplied value against every other value.

    **Failing workload:** 25,000 media plus 25,000 exact sidecars in one directory cause 625 million tier-1 candidate checks. A large equal-content group repeats quadratic field comparisons even when every expectation agrees.

    **Conformance misses scaling.** Add opt-in doubling benchmarks and large identical-expectation groups. B’s filename indexes and linear conflict checks are materially better.

A also has useful advantages that should survive integration:

- **`model.py`:** frozen, slotted, typed value records and explicit literals are clearer than B’s broadly mutable records and string/`Any` contracts. Slots also avoid per-instance dictionaries.
- **`strictjson.py`:** the pre-parse depth scan rejects excessive nesting before recursive decoding. Merge this with B’s finite-number and Unicode validation.
- **`inputs.py`:** advertised-size rejection avoids reading an obviously oversized media member. B currently discovers that limit by reading up to it.
- **`sidecar.py` / `pairing.py`:** A retains the valid capture timestamp separately from profile comparison expectations. Thus an `immich-go` zero timestamp can remain association evidence; B removes it before sidecar-only album matching.
- **Metadata comparison:** A determines candidate confidence from the sidecars supplying the particular field. B’s occurrence-wide candidate flag can downgrade an exact capture-time difference because an unrelated candidate sidecar supplied another field.
- **Album comparison:** A propagates sidecar-only album evidence onto the corresponding media observations outside that album directory. B currently updates album checks only for media physically in the album directory.
- **Reporting:** A’s typed finding/limitation records make ordering, deduplication, and references easier to inspect. B’s streamed publication is better for memory.

The conformance runner should also compare `expected`/`actual` values and identify observations by the full Source key. Its current finding projection omits those values, and its path-only observation dictionary collapses duplicate paths across parts or series.

| Module area | Take A, take B, or merge | Reason |
|---|---|---|
| CLI/configuration | Take B | Stronger URL, credential, root-path, and destination validation; earlier cache failure detection. |
| Input reading/hashing | Merge | Start with B’s entry preservation and stop handling; retain A’s advertised-size rejection. |
| Strict JSON | Merge | A’s pre-parse depth scan plus B’s finite-number, Unicode, and conversion-error handling. |
| HTTP transport | Take B | Cancellation deadline, request-shape validation, and successful-response secret checks. |
| Server inventory/state | Take B | Better retention of partial inventory, raw used fields, and per-field validity; fix scope-transition detection. |
| Report value types | Take A | Typed, immutable, slotted Source/Asset/Finding/Limitation records provide stronger interfaces. |
| Source metadata/profile | Merge | B’s stricter validation with A’s separate association timestamp. |
| Sidecar pairing/relations | Merge | B’s indexed lookup with A’s association evidence details and typed results. |
| Metadata comparison | Merge | B’s linear conflict detection and field blocking with A’s field-specific confidence. |
| Albums | Merge | B’s deferred membership comparison plus A’s linked-album observation propagation; fix late invalidation in both. |
| Report publication | Merge | B’s streaming/escaping and secret handling with A’s typed report records. |
| SQLite working state | Merge | Use B’s early lifecycle, but make SQLite authoritative; neither snapshot/export design bounds inventory memory. |
| Tests | Merge | Preserve useful tests from both and add the missing semantic, failure-sequence, secret, and resource fixtures above. |