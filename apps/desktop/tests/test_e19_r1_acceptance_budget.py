"""E19-R1 acceptance budget offline validation (transport double; zero MaaS)."""
import os
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from acceptance_budget import AcceptanceBudget, BatchStopped, BudgetedModel, BudgetExceeded  # noqa: E402
from followme_local.model_port import ModelUnavailable  # noqa: E402


class FakeModel:
    def __init__(self, fail_on=None):
        self.calls = 0
        self.fail_on = fail_on

    def status(self):
        return {"state": "TEST_TRANSPORT", "verified_call": False}

    def analyze(self, **request):
        self.calls += 1
        if self.fail_on is not None and self.calls == self.fail_on:
            raise RuntimeError("transport failure")
        return {"ok": self.calls}

    def respond(self, **request):
        return self.analyze(**request)

    def understand(self, **request):
        return self.analyze(**request)


def test_cap_four_and_fifth_rejected_before_send(tmp_path):
    budget = AcceptanceBudget(4, tmp_path / "budget.json")
    model = FakeModel()
    wrapped = BudgetedModel(model, budget)
    for _ in range(4):
        assert wrapped.analyze(task_instruction="t", authorized_snapshot_json=())
    assert model.calls == 4
    try:
        wrapped.analyze(task_instruction="t", authorized_snapshot_json=())
        assert False
    except BudgetExceeded:
        pass
    assert model.calls == 4          # fifth rejected before send


def test_budget_not_reset_by_new_object_or_service_like_reset(tmp_path):
    path = tmp_path / "budget.json"
    budget = AcceptanceBudget(4, path)
    model = FakeModel()
    wrapped = BudgetedModel(model, budget)
    for _ in range(4):
        wrapped.understand(goal="g")
    # a new task/scenario would build a new service/budget object over the same file
    again = AcceptanceBudget(4, path)
    assert again.state()["used"] == 4
    try:
        again.reserve("UNDERSTAND")
        assert False
    except BudgetExceeded:
        pass
    # a product quota reset is unrelated; the file remains at 4
    assert again.state()["used"] == 4


def test_failure_stops_batch_and_no_further_send(tmp_path):
    budget = AcceptanceBudget(4, tmp_path / "budget.json")
    model = FakeModel(fail_on=2)
    wrapped = BudgetedModel(model, budget)
    wrapped.analyze()
    try:
        wrapped.analyze()
        assert False
    except RuntimeError:
        pass
    assert model.calls == 2
    try:
        wrapped.analyze()
        assert False
    except BatchStopped:
        pass
    assert model.calls == 2          # no send after failure
    assert budget.state()["stopped"] is True


def test_cross_process_file_sharing(tmp_path):
    path = str(tmp_path / "budget.json")
    AcceptanceBudget(4, path)        # initialize
    code = (
        "import sys; sys.path.insert(0, r'" + str(TOOLS) + "');\n"
        "from acceptance_budget import AcceptanceBudget, BudgetExceeded\n"
        "try:\n"
        "    b=AcceptanceBudget(4, sys.argv[1]); print('OK', b.reserve('ANALYZE'))\n"
        "except BudgetExceeded:\n"
        "    print('REJECTED')\n"
    )
    outputs = []
    for _ in range(5):
        out = subprocess.run([sys.executable, "-c", code, path], capture_output=True,
                             text=True, timeout=60)
        outputs.append(out.stdout.strip())
    assert sum(1 for o in outputs if o.startswith("OK")) == 4
    assert sum(1 for o in outputs if o == "REJECTED") == 1
    assert AcceptanceBudget(4, path).state()["used"] == 4

class BudgetedModelTest:
    """Tests for BudgetedModel failure evidence persisted by AcceptanceBudget."""

    class FailingModel:
        def status(self):
            return {"state": "TEST_TRANSPORT", "verified_call": False}

        def understand(self, **request):
            raise ModelUnavailable("PRIVATE_MODEL_TEXT_SHOULD_NOT_BE_STORED",
                                   request_sent=True, code="UNDERSTAND_INVALID",
                                   diagnostic={"stage": "schema",
                                               "errors": [{"path": "summary",
                                                           "error": "string_type"}],
                                               "raw": "PRIVATE_MODEL_TEXT_SHOULD_NOT_BE_STORED"})

        def analyze(self, **request):
            raise AssertionError("not used")

        def respond(self, **request):
            raise AssertionError("not used")

    def test_failed_attempt_records_safe_code_sent_and_diagnostic(self, tmp_path):
        path = tmp_path / "budget.json"
        budget = AcceptanceBudget(4, path)
        wrapped = BudgetedModel(self.FailingModel(), budget)
        try:
            wrapped.understand(goal="g")
            assert False
        except ModelUnavailable:
            pass

        state = budget.state()
        assert state["stopped"] is True and state["used"] == 1
        assert state["stop_code"] == "UNDERSTAND_INVALID"
        assert state["stop_request_sent"] is True
        assert state["stop_diagnostic"] == {"stage": "schema", "errors": [
            {"path": "summary", "error": "string_type"}]}
        attempt = state["attempts"][0]
        assert attempt["kind"] == "UNDERSTAND" and attempt["result"] == "failed"
        assert attempt["code"] == "UNDERSTAND_INVALID"
        assert attempt["request_sent"] is True

    def test_failure_evidence_never_stores_model_text_or_raw_fields(self, tmp_path):
        path = tmp_path / "budget.json"
        wrapped = BudgetedModel(self.FailingModel(), AcceptanceBudget(4, path))
        try:
            wrapped.understand(goal="g")
        except ModelUnavailable:
            pass
        written = path.read_text(encoding="utf-8")
        assert "PRIVATE_MODEL_TEXT_SHOULD_NOT_BE_STORED" not in written
        assert "not-a-real" not in written
        assert "raw" not in written

    def test_successful_attempt_keeps_batch_open(self, tmp_path):
        class WorkingModel:
            def status(self):
                return {"state": "TEST_TRANSPORT", "verified_call": False}

            def understand(self, **request):
                return {"understood": True}

        path = tmp_path / "budget.json"
        budget = AcceptanceBudget(4, path)
        result = BudgetedModel(WorkingModel(), budget).understand(goal="g")
        assert result == {"understood": True}
        state = budget.state()
        assert state["stopped"] is False
        assert state["attempts"][0]["result"] == "ok"
        assert "stop_code" not in state and "stop_diagnostic" not in state