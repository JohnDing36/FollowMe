"""Seal a new E5 candidate; never writes to original/E4 trees."""
import ast
import difflib
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE/"deliverables/FollowMe-MVP-E5-20261121"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def put(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    assert ROOT.name == "FollowMe-MVP-E5" and OUT.is_dir()
    assert not (OUT/"E5-Source-Snapshot.zip").exists(), "Candidate already sealed; preserve it"
    e3 = BASE/"deliverables/FollowMe-MVP-E4-20261121"
    previous_verified = []
    for line in (e3/"SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        assert sha((e3/name).read_bytes()) == digest, name
        previous_verified.append(name)
    baseline = BASE/"deliverables/FollowMe-Phase2B1-review-20261115-000145/FollowMe-Phase2B1-c9997dd.zip"
    with ZipFile(baseline) as archive:
        baseline_names = [n for n in archive.namelist() if not n.endswith("/")]
        assert len(baseline_names) == 34
        assert all((ROOT/"vendor/baseline"/n).read_bytes() == archive.read(n) for n in baseline_names)
    put("Baseline-Proof.json", dict(commit="c9997ddab25fa3068050961ec2a3ba0f49af90c9",
        archive_sha256=sha(baseline.read_bytes()), vendor_members_verified=len(baseline_names),
        E4_sealed_files_verified_unchanged=previous_verified, author_verification=True))
    suite = ET.parse(ROOT/"evidence/e5-final.xml").getroot().find("testsuite")
    stats = {k:int(suite.attrib[k]) for k in ("tests", "failures", "errors", "skipped")}
    assert stats == dict(tests=209, failures=0, errors=0, skipped=0)
    live = json.loads((ROOT/"evidence/e5-live-r8/result.json").read_text(encoding="utf-8"))
    assert live["completed"] and not live["cleanup_errors"] and len(live["checks"]) == 52
    assert all(c["passed"] for c in live["checks"])
    exit_check = json.loads((ROOT/"evidence/excel-exit-check.json").read_text(encoding="utf-8-sig"))
    assert {r["pid"] for r in exit_check} == {37816,48964,35092,48872,46956,41020,19636,45492}
    assert all(not r["present"] for r in exit_check)
    put("Real-Excel-Check.json", live)
    put("Excel-Exit-Check.json", exit_check)
    (OUT/"e5-final.xml").write_bytes((ROOT/"evidence/e5-final.xml").read_bytes())
    (OUT/"e5-legacy-gui-followup.xml").write_bytes((ROOT/"evidence/e5-legacy-gui-followup.xml").read_bytes())
    (OUT/"Native-Exception-Followup.log").write_bytes((ROOT/"evidence/legacy-gui-followup.log").read_bytes())
    for name in ("e5-excel-highlight-and-arrow.png","e5-real-authorized-window.png"):
        (OUT/name).write_bytes((ROOT/"evidence/e5-live-r8"/name).read_bytes())
    history, summary, probes = {}, [], {}
    for index in range(1,9):
        run=f"e5-live-r{index}"
        path=ROOT/"evidence"/run/"result.json"
        record=json.loads(path.read_text(encoding="utf-8"))
        history[run]=record
        summary.append(dict(run=run,completed=record["completed"],checks=len(record["checks"]),
            failed_checks=[c["name"] for c in record["checks"] if not c["passed"]],
            error=record.get("error"),cleanup_errors=record.get("cleanup_errors",[]),
            owned_excel_pid=record["owned_excel_pid"],raw_sha256=sha(path.read_bytes())))
        probe=path.parent/"geometry-probe.json"
        if probe.exists(): probes[run]=json.loads(probe.read_text(encoding="utf-8"))
    put("Author-Execution-History.json",dict(records=history,author_only=True))
    put("Execution-History-Summary.json",dict(runs=summary,
        manual_app_switch="UNPROVEN: activation timed out in r7; not counted in final 52",
        native_notice="0x8001010d in unchanged legacy GUI tests; full 209 and focused 6 passed with process exit0; cause UNPROVEN"))
    put("Geometry-Probe-History.json",probes)
    with ZipFile(e3/"E4-Source-Snapshot.zip") as old:
        legacy_names=("src/followme_ui/application/presenter.py","src/followme_ui/composition.py",
            "src/followme_ui/excel_demo/backend.py","tests/test_excel_demo_gui.py")
        assert all(old.read(n)==(ROOT/n).read_bytes() for n in legacy_names)
        put("Legacy-GUI-Source-Proof.json",dict(author_verification=True,
            files=[dict(path=n,sha256=sha(old.read(n)),matches_E4=True) for n in legacy_names],
            native_notice_cause="UNPROVEN; source equality does not prove environmental causation"))
    put("E5-Evidence.json", dict(date="2026-11-21", status="PENDING_INDEPENDENT_REVIEW", pytest=stats,
        seconds=float(suite.attrib["time"]), author_execution_only=True, independent_execution_count=0,
        real_excel_checks=52, real_model_calls=0, cloud_activated=False, credential_created=False,
        new_dependencies_installed=False, native_notice_observed=True, manual_app_switch="UNPROVEN",
        source_qualification="controlled_unverified",
        production_READY=False, full_MVP_complete=False, visual_overlay=True, dynamic_AI_guidance=False,
        AI_and_visual_guidance_initial_MVP_required=True, mid_collection_interrupt=False,
        stop_queued_after_current_collection=True, old_core_grant_revoked_when_draft_pending=True,
        original_source_write_targets=False, git_commit_push_merge=False,
        live_probe_script_sha256=sha((ROOT/"tools/check_e5_live.py").read_bytes()),
        type_child_script_sha256=sha((ROOT/"tools/e5_type_probe.py").read_bytes())))
    paths = []
    for folder in ("src", "tests", "tools", "vendor"):
        paths += [p for p in (ROOT/folder).rglob("*") if p.is_file()
            and not {"__pycache__", ".pytest_cache", "node_modules"}.intersection(p.parts)]
    paths += [p for p in ROOT.iterdir() if p.is_file() and (p.suffix in (".cmd", ".md", ".toml", ".lock") or p.name in (".gitignore", ".env.example"))]
    paths.append(ROOT/"outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx")
    records = []
    zip_path = OUT/"E5-Source-Snapshot.zip"
    with ZipFile(zip_path, "w", ZIP_DEFLATED) as archive:
        for path in sorted(set(paths)):
            name = path.relative_to(ROOT).as_posix()
            parts = Path(name).parts
            assert not {".venv", ".followme-local", "evidence", "dist"}.intersection(parts)
            assert not any(p == ".env" or p.startswith(".env.") and p != ".env.example" for p in parts)
            raw = path.read_bytes()
            if path.suffix == ".py":
                ast.parse(raw.decode("utf-8-sig"), filename=name)
            archive.writestr(name, raw)
            records.append(dict(path=name, bytes=len(raw), sha256=sha(raw)))
    with ZipFile(zip_path) as archive:
        assert all(sha(archive.read(r["path"])) == r["sha256"] for r in records)
        assert {n for n in archive.namelist() if n.startswith("vendor/baseline/")} == {"vendor/baseline/"+n for n in baseline_names}
        env = archive.read(".env.example").decode("utf-8")
        config = dict(line.split("=",1) for line in env.splitlines() if line and not line.startswith("#"))
        assert all(config[k] == "" for k in ("MAAS_BASE_URL", "MAAS_API_KEY", "MAAS_MODEL", "MAAS_MODEL_FAST"))
    put("Source-Inventory.json", dict(root=str(ROOT), files=records, archive_sha256=sha(zip_path.read_bytes()),
        exclusions=[".venv", ".followme-local", "evidence", "active .env", "runtime workbook copies"],
        blank_env_template_verified=True, credential_name_is_not_a_secret=True,
        no_universal_secret_scanner_claim=True))
    put("Archive-Members.json", dict(members=[r["path"] for r in records],
        blank_env_example_included=True, gitignore_included=True,
        forbidden_runtime_and_active_env_paths_absent=True))
    patch, changes = [], []
    with ZipFile(e3/"E4-Source-Snapshot.zip") as old:
        old_names = set(old.namelist())
        current = {r["path"]:r for r in records}
        for name in sorted(old_names | set(current)):
            before = old.read(name) if name in old_names else b""
            after = (ROOT/name).read_bytes() if name in current else b""
            if before == after:
                continue
            assert not name.startswith("vendor/"), name
            changes.append(dict(path=name, before_sha256=sha(before) if before else None,
                                after_sha256=sha(after) if after else None))
            try:
                patch.extend(difflib.unified_diff(before.decode("utf-8-sig").splitlines(True),
                    after.decode("utf-8-sig").splitlines(True), fromfile="a/"+name, tofile="b/"+name))
            except UnicodeDecodeError:
                raise AssertionError("Unexpected binary change: "+name)
    (OUT/"E4-to-E5.patch").write_text("".join(patch), encoding="utf-8")
    put("E4-to-E5-Changes.json", dict(changed=changes, baseline_core_changes=0))
    selected = [OUT/n for n in ("E5-Report.md", "E4-Review-Disposition.md", "MaaS-Preparation-State.md")]
    selected += [ROOT/n for n in ("E5-LOCAL-GUIDE.md", ".env.example", ".gitignore", "Start-Local-Task.cmd")]
    selected += sorted((ROOT/"src/followme_local").glob("*.py"))
    selected += [ROOT/n for n in ("src/followme_ui/local_setup.py", "src/followme_ui/visual_guide.py", "src/followme_ui/application/task_client.py", "src/followme_ui/application/port.py",
        "src/followme_ui/excel_demo/process_reader.py", "src/followme_ui/excel_demo/protocol.py",
        "tools/local_authority_worker.py", "tools/local_excel_connector.py", "tools/check_local_environment.py",
        "tools/check_e5_live.py", "tools/e5_type_probe.py", "tools/e5_geometry_probe.py", "tools/start_local_task.py")]
    selected += [ROOT/"vendor/baseline/FollowMe/src/followme"/n for n in ("__init__.py", "contracts.py", "task_coordinator.py", "excel_mapper.py", "cell_reader.py", "models.py")]
    selected += [ROOT/"tests"/n for n in ("test_local_authority.py", "test_local_client.py", "test_local_setup_gui.py",
        "test_local_wire.py", "test_model_port.py", "test_import_boundaries.py", "test_e4_review_regressions.py", "test_presenter_gui.py", "test_visual_authority.py", "test_visual_guide.py", "test_excel_demo_gui.py")]
    selected += [OUT/n for n in ("E5-Evidence.json", "Real-Excel-Check.json", "Excel-Exit-Check.json", "Baseline-Proof.json",
        "Archive-Members.json", "E4-to-E5-Changes.json", "Execution-History-Summary.json", "Geometry-Probe-History.json", "Legacy-GUI-Source-Proof.json", "Native-Exception-Followup.log", "E4-Independent-Review-Verbatim.txt", "Implementation-References.md")]
    selected += [ROOT/n for n in ("src/followme_ui/application/presenter.py","src/followme_ui/composition.py","src/followme_ui/excel_demo/backend.py")]
    packet = [f"FollowMe MVP E5 visual guidance static review inputs\nDate: 2026-11-21 Asia/Shanghai\nSections: {len(selected)}\nRaw SHA hashes original bytes. Canonical SHA hashes numbered content restored with LF and one final LF. Author execution is not independent execution.\n\n"]
    sections = []
    for index,path in enumerate(selected,1):
        raw = path.read_bytes()
        lines = raw.decode("utf-8-sig").splitlines()
        canonical_sha = sha(("\n".join(lines)+"\n").encode("utf-8"))
        sid = f"R{index:03d}"
        packet.append(f"===== BEGIN {sid} =====\nPath: {path}\nRaw bytes: {len(raw)}\nSHA-256: {sha(raw)}\nCanonical-LF-SHA-256: {canonical_sha}\nOriginal lines: {len(lines)}\n")
        packet.extend(f"{n:05d} | {line}\n" for n,line in enumerate(lines,1))
        packet.append(f"===== END {sid} =====\n\n")
        sections.append(dict(id=sid,path=str(path),sha256=sha(raw),canonical_sha256=canonical_sha,lines=len(lines)))
    packet.append("END OF REVIEW INPUTS\n")
    raw = "".join(packet).encode("utf-8")
    (OUT/"DeepSeek-E5-Review-Inputs.txt").write_bytes(raw)
    put("Review-Materials.json", dict(sections=sections, bytes=len(raw), lines=len(raw.splitlines()), sha256=sha(raw),
        exclusions=["full unchanged old UI implementation", "third-party packages", "real credentials", "runtime workbook copies", "original Team and git index"],
        source_archive_separately_provided=True, independent_source_archive_verification_required_for_raw_byte_claims=True))
    sums = [sha(p.read_bytes())+"  "+p.name+"\n" for p in sorted(OUT.iterdir()) if p.is_file() and p.name != "SHA256SUMS.txt"]
    (OUT/"SHA256SUMS.txt").write_text("".join(sums), encoding="utf-8")
    print(json.dumps(dict(tests=stats, real_checks=52, sections=len(selected), bytes=len(raw),
        sha256=sha(raw), source_members=len(records), changed_files=len(changes))))


if __name__ == "__main__":
    raise SystemExit("Historical E5 packager disabled in E6")
