"""Package this local delivery and a focused text-only static review bundle."""
import ast
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
OUT = WORKSPACE / "deliverables" / "FollowMe-Excel-Demo-E1-20261120"
PLANNING = WORKSPACE / "deliverables" / "FollowMe-Demo-Delivery-20261207"
ORIGINAL = WORKSPACE / "FollowMe-UI-Prototype"
OUT.mkdir(parents=True, exist_ok=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    baseline = json.loads((PLANNING / "UI-Source-Baseline-20261120.json").read_text(encoding="utf-8-sig"))
    protected = []
    for item in baseline["files"]:
        actual = sha((ORIGINAL / item["path"]).read_bytes())
        if actual != item["sha256"]:
            raise RuntimeError("Original UI changed: " + item["path"])
        protected.append({"path": item["path"], "sha256": actual, "matches_recorded_baseline": True})
    dump("Original-UI-Protection.json", {"original_root": str(ORIGINAL), "all_match": True, "files": protected})
    paths = sorted([p for folder in ("src", "tests", "tools", "docs") for p in (ROOT / folder).rglob("*")
                    if p.is_file() and p.suffix in (".py", ".mjs", ".md", ".json") and "__pycache__" not in p.parts and "node_modules" not in p.parts])
    paths += [ROOT / name for name in ("README.md", "EXCEL-DEMO-GUIDE.md", "pyproject.toml", "requirements.lock", "Start-FollowMe-Demo.cmd", "Start-Excel-Demo.cmd")]
    workbook = ROOT / "outputs" / "followme-excel-demo-20261120" / "FollowMe-Demo.xlsx"
    paths.append(workbook)
    records = []
    for path in paths:
        data = path.read_bytes()
        if path.suffix == ".py":
            ast.parse(data.decode("utf-8-sig"), filename=str(path))
        records.append({"path": path.relative_to(ROOT).as_posix(), "bytes": len(data), "sha256": sha(data)})
    dump("Source-Inventory.json", {"root": str(ROOT), "files": records, "python_syntax_checked": sum(p.suffix == ".py" for p in paths)})
    with ZipFile(OUT / "E1-Source-Snapshot.zip", "w", ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path, path.relative_to(ROOT).as_posix())
    with ZipFile(OUT / "E1-Source-Snapshot.zip") as archive:
        for item in records:
            if sha(archive.read(item["path"])) != item["sha256"]:
                raise RuntimeError("Snapshot mismatch")

    patch = []
    changed = []
    with ZipFile(PLANNING / "UI-9b83f52-Baseline.zip") as baseline_zip:
        old_names = set(baseline_zip.namelist())
        for path in paths:
            if path.suffix == ".xlsx":
                continue
            name = path.relative_to(ROOT).as_posix()
            old = baseline_zip.read(name) if name in old_names else b""
            new = path.read_bytes()
            if old == new:
                continue
            changed.append({"path": name, "kind": "modified" if name in old_names else "added"})
            patch.append(f"diff --git a/{name} b/{name}\n")
            if name not in old_names:
                patch.append("new file mode 100644\n")
            patch.extend(difflib.unified_diff(old.decode("utf-8-sig").splitlines(keepends=True), new.decode("utf-8-sig").splitlines(keepends=True),
                fromfile="a/" + name if name in old_names else "/dev/null", tofile="b/" + name))
    (OUT / "E1-Against-UI-9b83f52.patch").write_text("".join(patch), encoding="utf-8", newline="")
    dump("Change-Inventory.json", {"baseline_commit": "9b83f520f1dc1b5b5a8aa184a877dcf41164c00d", "changes": changed,
        "patch_excludes": ["binary sample workbook", "local virtual environment"], "independent_export_not_git_clone": True})
    junit = ROOT / "evidence" / "excel-demo-all-final.xml"
    (OUT / junit.name).write_bytes(junit.read_bytes())
    suite = ET.parse(junit).getroot().find("testsuite")
    stats = {k: int(suite.attrib[k]) for k in ("tests", "failures", "errors", "skipped")}
    if stats != {"tests": 141, "failures": 0, "errors": 0, "skipped": 0}:
        raise RuntimeError("Unexpected final regression")
    probe = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / "check_environment.py")], capture_output=True, text=True, encoding="utf-8", timeout=15)
    if probe.returncode:
        raise RuntimeError(probe.stdout or probe.stderr)
    preflight = json.loads(probe.stdout)
    dump("E1-Evidence.json", {"date": "2026-11-20", "timezone": "Asia/Shanghai", "status": "LOCAL_IMPLEMENTATION_AND_AUTHOR_REGRESSION_COMPLETE_PENDING_REVIEW_AND_LIVE_EXCEL",
        "tests": stats, "seconds": float(suite.attrib["time"]), "author_execution_only": True,
        "independent_execution_count": 0, "actual_excel_test_count": 0, "real_ai_calls": 0,
        "native_qt_platform": "windows", "gui_read_source": "injected test fake, not Excel",
        "preflight": preflight, "new_dependencies_installed": False,
        "environment": {"python": sys.version, "dependency_mode": "Independent venv borrows original UI site-packages read-only; COM child uses existing core interpreter"},
        "test_cases": [{"class": t.attrib.get("classname"), "name": t.attrib["name"]} for t in suite.findall("testcase")],
        "original_ui_files_protected": len(protected), "source_snapshot_raw_bytes_verified": True,
        "stage_commit_push_merge": False, "full_production_accepted": False})
    with ZipFile(workbook) as sample:
        sheet = ET.fromstring(sample.read("xl/worksheets/sheet1.xml"))
        ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        cells = []
        for cell in sheet.findall(".//x:c", ns):
            if cell.attrib["r"] in ("B2", "B3", "B4", "B5"):
                formula, value = cell.find("x:f", ns), cell.find("x:v", ns)
                cells.append({"address": cell.attrib["r"], "formula": formula.text if formula is not None else None, "cached_value": value.text if value is not None else None})
        dump("Sample-Workbook-Structure.json", {"file": str(workbook), "sha256": sha(workbook.read_bytes()), "cells": cells,
            "intentional_error": "B5 SUM(B2:B3) omits B4 for the exercise", "native_excel_verified": False,
            "external_links_or_macros": any(n.startswith("xl/externalLinks/") or n.endswith("vbaProject.bin") for n in sample.namelist()),
            "calculation_checks": json.loads((workbook.parent / "sample-checks.json").read_text(encoding="utf-8"))["checks"]})

    selected = [
        ("DELIVERY_CONTEXT", OUT / "E1-Delivery-Report.md"),
        ("OPERATOR_GUIDE", ROOT / "EXCEL-DEMO-GUIDE.md"),
        *[("CURRENT_SOURCE", ROOT / name) for name in (
            "tools/excel_reader_worker.py", "src/followme_ui/excel_demo/protocol.py", "src/followme_ui/excel_demo/process_reader.py",
            "src/followme_ui/excel_demo/backend.py", "src/followme_ui/excel_demo/panel.py", "tools/check_environment.py",
            "Start-Excel-Demo.cmd", "src/followme_ui/app.py", "src/followme_ui/composition.py",
            "src/followme_ui/application/dto.py", "src/followme_ui/application/port.py", "src/followme_ui/application/presenter.py",
            "src/followme_ui/application/delivery.py", "src/followme_ui/presentation/main_window.py",
            "src/followme_ui/presentation/floating_panel.py", "src/followme_ui/presentation/components/common.py",
            "src/followme_ui/presentation/components/workspace.py", "src/followme_ui/presentation/components/cards.py",
            "src/followme_ui/presentation/components/floating_cards.py", "src/followme_ui/backends/production_disabled.py",
        )],
        *[("CURRENT_TEST", ROOT / "tests" / name) for name in (
            "test_excel_demo_rules.py", "test_excel_demo_backend.py", "test_excel_reader_worker.py",
            "test_excel_reader_process.py", "test_excel_demo_gui.py", "test_import_boundaries.py", "test_contract_backends.py",
        )],
        ("AUTHOR_EVIDENCE", OUT / "E1-Evidence.json"),
        ("AUTHOR_EVIDENCE", OUT / "Sample-Workbook-Structure.json"),
        ("AUTHOR_EVIDENCE", OUT / "Original-UI-Protection.json"),
        ("SOURCE_INVENTORY", OUT / "Source-Inventory.json"),
        ("CHANGE_INVENTORY", OUT / "Change-Inventory.json"),
    ]
    # Include the complete UI source import closure, not just changed widgets.
    already_selected = {path.resolve() for _, path in selected}
    for path in sorted((ROOT / "src").rglob("*.py")):
        if path.resolve() not in already_selected:
            selected.append(("CURRENT_SOURCE_DEPENDENCY", path))
    selected.append(("CURRENT_TEST_FIXTURE", ROOT / "tests" / "fixtures" / "ports.py"))
    packet = ["FollowMe Excel Demo E1 focused static review inputs\nDate: 2026-11-20 Asia/Shanghai\n",
              f"Sections: {len(selected)}\nNumbered bodies are decoded UTF-8 text. Per-file SHA-256 identifies original raw bytes, not numbered body.\n",
              "Author evidence is not independent execution. No live Excel or real AI run in this batch.\n",
              "Review focus: explicit workbook/cell scope, STA/process lifecycle, stopping, evidence freshness and truthful verification.\n\n"]
    sections = []
    for index, (role, path) in enumerate(selected, 1):
        raw = path.read_bytes()
        lines = raw.decode("utf-8-sig").splitlines()
        sid = f"R{index:03d}"
        packet.extend([f"===== BEGIN {sid} =====\n", f"Role: {role}\nPath: {path}\nRaw bytes: {len(raw)}\nSHA-256: {sha(raw)}\nOriginal lines: {len(lines)}\n"])
        packet.extend(f"{line_number:05d} | {line}\n" for line_number, line in enumerate(lines, 1))
        packet.append(f"===== END {sid} =====\n\n")
        sections.append({"id": sid, "role": role, "path": str(path), "sha256": sha(raw), "lines": len(lines)})
    packet.append("END OF REVIEW INPUTS\n")
    bundle = "".join(packet).encode("utf-8")
    (OUT / "DeepSeek-Excel-Demo-E1-Review-Inputs.txt").write_bytes(bundle)
    dump("Review-Materials.json", {"sections": sections, "bundle_bytes": len(bundle), "bundle_lines": len(bundle.splitlines()), "bundle_sha256": sha(bundle),
        "excluded": ["original GUI and other unchanged test source except included boundary/contract tests", "unrelated legacy docs", "real Excel evidence (not executed)"]})
    for item in sections:
        if sha(Path(item["path"]).read_bytes()) != item["sha256"]:
            raise RuntimeError("Source changed during sealing")
    sums = [f"{sha(p.read_bytes())}  {p.name}\n" for p in sorted(OUT.iterdir()) if p.is_file() and p.name != "SHA256SUMS.txt"]
    (OUT / "SHA256SUMS.txt").write_text("".join(sums), encoding="utf-8")
    print(json.dumps({"tests": stats, "source_files": len(records), "review_sections": len(selected), "review_bytes": len(bundle),
                      "review_sha256": sha(bundle), "protected_original_files": len(protected)}, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit("E1 sealer is disabled in this E2 copy. Use tools/seal_e2_delivery.py; preserve E1 artifacts.")
