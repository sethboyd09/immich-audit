from __future__ import annotations

import json
import math
from typing import Any

JSON_BYTES = 1024 * 1024
JSON_DEPTH = 32


class InvalidJSON(ValueError):
    pass


class JSONLimit(InvalidJSON):
    pass


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise InvalidJSON("duplicate key")
        result[key] = value
    return result


def _constant(value: str) -> Any:
    raise InvalidJSON("nonfinite number")


def _scan_depth(raw: bytes, max_depth: int) -> None:
    depth = 0
    quoted = False
    escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > max_depth:
                raise JSONLimit("depth limit")
        elif byte in (93, 125):
            depth -= 1


def loads(raw: bytes, *, max_bytes: int = JSON_BYTES, max_depth: int = JSON_DEPTH) -> Any:
    if len(raw) > max_bytes:
        raise JSONLimit("byte limit")
    _scan_depth(raw, max_depth)
    try:
        value: Any = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise InvalidJSON("invalid JSON") from exc
    pending = [(value, 1)]
    while pending:
        item, depth = pending.pop()
        if isinstance(item, (dict, list)):
            if depth > max_depth:
                raise JSONLimit("depth limit")
            children = item.values() if isinstance(item, dict) else item
            pending.extend((child, depth + 1) for child in children)
            if isinstance(item, dict):
                pending.extend((key, depth + 1) for key in item)
        elif isinstance(item, float) and not math.isfinite(item):
            raise InvalidJSON("nonfinite number")
        elif isinstance(item, str) and any(0xD800 <= ord(c) <= 0xDFFF for c in item):
            raise InvalidJSON("invalid Unicode scalar")
    return value


def canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
