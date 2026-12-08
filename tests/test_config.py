from __future__ import annotations

from pathlib import Path

import pytest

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
