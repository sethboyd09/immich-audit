from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Never
from urllib.parse import urlsplit, urlunsplit

import httpx

from . import __version__


class UsageError(ValueError):
    def __init__(self, message: str, *, guidance: str | None = None) -> None:
        super().__init__(guidance or message)
        self.guidance = guidance


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise UsageError("invalid arguments")


@dataclass(frozen=True, slots=True)
class Input:
    series: str
    path: Path
    canonical: str


@dataclass(frozen=True, slots=True)
class Config:
    inputs: list[Input]
    server: str
    out: Path
    cache: Path | None
    profile: str
    text: bool
    key: str = field(repr=False)


def origin_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or "?" in value
            or "#" in value
            or "\\" in value
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise UsageError("invalid server URL")
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise UsageError("invalid server URL")
        path = parsed.path.rstrip("/")
        if path.endswith("/api"):
            path = path[:-4]
        if any(part in {".", ".."} for part in path.split("/")):
            raise UsageError("invalid deployment path")
        host = parsed.hostname.lower()
        if "%" in host:
            raise UsageError("invalid server host")
        if ":" in host:
            host = f"[{host}]"
        netloc = host if port is None else f"{host}:{port}"
        result = urlunsplit((parsed.scheme, netloc, path, "", ""))
        httpx.URL(result)
        return result
    except (ValueError, httpx.InvalidURL) as exc:
        raise UsageError("invalid server URL") from exc


def canonical_path(path: Path) -> str:
    value = path.resolve().as_posix()
    if len(value) > 1 and value[1] == ":":
        value = value[0].upper() + value[1:]
    return value


def contains(parent: Path, child: Path) -> bool:
    return child == parent or parent in child.parents


def parse(argv: list[str] | None = None) -> Config:
    parser = Parser(prog="immich-audit", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    scan = commands.add_parser("scan", allow_abbrev=False)
    scan.add_argument("--version", action="version", version=__version__)
    scan.add_argument("--takeout", action="append", required=True)
    scan.add_argument("--server", required=True)
    scan.add_argument("--out", required=True)
    scan.add_argument("--cache")
    scan.add_argument("--text", action="store_true")
    scan.add_argument("--profile", choices=["immich-go"], default="default")
    args = parser.parse_args(argv)
    server = origin_url(args.server)
    inputs: list[Input] = []
    resolved: list[Path] = []
    for item in args.takeout:
        series, separator, raw = item.partition("=")
        if not separator or not raw or re.fullmatch(r"[A-Za-z0-9_-]+", series) is None:
            raise UsageError("invalid takeout")
        path = Path(os.path.abspath(raw))
        if not path.exists() and not path.is_symlink():
            raise UsageError("input does not exist")
        if path.is_dir() and any(
            child.suffix.lower() == ".zip" and child.is_file() for child in path.iterdir()
        ):
            raise UsageError(
                "takeout directory contains ZIP files",
                guidance=(
                    "Takeout directory contains ZIP files. Pass each ZIP with its own "
                    "--takeout using the same series label "
                    "(for example, --takeout e=takeout-001.zip --takeout e=takeout-002.zip)."
                ),
            )
        root = path.resolve()
        if any(contains(other, root) or contains(root, other) for other in resolved):
            raise UsageError("overlapping inputs")
        resolved.append(root)
        inputs.append(Input(series, path, canonical_path(path)))
    out = Path(args.out).resolve()
    cache = Path(args.cache).resolve() if args.cache else None
    if out.exists() or Path(args.out).is_symlink() or cache == out:
        raise UsageError("invalid output/cache")
    if cache is not None and (cache.is_dir() or Path(args.cache).is_symlink()):
        raise UsageError("invalid cache")
    for root in resolved:
        for destination in (out, cache):
            if destination is not None and (
                root == destination or (root.is_dir() and contains(root, destination))
            ):
                raise UsageError("output/cache overlaps input")
    key = os.environ.get("IMMICH_API_KEY", "")
    if not key and sys.stdin.isatty():
        key = getpass.getpass("Immich API key: ")
    if len(key) < 8 or key.strip() != key or any(ord(c) < 32 or ord(c) > 126 for c in key):
        raise UsageError("API key unavailable or invalid")
    if any(key in s for s in [server, str(out), str(cache), *(i.canonical for i in inputs)]):
        raise UsageError("credential in configuration")
    # Probe the destination without reserving the report name or replacing existing data.
    try:
        with tempfile.TemporaryFile(dir=out.parent):
            pass
        if cache is not None:
            with tempfile.TemporaryFile(dir=cache.parent):
                pass
    except OSError as exc:
        raise UsageError("output/cache unavailable") from exc
    return Config(
        sorted(inputs, key=lambda i: (i.series, i.canonical)),
        server,
        out,
        cache,
        args.profile,
        args.text,
        key,
    )
