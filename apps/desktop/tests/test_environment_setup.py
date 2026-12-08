"""Regression checks for environment identity and safe failed-setup cleanup."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import venv

import pytest

from followme_ui.application.runtime import console_python, require_local_source

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("setup_under_test", ROOT/"tools/setup_local_environment.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    shared = tmp_path/"gui-packages"
    for name in ("PySide6", "pydantic"):
        (shared/name).mkdir(parents=True)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["setup", "--packages", str(shared)])
    return module, shared


def successful_builder(module, monkeypatch):
    calls = []
    monkeypatch.setattr(module, "probe_base_python", lambda python: calls.append(("probe", python)))
    def create(command, **kwargs):
        calls.append(("create", Path(command[0])))
        assert command[1:4] == ["-I", "-B", "-m"]
        target = Path(command[-1])
        (target/"Scripts").mkdir()
        (target/"Scripts/python.exe").touch()
        (target/"Lib/site-packages").mkdir(parents=True)
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(module.subprocess, "run", create)
    return calls


def test_probe_and_creation_use_the_same_base_not_invoking_venv(setup, monkeypatch):
    module, shared = setup
    calls = successful_builder(module, monkeypatch)
    monkeypatch.setattr(module, "check_environment", lambda target: 0)
    assert module.main() == 0
    base = Path(sys._base_executable)
    if base.name.lower() == "pythonw.exe":
        base = base.with_name("python.exe")
    assert calls == [("probe", base), ("create", base)]
    import site
    monkeypatch.setattr(sys, "path", list(sys.path))
    site.addsitedir(str(module.ROOT/".venv/Lib/site-packages"))
    assert sys.path[-3:] == [str(module.ROOT/"src"), str(module.ROOT/"vendor/baseline/FollowMe/src"), str(shared.resolve())]
    assert not (module.ROOT/".venv/.followme-setup-owner").exists()


def test_base_missing_pywin32_never_creates_environment(setup, monkeypatch):
    module, _ = setup
    def missing(python):
        raise RuntimeError("Base lacks pywin32 even if the invoking venv provides it")
    monkeypatch.setattr(module, "probe_base_python", missing)
    assert module.main() == 2
    assert not (module.ROOT/".venv").exists()


@pytest.mark.parametrize("failure", ["creation", "readiness"])
def test_new_failed_environment_removed_without_touching_other_files(setup, monkeypatch, failure):
    module, _ = setup
    protected = module.ROOT/"other-environment"
    protected.mkdir()
    (protected/"keep.txt").write_text("preserve")
    successful_builder(module, monkeypatch)
    if failure == "creation":
        def fail(*args, **kwargs):
            raise subprocess.CalledProcessError(1, args[0])
        monkeypatch.setattr(module.subprocess, "run", fail)
    monkeypatch.setattr(module, "check_environment", lambda target: 1)
    assert module.main() == 2
    assert not (module.ROOT/".venv").exists()
    assert (protected/"keep.txt").read_text() == "preserve"


@pytest.mark.parametrize("has_python", [False, True])
def test_existing_environment_never_deleted_on_failure(setup, monkeypatch, has_python, capsys):
    module, _ = setup
    target = module.ROOT/".venv"
    target.mkdir()
    (target/"keep.txt").write_text("existing")
    if has_python:
        (target/"Scripts").mkdir()
        (target/"Scripts/python.exe").touch()
    monkeypatch.setattr(module, "check_environment", lambda target: 2)
    assert module.main() == 2
    assert (target/"keep.txt").read_text() == "existing"
    output = capsys.readouterr().out
    assert str(target.resolve()) in output and "rename" in output


def test_cleanup_refuses_changed_ownership(setup):
    module, _ = setup
    target = module.ROOT/".venv"
    target.mkdir()
    identity = (target.stat().st_dev, target.stat().st_ino)
    (target/".followme-setup-owner").write_text("someone-else")
    with pytest.raises(RuntimeError, match="ownership"):
        module.remove_owned_environment(target, identity, "our-token")
    assert target.exists()


def test_pythonw_requires_a_real_console_peer_and_source_must_match(tmp_path):
    gui = tmp_path/"pythonw.exe"
    gui.touch()
    with pytest.raises(FileNotFoundError):
        console_python(gui)
    peer = tmp_path/"python.exe"
    peer.touch()
    assert console_python(gui) == peer
    require_local_source(ROOT)
    with pytest.raises(RuntimeError):
        require_local_source(tmp_path)


def test_demo_script_rejects_a_foreign_editable_package_before_app_import(tmp_path):
    foreign = tmp_path/"foreign/followme_ui"
    (foreign/"application").mkdir(parents=True)
    (foreign/"__init__.py").write_text("")
    (foreign/"application/__init__.py").write_text("")
    (foreign/"application/runtime.py").write_bytes((ROOT/"src/followme_ui/application/runtime.py").read_bytes())
    (foreign/"app.py").write_text("raise AssertionError('foreign app must never be imported')\n")
    environment = tmp_path/"isolated"
    venv.create(environment, with_pip=False)
    (environment/"Lib/site-packages/foreign.pth").write_text("import sys; sys.path.append(" + ascii(str(foreign.parent)) + ")\n", encoding="ascii")
    result = subprocess.run([str(environment/"Scripts/python.exe"), "-I", "-B",
                             str(ROOT/"tools/start_desktop.py"), "--check"],
                            capture_output=True, text=True, errors="replace", timeout=20)
    assert result.returncode != 0
    assert "source does not belong" in result.stderr
    assert "foreign app must never be imported" not in result.stderr
