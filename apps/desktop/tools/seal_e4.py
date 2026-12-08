"""Seal a new E4 review candidate; never writes to original/E3 trees."""
import ast
import difflib
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE/"deliverables/FollowMe-MVP-E4-20261121"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def put(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    assert ROOT.name == "FollowMe-MVP-E4" and OUT.is_dir()
    assert not (OUT/"E4-Source-Snapshot.zip").exists(), "Candidate already sealed; preserve it"
    e3 = BASE/"deliverables/FollowMe-MVP-E3-20261121"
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
        restored_noncode_files_missing_from_E3_zip=["FollowMe/.gitattributes", "FollowMe/.gitignore"],
        E3_sealed_files_verified_unchanged=previous_verified, author_verification=True))
    suite = ET.parse(ROOT/"evidence/e4-final-r2.xml").getroot().find("testsuite")
    stats = {k:int(suite.attrib[k]) for k in ("tests", "failures", "errors", "skipped")}
    assert stats == dict(tests=186, failures=0, errors=0, skipped=0)
    live = json.loads((ROOT/"evidence/e4-live-r4/result.json").read_text(encoding="utf-8"))
    assert live["completed"] and not live["cleanup_errors"] and len(live["checks"]) == 41
    assert all(c["passed"] for c in live["checks"])
    exit_check = json.loads((ROOT/"evidence/excel-exit-check.json").read_text(encoding="utf-8-sig"))
    assert {r["pid"] for r in exit_check} == {42568,44504,39912,39544}
    assert all(not r["present"] for r in exit_check)
    put("Real-Excel-Check.json", live)
    put("Excel-Exit-Check.json", exit_check)
    for source, name in [("e4-final-r2.xml", "e4-final.xml"), ("e4-final.xml", "e4-first-run-failure.xml")]:
        (OUT/name).write_bytes((ROOT/"evidence"/source).read_bytes())
    history = {}
    for run in ("e4-live", "e4-live-r2", "e4-live-r3"):
        for name in ("result.json", "verified-cleanup.json"):
            path = ROOT/"evidence"/run/name
            if path.exists():
                history[f"{run}/{name}"] = json.loads(path.read_text(encoding="utf-8"))
    put("Author-Execution-History.json", dict(records=history,
        r2_result_missing="COM cleanup exception prevented result write; not counted as passed",
        r1_date_fixture="naive Python datetime assignment applied local time conversion",
        r3_script_limitation="same-thread oracle COM reference invalidation after connector close",
        final_r4="separate authority child; 41 passed; normal owned cleanup confirmed"))
    put("E4-Evidence.json", dict(date="2026-11-21", status="PENDING_INDEPENDENT_REVIEW", pytest=stats,
        seconds=float(suite.attrib["time"]), author_execution_only=True, independent_execution_count=0,
        real_excel_checks=41, real_model_calls=0, cloud_activated=False, credential_created=False,
        new_dependencies_installed=False, source_qualification="controlled_unverified",
        production_READY=False, full_MVP_complete=False, visual_overlay=False, dynamic_AI_guidance=False,
        AI_and_visual_guidance_initial_MVP_required=True, mid_collection_interrupt=False,
        stop_queued_after_current_collection=True, old_core_grant_revoked_when_draft_pending=True,
        original_source_write_targets=False, git_commit_push_merge=False,
        live_probe_script_sha256=sha((ROOT/"tools/check_e4_live.py").read_bytes()),
        type_child_script_sha256=sha((ROOT/"tools/e4_type_probe.py").read_bytes())))
    paths = []
    for folder in ("src", "tests", "tools", "vendor"):
        paths += [p for p in (ROOT/folder).rglob("*") if p.is_file()
            and not {"__pycache__", ".pytest_cache", "node_modules"}.intersection(p.parts)]
    paths += [p for p in ROOT.iterdir() if p.is_file() and (p.suffix in (".cmd", ".md", ".toml", ".lock") or p.name in (".gitignore", ".env.example"))]
    paths.append(ROOT/"outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx")
    records = []
    zip_path = OUT/"E4-Source-Snapshot.zip"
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
    with ZipFile(e3/"E3-Source-Snapshot.zip") as old:
        old_names = set(old.namelist())
        current = {r["path"]:r for r in records}
        for name in sorted(old_names | set(current)):
            before = old.read(name) if name in old_names else b""
            after = (ROOT/name).read_bytes() if name in current else b""
            if before == after:
                continue
            if name.startswith("vendor/"):
                assert not before and name in ("vendor/baseline/FollowMe/.gitattributes", "vendor/baseline/FollowMe/.gitignore"), name
            changes.append(dict(path=name, before_sha256=sha(before) if before else None,
                                after_sha256=sha(after) if after else None))
            try:
                patch.extend(difflib.unified_diff(before.decode("utf-8-sig").splitlines(True),
                    after.decode("utf-8-sig").splitlines(True), fromfile="a/"+name, tofile="b/"+name))
            except UnicodeDecodeError:
                raise AssertionError("Unexpected binary change: "+name)
    (OUT/"E3-to-E4.patch").write_text("".join(patch), encoding="utf-8")
    put("E3-to-E4-Changes.json", dict(changed=changes, baseline_core_changes=0))
    selected = [OUT/n for n in ("E4-Report.md", "E3-Finding-Disposition.md", "MaaS-Preparation-State.md")]
    selected += [ROOT/n for n in ("E4-LOCAL-GUIDE.md", ".env.example", ".gitignore", "Start-Local-Task.cmd")]
    selected += sorted((ROOT/"src/followme_local").glob("*.py"))
    selected += [ROOT/n for n in ("src/followme_ui/local_setup.py", "src/followme_ui/application/task_client.py", "src/followme_ui/application/port.py",
        "src/followme_ui/excel_demo/process_reader.py", "src/followme_ui/excel_demo/protocol.py",
        "tools/local_authority_worker.py", "tools/local_excel_connector.py", "tools/check_local_environment.py",
        "tools/check_e4_live.py", "tools/e4_type_probe.py", "tools/start_local_task.py")]
    selected += [ROOT/"vendor/baseline/FollowMe/src/followme"/n for n in ("__init__.py", "contracts.py", "task_coordinator.py", "excel_mapper.py", "cell_reader.py", "models.py")]
    selected += [ROOT/"tests"/n for n in ("test_local_authority.py", "test_local_client.py", "test_local_setup_gui.py",
        "test_local_wire.py", "test_model_port.py", "test_import_boundaries.py", "test_e4_review_regressions.py", "test_presenter_gui.py")]
    selected += [OUT/n for n in ("E4-Evidence.json", "Real-Excel-Check.json", "Excel-Exit-Check.json", "Baseline-Proof.json",
        "Archive-Members.json", "E3-to-E4-Changes.json", "Author-Execution-History.json", "E3-Independent-Review-Verbatim.txt")]
    packet = [f"FollowMe MVP E4 focused static review inputs\nDate: 2026-11-21 Asia/Shanghai\nSections: {len(selected)}\nRaw SHA hashes original bytes. Canonical SHA hashes numbered content restored with LF and one final LF. Author execution is not independent execution.\n\n"]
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
    (OUT/"DeepSeek-E4-Review-Inputs.txt").write_bytes(raw)
    put("Review-Materials.json", dict(sections=sections, bytes=len(raw), lines=len(raw.splitlines()), sha256=sha(raw),
        exclusions=["full unchanged old UI implementation", "third-party packages", "real credentials", "runtime workbook copies", "original Team and git index"],
        source_archive_separately_provided=True, independent_source_archive_verification_required_for_raw_byte_claims=True))
    sums = [sha(p.read_bytes())+"  "+p.name+"\n" for p in sorted(OUT.iterdir()) if p.is_file() and p.name != "SHA256SUMS.txt"]
    (OUT/"SHA256SUMS.txt").write_text("".join(sums), encoding="utf-8")
    print(json.dumps(dict(tests=stats, real_checks=41, sections=len(selected), bytes=len(raw),
        sha256=sha(raw), source_members=len(records), changed_files=len(changes))))


if __name__ == "__main__":
    raise SystemExit("Historical E4 packager disabled in E5")
