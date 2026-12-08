"""Local interpreter and source identity checks; no core/COM imports."""
from pathlib import Path
import sys


def console_python(executable=None):
    path = Path(sys.executable if executable is None else executable)
    if path.name.lower() == "pythonw.exe":
        path = path.with_name("python.exe")
    if not path.is_file():
        raise FileNotFoundError("The current environment has no console Python interpreter")
    return path


def require_local_source(root):
    actual = Path(__file__).resolve().parents[1]
    expected = Path(root).resolve() / "src/followme_ui"
    if actual != expected:
        raise RuntimeError("FollowMe source does not belong to this desktop directory")
