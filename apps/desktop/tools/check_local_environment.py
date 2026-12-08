"""Check GUI imports locally and authority imports in a separate owned child."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from followme_ui.application.runtime import console_python, require_local_source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-uia", action="store_true")
    args = parser.parse_args()
    import followme_ui.local_setup
    import followme_ui.application.task_client
    forbidden = {"followme", "followme_local", "pythoncom", "win32com", "comtypes"}
    assert not forbidden.intersection(sys.modules)
    root = Path(__file__).resolve().parents[1]
    require_local_source(root)
    worker_python = console_python()
    script = "import sys; sys.path[:0] = " + repr([
        str(root / "src"), str(root / "vendor/baseline/FollowMe/src")
    ]) + "; import followme_local.service, pythoncom"
    if args.require_uia:
        script += "; import comtypes.client"
    script += "; print('authority imports ready')"
    child = subprocess.run([str(worker_python), "-I", "-B", "-c", script],
        capture_output=True, text=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert child.returncode == 0, child.stderr
    assert not forbidden.intersection(sys.modules)
    result = dict(gui_core_loaded=False, separate_authority_check=True, uia_import_checked=args.require_uia,
                         excel_connected=False, model_connected=False,
                         desktop_source=str(Path(followme_ui.local_setup.__file__).resolve()),
                         worker_python=str(worker_python))
    if sys.stdout is not None:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
