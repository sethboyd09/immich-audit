from __future__ import annotations

from pathlib import Path

import pytest

from immich_audit.cli import main
from immich_audit.config import UsageError, origin_url, parse


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://EXAMPLE.invalid/", "https://example.invalid"),
        ("https://example.invalid/photos/api/", "https://example.invalid/photos"),
        ("http://127.0.0.1:2283/api", "http://127.0.0.1:2283"),
        ("https://[::1]/api/", "https://[::1]"),
    ],
)
def test_url_normalization(raw: str, expected: str) -> None:
    assert origin_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "/relative",
        "ftp://example.invalid",
        "http://user:pass@host",
        "http://host?x=1",
        "http://host#fragment",
        "http://host:bad",
        "http://host/../path",
        "http://host/\\path",
    ],
)
def test_invalid_url(raw: str) -> None:
    with pytest.raises(UsageError):
        origin_url(raw)


def test_argument_order_and_secret_repr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.setenv("IMMICH_API_KEY", "SENTINEL-SECRET")
    common = ["--server", "http://localhost/api", "--out", str(tmp_path / "out.json")]
    a = parse(["scan", "--takeout", f"s={first}", "--takeout", f"s={second}", *common])
    b = parse(["scan", "--takeout", f"s={second}", "--takeout", f"s={first}", *common])
    assert a == b
    assert "SENTINEL-SECRET" not in repr(a)


def test_overlapping_inputs_and_output_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IMMICH_API_KEY", "secret")
    root = tmp_path / "input"
    nested = root / "nested"
    nested.mkdir(parents=True)
    args = ["scan", "--takeout", f"s={root}", "--server", "http://localhost"]
    with pytest.raises(UsageError):
        parse([*args, "--out", str(root / "report.json")])
    with pytest.raises(UsageError):
        parse([*args, "--takeout", f"other={nested}", "--out", str(tmp_path / "out.json")])


@pytest.mark.parametrize("suffix", [".zip", ".ZIP", ".ZiP"])
def test_directory_of_zips_rejected_before_work(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    suffix: str,
) -> None:
    root = tmp_path / "takeout"
    root.mkdir()
    (root / f"takeout-001{suffix}").write_bytes(b"")
    out = tmp_path / "report.json"
    cache = tmp_path / "cache.sqlite"

    def unexpected_work(*args: object, **kwargs: object) -> None:
        pytest.fail("ZIP directory must be rejected before network or report/cache work")

    monkeypatch.setattr("immich_audit.cli.API", unexpected_work)
    monkeypatch.setattr("immich_audit.cli.Working", unexpected_work)
    monkeypatch.setattr("immich_audit.config.tempfile.TemporaryFile", unexpected_work)
    args = [
        "scan",
        "--takeout",
        f"e={root}",
        "--server",
        "http://localhost",
        "--out",
        str(out),
        "--cache",
        str(cache),
    ]
    with pytest.raises(UsageError, match="directory contains ZIP"):
        parse(args)
    assert main(args) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Pass each ZIP with its own --takeout using the same series label" in captured.err
    assert "--takeout e=takeout-001.zip --takeout e=takeout-002.zip" in captured.err
    assert not out.exists()
    assert not cache.exists()


def test_nested_zips_zip_directories_and_direct_zip_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "takeout"
    nested = root / "nested.zip"
    nested.mkdir(parents=True)
    archive = nested / "takeout-001.zip"
    archive.write_bytes(b"")
    monkeypatch.setenv("IMMICH_API_KEY", "SENTINEL-SECRET")
    common = ["--server", "http://localhost", "--out", str(tmp_path / "out.json")]
    assert parse(["scan", "--takeout", f"e={root}", *common]).inputs[0].path == root
    assert parse(["scan", "--takeout", f"e={archive}", *common]).inputs[0].path == archive
