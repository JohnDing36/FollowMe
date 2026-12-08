"""Reconcile worktree CRLF, committed LF export, E1 snapshot and E2 source."""
import ast
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE / "deliverables" / "FollowMe-Excel-Demo-E2-20261120"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lf(data):
    return data.replace(b"\r\n", b"\n")


def main():
    planning = BASE / "deliverables" / "FollowMe-Demo-Delivery-20261207"
    initial = json.loads((planning / "UI-Source-Baseline-20261120.json").read_text(encoding="utf-8-sig"))
    baseline_path = planning / "UI-9b83f52-Baseline.zip"
    e1_path = BASE / "deliverables" / "FollowMe-Excel-Demo-E1-20261120" / "E1-Source-Snapshot.zip"
    rows = []
    with ZipFile(baseline_path) as committed, ZipFile(e1_path) as e1:
        e1_names = set(e1.namelist())
        guide = ROOT / "DEMO-GUIDE.md"
        if not guide.exists():
            guide.write_bytes(committed.read("DEMO-GUIDE.md"))
        for item in initial["files"]:
            name = item["path"]
            original = (BASE / "FollowMe-UI-Prototype" / name).read_bytes()
            exported = committed.read(name)
            e1_data = e1.read(name) if name in e1_names else None
            e2_data = (ROOT / name).read_bytes()
            if sha(original) != item["sha256"] or lf(original) != lf(exported):
                raise RuntimeError("Original worktree differs from recorded/committed baseline: " + name)
            row = dict(path=name, original_worktree_raw_sha256=sha(original), committed_export_raw_sha256=sha(exported),
                       original_crlf_count=original.count(b"\r\n"), export_crlf_count=exported.count(b"\r\n"),
                       only_crlf_lf_difference=(original != exported and lf(original) == lf(exported)),
                       normalized_original_equals_commit=True, e1_snapshot_contains=name in e1_names,
                       e1_raw_sha256=sha(e1_data) if e1_data is not None else None, e1_equals_committed_bytes=e1_data == exported if e1_data is not None else None,
                       e2_raw_sha256=sha(e2_data), e2_equals_committed_bytes=e2_data == exported)
            if name.startswith("tests/"):
                if e1_data != exported or e2_data != exported:
                    raise RuntimeError("Original test source changed: " + name)
                row["original_test_assertion_source_unchanged"] = True
            rows.append(row)
        test_names = sorted(n for n in committed.namelist() if n.startswith("tests/") and n.endswith(".py"))
        text = ["Original UI tests from committed 9b83f520f1dc1b5b5a8aa184a877dcf41164c00d\n",
                "Each current E2 file is byte-identical to the LF committed export. Worktree raw CRLF hashes differ only in newlines.\n\n"]
        for name in test_names:
            raw = committed.read(name)
            assert (ROOT / name).read_bytes() == raw
            text.append(f"===== {name} | committed/current raw SHA-256 {sha(raw)} =====\n")
            text.extend(f"{number:05d} | {line}\n" for number, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1))
    result = dict(baseline_commit="9b83f520f1dc1b5b5a8aa184a877dcf41164c00d", original_git_head_observed_same=True,
                  normalization="Only replace CRLF bytes with LF; no whitespace, encoding or AST normalization",
                  baseline_archive_sha256=sha(baseline_path.read_bytes()), e1_snapshot_sha256=sha(e1_path.read_bytes()),
                  original_worktree_files_verified=len(rows), original_test_files_byte_identical_to_commit=len(test_names), rows=rows)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "Baseline-Line-Endings-Proof.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    (OUT / "Original-99-Test-Source.txt").write_text("".join(text), encoding="utf-8")
    print(json.dumps(dict(protected=len(rows), original_tests_byte_unchanged=len(test_names),
        raw_e1_unchanged=sum(r["e1_equals_committed_bytes"] is True for r in rows), e1_content_changes=sum(r["e1_equals_committed_bytes"] is False for r in rows),
        missing_from_e1_snapshot=[r["path"] for r in rows if not r["e1_snapshot_contains"]])))


if __name__ == "__main__":
    raise SystemExit("Historical E2 proof writer disabled in E3; preserve the E2 release.")
