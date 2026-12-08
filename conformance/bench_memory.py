"""Opt-in peak-memory benchmark (PLAN.md: target <= 512 MiB peak RSS).

Builds a synthetic Takeout ZIP with N photo+sidecar pairs and a fake server
holding every other photo, runs the audit once, and prints peak working set.
Windows only: reads PeakWorkingSetSize of the base interpreter running the audit.

    python -I bench_memory.py --python <venv>/Scripts/python.exe --entries 50000 --work <empty dir>
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import subprocess
import sys
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from fake_immich import FakeImmich

KEY = "bench-key-0123456789abcdefghijklmnopqrstuvwxyz"


class Counters(ctypes.Structure):
    _fields_ = [  # noqa: RUF012 - ctypes layout
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def peak_bytes(handle: int) -> int:
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(  # type: ignore[attr-defined]
        wintypes.HANDLE(handle), ctypes.byref(counters), counters.cb
    )
    if not ok:
        raise OSError("GetProcessMemoryInfo failed")
    return int(counters.PeakWorkingSetSize)


def real_interpreter(venv_python: Path) -> list[str]:
    """A Windows venv python.exe is a redirector; measure the base interpreter instead."""
    venv = venv_python.parent.parent
    cfg = dict(
        line.split(" = ", 1) for line in (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines() if " = " in line
    )
    base = str(Path(cfg["home"]) / "python.exe")
    site_packages = str(venv / "Lib" / "site-packages")
    code = (
        "import runpy, site, sys; site.addsitedir(sys.argv[1]); del sys.argv[1]; "
        "runpy.run_module('immich_audit', run_name='__main__', alter_sys=True)"
    )
    return [base, "-I", "-c", code, site_packages]


def build(work: Path, entries: int) -> tuple[Path, list[dict[str, object]]]:
    archive_path = work / "part1.zip"
    assets: list[dict[str, object]] = []
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for index in range(entries):
            name = f"Takeout/Google Photos/Photos from 2019/img{index:07d}.jpg"
            data = b"\xff\xd8\xff\xe0" + index.to_bytes(8, "big") + b"\x00" * 52
            archive.writestr(name, data)
            sidecar = {
                "title": name.rsplit("/", 1)[1],
                "photoTakenTime": {"timestamp": str(1556965230 + index)},
                "description": "",
                "favorited": False,
            }
            archive.writestr(name + ".json", json.dumps(sidecar))
            if index % 2 == 0:
                stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(1556965230 + index))
                assets.append(
                    {
                        "id": f"a-{index}",
                        "owner_id": "u-owner",
                        "media": name,
                        "sha1_hex": hashlib.sha1(data, usedforsecurity=False).hexdigest(),
                        "original_file_name": name.rsplit("/", 1)[1],
                        "file_created_at": stamp,
                        "is_favorite": False,
                        "visibility": "timeline",
                        "is_trashed": False,
                        "latitude": None,
                        "longitude": None,
                        "description": "",
                        "live_photo_video_id": None,
                    }
                )
    return archive_path, assets


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, help="the build's venv python.exe")
    parser.add_argument("--entries", type=int, default=50_000)
    parser.add_argument("--work", required=True, type=Path, help="new, empty directory")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=False)
    archive_path, assets = build(args.work, args.entries)
    server = {
        "version": {"major": 3, "minor": 4, "patch": 2},
        "user_id": "u-owner",
        "key_permissions": ["asset.read", "album.read", "user.read"],
        "assets": assets,
        "albums": [],
        "faults": [],
    }
    with FakeImmich(server, KEY, args.work) as fake:
        started = time.monotonic()
        process = subprocess.Popen(  # noqa: S603 - fixed argv from the operator
            [
                *real_interpreter(Path(args.python)),
                "scan",
                "--takeout",
                f"s1={archive_path}",
                "--server",
                fake.url,
                "--out",
                str(args.work / "report.json"),
            ],
            env={"IMMICH_API_KEY": KEY, "SYSTEMROOT": __import__("os").environ["SYSTEMROOT"]},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        _, err = process.communicate(timeout=3600)
        elapsed = time.monotonic() - started
        peak = peak_bytes(int(process._handle))  # type: ignore[attr-defined]  # noqa: SLF001
    result = {
        "entries": args.entries * 2,
        "server_assets": len(assets),
        "exit": process.returncode,
        "seconds": round(elapsed, 1),
        "peak_mib": round(peak / 2**20, 1),
        "requests": len(fake.state.requests),
    }
    print(json.dumps(result))
    if process.returncode not in (0, 1):
        print(err.decode("utf-8", "replace")[-2000:], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
