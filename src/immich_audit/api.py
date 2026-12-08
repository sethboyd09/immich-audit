from __future__ import annotations

import asyncio
import base64
import binascii
import heapq
import re
import sys
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from .metadata import actual_field
from .model import EMPTY_FIELDS, FIELDS, Asset, Audit
from .strict_json import InvalidJSON, JSONLimit, loads

RETRY_STATUSES = {429, 502, 503, 504}
HTTP_BYTES = 64 * 1024**2
PAGE_LIMIT = 100_000
OPERATION_SECONDS = 120.0
TESTED_PATCHES = {2: 4, 3: 6, 4: 2}


class APIError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def retry_delay(attempt: int, value: str | None, now: datetime | None = None) -> float:
    delay = float(attempt + 1)
    if value is None:
        return delay
    if re.fullmatch(r"[0-9]+", value.strip()):
        return max(delay, float(value))
    try:
        instant = parsedate_to_datetime(value)
        if instant.tzinfo is None:
            return delay
        remaining = (instant - (now or datetime.now(UTC))).total_seconds()
        return max(delay, remaining)
    except (TypeError, ValueError, OverflowError):
        return delay


def contains_secret(value: Any, key: str) -> bool:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and key in item:
            return True
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


class API:
    def __init__(
        self, server: str, key: str, audit: Audit, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._base = server + "/api"
        self._key = key
        self.audit = audit
        self.requests = 0
        self.pages = 0
        self._runner = asyncio.Runner()
        self.client = httpx.AsyncClient(
            headers={"x-api-key": key},
            follow_redirects=False,
            verify=True,
            timeout=httpx.Timeout(connect=10, pool=10, read=60, write=60),
            trust_env=False,
            transport=transport,
        )

    def close(self) -> None:
        try:
            self._runner.run(self.client.aclose())
        finally:
            self._runner.close()

    def _allow(self, method: str, path: str, body: dict[str, Any] | None) -> None:
        gets = {"/server/version", "/api-keys/me", "/users/me", "/albums"}
        detail = re.fullmatch(r"/assets/[^/?#\\]+", path) is not None and path.rsplit("/", 1)[
            -1
        ] not in {".", ".."}
        if method == "GET" and (path in gets or detail) and body is None:
            return
        if method == "POST" and path == "/search/metadata" and body is not None:
            if set(body) not in (
                {"size", "withExif", "withStacked", "filter"},
                {"size", "withExif", "withStacked", "filter", "cursor"},
            ):
                raise APIError("internal_error")
            filt = body.get("filter")
            if (
                body.get("size") == 1000
                and body.get("withExif") is True
                and body.get("withStacked") is True
                and isinstance(filt, dict)
                and filt.get("trashedAt") == {"eq": None}
                and set(filt) <= {"trashedAt", "albumIds"}
                and (
                    "albumIds" not in filt
                    or (
                        isinstance(filt["albumIds"], dict)
                        and set(filt["albumIds"]) == {"any"}
                        and isinstance(filt["albumIds"]["any"], list)
                        and len(filt["albumIds"]["any"]) == 1
                        and isinstance(filt["albumIds"]["any"][0], str)
                    )
                )
                and ("cursor" not in body or isinstance(body["cursor"], str))
            ):
                return
        raise APIError("internal_error")

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        self._allow(method, path, body)
        if self.audit.denied:
            raise APIError("access_denied")
        run_remaining = self.audit.started + 86400 - time.monotonic()
        seconds = min(OPERATION_SECONDS, run_remaining)
        failure = "limit_exceeded" if run_remaining <= OPERATION_SECONDS else "request_failed"
        if seconds <= 0 or self.audit.global_stop:
            self.audit.global_stop = True
            raise APIError("limit_exceeded")
        try:
            return self._runner.run(self._deadline_request(method, path, body, seconds, failure))
        except TimeoutError as exc:
            raise self._expired(failure) from exc

    def _expired(self, code: str) -> APIError:
        if code == "limit_exceeded":
            self.audit.global_stop = True
        return APIError(code)

    async def _deadline_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        seconds: float,
        failure: str,
    ) -> Any:
        # Cancellation bounds stalled headers and body reads as well as retry sleeps.
        async with asyncio.timeout(seconds):
            return await self._request(method, path, body, time.monotonic() + seconds, failure)

    async def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        deadline: float,
        failure: str,
    ) -> Any:
        for attempt in range(3):
            if self.audit.global_stop or time.monotonic() >= self.audit.started + 86400:
                raise self._expired("limit_exceeded")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._expired(failure)
            wait = float(attempt + 1)
            try:
                self.requests += 1
                timeout = httpx.Timeout(
                    connect=min(10, remaining),
                    pool=min(10, remaining),
                    read=min(60, remaining),
                    write=min(60, remaining),
                )
                async with self.client.stream(
                    method, self._base + path, json=body, timeout=timeout
                ) as response:
                    if response.status_code in {401, 403}:
                        self.audit.denied = True
                        raise APIError("access_denied")
                    if response.status_code in RETRY_STATUSES:
                        wait = retry_delay(attempt, response.headers.get("Retry-After"))
                    elif response.status_code != 200:
                        raise APIError("request_failed")
                    else:
                        raw = bytearray()
                        async for chunk in response.aiter_bytes():
                            if time.monotonic() >= deadline:
                                raise self._expired(failure)
                            if len(raw) + len(chunk) > HTTP_BYTES:
                                raise APIError("limit_exceeded")
                            raw.extend(chunk)
                        if time.monotonic() >= deadline:
                            raise self._expired(failure)
                        # Reject reflected credentials before any server data can enter working state.
                        if self._key.encode() in raw:
                            raise APIError("invalid_response")
                        try:
                            value = loads(bytes(raw), max_bytes=HTTP_BYTES)
                            if contains_secret(value, self._key):
                                raise APIError("invalid_response")
                            if time.monotonic() >= deadline:
                                raise self._expired(failure)
                            return value
                        except JSONLimit as exc:
                            raise APIError("limit_exceeded") from exc
                        except InvalidJSON as exc:
                            raise APIError("invalid_response") from exc
            except httpx.DecodingError as exc:
                raise APIError("invalid_response") from exc
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                pass
            if attempt == 2:
                raise APIError("request_failed")
            if time.monotonic() + wait >= deadline:
                raise self._expired(failure)
            await asyncio.sleep(wait)
        raise APIError("request_failed")

    def preflight(self) -> bool:
        self.audit.stage = "preflight"
        try:
            version = self.request("GET", "/server/version")
            if not isinstance(version, dict) or any(
                type(version.get(k)) is not int or version[k] < 0
                for k in ("major", "minor", "patch")
            ):
                raise APIError("invalid_response")
            self.audit.version = ".".join(str(version[k]) for k in ("major", "minor", "patch"))
            prerelease = version.get("prerelease")
            if prerelease is not None and not isinstance(prerelease, str):
                raise APIError("invalid_response")
            if prerelease:
                self.audit.version += "-" + prerelease
            if version["major"] != 3 or version["minor"] not in TESTED_PATCHES or prerelease:
                self.audit.denied = True
                raise APIError("unsupported_version")
            tested_patch = TESTED_PATCHES[version["minor"]]
            if version["patch"] != tested_patch:
                print(
                    f"Warning: Immich adapter tested on 3.{version['minor']}.{tested_patch}.",
                    file=sys.stderr,
                )
            key = self.request("GET", "/api-keys/me")
            permissions = key.get("permissions") if isinstance(key, dict) else None
            if not isinstance(permissions, list) or any(
                not isinstance(p, str) for p in permissions
            ):
                raise APIError("invalid_response")
            if "all" not in permissions and not {"asset.read", "album.read", "user.read"} <= set(
                permissions
            ):
                self.audit.denied = True
                raise APIError("access_denied")
            user = self.request("GET", "/users/me")
            if not isinstance(user, dict) or not isinstance(user.get("id"), str) or not user["id"]:
                raise APIError("invalid_response")
            self.audit.owner = user["id"]
            self.audit.preflight_ok = True
            return True
        except APIError as exc:
            self.audit.gap(exc.code, "preflight")
            return False

    def accept_asset(self, raw: Any) -> Asset | None:
        if not isinstance(raw, dict):
            raise ValueError("invalid asset")
        if not isinstance(raw.get("ownerId"), str) or type(raw.get("isTrashed")) is not bool:
            raise ValueError("invalid scope")
        if (
            raw["ownerId"] != self.audit.owner
            or raw["isTrashed"]
            or raw.get("visibility") == "locked"
        ):
            asset_id = raw.get("id")
            previous = self.audit.assets.get(asset_id) if isinstance(asset_id, str) else None
            if previous is not None:
                previous.changed = True
                self.audit.assets_complete = False
                raise APIError("inventory_changed")
            return None
        if any(
            not isinstance(raw.get(k), str) or not raw[k]
            for k in ("id", "originalFileName", "checksum", "updatedAt")
        ):
            raise ValueError("invalid asset")
        live = raw.get("livePhotoVideoId")
        if live is not None and (not isinstance(live, str) or not live):
            raise ValueError("invalid link")
        checksum = base64.b64decode(raw["checksum"], validate=True)
        if len(checksum) != 20 or base64.b64encode(checksum).decode() != raw["checksum"]:
            raise ValueError("invalid checksum")
        actual: dict[str, Any] = {}
        invalid: set[str] = set()
        for field in FIELDS:
            try:
                actual[field] = actual_field(raw, field)
            except (ValueError, OverflowError):
                invalid.add(field)
        used = {
            k: raw.get(k)
            for k in (
                "ownerId",
                "id",
                "originalFileName",
                "updatedAt",
                "isTrashed",
                "visibility",
                "livePhotoVideoId",
                "checksum",
                "fileCreatedAt",
                "isFavorite",
            )
        }
        exif = raw.get("exifInfo")
        used["exifInfo"] = (
            {k: exif.get(k) for k in ("latitude", "longitude", "description")}
            if isinstance(exif, dict)
            else None
        )
        used["actual"] = actual
        assert self.audit.owner is not None
        return Asset(
            raw["id"],
            self.audit.owner,
            raw["originalFileName"],
            checksum.hex(),
            live,
            used,
            actual,
            invalid_fields=invalid if invalid else EMPTY_FIELDS,
        )

    def remember(self, asset: Asset) -> bool:
        previous = self.audit.assets.get(asset.id)
        if previous is None:
            self.audit.assets[asset.id] = asset
            return True
        if previous.signature != asset.signature:
            previous.changed = True
            self.audit.assets_complete = False
            return False
        return True

    def traverse(self, album_id: str | None = None) -> tuple[set[str], bool]:
        stage = "membership" if album_id is not None else "assets"
        self.audit.stage = stage
        seen_ids: set[str] = set()
        in_scope: set[str] = set()
        cursors: set[str] = set()
        cursor: str | None = None
        failure: str | None = None
        try:
            while True:
                if self.pages >= PAGE_LIMIT:
                    self.audit.global_stop = True
                    raise APIError("limit_exceeded")
                body: dict[str, Any] = {
                    "size": 1000,
                    "withExif": True,
                    "withStacked": True,
                    "filter": {"trashedAt": {"eq": None}},
                }
                if album_id is not None:
                    body["filter"]["albumIds"] = {"any": [album_id]}
                if cursor is not None:
                    body["cursor"] = cursor
                self.pages += 1
                page = self.request("POST", "/search/metadata", body)
                assets = page.get("assets") if isinstance(page, dict) else None
                if not isinstance(assets, dict) or not isinstance(assets.get("items"), list):
                    raise APIError("invalid_response")
                for raw in assets["items"]:
                    try:
                        asset = self.accept_asset(raw)
                        raw_id = raw.get("id")
                        if not isinstance(raw_id, str) or not raw_id:
                            raise ValueError("invalid ID")
                        if raw_id in seen_ids:
                            failure = "inventory_changed"
                        seen_ids.add(raw_id)
                        if asset is not None:
                            if asset.invalid_fields:
                                failure = failure or "invalid_response"
                            if album_id is not None and asset.id not in self.audit.assets:
                                asset.changed = True
                                self.audit.assets_complete = False
                                failure = "inventory_changed"
                            if not self.remember(asset):
                                failure = "inventory_changed"
                            in_scope.add(asset.id)
                    except (ValueError, binascii.Error, OverflowError) as exc:
                        code = exc.code if isinstance(exc, APIError) else "invalid_response"
                        failure = code if code == "inventory_changed" else failure or code
                if "nextCursor" not in assets:
                    raise APIError("invalid_response")
                next_cursor = assets["nextCursor"]
                if next_cursor is None:
                    break
                if not isinstance(next_cursor, str) or not next_cursor or next_cursor in cursors:
                    raise APIError("invalid_response")
                cursors.add(next_cursor)
                cursor = next_cursor
            if failure:
                raise APIError(failure)
            return in_scope, True
        except APIError as exc:
            self.audit.gap(exc.code, stage, album_id=album_id)
            return in_scope, False

    def linked_details(self) -> bool:
        complete = True
        visited: set[str] = set()
        pending = list(
            {a.live for a in self.audit.assets.values() if a.live is not None}
            - self.audit.assets.keys()
        )
        heapq.heapify(pending)
        while pending and not self.audit.denied and not self.audit.global_stop:
            asset_id = heapq.heappop(pending)
            if asset_id in visited or asset_id in self.audit.assets:
                continue
            visited.add(asset_id)
            self.audit.stage = "asset_detail"
            try:
                if asset_id in {".", ".."}:
                    raise APIError("invalid_response")
                raw = self.request("GET", "/assets/" + quote(asset_id, safe=""))
                asset = self.accept_asset(raw)
                if not isinstance(raw, dict) or raw.get("id") != asset_id:
                    raise APIError("invalid_response")
                if asset is not None and not self.remember(asset):
                    raise APIError("inventory_changed")
                if asset is not None and asset.live is not None and asset.live not in visited:
                    heapq.heappush(pending, asset.live)
                if asset is not None and asset.invalid_fields:
                    raise APIError("invalid_response")
            except (ValueError, binascii.Error, OverflowError) as exc:
                code = exc.code if isinstance(exc, APIError) else "invalid_response"
                self.audit.gap(code, "asset_detail", asset_id=asset_id)
                complete = False
        return complete and not self.audit.denied and not self.audit.global_stop

    def albums(self) -> tuple[dict[str, dict[str, Any]], bool]:
        self.audit.stage = "albums"
        result: dict[str, dict[str, Any]] = {}
        try:
            rows = self.request("GET", "/albums")
            if not isinstance(rows, list):
                raise APIError("invalid_response")
            for raw in rows:
                if not isinstance(raw, dict) or not isinstance(raw.get("albumUsers"), list):
                    raise APIError("invalid_response")
                owners: list[str] = []
                for user in raw["albumUsers"]:
                    if not isinstance(user, dict):
                        raise APIError("invalid_response")
                    if user.get("role") == "owner":
                        record = user.get("user")
                        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                            raise APIError("invalid_response")
                        owners.append(record["id"])
                if len(owners) != 1:
                    raise APIError("invalid_response")
                if owners[0] != self.audit.owner:
                    continue
                if (
                    not isinstance(raw.get("id"), str)
                    or not raw["id"]
                    or not isinstance(raw.get("albumName"), str)
                    or type(raw.get("assetCount")) is not int
                    or raw["assetCount"] < 0
                ):
                    raise APIError("invalid_response")
                if raw["id"] in result:
                    raise APIError("inventory_changed")
                result[raw["id"]] = {
                    "id": raw["id"],
                    "owner": owners[0],
                    "title": raw["albumName"],
                    "count": raw["assetCount"],
                }
            return result, True
        except APIError as exc:
            self.audit.gap(exc.code, "albums")
            return result, False
