import ast
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {"followme", "followme_local", "pythoncom", "win32com", "win32api", "win32gui", "pywinauto", "uiautomation", "openpyxl", "xlwings", "pandas", "requests", "httpx", "socket"}


def test_no_privileged_or_network_imports_and_no_dynamic_execution():
    # The new non-UI authority imports the pinned core deliberately. All UI
    # code, including its private-pipe client, retains this original boundary.
    for path in (ROOT / "src" / "followme_ui").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(alias.name.split(".")[0] in FORBIDDEN for alias in node.names), path
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                assert (node.module or "").split(".")[0] not in FORBIDDEN, path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("eval", "exec", "__import__"), path
    for path in (ROOT / "src" / "followme_ui" / "presentation").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not any(isinstance(node, ast.ImportFrom) and "backends" in (node.module or "") for node in ast.walk(tree)), path


def test_runtime_probe_no_core_excel_files_network_or_privileged_modules():
    script = r'''
import sys, json, importlib.abc
blocked = {"followme", "followme_local", "pythoncom", "win32com", "win32api", "win32gui", "pywinauto", "uiautomation", "openpyxl", "xlwings"}
seen = []
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in blocked:
            raise AssertionError("privileged import")
sys.meta_path.insert(0, Guard())
def audit(event, args):
    if event in ("socket.connect", "subprocess.Popen"):
        raise AssertionError("unexpected IO")
    if event == "open" and type(args[0]) is str and args[0].lower().endswith((".xlsx", ".xlsm", ".xls", ".csv")):
        raise AssertionError("spreadsheet file access")
sys.addaudithook(audit)
from followme_ui.backends.demo import DemoBackend, DemoControls
from followme_ui.backends.production_disabled import ProductionDisabledBackend
from followme_ui.application.dto import make_command
for port in (DemoBackend(), ProductionDisabledBackend()):
    port.open().result(5)
    s = port.get_snapshot().result(5)
    if s.mode == "DEMO":
        tid = s.active_task.active_task_id
        controls = DemoControls(port)
        controls.apply("SUM_CORRECT", tid).result(5)
        port.submit(make_command("REQUEST_VERIFICATION", tid)).result(5)
    else:
        assert not s.context and not s.task_catalog.tasks
    port.close().result(5)
    port.shutdown()
assert not blocked.intersection(sys.modules)
print(json.dumps({"probe":"passed", "privileged_modules_loaded":False, "real_spreadsheet_io":False, "network":False}))
'''
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["probe"] == "passed"
