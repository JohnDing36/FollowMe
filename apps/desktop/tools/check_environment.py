"""Read-only preflight. Never initializes COM or connects to Excel."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from followme_ui.application.runtime import console_python, require_local_source


def main():
    root = Path(__file__).resolve().parents[1]
    errors = []
    if sys.version_info[:2] != (3, 11):
        errors.append("UI interpreter must be Python 3.11")
    for module in ("followme_ui.excel_demo.backend", "PySide6.QtWidgets"):
        if importlib.util.find_spec(module) is None:
            errors.append(f"Missing UI module: {module}")
    import followme_ui
    if Path(followme_ui.__file__).resolve() != root / "src" / "followme_ui" / "__init__.py":
        errors.append("UI source path does not match this independent demo")
    try:
        require_local_source(root)
        reader = console_python()
    except (RuntimeError, FileNotFoundError) as error:
        errors.append(str(error))
    else:
        probe = subprocess.run([str(reader), "-I", "-B", "-c",
            "import importlib.util,sys;sys.exit(0 if all(importlib.util.find_spec(x) is not None for x in ('pythoncom','win32com')) else 2)"],
            capture_output=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if probe.returncode:
            errors.append("Existing reader environment does not provide pywin32")
    sample = root / "outputs" / "followme-excel-demo-20261120" / "FollowMe-Demo.xlsx"
    if not sample.is_file():
        errors.append("Synthetic exercise workbook is missing")
    if sys.stdout is not None:
        print(json.dumps({"ready": not errors, "errors": errors, "excel_initialized": False, "workbook_reads": 0}, ensure_ascii=False))
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
