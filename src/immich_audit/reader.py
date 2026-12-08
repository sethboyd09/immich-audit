from __future__ import annotations

import hashlib
import heapq
import re
import stat
import zipfile
import zlib
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import IO

from .config import Input
from .model import EXTENSIONS, Audit, Checks, Entry, Source
from .strict_json import JSON_BYTES, InvalidJSON, JSONLimit, loads

MEMBER_BYTES = 128 * 1024**3
TOTAL_BYTES = 2 * 1024**4
ZIP_ENTRIES = 250_000
RUN_ENTRIES = 1_000_000
CHUNK = 1024 * 1024


class ReadLimit(ValueError):
    pass


def safe_path(name: str) -> bool:
    logical = name.replace("\\", "/")
    return not (
        "\x00" in logical
        or logical.startswith("/")
        or re.match(r"^[A-Za-z]:", logical)
        or ".." in logical.split("/")
    )


def unsafe_object(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or path.is_junction()


def _required(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in (*EXTENSIONS, ".json")


def _advertised_ok(audit: Audit, entry: Entry, size: int) -> bool:
    cap = JSON_BYTES if PurePosixPath(entry.source.path).suffix.lower() == ".json" else MEMBER_BYTES
    if size > cap:
        audit.invalid(entry, "limit_exceeded")
        return False
    return True


def _entry(audit: Audit, inp: Input, path: str, index: int | None = None) -> Entry:
    entry = Entry(Source(inp.series, inp.canonical, path, index))
    audit.entries.append(entry)
    return entry


def _count(audit: Audit) -> bool:
    if audit.entries_total >= RUN_ENTRIES:
        audit.gap("limit_exceeded", "input")
        audit.global_stop = True
        return False
    audit.entries_total += 1
    return audit.time_ok()


def read_entry(audit: Audit, entry: Entry, stream: IO[bytes]) -> None:
    if not _required(entry.source.path):
        return
    extension = PurePosixPath(entry.source.path).suffix.lower()
    media = extension in EXTENSIONS
    json_file = extension == ".json"
    if media:
        entry.role, entry.status = "media", "unresolved"
    digest = hashlib.sha1(usedforsecurity=False)
    buffer = bytearray()
    size = 0
    cap = JSON_BYTES if json_file else MEMBER_BYTES if media else TOTAL_BYTES
    while True:
        if not audit.time_ok():
            entry.status = "unresolved"
            return
        chunk = stream.read(min(CHUNK, cap - size + 1, TOTAL_BYTES - audit.input_bytes + 1))
        if not chunk:
            break
        size += len(chunk)
        audit.input_bytes += len(chunk)
        if audit.input_bytes > TOTAL_BYTES:
            audit.global_stop = True
            raise ReadLimit("run bytes")
        if size > cap:
            raise ReadLimit("member bytes")
        if media:
            digest.update(chunk)
        elif json_file:
            buffer.extend(chunk)
    if media:
        entry.source = replace(entry.source, sha1=digest.hexdigest())
        entry.role, entry.status = "media", "processed"
        entry.checks = Checks("unavailable")
        audit.media_hashed += 1
    elif json_file:
        try:
            value = loads(bytes(buffer))
        except JSONLimit:
            audit.invalid(entry, "limit_exceeded")
            return
        except InvalidJSON:
            audit.invalid(entry, "invalid_json")
            return
        if not isinstance(value, dict):
            return
        if "photoTakenTime" in value or "url" in value:
            entry.role, entry.status = "photo_sidecar", "unresolved"
            entry.data = {
                key: value[key]
                for key in (
                    "title",
                    "trashed",
                    "description",
                    "favorited",
                    "archived",
                    "photoTakenTime",
                    "geoData",
                    "geoDataExif",
                )
                if key in value
            }
        elif isinstance(value.get("albumData"), dict) or (
            isinstance(value.get("title"), str) and bool(value["title"])
        ):
            entry.role, entry.status = "album_sidecar", "processed"
            data = value.get("albumData", value)
            title = data.get("title") if isinstance(data, dict) else None
            entry.data = {"title": title if isinstance(title, str) else None}
        else:
            return
        audit.sidecars_parsed += 1


def _read_folder(audit: Audit, inp: Input) -> None:
    pending: list[tuple[str, Path]] = []
    try:
        for path in inp.path.iterdir():
            heapq.heappush(pending, (path.relative_to(inp.path).as_posix(), path))
    except OSError:
        audit.invalid(_entry(audit, inp, ""), "unreadable")
        return
    while pending and not audit.global_stop:
        logical, path = heapq.heappop(pending)
        if not _count(audit):
            return
        try:
            if not safe_path(logical) or unsafe_object(path):
                audit.invalid(_entry(audit, inp, logical), "unsafe_path")
            elif path.is_dir():
                for child in path.iterdir():
                    heapq.heappush(pending, (child.relative_to(inp.path).as_posix(), child))
            elif path.is_file():
                entry = _entry(audit, inp, logical)
                if not _required(logical) or not _advertised_ok(audit, entry, path.stat().st_size):
                    continue
                try:
                    with path.open("rb") as stream:
                        read_entry(audit, entry, stream)
                except ReadLimit:
                    audit.invalid(entry, "limit_exceeded")
                except OSError:
                    audit.invalid(entry, "unreadable")
            else:
                audit.invalid(_entry(audit, inp, logical), "unsafe_path")
        except OSError:
            audit.invalid(_entry(audit, inp, logical), "unreadable")


def _read_zip(audit: Audit, inp: Input) -> None:
    try:
        with zipfile.ZipFile(inp.path) as archive:
            infos = archive.infolist()
            if len(infos) > ZIP_ENTRIES:
                audit.invalid(_entry(audit, inp, ""), "limit_exceeded")
                return
            for index, info in enumerate(infos):
                if not _count(audit):
                    return
                name = info.orig_filename
                mode = info.external_attr >> 16
                if not safe_path(name) or stat.S_ISLNK(mode):
                    audit.invalid(_entry(audit, inp, name, index), "unsafe_path")
                    continue
                if info.is_dir():
                    continue
                entry = _entry(audit, inp, name.replace("\\", "/"), index)
                if info.flag_bits & 1 or (stat.S_IFMT(mode) not in {0, stat.S_IFREG}):
                    audit.invalid(entry, "unsupported_zip")
                    continue
                if not _required(entry.source.path) or not _advertised_ok(
                    audit, entry, info.file_size
                ):
                    continue
                try:
                    with archive.open(info) as stream:
                        read_entry(audit, entry, stream)
                except ReadLimit:
                    audit.invalid(entry, "limit_exceeded")
                except (
                    zipfile.BadZipFile,
                    NotImplementedError,
                    RuntimeError,
                    zlib.error,
                    EOFError,
                    ValueError,
                ):
                    audit.invalid(entry, "unsupported_zip")
                except OSError:
                    audit.invalid(entry, "unreadable")
                if audit.global_stop:
                    return
    except (zipfile.BadZipFile, zipfile.LargeZipFile, UnicodeError):
        audit.invalid(_entry(audit, inp, ""), "unsupported_zip")
    except OSError:
        audit.invalid(_entry(audit, inp, ""), "unreadable")


def index_inputs(audit: Audit, inputs: list[Input]) -> None:
    audit.stage = "input"
    for inp in inputs:
        if not audit.time_ok():
            break
        try:
            if unsafe_object(inp.path):
                audit.invalid(_entry(audit, inp, ""), "unsafe_path")
            elif inp.path.is_dir():
                _read_folder(audit, inp)
            else:
                _read_zip(audit, inp)
        except OSError:
            audit.invalid(_entry(audit, inp, ""), "unreadable")
    audit.entries.sort(key=lambda e: e.source.key())
