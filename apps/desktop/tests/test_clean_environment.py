"""Installer boundaries: explicit network opt-in, isolation, and preserved failures."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def installer(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "clean_setup_under_test", ROOT / "tools/setup_clean_environment.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "supported_runtime", lambda: True)
    for path in ("src/followme_ui", "vendor/baseline/FollowMe/src/followme"):
        (tmp_path / path).mkdir(parents=True)
    (tmp_path / "requirements-runtime-windows.lock").write_bytes(
        (ROOT / "requirements-runtime-windows.lock").read_bytes())
    return module


def fake_runner(module, monkeypatch, failure=None):
    commands = []
    def execute(command, *, timeout):
        command = [str(item) for item in command]
        commands.append(command)
        if "venv" in command:
            (module.ROOT / ".venv/Scripts").mkdir()
            (module.ROOT / ".venv/Scripts/python.exe").touch()
            (module.ROOT / ".venv/Lib/site-packages").mkdir(parents=True)
        if failure and failure(command):
            raise subprocess.CalledProcessError(1, command, stderr="private-error-sentinel")
    monkeypatch.setattr(module, "run", execute)
    return commands


def test_network_requires_explicit_choice(installer, monkeypatch):
    calls = fake_runner(installer, monkeypatch)
    assert installer.main([]) == 2
    assert not calls and not (installer.ROOT / ".venv").exists()


def test_unsupported_runtime_creates_nothing(installer, monkeypatch):
    monkeypatch.setattr(installer, "supported_runtime", lambda: False)
    calls = fake_runner(installer, monkeypatch)
    assert installer.main(["--download"]) == 2
    assert not calls and not (installer.ROOT / ".venv").exists()


def test_existing_environment_is_never_installed_into(installer, monkeypatch):
    target = installer.ROOT / ".venv"
    target.mkdir()
    keep = target / "existing.txt"
    keep.write_text("keep")
    calls = fake_runner(installer, monkeypatch)
    assert installer.main(["--download"]) == 2
    assert not calls and keep.read_text() == "keep"


def test_missing_offline_directory_creates_nothing(installer, monkeypatch):
    calls = fake_runner(installer, monkeypatch)
    assert installer.main(["--wheelhouse", str(installer.ROOT / "absent")]) == 2
    assert not calls and not (installer.ROOT / ".venv").exists()


@pytest.mark.parametrize("offline", [False, True])
def test_success_is_isolated_hash_locked_and_uses_only_repository_sources(installer, monkeypatch, offline):
    calls = fake_runner(installer, monkeypatch)
    wheels = installer.ROOT / "wheels"
    wheels.mkdir()
    args = ["--wheelhouse", str(wheels)] if offline else ["--download"]
    assert installer.main(args) == 0
    create = next(command for command in calls if "venv" in command)
    assert "--system-site-packages" not in create
    install = next(command for command in calls if "install" in command)
    assert {"--isolated", "--require-hashes", "--no-deps", "--only-binary=:all:"}.issubset(install)
    assert ("--no-index" in install) == offline
    assert ("--index-url" in install) != offline
    if not offline:
        assert install[install.index("--index-url") + 1] == "https://pypi.org/simple"
    assert any(command[-1] == "check" for command in calls)
    target = installer.ROOT / ".venv"
    assert not (target / installer.MARKER).exists()
    data = (target / "Lib/site-packages/followme-local.pth").read_bytes()
    assert data.isascii() and data.startswith(b"import sys; sys.path.extend(")


@pytest.mark.parametrize("stage", ["venv", "install", "check", "check_local_environment.py"])
def test_failed_stages_preserve_incomplete_environment_and_redact_errors(installer, monkeypatch, capsys, stage):
    calls = fake_runner(installer, monkeypatch,
                        lambda command: any(Path(item).name == stage for item in command))
    assert installer.main(["--download"]) == 2
    target = installer.ROOT / ".venv"
    assert target.is_dir() and (target / installer.MARKER).exists()
    assert "private-error-sentinel" not in capsys.readouterr().out
    before = len(calls)
    assert installer.main(["--download"]) == 2
    assert len(calls) == before


def test_check_never_installs_and_rejects_incomplete_or_redirected_runtime(installer, monkeypatch):
    target = installer.ROOT / ".venv"
    target.mkdir()
    monkeypatch.setattr(installer, "is_reparse", lambda path: False)
    calls = fake_runner(installer, monkeypatch)
    (target / installer.MARKER).touch()
    assert installer.main(["--check"]) == 2 and not calls
    (target / installer.MARKER).unlink()
    monkeypatch.setattr(installer, "is_reparse", lambda path: True)
    assert installer.main(["--check"]) == 2 and not calls
    monkeypatch.setattr(installer, "is_reparse", lambda path: False)
    assert installer.main(["--check"]) == 0
    assert len(calls) == 1
    assert Path(calls[0][-2]).name == "check_local_environment.py"
    assert calls[0][-1] == "--require-uia"


def test_child_process_ignores_custom_pip_configuration(installer, monkeypatch):
    recorded = {}
    monkeypatch.setenv("PIP_INDEX_URL", "https://private.invalid/")
    monkeypatch.setenv("PIP_EXTRA_INDEX_URL", "https://private.invalid/extra")
    def run(command, **kwargs):
        recorded.update(kwargs)
    monkeypatch.setattr(installer.subprocess, "run", run)
    installer.run(["python", "--version"], timeout=5)
    env = recorded["env"]
    assert "PIP_INDEX_URL" not in env and "PIP_EXTRA_INDEX_URL" not in env
    assert env["PIP_CONFIG_FILE"] == installer.os.devnull
    assert recorded["capture_output"] and recorded["check"]


@pytest.mark.parametrize("codec", ["cp936", "cp1252", "utf-8"])
def test_unicode_and_quoted_paths_survive_pth_locale_decoding(installer, monkeypatch, codec):
    root = installer.ROOT / "中文 空格 café ' ; 路径"
    monkeypatch.setattr(installer, "ROOT", root)
    site = root / ".venv/Lib/site-packages"
    site.mkdir(parents=True)
    installer.write_source_paths(root / ".venv")
    raw = (site / "followme-local.pth").read_bytes()
    assert raw.decode(codec) == raw.decode("ascii")
    script = ("import site,sys,json; site.addsitedir(" + ascii(str(site))
              + "); print(json.dumps(sys.path))")
    child = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8=0", "-S", "-c", script],
                           capture_output=True, text=True, timeout=15)
    assert child.returncode == 0 and not child.stderr, child.stderr
    paths = json.loads(child.stdout)
    assert str((root / "src").resolve()) in paths
    assert str((root / "vendor/baseline/FollowMe/src").resolve()) in paths


@pytest.mark.parametrize("filename", [".followme-install-incomplete", "followme-local.pth"])
def test_metadata_write_failure_preserves_target(installer, monkeypatch, filename):
    fake_runner(installer, monkeypatch)
    original = Path.write_text
    def write(path, *args, **kwargs):
        if path.name == filename:
            raise OSError("metadata write refused")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "write_text", write)
    assert installer.main(["--download"]) == 2
    assert (installer.ROOT / ".venv").is_dir()
    assert installer.main(["--download"]) == 2


def test_relative_wheelhouse_keeps_callers_directory(installer, monkeypatch):
    caller = installer.ROOT / "caller"
    (caller / "wheels").mkdir(parents=True)
    monkeypatch.chdir(caller)
    calls = fake_runner(installer, monkeypatch)
    assert installer.main(["--wheelhouse", "wheels"]) == 0
    command = next(c for c in calls if "install" in c)
    assert command[command.index("--find-links") + 1] == str((caller / "wheels").resolve())


def test_concurrent_creator_is_preserved(installer, monkeypatch):
    calls = fake_runner(installer, monkeypatch)
    original = Path.mkdir
    target = installer.ROOT / ".venv"
    def create(path, *args, **kwargs):
        original(path, *args, **kwargs)
        if path == target:
            (target / "other-installer.txt").write_text("keep")
            raise FileExistsError("another creator won")
    monkeypatch.setattr(Path, "mkdir", create)
    assert installer.main(["--download"]) == 2
    assert not calls and (target / "other-installer.txt").read_text() == "keep"


@pytest.mark.parametrize("isolated", [False, True])
def test_pip_devnull_disables_global_user_and_site_files(tmp_path, monkeypatch, isolated):
    from pip._internal import configuration
    files = {}
    for kind in (configuration.kinds.GLOBAL, configuration.kinds.USER, configuration.kinds.SITE):
        path = tmp_path / (kind + ".ini")
        path.write_text("[global]\nextra-index-url = https://example.invalid/never-contact\n")
        files[kind] = [str(path)]
    monkeypatch.setattr(configuration, "get_configuration_files", lambda: files)
    monkeypatch.delenv("PIP_CONFIG_FILE", raising=False)
    control = configuration.Configuration(isolated=True)
    control.load()
    assert control.get_value("global.extra-index-url") == "https://example.invalid/never-contact"
    monkeypatch.setenv("PIP_CONFIG_FILE", configuration.os.devnull)
    config = configuration.Configuration(isolated=isolated)
    config.load()
    # Non-isolated mode may report the PIP_CONFIG_FILE control variable itself;
    # none of the three synthetic configuration files may contribute values.
    assert set(dict(config.items())).issubset({":env:.config-file"})
