"""Load a known state into the disposable test Immich and write the matching synthetic Takeout.

Never run against a real library: this uploads, creates albums and changes favorites. The key comes from
IMMICH_FIXTURE_KEY; the audit under test gets a separate restricted key.

Expected audit result (see EXPECTED below): one missing photo, one favorite difference, album equal.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import httpx
from PIL import Image

PHOTOS = {  # name: (RGB colour, uploaded, favorite on server)
    "live-exact.jpg": ((10, 90, 200), True, False),
    "live-favorite-differs.jpg": ((200, 120, 10), True, True),
    "live-missing.jpg": ((40, 180, 60), False, False),
}
TAKEN = 1_577_880_000  # 2020-01-01T12:00:00Z
ALBUM = "Live Audit Trip"
EXPECTED = {"complete": True, "exit": 1, "missing": 1, "metadata_differs": 1, "album_missing": 0}


def jpeg(colour: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), colour).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def sidecar(name: str) -> bytes:
    data = {
        "title": name,
        "description": "",
        "photoTakenTime": {"timestamp": str(TAKEN)},
        "geoData": {"latitude": 0.0, "longitude": 0.0},
        "favorited": False,
        "url": "https://photos.google.com/",
    }
    return json.dumps(data).encode()


def write_takeout(root: Path) -> dict[str, bytes]:
    media = {name: jpeg(colour) for name, (colour, _, _) in PHOTOS.items()}
    year = root / "Takeout" / "Google Photos" / "Photos from 2020"
    album = root / "Takeout" / "Google Photos" / ALBUM
    for folder in (year, album):
        folder.mkdir(parents=True, exist_ok=False)
    for name, data in media.items():
        (year / name).write_bytes(data)
        (year / f"{name}.json").write_bytes(sidecar(name))
    (album / "live-exact.jpg").write_bytes(media["live-exact.jpg"])
    (album / "live-exact.jpg.json").write_bytes(sidecar("live-exact.jpg"))
    (album / "metadata.json").write_text(json.dumps({"title": ALBUM}), encoding="utf-8")
    return media


def load(server: str, key: str, media: dict[str, bytes]) -> None:
    stamp = "2020-01-01T12:00:00.000Z"
    with httpx.Client(base_url=server.rstrip("/") + "/api", headers={"x-api-key": key}, timeout=60) as api:
        ids: dict[str, str] = {}
        for name, (_, uploaded, favorite) in PHOTOS.items():
            if not uploaded:
                continue
            response = api.post(
                "/assets",
                files={"assetData": (name, media[name], "image/jpeg")},
                data={
                    "deviceAssetId": hashlib.sha1(media[name], usedforsecurity=False).hexdigest(),
                    "deviceId": "immich-audit-live-loader",
                    "fileCreatedAt": stamp,
                    "fileModifiedAt": stamp,
                },
            )
            response.raise_for_status()
            ids[name] = response.json()["id"]
            api.put("/assets", json={"ids": [ids[name]], "isFavorite": favorite}).raise_for_status()
        albums = api.get("/albums").raise_for_status().json()
        existing = [a["id"] for a in albums if a["albumName"] == ALBUM]
        if existing:
            api.put(f"/albums/{existing[0]}/assets", json={"ids": [ids["live-exact.jpg"]]}).raise_for_status()
        else:
            api.post("/albums", json={"albumName": ALBUM, "assetIds": [ids["live-exact.jpg"]]}).raise_for_status()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--takeout", required=True, type=Path, help="new, empty directory for the Takeout")
    args = parser.parse_args()
    key = os.environ.get("IMMICH_FIXTURE_KEY", "")
    if not key:
        print("set IMMICH_FIXTURE_KEY", file=sys.stderr)
        return 2
    media = write_takeout(args.takeout)
    load(args.server, key, media)
    print(json.dumps(EXPECTED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
