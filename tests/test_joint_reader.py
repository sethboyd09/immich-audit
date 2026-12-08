from __future__ import annotations

import io
import json
import stat
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import IO, Any
from unittest.mock import Mock

import pytest

from immich_audit import reader
from immich_audit.config import Input
from immich_audit.model import Audit, Entry, Source
from immich_audit.reader import index_inputs, read_entry, unsafe_object
from immich_audit.strict_json import JSONLimit, loads


@pytest.mark.parametrize(
    "data,role",
    [
        (
            {
                "title": "Trip",
                "description": "Holiday",
                "access": "protected",
                "date": {"timestamp": "10"},
                "enrichments": [],
            },
            "album_sidecar",
        ),
        ({"albumData": {"title": "Trip"}}, "album_sidecar"),
        ({"title": "Notes", "extra": 1}, "album_sidecar"),
        ({"title": "a.jpg", "photoTakenTime": {"timestamp": "10"}}, "photo_sidecar"),
        ({"title": "a.jpg", "url": ""}, "photo_sidecar"),
        ({"title": "a.jpg", "photoTakenTime": None}, "photo_sidecar"),
        ({"title": ""}, "ignored"),
        ({"title": 1}, "ignored"),
    ],
)
def test_album_classification_ruling(data: dict[str, Any], role: str) -> None:
    audit = Audit(1)
    entry = Entry(Source("s", "/p", "metadata.json"))
    read_entry(audit, entry, io.BytesIO(json.dumps(data).encode()))
    assert entry.role == role
    assert audit.sidecars_parsed == (0 if role == "ignored" else 1)


def test_depth_limit_precedes_recursive_decoder(monkeypatch: pytest.MonkeyPatch) -> None:
    decoder = Mock(side_effect=AssertionError("decoder reached"))
    monkeypatch.setattr(json, "loads", decoder)
    with pytest.raises(JSONLimit):
        loads(b"[" * 10_000 + b"0" + b"]" * 10_000)
    decoder.assert_not_called()


def test_depth_scan_ignores_escaped_strings() -> None:
    value = {"brackets": '[{\\"}]' * 40}
    assert loads(json.dumps(value).encode(), max_depth=1) == value
    assert loads(b"[" * 32 + b"0" + b"]" * 32)
    with pytest.raises(JSONLimit):
        loads(b"[" * 33 + b"0" + b"]" * 33)


@pytest.mark.parametrize("zipped", [False, True])
@pytest.mark.parametrize("extension", [".jpg", ".json"])
def test_advertised_size_rejected_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, zipped: bool, extension: str
) -> None:
    path = tmp_path / ("input.zip" if zipped else "folder")
    if zipped:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("too-large" + extension, b"12345")
    else:
        path.mkdir()
        (path / ("too-large" + extension)).write_bytes(b"12345")
    monkeypatch.setattr(reader, "MEMBER_BYTES", 4)
    monkeypatch.setattr(reader, "JSON_BYTES", 4)
    opened = Mock(side_effect=AssertionError("oversized entry opened"))
    monkeypatch.setattr(zipfile.ZipFile if zipped else Path, "open", opened)
    audit = Audit(1)
    index_inputs(audit, [Input("s", path, path.as_posix())])
    opened.assert_not_called()
    assert audit.entries_total == 1
    assert audit.input_bytes == audit.media_hashed == 0
    assert audit.entries[0].status == "invalid"
    assert audit.findings[0]["reason"] == "limit_exceeded"


@pytest.mark.parametrize("zipped", [False, True])
def test_ignored_extensions_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, zipped: bool
) -> None:
    path = tmp_path / ("input.zip" if zipped else "folder")
    if zipped:
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("notes.txt", b"12345")
    else:
        path.mkdir()
        (path / "notes.txt").write_bytes(b"12345")
    monkeypatch.setattr(reader, "TOTAL_BYTES", 1)
    opened = Mock(side_effect=AssertionError("ignored entry opened"))
    monkeypatch.setattr(zipfile.ZipFile if zipped else Path, "open", opened)
    audit = Audit(1)
    index_inputs(audit, [Input("s", path, path.as_posix())])
    opened.assert_not_called()
    assert audit.entries_total == 1
    assert audit.input_bytes == 0 and not audit.limitations
    assert audit.entries[0].role == audit.entries[0].status == "ignored"


@pytest.mark.parametrize("error", [EOFError, ValueError])
def test_zip_member_failure_preserves_following_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("broken.jpg", b"bad")
        archive.writestr("valid.jpg", b"good")
    original = reader.read_entry

    def broken(audit: Audit, entry: Entry, stream: IO[bytes]) -> None:
        if entry.name == "broken.jpg":
            raise error("member decode failed")
        original(audit, entry, stream)

    monkeypatch.setattr(reader, "read_entry", broken)
    audit = Audit(1)
    index_inputs(audit, [Input("s", path, path.as_posix())])
    assert [e.status for e in audit.entries] == ["invalid", "processed"]
    assert audit.media_hashed == 1
    assert [f["reason"] for f in audit.findings] == ["unsupported_zip"]
    assert [g["code"] for g in audit.limitations] == ["invalid_input"]


@pytest.mark.parametrize(
    "mode,junction,unsafe",
    [(stat.S_IFREG, False, False), (stat.S_IFDIR, True, True), (stat.S_IFLNK, False, True)],
)
def test_only_symlinks_and_junctions_are_unsafe(
    monkeypatch: pytest.MonkeyPatch, mode: int, junction: bool, unsafe: bool
) -> None:
    info = SimpleNamespace(st_mode=mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
    monkeypatch.setattr(Path, "lstat", Mock(return_value=info))
    monkeypatch.setattr(Path, "is_junction", Mock(return_value=junction))
    assert unsafe_object(Path("placeholder")) is unsafe
