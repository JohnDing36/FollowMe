"""Install an isolated Windows runtime from hash-locked wheels.

No existing environment is modified or removed, including on failure. This
script never opens Excel, loads a model configuration, or calls a model.
"""
import argparse
import os
from pathlib import Path
import platform
import stat
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MARKER = ".followme-install-incomplete"


def supported_runtime():
    return (os.name == "nt" and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 11) and struct.calcsize("P") == 8
            and platform.machine().lower() in ("amd64", "x86_64"))


def is_reparse(path):
    return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def run(command, *, timeout):
    # Disable pip configuration, indexes and credentials inherited from the shell.
    # Existing OS proxy settings remain available; no proxy is persisted here.
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith("PIP_")}
    environment["PIP_CONFIG_FILE"] = os.devnull
    subprocess.run([str(arg) for arg in command], check=True, timeout=timeout,
                   capture_output=True, text=True, env=environment,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def preflight(target):
    run([target / "Scripts/python.exe", "-I", "-B",
         ROOT / "tools/check_local_environment.py", "--require-uia"], timeout=45)


def write_source_paths(target):
    # Python 3.11 decodes .pth using the Windows locale. ASCII Python string
    # literals preserve Unicode paths under cp936, cp1252 and UTF-8 alike.
    # ascii() quotes and escapes the paths; directory text cannot become code.
    paths = [str((ROOT / "src").resolve()),
             str((ROOT / "vendor/baseline/FollowMe/src").resolve())]
    line = "import sys; sys.path.extend(" + ascii(paths) + ")\n"
    (target / "Lib/site-packages/followme-local.pth").write_text(line, encoding="ascii")


def recovery(target):
    print("Environment preserved: " + str(target.resolve()))
    print("Close its FollowMe processes, then manually rename it to a backup before retrying.")
    print("No existing environment or global Python installation was changed by this installer.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--download", action="store_true",
                      help="Explicitly allow downloading locked wheels from official PyPI")
    mode.add_argument("--wheelhouse", type=Path,
                      help="Offline directory containing the exact locked wheels")
    mode.add_argument("--check", action="store_true",
                      help="Only check an existing runtime; never install")
    args = parser.parse_args(argv)
    if not supported_runtime():
        print("Windows x64 CPython 3.11 is required; no environment created.")
        return 2
    target = ROOT / ".venv"
    if args.check:
        try:
            if not target.is_dir() or is_reparse(target) or (target / MARKER).exists():
                raise ValueError("Missing, redirected or incomplete runtime")
            preflight(target)
        except Exception as error:
            print("Runtime check failed: " + type(error).__name__)
            return 2
        print("Startup imports ready. No Excel, model, or GUI interaction was tested.")
        return 0
    if not args.download and args.wheelhouse is None:
        parser.print_help()
        print("Choose --download or --wheelhouse explicitly; no environment created.")
        return 2
    if os.path.lexists(target):
        print("Existing .venv will not be installed into or overwritten.")
        recovery(target)
        return 2
    lock = ROOT / "requirements-runtime-windows.lock"
    if not lock.is_file() or not (ROOT / "src/followme_ui").is_dir() or not (
            ROOT / "vendor/baseline/FollowMe/src/followme").is_dir():
        print("Incomplete source checkout; no environment created.")
        return 2
    if args.wheelhouse is not None and not args.wheelhouse.is_dir():
        print("Offline wheel directory not found; no environment created.")
        return 2
    base = Path(sys._base_executable)
    if base.name.lower() == "pythonw.exe":
        base = base.with_name("python.exe")
    # Exclusive mkdir also prevents two installers from owning the same target.
    try:
        target.mkdir()
    except FileExistsError:
        print("Another installer created .venv; no existing files changed.")
        return 2
    stage = "create isolated venv"
    try:
        (target / MARKER).write_text("Installation incomplete\n", encoding="utf-8")
        print("Creating an isolated Python runtime.", flush=True)
        run([base, "-I", "-B", "-m", "venv", target], timeout=120)
        python = target / "Scripts/python.exe"
        stage = "install locked runtime wheels"
        command = [python, "-I", "-B", "-m", "pip", "--isolated",
                   "--disable-pip-version-check", "--no-input", "install",
                   "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
                   "--no-deps", "--retries", "0", "--timeout", "30", "-r", lock]
        if args.wheelhouse is not None:
            command += ["--no-index", "--find-links", args.wheelhouse.resolve()]
        else:
            command += ["--index-url", "https://pypi.org/simple"]
        print("Installing hash-checked wheels; this may take several minutes.", flush=True)
        run(command, timeout=1200)
        stage = "check dependency consistency"
        run([python, "-I", "-B", "-m", "pip", "--isolated",
             "--disable-pip-version-check", "check"], timeout=45)
        stage = "write locale-independent source paths"
        write_source_paths(target)
        stage = "check application imports"
        preflight(target)
        (target / MARKER).unlink()
    except Exception as error:
        print("Setup failed at " + stage + ": " + type(error).__name__)
        # Do not echo child stderr: pip or a corporate proxy could include secrets.
        recovery(target)
        return 2
    print("Runtime ready. Start with Start-FollowMe.cmd; Excel still needs separate verification.")
    print("No workbook was opened and no MaaS configuration or API was used.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
