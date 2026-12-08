"""A local stand-in for the Immich 3.4.2 API, driven by a conformance case's server state.

Response shapes follow samples/immich-3.4.2-responses.json, captured from a real 3.4.2 server.
Only the endpoints in PLAN.md's allowlist exist; any other request is recorded as a violation.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self

ALLOWED = {
    ("GET", "/api/server/version"),
    ("GET", "/api/api-keys/me"),
    ("GET", "/api/users/me"),
    ("GET", "/api/albums"),
    ("POST", "/api/search/metadata"),
}
ASSET_DETAIL_PREFIX = "/api/assets/"
MAX_SEARCH_SIZE = 1000
DEFAULT_SEARCH_SIZE = 250


@dataclass
class Recorded:
    method: str
    path: str
    api_key: str | None
    body: Any


@dataclass
class FakeState:
    server: dict[str, Any]
    api_key: str
    media_root: Path
    requests: list[Recorded] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    fault_hits: dict[int, int] = field(default_factory=dict)
    fault_seen: dict[int, int] = field(default_factory=dict)
    served: dict[str, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def checksum(self, asset: dict[str, Any]) -> str:
        if "sha1_hex" in asset:
            return base64.b64encode(bytes.fromhex(asset["sha1_hex"])).decode()
        # Immich identifies content by SHA-1; this is interoperability, not a security use.
        digest = hashlib.sha1(read_media(self.media_root, asset["media"]), usedforsecurity=False).digest()
        return base64.b64encode(digest).decode()


def read_media(root: Path, logical_path: str) -> bytes:
    """Find a member by logical path in the case's built inputs (folders first, then ZIPs, sorted)."""
    for candidate in sorted(root.iterdir()):
        if candidate.is_dir():
            target = candidate / logical_path
            if target.is_file():
                return target.read_bytes()
        elif candidate.suffix == ".zip":
            with zipfile.ZipFile(candidate) as archive:
                # First entry with that name: archive.read(name) would return the last duplicate.
                first = next((i for i in archive.infolist() if i.filename == logical_path), None)
                if first is not None:
                    return archive.read(first)
    raise FileNotFoundError(f"server state references media not in the built takeout: {logical_path}")


def asset_json(state: FakeState, a: dict[str, Any], detail: bool) -> dict[str, Any]:
    exif: dict[str, Any] | None = None
    if a.get("exif", True):
        exif = {
            "make": None,
            "model": None,
            "exifImageWidth": None,
            "exifImageHeight": None,
            "fileSizeInByte": None,
            "orientation": None,
            "dateTimeOriginal": None,
            "modifyDate": None,
            "timeZone": None,
            "lensModel": None,
            "fNumber": None,
            "focalLength": None,
            "iso": None,
            "exposureTime": None,
            "latitude": a.get("latitude"),
            "longitude": a.get("longitude"),
            "city": None,
            "state": None,
            "country": None,
            "description": a.get("description"),
            "projectionType": None,
            "rating": None,
        }
    served = state.served.get(a["id"], 0)
    state.served[a["id"]] = served + 1
    change = next(
        (f for f in state.server.get("faults", []) if f["type"] == "change_asset" and f["asset_id"] == a["id"]),
        None,
    )
    if change is not None and served >= 1:
        a = {**a, "updated_at": change["updated_at"], **change.get("fields", {})}
    visibility = a.get("visibility", "timeline")
    body: dict[str, Any] = {
        "id": a["id"],
        "createdAt": "2026-12-07T00:00:00.000Z",
        "ownerId": a["owner_id"],
        "libraryId": None,
        "type": "VIDEO" if a.get("type") == "VIDEO" else "IMAGE",
        "originalPath": f"/data/upload/{a['owner_id']}/{a['id']}",
        "originalFileName": a["original_file_name"],
        "originalMimeType": "application/octet-stream",
        "thumbhash": None,
        "fileCreatedAt": a["file_created_at"],
        "fileModifiedAt": a["file_created_at"],
        "localDateTime": a["file_created_at"],
        "updatedAt": a.get("updated_at", "2026-12-07T00:00:00.000Z"),
        "isFavorite": a.get("is_favorite", False),
        "isArchived": visibility == "archive",
        "isTrashed": a.get("is_trashed", False),
        "visibility": visibility,
        "duration": None,
        "exifInfo": exif,
        "livePhotoVideoId": a.get("live_photo_video_id"),
        "people": [],
        "checksum": a.get("checksum_override") or state.checksum(a),
        "isOffline": False,
        "hasMetadata": True,
        "duplicateId": None,
        "resized": True,
        "width": None,
        "height": None,
        "isEdited": False,
    }
    for key in a.get("omit_fields", []):
        body.pop(key, None)
    if detail:
        body["owner"] = {"id": a["owner_id"]}
        body["stack"] = None
        body["tags"] = []
    return body


def album_json(al: dict[str, Any]) -> dict[str, Any]:
    return {
        "albumName": al["name"],
        "albumThumbnailAssetId": None,
        "albumUsers": [{"role": "owner", "user": {"id": al["owner_id"], "name": "", "email": ""}}],
        "assetCount": len(al.get("asset_ids", [])),
        "createdAt": "2026-12-07T00:00:00.000Z",
        "description": "",
        "endDate": None,
        "hasSharedLink": False,
        "id": al["id"],
        "isActivityEnabled": True,
        "lastModifiedAssetTimestamp": None,
        "order": "desc",
        "shared": False,
        "startDate": None,
        "updatedAt": "2026-12-07T00:00:00.000Z",
    }


def search(state: FakeState, body: dict[str, Any]) -> tuple[int, Any]:
    size = body.get("size", DEFAULT_SEARCH_SIZE)
    if not isinstance(size, int) or not 1 <= size <= MAX_SEARCH_SIZE:
        return 400, {
            "message": "Validation failed",
            "errors": [{"path": ["size"], "code": "too_big"}],
        }
    filt = body.get("filter") or {}
    flat_keys = {
        "page",
        "albumIds",
        "takenAfter",
        "takenBefore",
        "isFavorite",
        "withDeleted",
    } & body.keys()
    if flat_keys and filt:
        state.violations.append(f"mixed flat and structured search fields: {sorted(flat_keys)}")
    if "filter" not in body:
        state.violations.append("search without structured filter")

    faults = state.server.get("faults", [])
    assets = [a for a in state.server["assets"] if a.get("visibility") != "locked" and not a.get("detail_only", False)]
    if body.get("withStacked") is not True:
        state.violations.append("search without withStacked=true")
        assets = [a for a in assets if not a.get("stacked", False)]
    if filt.get("trashedAt") == {"eq": None}:
        assets = [a for a in assets if not a.get("is_trashed", False)]
    else:
        state.violations.append("search without filter.trashedAt.eq=null")
    album_filter = filt.get("albumIds")
    if album_filter is not None:
        wanted = album_filter.get("any", [])
        albums = {al["id"]: al for al in state.server.get("albums", [])}
        for album_id in wanted:
            if album_id not in albums:
                return 400, {"message": "Not found or no album.read access"}
        member_ids = {aid for album_id in wanted for aid in albums[album_id].get("asset_ids", [])}
        assets = [a for a in assets if a["id"] in member_ids]
    assets.sort(key=lambda a: a["id"])

    def has(kind: str) -> bool:
        return any(f["type"] == kind for f in faults)

    page_cap = next((f["size"] for f in faults if f["type"] == "page_size"), None)
    effective = min(size, page_cap) if page_cap else size
    cursor = body.get("cursor")
    if has("repeat_cursor") and cursor == REPEAT_TOKEN:
        return 200, search_page([], len(assets), REPEAT_TOKEN, None)
    if has("empty_page") and cursor is None:
        return 200, search_page([], len(assets), encode_offset(0), "2")
    offset = int(base64.b64decode(cursor).decode()) if cursor else 0
    start_at = 0 if has("repeat_asset_id") and offset == effective else offset
    page = assets[start_at : start_at + effective]
    next_offset = offset + effective
    next_cursor = encode_offset(next_offset) if next_offset < len(assets) else None
    if has("repeat_cursor"):
        next_cursor = REPEAT_TOKEN
    items = [asset_json(state, a, detail=False) for a in page]
    next_page = None if next_cursor is None else str(offset // effective + 2)
    return 200, search_page(items, len(assets), next_cursor, next_page)


REPEAT_TOKEN = "cmVwZWF0"  # noqa: S105 - opaque cursor, not a secret


def encode_offset(offset: int) -> str:
    return base64.b64encode(str(offset).encode()).decode()


def search_page(items: list[Any], total: int, next_cursor: str | None, next_page: str | None) -> dict[str, Any]:
    return {
        "albums": {"total": 0, "count": 0, "items": [], "facets": []},
        "assets": {
            "total": total,
            "count": len(items),
            "items": items,
            "facets": [],
            "nextPage": next_page,
            "nextCursor": next_cursor,
        },
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "fake-immich/3.4.2"
    state: FakeState

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(
        self,
        status: int,
        body: Any,
        headers: dict[str, str] | None = None,
        raw: bytes | None = None,
    ) -> None:
        payload = raw if raw is not None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def _handle(self, method: str) -> None:
        state = self.state
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw_body) if raw_body else None
        except json.JSONDecodeError:
            body = None
        path = self.path.split("?", 1)[0]
        key = self.headers.get("x-api-key")
        with state.lock:
            state.requests.append(Recorded(method, path, key, body))
            allowed = (method, path) in ALLOWED or (method == "GET" and path.startswith(ASSET_DETAIL_PREFIX))
            if not allowed:
                state.violations.append(f"non-allowlisted request {method} {path}")
                self._send(404, {"message": "Not Found"})
                return
            filt = body.get("filter") if isinstance(body, dict) else None
            albums_sel = filt.get("albumIds") if isinstance(filt, dict) else None
            searched_albums = albums_sel.get("any", []) if isinstance(albums_sel, dict) else []
            for index, fault in enumerate(state.server.get("faults", [])):
                if fault.get("path") not in (None, path):
                    continue
                if "album_id" in fault and fault["album_id"] not in searched_albums:
                    continue
                seen = state.fault_seen.get(index, 0)
                state.fault_seen[index] = seen + 1
                if seen < fault.get("after", 0):
                    continue
                hits = state.fault_hits.get(index, 0)
                if fault["type"] == "status" and hits < fault.get("times", 1):
                    state.fault_hits[index] = hits + 1
                    retry = {"Retry-After": str(fault.get("retry_after", 1))}
                    self._send(fault["status"], {"message": "fault"}, retry if fault["status"] in (429, 503) else {})
                    return
                if fault["type"] == "partial_response" and hits < fault.get("times", 1):
                    state.fault_hits[index] = hits + 1
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100000")
                    self.end_headers()
                    self.wfile.write(b'{"assets": {"items": [')
                    self.wfile.flush()
                    self.close_connection = True
                    return
                if fault["type"] == "redirect":
                    self._send(302, {}, {"Location": fault["to"]})
                    return
                if fault["type"] == "reflect_key":
                    self._send(fault.get("status", 500), {"message": f"bad key {key}"})
                    return
                if fault["type"] == "malformed":
                    self._send(200, None, raw=b'{"assets": {"items": [')
                    return
        if key != state.api_key:
            self._send(401, {"message": "Invalid API key"})
            return
        server = state.server
        perms = server.get("key_permissions", ["asset.read", "album.read", "user.read"])

        def needs(perm: str) -> bool:
            if "all" in perms or perm in perms:
                return True
            self._send(403, {"message": f"Missing required permission: {perm}"})
            return False

        if path == "/api/server/version":
            v = server.get("version", {"major": 3, "minor": 4, "patch": 2})
            self._send(
                200,
                {
                    "major": v["major"],
                    "minor": v["minor"],
                    "patch": v["patch"],
                    "prerelease": v.get("prerelease"),
                    "featureLevel": 2,
                },
            )
        elif path == "/api/api-keys/me":
            self._send(
                200,
                {
                    "id": "key-1",
                    "name": "audit",
                    "permissions": perms,
                    "createdAt": "2026-12-07T00:00:00.000Z",
                    "updatedAt": "2026-12-07T00:00:00.000Z",
                },
            )
        elif path == "/api/users/me":
            if needs("user.read"):
                self._send(
                    200,
                    {
                        "id": server.get("user_id", "u-owner"),
                        "email": "owner@example.invalid",
                        "name": "Owner",
                        "isAdmin": False,
                    },
                )
        elif path == "/api/albums":
            if needs("album.read"):
                self._send(200, [album_json(al) for al in server.get("albums", [])])
        elif path.startswith(ASSET_DETAIL_PREFIX):
            if needs("asset.read"):
                asset_id = path[len(ASSET_DETAIL_PREFIX) :]
                match = next((a for a in server["assets"] if a["id"] == asset_id), None)
                if match is None or match.get("visibility") == "locked":
                    self._send(400, {"message": "Not found or no asset.read access"})
                else:
                    self._send(200, asset_json(state, match, detail=True))
        elif path == "/api/search/metadata" and needs("asset.read"):
            status, payload = search(state, body or {})
            self._send(status, payload)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


class FakeImmich:
    """Context manager running the fake server on a free localhost port."""

    def __init__(self, server_state: dict[str, Any], api_key: str, media_root: Path) -> None:
        self.state = FakeState(server_state, api_key, media_root)
        handler = type("BoundHandler", (Handler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host!s}:{port}"

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
