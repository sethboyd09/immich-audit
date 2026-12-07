# Conformance suite

Portable black-box tests shared by every implementation. They run an installed `immich-audit` executable and check its exit code, stdout and JSON report. They never import implementation code.

| Path | Owner | What it is |
|---|---|---|
| `../docs/contract/report.schema.json` | Claude | JSON Schema (2020-12) for report schema_version 1 |
| `fake_immich.py` | Claude | Local HTTP server that imitates Immich 3.4.2 from a state file, with fault injection |
| `test_conformance.py`, `conftest.py` | Claude | pytest runner: `pytest conformance --cli "<command prefix>"` |
| `fixtures/build_fixtures.py` | Codex | Builds every case's Takeout inputs deterministically into `build/fixtures/<case>/` |
| `fixtures/media/` | Codex | Small committed seed media (generated, provenance in `fixtures/media/PROVENANCE.md`) |
| `fixtures/manifest.json` | Codex | List of cases with inputs, fake-server state and expected outcomes |
| `samples/immich-3.4.2-responses.json` | Claude | Real responses captured from the test server, the model for `fake_immich.py` |

Run: `python conformance/fixtures/build_fixtures.py` then `pytest conformance --cli "path/to/immich-audit"`.

## Manifest format (`fixtures/manifest.json`)

```json
{
  "manifest_version": 1,
  "cases": [
    {
      "id": "basic_exact_match",
      "description": "One photo with a full-name sidecar, present in Immich with equal metadata.",
      "takeout": [{"series": "s1", "input": "part1.zip"}],
      "args": [],
      "server": { ...server state, see below... },
      "expect": {
        "exit": 0,
        "complete": true,
        "stdout_text": null,
        "by_kind": {"missing": 0},
        "findings": [
          {"kind": "missing", "reason": "no_content_checksum_match", "confidence": "exact",
           "takeout_paths": ["Takeout/Google Photos/Photos from 2019/b.jpg"],
           "immich_ids": [], "field": null, "album_title": null}
        ],
        "limitations": [{"code": "association_candidate", "stage": "compare"}],
        "observations": [{"path": "Takeout/Google Photos/Photos from 2019/a.jpg", "role": "media", "status": "processed",
                          "checks": {"capture_time": "equal"}}]
      }
    }
  ]
}
```

- `takeout[].input` is relative to `build/fixtures/<case id>/`. The runner passes `--takeout SERIES=<absolute path>` in manifest order, and again in reversed order for the order-invariance check.
- `args` are extra CLI arguments, for example `["--profile", "immich-go"]` or `["--text"]`.
- `expect.by_kind` lists only the kinds the case checks. Kinds not listed are not checked.
- `expect.findings` is the **exact** set of findings, compared on the projected keys shown (`takeout_paths` and `immich_ids` sorted). The runner compares no other finding fields. Use `"findings": null` to skip.
- `expect.limitations` is the exact set of `(code, stage)` pairs, or null to skip.
- `expect.observations` lists observations to check by path; only the listed keys and check fields are compared.

## Server state format (`case.server`)

```json
{
  "version": {"major": 3, "minor": 4, "patch": 2},
  "user_id": "u-owner",
  "key_permissions": ["asset.read", "album.read", "user.read"],
  "assets": [
    {"id": "a-1", "owner_id": "u-owner", "media": "Takeout/Google Photos/Photos from 2019/a.jpg",
     "original_file_name": "a.jpg", "file_created_at": "2019-05-04T10:20:30.000Z",
     "is_favorite": false, "visibility": "timeline", "is_trashed": false,
     "latitude": 40.5, "longitude": -3.25, "description": "hello",
     "live_photo_video_id": null}
  ],
  "albums": [{"id": "al-1", "name": "Trip", "owner_id": "u-owner", "asset_ids": ["a-1"]}],
  "faults": []
}
```

- `media` names a file inside the case's built Takeout (the first input that contains it); the fake server computes the base64 SHA-1 checksum from those bytes. `sha1_hex` can be given instead, for a server asset with no Takeout counterpart.
- `latitude`, `longitude`, `description` null means no EXIF value. `exif: false` makes `exifInfo` null.
- Asset IDs and user IDs may be any string; the fake server does not require UUIDs.
- `faults` inject failures. Each fault is an object with `type`:
  - `{"type": "status", "path": "/api/search/metadata", "status": 503, "times": 1}` returns the status for the first N matching requests (with `Retry-After: 1` for 429/503).
  - `{"type": "repeat_cursor"}` returns the same `nextCursor` forever.
  - `{"type": "redirect", "path": "/api/users/me", "to": "http://127.0.0.2:9/api/users/me"}`.
  - `{"type": "reflect_key", "path": "/api/albums", "status": 500}` returns an error body that contains the received API key.
  - `{"type": "page_size", "size": 2}` caps search pages at 2 items, to test pagination.
  - `{"type": "malformed", "path": "/api/search/metadata"}` returns invalid JSON.

The runner sets `IMMICH_API_KEY` to a sentinel value and asserts it never appears in stdout, stderr, the report or the cache.
