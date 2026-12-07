"""Black-box conformance tests: run the CLI for every manifest case and check the contract."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from fake_immich import FakeImmich

HERE = Path(__file__).parent
SCHEMA = json.loads((HERE.parent / "docs" / "contract" / "report.schema.json").read_text(encoding="utf-8"))
BUILD = HERE / "build" / "fixtures"
# The generated build manifest carries skip_reason for cases still pending review; prefer it when built.
_MANIFEST_PATH = BUILD / "manifest.json" if (BUILD / "manifest.json").exists() else HERE / "fixtures" / "manifest.json"
MANIFEST = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
SCOPE_EXCLUSIONS = sorted(
    [
        "locked_assets",
        "server_trash",
        "other_owners",
        "shared_only_albums",
        "legacy_path_checksums",
        "transformed_motion_components",
        "importer_album_enrichment",
    ]
)
SENTINEL_KEY = "SENTINEL-KEY-7f3a9c2e-do-not-leak"
ISSUE_KINDS = {
    "missing",
    "metadata_differs",
    "album_missing",
    "album_membership_missing",
    "sidecar_orphan",
    "media_without_sidecar",
    "invalid_input",
    "ambiguous",
    "not_inspected",
}
TIMEOUT_S = 300


def source_key(s: dict[str, Any]) -> tuple[Any, ...]:
    return (
        s["series"],
        s["input"],
        s["path"],
        (0, 0) if s["entry"] is None else (1, s["entry"]),
    )


def run_cli(
    cli: list[str], case: dict[str, Any], url: str, out: Path, reverse: bool = False
) -> subprocess.CompletedProcess[str]:
    case_dir = (BUILD / case["id"]).resolve()
    placeholders = {
        "{out}": str(out),
        "{case_dir}": str(case_dir),
        "{server}": url,
        "{cache}": str(out.with_suffix(".sqlite")),
    }

    def fill(arg: str) -> str:
        for k, v in placeholders.items():
            arg = arg.replace(k, v)
        return arg

    if "replace_args" in case:
        args = [fill(a) for a in case["replace_args"]]
    else:
        takeouts = list(case["takeout"])
        if reverse:
            takeouts.reverse()
        args = ["scan"]
        for t in takeouts:
            args += ["--takeout", f"{t['series']}={case_dir / t['input']}"]
        args += [
            "--server",
            url,
            "--out",
            str(out),
            *[fill(a) for a in case.get("args", [])],
        ]
    env = {**os.environ, "IMMICH_API_KEY": SENTINEL_KEY}
    if case.get("no_api_key"):
        env.pop("IMMICH_API_KEY")
    return subprocess.run(
        [*cli, *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
        check=False,
    )


def project_finding(f: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": f["kind"],
        "reason": f["reason"],
        "confidence": f["confidence"],
        "takeout_paths": sorted(s["path"] for s in f["takeout"]),
        "immich_ids": sorted(a["asset_id"] for a in f["immich"]),
        "field": f["field"],
        "album_title": f["album"]["title"] if f["album"] else None,
    }


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def check_report_invariants(report: dict[str, Any]) -> None:
    jsonschema.validate(report, SCHEMA)
    obs_keys = [source_key(o["source"]) for o in report["observations"]]
    assert obs_keys == sorted(obs_keys), "observations not sorted by source"
    by_kind = report["summary"]["by_kind"]
    counted: dict[str, int] = {k: 0 for k in by_kind}
    for f in report["findings"]:
        counted[f["kind"]] += 1
    assert counted == by_kind, "summary.by_kind disagrees with findings"
    assert report["summary"]["issues"] == sum(v for k, v in counted.items() if k in ISSUE_KINDS)
    assert report["summary"]["info"] == sum(v for k, v in counted.items() if k not in ISSUE_KINDS)
    assert len({canonical(f) for f in report["findings"]}) == len(report["findings"]), "duplicate findings"
    for f in report["findings"]:
        keys = [source_key(s) for s in f["takeout"]]
        assert keys == sorted(keys), f"finding takeout sources not sorted: {f['kind']}"
        ids = [a["asset_id"] for a in f["immich"]]
        assert ids == sorted(ids), f"finding immich assets not sorted: {f['kind']}"
    if report["coverage"]["limitations"]:
        assert report["coverage"]["complete"] is False, "limitations present but coverage complete"


def strip_run(report: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in report.items() if k != "run"}


CASES = MANIFEST["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case(case: dict[str, Any], cli: list[str], tmp_path: Path) -> None:
    if case.get("skip_reason"):
        pytest.skip(case["skip_reason"])
    case_dir = BUILD / case["id"]
    assert case_dir.is_dir(), f"fixtures not built: run conformance/fixtures/build_fixtures.py ({case_dir})"
    expect = case["expect"]
    out = tmp_path / "report.json"
    if case.get("precreate_out"):
        out.write_text("{}", encoding="utf-8")

    with FakeImmich(case["server"], SENTINEL_KEY, case_dir) as fake:
        result = run_cli(cli, case, fake.url, out)
        assert not fake.state.violations, f"server contract violations: {fake.state.violations}"
        if case.get("expect_no_requests"):
            assert not fake.state.requests, "requests sent although the run should stop before network use"

    for stream_name, text in (("stdout", result.stdout), ("stderr", result.stderr)):
        assert SENTINEL_KEY not in text, f"API key leaked to {stream_name}"
    assert result.returncode == expect["exit"], (
        f"exit {result.returncode} != {expect['exit']}\nstderr:\n{result.stderr[-2000:]}"
    )

    if expect["exit"] == 3:
        if case.get("precreate_out"):
            assert out.read_text(encoding="utf-8") == "{}", "existing report was overwritten"
        else:
            assert not out.exists(), "exit 3 must not write a report"
        return

    raw = out.read_bytes()
    assert SENTINEL_KEY.encode() not in raw, "API key leaked into the report"
    for cache in tmp_path.glob("*.sqlite*"):
        assert SENTINEL_KEY.encode() not in cache.read_bytes(), "API key leaked into the cache"
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n"), "report must end with exactly one LF"
    report = json.loads(raw)
    assert raw.decode("utf-8") == json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n", (
        "report is not sorted-key, two-space JSON"
    )
    check_report_invariants(report)
    assert sorted(report["scope"]["exclusions"]) == SCOPE_EXCLUSIONS, "scope.exclusions must be the 7 fixed exclusions"

    expected_stdout = expect.get("stdout_text")
    if expected_stdout is not None:
        assert result.stdout == expected_stdout
    elif "--text" not in case.get("args", []):
        assert result.stdout == "", "stdout must be empty without --text"
    if "--text" in case.get("args", []):
        cov, summ = report["coverage"], report["summary"]
        assert result.stdout == (
            f"complete={'true' if cov['complete'] else 'false'} issues={summ['issues']} "
            f"info={summ['info']} limitations={len(cov['limitations'])}\n"
        )

    assert report["coverage"]["complete"] is expect["complete"]
    for kind, n in expect.get("by_kind", {}).items():
        assert report["summary"]["by_kind"][kind] == n, f"by_kind[{kind}]"
    if expect.get("findings") is not None:
        got = sorted((project_finding(f) for f in report["findings"]), key=canonical)
        want = sorted(expect["findings"], key=canonical)
        assert got == want, (
            "findings differ:\n got: " + json.dumps(got, indent=1) + "\nwant: " + json.dumps(want, indent=1)
        )
    if expect.get("limitations") is not None:
        got_l = sorted({(lim["code"], lim["stage"]) for lim in report["coverage"]["limitations"]})
        want_l = sorted({(lim["code"], lim["stage"]) for lim in expect["limitations"]})
        assert got_l == want_l, f"limitations {got_l} != {want_l}"
    by_path = {o["source"]["path"]: o for o in report["observations"]}
    for want_obs in expect.get("observations", []):
        got_obs = by_path.get(want_obs["path"])
        assert got_obs is not None, f"no observation for {want_obs['path']}"
        for key in ("role", "status"):
            if key in want_obs:
                assert got_obs[key] == want_obs[key], f"{want_obs['path']}: {key}"
        for check, value in want_obs.get("checks", {}).items():
            assert got_obs["checks"][check] == value, f"{want_obs['path']}: checks.{check}"

    if len(case.get("takeout", [])) > 1 and "replace_args" not in case and not case.get("skip_order_check"):
        out2 = tmp_path / "report-reversed.json"
        with FakeImmich(case["server"], SENTINEL_KEY, case_dir) as fake:
            run_cli(cli, case, fake.url, out2, reverse=True)
        assert strip_run(json.loads(out2.read_bytes())) == strip_run(report), "argument order changed the report"
    out3 = tmp_path / "report-repeat.json"
    with FakeImmich(case["server"], SENTINEL_KEY, case_dir) as fake:
        run_cli(cli, case, fake.url, out3)
    assert strip_run(json.loads(out3.read_bytes())) == strip_run(report), "second identical run changed the report"
