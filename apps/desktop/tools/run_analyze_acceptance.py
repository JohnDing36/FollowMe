"""Reusable single-shot ANALYZE acceptance runner (test-only tooling).

Runs the product service against an isolated, read-only Excel instance and a
synthetic workbook, with a one-attempt gate that allows ANALYZE only. No
expected answer is sent: only the confirmed goal and the authorized A1:B8
observations leave the machine.

Usage:
  python tools/run_analyze_acceptance.py --budget <new.json> --workbook <path> --sheet <name> [--evidence <out.json>]
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from followme_local.model_client import OpenAICompatibleModel, load_backend_model  # noqa: E402
from followme_local.model_port import ModelSettings, ModelUnavailable, LocalRejection  # noqa: E402
from followme_local.service import LocalTaskService  # noqa: E402
from safe_diagnostic import safe_diagnostic  # noqa: E402
import run_understand_acceptance as ua  # noqa: E402

GOAL = "检查这张销售表的合计是否正确，发现问题时指导我修改。"
SOURCE_FILES = ("src/followme_local/service.py", "src/followme_local/model_client.py",
                "src/followme_local/model_port.py", "tools/safe_diagnostic.py",
                "tools/run_analyze_acceptance.py", "tools/run_understand_acceptance.py")


class OnlyAnalyzeGate:
    def __init__(self, service, path, limit=1):
        self.service, self.path, self.limit = service, Path(path), int(limit)
        self.used, self.stopped = 0, False
        self.entries, self.blocked, self.evidence = [], [], {}
        self._flush()

    def _flush(self):
        tmp = str(self.path) + ".tmp"
        Path(tmp).write_text(json.dumps(dict(
            limit=self.limit, allowed=["ANALYZE"], used=self.used, stopped=self.stopped,
            attempts=self.entries, blocked=self.blocked, result=self.evidence),
            ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, str(self.path))

    def _block(self, name):
        self.blocked.append(name)
        self._flush()
        raise RuntimeError("NON_ANALYZE_BLOCKED")

    def understand(self, **kwargs):
        self._block("UNDERSTAND")

    def chat(self, **kwargs):
        self._block("CHAT")

    analyze = None  # set below

    def analyze(self, **kwargs):
        if self.stopped or self.used >= self.limit:
            raise RuntimeError("LIMIT_REACHED")
        self.used += 1
        self.entries.append(dict(n=self.used, kind="ANALYZE", at=time.time()))
        self._flush()
        started = time.perf_counter()
        try:
            result = self.service.analyze(**kwargs)
        except BaseException as exc:
            self.stopped = True
            self.evidence = dict(n=self.used, ok=False, code=getattr(exc, "code", None),
                                 request_sent=getattr(exc, "request_sent", None),
                                 diagnostic=safe_diagnostic(getattr(exc, "diagnostic", None)),
                                 error_type=type(exc).__name__,
                                 elapsed_s=round(time.perf_counter() - started, 3))
            self._flush()
            raise
        self.evidence = dict(n=self.used, ok=True, elapsed_s=round(time.perf_counter() - started, 3))
        self._flush()
        return result


def _expand(used):
    import re
    match = re.fullmatch(r"\$?([A-Z]+)\$?(\d+):\$?([A-Z]+)\$?(\d+)", (used or "").upper())
    if not match:
        return []
    def num(text):
        value = 0
        for ch in text:
            value = value * 26 + (ord(ch) - 64)
        return value
    c1, r1, c2, r2 = num(match.group(1)), int(match.group(2)), num(match.group(3)), int(match.group(4))
    out = []
    for row in range(min(r1, r2), max(r1, r2) + 1):
        for col in range(min(c1, c2), max(c1, c2) + 1):
            text = ""
            value = col
            while value > 0:
                value, rest = divmod(value - 1, 26)
                text = chr(65 + rest) + text
            out.append(text + str(row))
    return out


def run(budget_path, evidence_path=None, config_path=None, workbook=None, sheet=None):
    cfg = Path(config_path) if config_path else (Path.home() / ".followme" / "server.env")
    budget = Path(budget_path)
    if budget.exists():
        raise SystemExit("ABORT: budget already exists -> %s" % budget)
    if not cfg.exists() or not workbook or not sheet:
        raise SystemExit("ABORT: config/workbook/sheet required")
    from local_excel_connector import LocalExcelConnector

    model = load_backend_model(cfg)
    assert type(model) is OpenAICompatibleModel and type(model._settings) is ModelSettings
    app = book = None
    pid = None
    gate = None
    status = "UNEXPECTED"
    record = dict(outcome=status, attempts=0, budget_used=0,
                  source_sha256={rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
                                 for rel in SOURCE_FILES})
    try:
        app, book = ua._open_isolated_excel(workbook)
        pid = ua._excel_pid(app)
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=model,
                                   evidence_root=Path(tempfile.mkdtemp(prefix="followme-analyze-")))
        area = connector.used_range() or None
        state = service.begin_intent(goal=GOAL, workbook=str(workbook), sheet=sheet,
                                     area=area, observe=True, cloud=True)
        service.read()
        expected = _expand(area)
        observed = [snap.cells[0].ref.address for snap in service._snapshots]
        checks = dict(
            state_active=state.get("state") == "ACTIVE",
            cloud_allowed=service.state().get("cloud_allowed") is True,
            workbook_matches=connector.active_workbook_key() == ua._norm(workbook),
            sheet_matches=connector.active_sheet() == sheet,
            observation_complete=(len(observed) == len(expected) and set(observed) == set(expected)),
            contains_total_and_tail=("B8" in observed and "B7" in observed),
            uses_product_observation=service.state().get("observation", {}).get("ready") is True,
        )
        record.update(precheck=checks, observed_area=area, observed_count=len(observed))
        if not all(checks.values()):
            record.update(outcome="PRECHECK_FAILED", attempts=0)
            status = "PRECHECK_FAILED"
        else:
            gate = OnlyAnalyzeGate(service, budget)
            result = gate.analyze()
            status = "OK"
            issues = result.get("issues") or []
            steps = result.get("steps") or []
            record.update(
                outcome="OK", attempts=1, budget_used=1,
                elapsed_s=gate.evidence.get("elapsed_s"),
                transport_entries="1 (response obtained)",
                summary=result.get("summary"), hint=result.get("hint"),
                diagnostics_status=result.get("diagnostics_status"),
                issues=[dict(target_address=item.get("target_address"),
                             target_address_source=item.get("target_address_source"),
                             issue_type=item.get("issue_type"), reason=item.get("reason"),
                             impact=item.get("impact"), uncertainty=item.get("uncertainty"))
                        for item in issues],
                steps=[dict(text=item.get("text"), target_address=item.get("target_address"),
                            target_address_source=item.get("target_address_source"))
                       for item in steps],
                model_reported_b8=any(item.get("target_address") == "B8" for item in issues + steps),
                model_text_mentions_tail=any("B7" in (str(item.get("reason") or "") + str(item.get("impact") or "")
                                                     + str(item.get("text") or "") + str(item.get("uncertainty") or ""))
                                             for item in issues + steps),
                task_completed=result.get("task_completed"),
                analysis_source=result.get("analysis_source"))
    except (ModelUnavailable, LocalRejection) as exc:
        status = "FAILED"
        record.update(outcome="FAILED", attempts=gate.used if gate else 0,
                      budget_used=gate.used if gate else 0,
                      code=getattr(exc, "code", None), request_sent=getattr(exc, "request_sent", None),
                      diagnostic=safe_diagnostic(getattr(exc, "diagnostic", None)))
    except SystemExit:
        raise
    except BaseException as exc:
        record.update(outcome="UNEXPECTED", error_type=type(exc).__name__)
    finally:
        if gate is not None:
            record.update(requested_others=gate.blocked,
                          understand_requests=len([b for b in gate.blocked if b == "UNDERSTAND"]),
                          chat_requests=len([b for b in gate.blocked if b == "CHAT"]))
        if app is not None:
            record["excel_cleanup"] = ua._close_isolated_excel(app, book, pid)
            record["excel_owned_pid"] = pid
        record["outcome"] = status
        if evidence_path:
            Path(evidence_path).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print("OUTCOME", status)
    print("PRECHECK", json.dumps(record.get("precheck"), ensure_ascii=False))
    print("ATTEMPTS", record.get("attempts"), "BUDGET", budget, "ELAPSED_S", record.get("elapsed_s"))
    if status == "OK":
        print(json.dumps(dict(summary=record.get("summary"), hint=record.get("hint"),
                              diagnostics_status=record.get("diagnostics_status"),
                              issues=record.get("issues"), steps=record.get("steps"),
                              model_reported_b8=record.get("model_reported_b8"),
                              model_text_mentions_tail=record.get("model_text_mentions_tail")),
                         ensure_ascii=False, indent=1))
    elif status == "FAILED":
        print(json.dumps(dict(code=record.get("code"), request_sent=record.get("request_sent"),
                              diagnostic=record.get("diagnostic")), ensure_ascii=False))
    return status == "OK"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--budget", required=True)
    parser.add_argument("--evidence")
    parser.add_argument("--config")
    parser.add_argument("--workbook", required=True)
    parser.add_argument("--sheet", required=True)
    args = parser.parse_args()
    raise SystemExit(0 if run(args.budget, args.evidence, args.config, args.workbook, args.sheet) else 2)


if __name__ == "__main__":
    main()