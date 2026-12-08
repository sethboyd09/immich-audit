from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from immich_audit import reader
from immich_audit.config import Input
from immich_audit.model import Audit, Entry, Source
from immich_audit.reader import index_inputs, read_entry, safe_path
from immich_audit.strict_json import JSON_BYTES, InvalidJSON, JSONLimit, loads


@pytest.mark.parametrize(
    "raw",
    [b'{"a":1,"a":2}', b'{"v":NaN}', b'{"v":Infinity}', b'{"v":1e999}', b'"\xff"', b'"\\ud800"'],
)
def test_strict_json_rejects(raw: bytes) -> None:
    with pytest.raises(InvalidJSON):
        loads(raw)


def test_json_size_inclusive() -> None:
    assert loads(b"{}" + b" " * (JSON_BYTES - 2)) == {}
    with pytest.raises(JSONLimit):
        loads(b"{}" + b" " * (JSON_BYTES - 1))


def test_container_depth_inclusive() -> None:
    assert loads(b"[" * 32 + b"0" + b"]" * 32)
    with pytest.raises(JSONLimit):
        loads(b"[" * 33 + b"0" + b"]" * 33)


@given(st.lists(st.integers(min_value=-(10**12), max_value=10**12), max_size=50))
def test_json_roundtrip(values: list[int]) -> None:
    import json

    assert loads(json.dumps(values).encode()) == values


@pytest.mark.parametrize(
    "name", ["../x.jpg", "a\\..\\x.jpg", "/a.jpg", "C:a.jpg", "\\\\host\\a.jpg", "x\x00.jpg"]
)
def test_unsafe_paths(name: str) -> None:
    assert not safe_path(name)


def test_read_media_hashes_bytes_without_sidecar() -> None:
    data = b"synthetic media" * 200
    audit = Audit(1)
    entry = Entry(Source("s", "/input.zip", "UPPER.JPG", 0))
    read_entry(audit, entry, io.BytesIO(data))
    assert entry.role == "media"
    assert entry.source.sha1 == hashlib.sha1(data, usedforsecurity=False).hexdigest()
    assert audit.input_bytes == len(data)


def test_zip_directory_indexes_and_duplicate_names(tmp_path: Path) -> None:
    path = tmp_path / "parts.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("directory/", "")
        archive.writestr("directory/a.jpg", b"a")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("directory/a.jpg", b"b")
    audit = Audit(1)
    index_inputs(audit, [Input("s", path, path.as_posix())])
    assert audit.entries_total == 3
    assert [e.source.entry for e in audit.entries] == [1, 2]
    assert len({e.source.sha1 for e in audit.entries}) == 2


def test_global_byte_limit_is_visible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "TOTAL_BYTES", 4)
    root = tmp_path / "folder"
    root.mkdir()
    (root / "a.jpg").write_bytes(b"12345")
    audit = Audit(1)
    index_inputs(audit, [Input("s", root, root.as_posix())])
    assert audit.global_stop
    assert audit.media_hashed == 0
    assert audit.entries[0].source.sha1 is None
    assert audit.limitations[0]["code"] == "limit_exceeded"


def test_folder_global_lexical_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "folder"
    (root / "a").mkdir(parents=True)
    (root / "a" / "x.jpg").write_bytes(b"nested")
    (root / "a.jpg").write_bytes(b"sibling")
    monkeypatch.setattr(reader, "RUN_ENTRIES", 2)
    audit = Audit(1)
    index_inputs(audit, [Input("s", root, root.as_posix())])
    assert [e.source.path for e in audit.entries] == ["a.jpg"]
    assert audit.limitations[0]["code"] == "limit_exceeded"


def test_folder_link_not_followed(tmp_path: Path) -> None:
    root = tmp_path / "folder"
    root.mkdir()
    target = tmp_path / "target.jpg"
    target.write_bytes(b"private")
    try:
        (root / "link.jpg").symlink_to(target)
    except OSError:
        pytest.skip("symlink privilege unavailable")
    audit = Audit(1)
    index_inputs(audit, [Input("s", root, root.as_posix())])
    assert audit.media_hashed == 0
    assert audit.findings[0]["reason"] == "unsafe_path"
