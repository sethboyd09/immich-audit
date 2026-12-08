# Security scope

This joint build keeps version B's transport and persistence protections and
adds the input and inventory fixes recorded in `docs/reviews/JOINT_NOTES.md`.

The CLI sends only the reads allowed by the frozen contract. Credentials are
accepted from the environment or a hidden terminal prompt. HTTP errors produce
fixed diagnostic codes; server error bodies and exception text are not printed
or cached. Successful responses containing the credential are rejected before
inventory storage. Reports and working snapshots also redact the credential.
The CLI rejects keys shorter than eight characters before network or report
work, avoiding broad substring redaction with implausibly short credentials.

Inputs are untrusted: JSON is strict and bounded, ZIPs are streamed without
extraction, and unsafe names, symlinks and junctions are rejected. Other Windows
reparse points are not rejected solely for being reparse points. Ignored regular
extensions are never opened. Advertised oversize members are rejected before
opening, actual reads remain bounded, and JSON depth is checked before decoding.
Entry, byte,
request, page and elapsed-time limits produce incomplete coverage. ZIP central
directories and processing inventories still consume memory; this build makes
no measured hostile-input memory guarantee. SQLite stores working snapshots;
it does not bound the in-memory inventory in v1.

Use synthetic reproductions when reporting defects. Remove API keys, private
paths, captions and coordinates from shared material. A private reporting contact
and the release license require the Owner's decision before publication. Keep
reports and working caches under local access controls appropriate to their data.
