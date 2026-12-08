"""Create a local development venv from installed dependencies; no network.

The prepared Python 3.11 base supplies pywin32. The borrowed GUI directory
supplies Qt and its pinned packages. This is not a standalone installer.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]


def probe_base_python(python):
    script = "import json,sys,pythoncom,win32com.client; print(json.dumps({'executable':sys.executable,'version':list(sys.version_info[:2])}))"
    result = subprocess.run([str(python), "-I", "-B", "-c", script],
                            capture_output=True, text=True, timeout=20,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("Base Python cannot import pywin32; no environment created")
    record = json.loads(result.stdout)
    if record.get("version") != [3, 11]:
        raise RuntimeError("Base Python must be 3.11; no environment created")
    return record


def check_environment(target):
    return subprocess.run([str(target/"Scripts/python.exe"), "-I", "-B",
                           str(ROOT/"tools/check_local_environment.py")]).returncode


def remove_owned_environment(target, identity, token):
    # Only undo this invocation's exclusive creation; never remove an existing venv.
    expected = ROOT.resolve()/".venv"
    marker = target/".followme-setup-owner"
    if (target.is_symlink() or target.resolve() != expected
            or (target.stat().st_dev, target.stat().st_ino) != identity
            or marker.read_text(encoding="utf-8") != token):
        raise RuntimeError("Environment ownership changed; cleanup refused")
    shutil.rmtree(target)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--packages", type=Path, help="Prepared GUI site-packages")
    args=parser.parse_args()
    target=ROOT/".venv"
    if target.exists():
        print("Existing .venv preserved; checking readiness.")
        python=target/"Scripts/python.exe"
        if not python.is_file():
            print("Existing environment is incomplete; no files changed.")
            recovery_hint(target)
            return 2
        result = check_environment(target)
        if result:
            recovery_hint(target)
        return result
    if sys.version_info[:2]!=(3,11):
        print("Python 3.11 required; no environment created.")
        return 2
    shared=args.packages or ROOT.parents[2]/"FollowMe-UI-Prototype/.venv/Lib/site-packages"
    if not (shared/"PySide6").is_dir() or not (shared/"pydantic").is_dir():
        print("Missing prepared GUI packages. See NEW-MACHINE.md; no environment created.")
        return 2
    base = Path(sys._base_executable)
    if base.name.lower()=="pythonw.exe":
        base = base.with_name("python.exe")
    print("Actual venv base interpreter: "+str(base), flush=True)
    try:
        probe_base_python(base)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print("Base Python preflight failed: "+type(error).__name__+"; no environment created.")
        return 2
    # mkdir is exclusive, preventing a concurrent setup from becoming ours to delete.
    try:
        target.mkdir()
    except FileExistsError:
        print("Another setup created the target; existing environment preserved.")
        return 2
    identity = (target.stat().st_dev, target.stat().st_ino)
    token = str(uuid4())
    marker = target/".followme-setup-owner"
    try:
        marker.write_text(token,encoding="utf-8")
        # Invoke the exact base interpreter that passed the pywin32 preflight.
        subprocess.run([str(base), "-I", "-B", "-m", "venv", "--without-pip",
                        "--system-site-packages", str(target)], check=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        paths=[ROOT/"src",ROOT/"vendor/baseline/FollowMe/src",shared.resolve()]
        line = "import sys; sys.path.extend(" + ascii([str(p) for p in paths]) + ")\n"
        (target/"Lib/site-packages/followme-local.pth").write_text(line, encoding="ascii")
        if check_environment(target):
            raise RuntimeError("New environment readiness check failed")
        marker.unlink()
        return 0
    except Exception as error:
        print("New environment setup failed: "+type(error).__name__)
        try:
            remove_owned_environment(target, identity, token)
        except Exception as cleanup_error:
            print("Cleanup NOT CONFIRMED: "+type(cleanup_error).__name__+"; inspect the newly created .venv.")
            recovery_hint(target)
        else:
            print("This invocation's new environment was removed; existing environments were not touched.")
        return 2


def recovery_hint(target):
    print("Preserved environment: "+str(target.resolve()))
    print("Close all FollowMe processes using this environment first. Manually rename this directory to a backup, then rerun setup.")
    print("No existing environment will be deleted or repaired automatically.")


if __name__=="__main__": raise SystemExit(main())
