"""Tests for stress_test.py, benchmark_perception.py, desktop shortcut script, and competition docs."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = DESKTOP_ROOT.parents[1]
TOOLS_DIR = DESKTOP_ROOT / "tools"
DOCS_COMP_DIR = REPO_ROOT / "docs" / "competition"


def test_stress_test_cli_and_import(tmp_path: Path) -> None:
    if str(TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(TOOLS_DIR))
    import stress_test

    direct_report = stress_test.run_stress_test(iterations=5, privacy_samples=50)
    assert direct_report["passed"] is True
    assert direct_report["stages"]["privacy_gateway"]["raw_leaks"] == 0
    assert direct_report["stages"]["privacy_gateway"]["restoration_failures"] == 0
    assert direct_report["stages"]["tiered_routing_and_telemetry"]["telemetry_ok"] is True
    assert direct_report["stages"]["vision_perception_l2"]["consent_failures"] == 0
    assert direct_report["stages"]["chains_habits_and_wps"]["passed"] is True

    json_out = tmp_path / "stress_report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(TOOLS_DIR / "stress_test.py"),
            "--iterations",
            "5",
            "--json-out",
            str(json_out),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert json_out.is_file()
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["passed"] is True
    assert loaded["privacy_samples"] >= 500
    assert loaded["stages"]["privacy_gateway"]["raw_leaks"] == 0
    assert loaded["memory"]["peak_kb"] > 0


def test_benchmark_perception_cli(tmp_path: Path) -> None:
    json_out = tmp_path / "bench_report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(TOOLS_DIR / "benchmark_perception.py"),
            "--steps",
            "5",
            "--l2-rate",
            "0.2",
            "--synthetic",
            "--json-out",
            str(json_out),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert json_out.is_file()
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["steps"] == 5
    assert data["l2_steps"] == 1
    assert data["privacy_exposure_pct"] == 20.0
    assert data["baseline_privacy_exposure_pct"] == 100.0
    assert data["bandwidth_reduction_pct"] > 50.0
    assert data["token_savings_pct"] > 50.0


def test_desktop_shortcut_script_and_assets() -> None:
    script = TOOLS_DIR / "create_desktop_shortcut.ps1"
    start_cmd = REPO_ROOT / "Start-FollowMe.cmd"
    icon_file = DESKTOP_ROOT / "assets" / "followme.ico"

    assert script.is_file()
    assert start_cmd.is_file()
    assert icon_file.is_file()

    content = script.read_text(encoding="utf-8")
    assert "Start-FollowMe.cmd" in content
    assert "followme.ico" in content
    assert 'GetFolderPath("Desktop")' in content
    assert "WScript.Shell" in content
    assert "CreateShortcut" in content
    assert "0x5DE5" in content and "0x4F5C" in content and "0x53F0" in content

    # Verify PowerShell parser syntax without modifying desktop state
    ps_check = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            (
                "$errs=$null; "
                f"[System.Management.Automation.Language.Parser]::ParseFile('{script}', [ref]$null, [ref]$errs) | Out-Null; "
                "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; exit 1 }"
            ),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert ps_check.returncode == 0, f"PowerShell parse error: {ps_check.stderr}"


def test_competition_docs_exist_and_complete() -> None:
    ab_doc = DOCS_COMP_DIR / "AB_USER_STUDY_PROTOCOL.md"
    defense_doc = DOCS_COMP_DIR / "COMPETITION_DEFENSE_GUIDE.md"

    assert ab_doc.is_file()
    assert defense_doc.is_file()

    ab_text = ab_doc.read_text(encoding="utf-8")
    for required in (
        "Control Group A",
        "Treatment Group B",
        "NASA-TLX",
        "SUS",
        "Wilcoxon",
        "Measured",
        "Target",
        "server.env",
        "Printable Experiment Recording Sheet",
    ):
        assert required in ab_text, f"Missing '{required}' in AB_USER_STUDY_PROTOCOL.md"

    defense_text = defense_doc.read_text(encoding="utf-8")
    for required in (
        "ModelArts",
        "OFFLINE_SIMULATION",
        "单次视觉扫描定位",
        "Excel→Word→浏览器",
        "benchmark_perception.py",
        "stress_test.py",
        "test_import_boundaries.py",
        "Measured",
        "Target",
        "Q10",
    ):
        assert required in defense_text, f"Missing '{required}' in COMPETITION_DEFENSE_GUIDE.md"
