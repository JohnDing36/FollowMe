"""The reusable acceptance entry must exercise the product service context path.

Its `--offline` mode blocks the socket layer and injects a sender, so this test
proves the request content without any real network request.
"""
import importlib.util
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_understand_acceptance", TOOLS / "run_understand_acceptance.py")
    module = importlib.util.module_from_spec(spec)
    sys.path[:0] = [str(TOOLS)]
    spec.loader.exec_module(module)
    return module


def test_acceptance_offline_precheck_uses_service_context(capsys):
    runner = _load_runner()
    assert runner.offline_check() is True
    printed = capsys.readouterr().out
    assert "CONTEXT_SUMMARY" in printed
    assert "=SUM(B2:B6)" in printed
    assert "B7" in printed