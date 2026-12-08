from __future__ import annotations

import json
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import Audit


@dataclass(frozen=True, slots=True)
class JsonRows:
    """Repeatable report rows, materialized and redacted one at a time."""

    rows: Callable[[], Iterator[dict[str, Any]]]
    key: str | None = field(default=None, repr=False)

    def __iter__(self) -> Iterator[dict[str, Any]]:
        for row in self.rows():
            yield redact(row, self.key) if self.key is not None else row


def redact(value: Any, key: str) -> Any:
    if isinstance(value, str):
        return value.replace(key, "[REDACTED]")
    if isinstance(value, JsonRows):
        return JsonRows(lambda: iter(value), key)
    if isinstance(value, list):
        return [redact(item, key) for item in value]
    if isinstance(value, dict):
        return {redact(k, key): redact(v, key) for k, v in value.items()}
    return value


def storage_json(value: Any, key: str) -> str:
    # Escapes also preserve filesystem names containing undecodable byte surrogates in SQLite.
    return json.dumps(redact(value, key), sort_keys=True, separators=(",", ":"), allow_nan=False)


class Working:
    def __init__(self, path: Path | None, key: str) -> None:
        self._temporary: tempfile.TemporaryDirectory[str] | None = None
        self._connection: sqlite3.Connection | None = None
        self._key = key
        self.path = path

    def open(self) -> None:
        if self.path is None:
            self._temporary = tempfile.TemporaryDirectory(prefix="immich-audit-")
            self.path = Path(self._temporary.name) / "working.sqlite"
        self._connection = sqlite3.connect(self.path)
        # No previous run's inventory or hashes can certify this run's input bytes.
        self._connection.executescript("""
            PRAGMA journal_mode=DELETE;
            DROP TABLE IF EXISTS audit_observations;
            DROP TABLE IF EXISTS audit_assets;
            DROP TABLE IF EXISTS audit_findings;
            DROP TABLE IF EXISTS audit_associations;
            CREATE TABLE audit_observations (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE audit_assets (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE audit_findings (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE audit_associations (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
        """)
        self._connection.commit()

    def snapshot(self, audit: Audit) -> None:
        connection = self._connection
        assert connection is not None
        with connection:
            connection.execute("DELETE FROM audit_observations")
            connection.execute("DELETE FROM audit_assets")
            connection.execute("DELETE FROM audit_findings")
            connection.execute("DELETE FROM audit_associations")
            connection.executemany(
                "INSERT INTO audit_observations VALUES (?, ?)",
                ((i, storage_json(e.json(), self._key)) for i, e in enumerate(audit.entries)),
            )
            connection.executemany(
                "INSERT INTO audit_assets VALUES (?, ?)",
                (
                    (a.id, storage_json({"asset": a.json(), "actual": a.actual}, self._key))
                    for a in audit.assets.values()
                ),
            )
            connection.executemany(
                "INSERT INTO audit_findings VALUES (?, ?)",
                ((i, storage_json(dict(f), self._key)) for i, f in enumerate(audit.findings)),
            )
            connection.executemany(
                "INSERT INTO audit_associations VALUES (?, ?)",
                (
                    (
                        i,
                        storage_json(
                            {
                                "source": e.source.json(),
                                "media": [m.source.json() for m in e.associated],
                            },
                            self._key,
                        ),
                    )
                    for i, e in enumerate(audit.entries)
                    if e.associated
                ),
            )

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
