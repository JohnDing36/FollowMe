"""Seal E2 without modifying the E1 release or original projects."""
import ast
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE / "deliverables" / "FollowMe-Excel-Demo-E2-20261120"
E1 = BASE / "deliverables" / "FollowMe-Excel-Demo-E1-20261120"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for line in (E1 / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        if sha((E1 / line[66:]).read_bytes()) != line[:64]:
            raise RuntimeError("E1 sealed artifact changed")
    report = OUT / "DeepSeek-E1-External-Report.txt"
    assert sha(report.read_bytes()) == "38e71a0ceb6abfc315b2b8958e763260fb9b5450e178f5270e00f88dd4ad934a"
    sys.path.insert(0, str(ROOT / "tools"))
    from prove_baseline import main as prove
    prove()
    suite_path = ROOT / "evidence" / "e2-all-final.xml"
    suite = ET.parse(suite_path).getroot().find("testsuite")
    stats = {key: int(suite.attrib[key]) for key in ("tests", "failures", "errors", "skipped")}
    assert stats == dict(tests=148, failures=0, errors=0, skipped=0)
    shutil.copyfile(suite_path, OUT / "e2-all-final.xml")
    final_runs = []
    for run in ("r10", "r11", "r12"):
        live = load(ROOT / "evidence" / "live-excel" / run / "live-excel-check.json")
        external = load(ROOT / "evidence" / "live-excel" / f"{run}-external-exit.json")
        assert live["complete"] and len(live["checks"]) == 29 and all(c["passed"] for c in live["checks"])
        assert external["owned_excel_exited_after_harness"]
        final_runs.append(dict(run=run, checks=29, all_passed=True, owned_excel_pid=live["owned_excel_pid"],
            excel_version=live["excel_version"], excel_exited_after_harness=True,
            driver="actual Qt button signals, not human physical mouse rehearsal"))
    attempts = []
    for path in sorted((ROOT / "evidence" / "live-excel").rglob("live-excel-check.json")):
        value = load(path)
        attempts.append(dict(run=path.parent.name, complete=value.get("complete"), checks=len(value.get("checks", [])),
            error=value.get("error"), blocked=value.get("blocked"), gui_wait_failure=value.get("gui_wait_failure", {}).get("wait_number")))
    dump("Owned-Test-Process-Cleanup.json", dict(run="r4", pid=9448, expected_process_start="2026-11-20T18:06:00.6707309+08:00",
         verified_name="EXCEL", verified_no_visible_window=True, cleanup="Terminated only this matching owned residual after Quit; no other Excel touched",
         product_does_not_kill_excel=True, evidence_kind="Author action record; not generic COM release proof"))
    dump("Live-Excel-Summary.json", dict(final_normal_runs=final_runs, attempts=attempts,
         idle_real_com_kill_recovery_checks=load(ROOT / "evidence" / "live-excel" / "r4" / "live-excel-check.json")["checks"][-3:],
         idle_kill_run_left_owned_background_process=True, actual_edit_or_modal_recovery_verified=False,
         human_mouse_rehearsal_verified=False, original_unmodified_sample_sha256=sha((ROOT / "outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx").read_bytes())))
    launches = {name: load(ROOT / "evidence" / "launch-modes" / f"{name}.json") for name in ("demo", "production")}
    assert all(item["completed"] and item["entry_exit_code"] == 0 for item in launches.values())
    dump("Launch-Mode-Smoke.json", launches)
    with ZipFile(OUT / "Live-Excel-Evidence.zip", "w", ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "evidence" / "live-excel").rglob("*")):
            if path.is_file() and path.suffix in (".json", ".log", ".png", ".py", ".ready"):
                archive.write(path, path.relative_to(ROOT / "evidence").as_posix())
        for path in sorted((ROOT / "evidence" / "launch-modes").glob("*.json")):
            archive.write(path, path.relative_to(ROOT / "evidence").as_posix())
    selected = sorted([path for folder in ("src", "tests", "tools", "docs") for path in (ROOT / folder).rglob("*")
        if path.is_file() and path.suffix in (".py", ".mjs", ".md", ".json") and "__pycache__" not in path.parts and "node_modules" not in path.parts])
    selected += sorted(path for path in ROOT.iterdir() if path.is_file() and path.suffix in (".md", ".cmd", ".toml", ".lock"))
    selected.append(ROOT / "outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx")
    records = []
    patch = []
    changes = []
    with ZipFile(E1 / "E1-Source-Snapshot.zip") as old, ZipFile(OUT / "E2-Source-Snapshot.zip", "w", ZIP_DEFLATED) as archive:
        old_names = set(old.namelist())
        for path in selected:
            name = path.relative_to(ROOT).as_posix()
            raw = path.read_bytes()
            if path.suffix == ".py":
                ast.parse(raw.decode("utf-8-sig"), filename=name)
            records.append(dict(path=name, bytes=len(raw), sha256=sha(raw)))
            archive.write(path, name)
            before = old.read(name) if name in old_names else b""
            if before == raw:
                continue
            changes.append(dict(path=name, kind="modified" if name in old_names else "added", before_sha256=sha(before) if name in old_names else None, after_sha256=sha(raw)))
            if path.suffix == ".xlsx":
                continue
            patch.append(f"diff --git a/{name} b/{name}\n")
            if name not in old_names:
                patch.append("new file mode 100644\n")
            patch.extend(difflib.unified_diff(before.decode("utf-8-sig").splitlines(keepends=True), raw.decode("utf-8-sig").splitlines(keepends=True),
                fromfile="a/"+name if name in old_names else "/dev/null", tofile="b/"+name))
    with ZipFile(OUT / "E2-Source-Snapshot.zip") as archive:
        assert all(sha(archive.read(item["path"])) == item["sha256"] for item in records)
    (OUT / "E2-Over-E1.patch").write_text("".join(patch), encoding="utf-8", newline="")
    dump("Source-Inventory.json", dict(root=str(ROOT), files=records, python_ast_parsed=sum(p.suffix == ".py" for p in selected)))
    dump("Change-Inventory.json", dict(baseline="Sealed E1 source ZIP", baseline_sha256=sha((E1/"E1-Source-Snapshot.zip").read_bytes()), changes=changes))
    dump("E2-Evidence.json", dict(status="LOCAL_REVIEW_DISPOSITION_COMPLETE_OPERATOR_REHEARSAL_PENDING", date="2026-11-20", timezone="Asia/Shanghai",
        pytest=stats, pytest_seconds=float(suite.attrib["time"]), original_tests=99, E1_new_tests=42, E2_new_tests=7,
        real_excel_final_runs=final_runs, evidence_execution="Author only; external review was static and has not re-reviewed E2",
        actual_edit_modal_verified=False, human_mouse_rehearsal_verified=False,
        E1_sealed_files_unchanged=True, original_UI_commit="9b83f520f1dc1b5b5a8aa184a877dcf41164c00d", original_UI_protected_files=33,
        original_test_files_unchanged=8, dependency_installations=0, real_AI_calls=0, stage_commit_push_merge=False,
        original_external_verdict="CHANGES REQUESTED (E1); not rewritten", phase_ended=False, production_accepted=False))
    sums = [sha(path.read_bytes())+"  "+path.name+"\n" for path in sorted(OUT.iterdir()) if path.is_file() and path.name != "SHA256SUMS.txt"]
    (OUT / "SHA256SUMS.txt").write_text("".join(sums), encoding="utf-8")
    print(json.dumps(dict(tests=stats, final_live_runs=len(final_runs), live_checks_per_run=29, source_files=len(records), original_test_source_files=8)))


if __name__ == "__main__":
    raise SystemExit("Historical E2 sealer disabled in E3; preserve the E2 release.")
