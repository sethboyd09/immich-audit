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
request, page and elapsed-time limits produce incomplete coverage. Memory grows
with the number of entries (measured 508 MiB peak at 250,000 entries; see README),
not with media size. There is no memory guarantee for hostile inputs.

## Reporting a vulnerability

Report security problems privately through GitHub: the repository's **Security**
tab, then **Report a vulnerability**. Do not open a public issue for them.

Use synthetic reproductions. Remove API keys, private paths, captions and
coordinates from anything you share. Keep reports and working caches under local
access controls appropriate to their data.
