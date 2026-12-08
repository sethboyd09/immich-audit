from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from immich_audit.api import API, APIError, retry_delay
from immich_audit.model import Audit

KEY = "PRIVATE-SENTINEL-do-not-leak"


def asset(asset_id: str = "a", **updates: Any) -> dict[str, Any]:
    return {
        "id": asset_id,
        "ownerId": "owner",
        "originalFileName": "a.jpg",
        "checksum": base64.b64encode(b"a" * 20).decode(),
        "updatedAt": "2026-01-01T00:00:00Z",
        "fileCreatedAt": "2019-01-01T00:00:00Z",
        "isTrashed": False,
        "isFavorite": False,
        "visibility": "timeline",
        **updates,
    }


def test_retry_exhaustion_never_leaks(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_sleep(delay: float) -> None:
        return None

    monkeypatch.setattr("immich_audit.api.asyncio.sleep", no_sleep)

    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError(KEY)

    api = API("https://example.invalid", KEY, Audit(1), httpx.MockTransport(handle))
    try:
        with pytest.raises(APIError, match="^request_failed$") as caught:
            api.request("GET", "/server/version")
        assert api.requests == 3
        assert KEY not in str(caught.value)
        assert KEY not in repr(api)
    finally:
        api.close()


@pytest.mark.parametrize("status", [401, 403, 302, 400, 500])
def test_nonretry_statuses(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, json={"message": KEY}, headers={"Location": "https://other.invalid"}
        )

    audit = Audit(1)
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        with pytest.raises(APIError) as caught:
            api.request("GET", "/server/version")
        assert api.requests == 1
        assert audit.denied == (status in {401, 403})
        assert KEY not in str(caught.value)
    finally:
        api.close()


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_retry_status_then_success(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("immich_audit.api.asyncio.sleep", record_sleep)
    count = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(status if count < 3 else 200, json={"ok": True})

    api = API("https://example.invalid", KEY, Audit(1), httpx.MockTransport(handle))
    try:
        assert api.request("GET", "/server/version") == {"ok": True}
        assert sleeps == [1, 2]
        assert api.requests == 3
    finally:
        api.close()


def test_retry_after_outside_deadline_does_not_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("immich_audit.api.asyncio.sleep", record_sleep)

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Retry-After": "121"}, json={})

    api = API("https://example.invalid", KEY, Audit(1), httpx.MockTransport(handle))
    try:
        with pytest.raises(APIError, match="request_failed"):
            api.request("GET", "/server/version")
        assert api.requests == 1 and sleeps == []
    finally:
        api.close()


@pytest.mark.parametrize(
    "raw",
    [
        b"{broken",
        b'{"x":1,"x":2}',
        json.dumps({"message": KEY}).encode(),
        ('{"message":"' + "".join(f"\\u{ord(c):04x}" for c in KEY) + '"}').encode(),
    ],
)
def test_bad_success_response_is_not_retried(raw: bytes) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=raw)

    api = API("https://example.invalid", KEY, Audit(1), httpx.MockTransport(handle))
    try:
        with pytest.raises(APIError, match="invalid_response"):
            api.request("GET", "/server/version")
        assert api.requests == 1
    finally:
        api.close()


def test_retry_after_parsing() -> None:
    assert retry_delay(0, "10") == 10
    assert retry_delay(1, "0") == 2
    assert retry_delay(0, "nonsense") == 1


def test_preflight_order_and_permission_gate() -> None:
    paths: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        body: Any = (
            {"major": 3, "minor": 4, "patch": 2}
            if len(paths) == 1
            else {
                "permissions": ["asset.read", "album.read"],
            }
        )
        return httpx.Response(200, json=body)

    audit = Audit(1)
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        assert not api.preflight()
        assert paths == ["/api/server/version", "/api/api-keys/me"]
        assert audit.denied and not audit.entries
    finally:
        api.close()


def test_empty_cursor_page_continues() -> None:
    bodies: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "assets": {
                    "items": [] if len(bodies) == 1 else [asset()],
                    "nextCursor": "opaque" if len(bodies) == 1 else None,
                    "nextPage": "ignore",
                }
            },
        )

    audit = Audit(1, owner="owner")
    api = API("https://example.invalid", KEY, audit, httpx.MockTransport(handle))
    try:
        assert api.traverse() == ({"a"}, True)
        assert "cursor" not in bodies[0]
        assert bodies[1]["cursor"] == "opaque"
        assert bodies[0]["withStacked"] is True
    finally:
        api.close()


def test_first_record_retained_and_change_blocked() -> None:
    audit = Audit(1, owner="owner")
    api = API("https://example.invalid", KEY, audit)
    try:
        first = api.accept_asset(asset())
        second = api.accept_asset(asset(isFavorite=True))
        assert first is not None and second is not None
        assert api.remember(first)
        assert not api.remember(second)
        assert audit.assets["a"] is first
        assert first.actual["favorite"] is False
        assert first.changed
    finally:
        api.close()


def test_invalid_metadata_keeps_valid_identity_and_other_fields() -> None:
    audit = Audit(1, owner="owner")
    api = API("https://example.invalid", KEY, audit)
    try:
        record = api.accept_asset(asset(isFavorite="not a boolean"))
        assert record is not None
        assert record.invalid_fields == {"favorite"}
        assert record.actual["capture_time"] == 1546300800
        assert record.sha1 == (b"a" * 20).hex()
    finally:
        api.close()


def test_mutation_and_search_shape_refused_before_request() -> None:
    api = API("https://example.invalid", KEY, Audit(1))
    try:
        with pytest.raises(APIError, match="internal_error"):
            api.request("POST", "/albums", {})
        with pytest.raises(APIError, match="internal_error"):
            api.request("POST", "/search/metadata", {"page": 1})
        assert api.requests == 0
    finally:
        api.close()


def test_wall_deadline_cancels_stalled_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class StalledBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            await asyncio.sleep(3600)
            yield b"{}"

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=StalledBody())

    monkeypatch.setattr("immich_audit.api.OPERATION_SECONDS", 0.01)
    api = API("https://example.invalid", KEY, Audit(1), httpx.MockTransport(handle))
    try:
        with pytest.raises(APIError, match="request_failed"):
            api.request("GET", "/server/version")
        assert api.requests == 1
    finally:
        api.close()
