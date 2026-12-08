"""Behavioral installer checks using complete, independent connector fixtures."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / "scripts" / "install_hermes_plugin.py"
FILES = (
    "plugin.yaml",
    "__init__.py",
    "client.py",
    "settings.py",
    "schemas.py",
    "tools.py",
    "skills/kubepilot/SKILL.md",
    "dashboard/manifest.json",
    "dashboard/dist/index.js",
    "dashboard/dist/style.css",
    "dashboard/plugin_api.py",
)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    for name in FILES:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name == "plugin.yaml":
            text = 'name: kubepilot\nversion: "0.1.0"\ndescription: Fixture connector\n'
        elif name == "dashboard/manifest.json":
            text = json.dumps({
                "name": "kubepilot",
                "tab": {"path": "/kubepilot", "position": "end"},
                "entry": "dist/index.js",
                "css": "dist/style.css",
                "api": "plugin_api.py",
            })
        elif name.endswith(".py"):
            text = 'raise AssertionError("installer must never import connector code")\n'
        else:
            text = '---\nname: kubepilot\ndescription: Fixture usage\n---\nRead only.\n'
        target.write_text(text)
    return root


@pytest.fixture
def installer():
    assert INSTALLER.is_file(), "safe local installer has not been implemented"
    spec = importlib.util.spec_from_file_location("kubepilot_installer_test", INSTALLER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cli(source: Path, home: Path | None, tmp_path: Path, **env: str) -> subprocess.CompletedProcess:
    command = [sys.executable, str(INSTALLER), "--source", str(source)]
    if home is not None:
        command.extend(["--hermes-home", str(home)])
    environment = dict(os.environ)
    environment.pop("HERMES_HOME", None)
    environment.update(HOME=str(tmp_path / "default-user"), PYTHONDONTWRITEBYTECODE="1")
    environment.update(env)
    return subprocess.run(command, env=environment, capture_output=True, text=True, check=False)


def test_cli_installs_only_connector_and_leaves_config_unchanged(source: Path, tmp_path: Path):
    home = tmp_path / "isolated-home"
    home.mkdir()
    (home / "config.yaml").write_text("plugins:\n  enabled: []\n")
    (home / ".env").write_text("EXISTING_SECRET=leave-unchanged\n")
    for name in (".env", "private.pem", "__pycache__/client.pyc", "extra.py", "README.md"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("must not be copied")
    result = cli(source, home, tmp_path)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["plugin"] == "kubepilot"
    assert payload["enabled_by_installer"] is False
    assert payload["effective_enabled"] == "unknown"
    assert payload["destination"] == str(home / "plugins" / "kubepilot")
    installed = home / "plugins" / "kubepilot"
    assert sorted(str(p.relative_to(installed)) for p in installed.rglob("*") if p.is_file()) == sorted(FILES)
    for name in FILES:
        assert (installed / name).read_bytes() == (source / name).read_bytes()
    assert (home / "config.yaml").read_text() == "plugins:\n  enabled: []\n"
    assert (home / ".env").read_text() == "EXISTING_SECRET=leave-unchanged\n"
    assert sorted(p.name for p in home.iterdir()) == [".env", "config.yaml", "plugins"]
    assert sorted(p.name for p in (home / "plugins").iterdir()) == ["kubepilot"]


@pytest.mark.parametrize("selection", ["option", "environment", "default"])
def test_cli_home_precedence_never_targets_a_sibling_profile(source: Path, tmp_path: Path, selection: str):
    explicit = tmp_path / "explicit"
    environment_home = tmp_path / "profile-environment"
    default = tmp_path / "default-user" / ".hermes"
    env = {} if selection == "default" else {"HERMES_HOME": str(environment_home)}
    result = cli(source, explicit if selection == "option" else None, tmp_path, **env)
    assert result.returncode == 0, result.stderr
    expected = {"option": explicit, "environment": environment_home, "default": default}[selection]
    assert json.loads(result.stdout)["destination"] == str(expected / "plugins" / "kubepilot")
    assert {p for p in (explicit, environment_home, default) if p.exists()} == {expected}


@pytest.mark.parametrize("kind", ["empty-directory", "populated-directory", "file", "broken-symlink"])
def test_refuses_existing_destination_without_overwrite(source: Path, tmp_path: Path, kind: str):
    home = tmp_path / "home"
    destination = home / "plugins" / "kubepilot"
    destination.parent.mkdir(parents=True)
    if kind.endswith("directory"):
        destination.mkdir()
        if kind == "populated-directory":
            (destination / "keep.txt").write_text("keep")
    elif kind == "file":
        destination.write_text("keep")
    else:
        destination.symlink_to(tmp_path / "missing", target_is_directory=True)
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "destination_exists"
    assert destination.is_symlink() or destination.exists()
    if kind == "populated-directory":
        assert (destination / "keep.txt").read_text() == "keep"
    elif kind == "file":
        assert destination.read_text() == "keep"
    assert sorted(p.name for p in destination.parent.iterdir()) == ["kubepilot"]


@pytest.mark.parametrize("missing", FILES)
def test_incomplete_source_is_rejected_before_home_writes(source: Path, tmp_path: Path, missing: str):
    (source / missing).unlink()
    home = tmp_path / "home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "invalid_source"
    assert not home.exists()


@pytest.mark.parametrize("component", ["home", "plugins", "ancestor"])
def test_rejects_destination_symlink_escape(source: Path, tmp_path: Path, component: str):
    outside = tmp_path / "outside"
    outside.mkdir()
    home = tmp_path / "home"
    if component == "home":
        home.symlink_to(outside, target_is_directory=True)
    elif component == "plugins":
        home.mkdir()
        (home / "plugins").symlink_to(outside, target_is_directory=True)
    else:
        link = tmp_path / "linked-ancestor"
        link.symlink_to(outside, target_is_directory=True)
        home = link / "nested-home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "unsafe_path"
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("component", ["root", "ancestor", "client.py", "skills", "skills/kubepilot/SKILL.md"])
def test_rejects_source_symlinks(source: Path, tmp_path: Path, component: str):
    if component == "root":
        link = tmp_path / "source-link"
        link.symlink_to(source, target_is_directory=True)
        source = link
    elif component == "ancestor":
        link = tmp_path / "source-parent-link"
        link.symlink_to(tmp_path, target_is_directory=True)
        source = link / "source"
    else:
        target = source / component
        saved = tmp_path / "original"
        target.rename(saved)
        target.symlink_to(saved, target_is_directory=saved.is_dir())
    home = tmp_path / "home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] in {"unsafe_path", "invalid_source"}
    assert not home.exists()


def test_nonregular_source_file_is_rejected_without_blocking(source: Path, tmp_path: Path):
    (source / "client.py").unlink()
    os.mkfifo(source / "client.py")
    result = cli(source, tmp_path / "home", tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "invalid_source"
    assert not (tmp_path / "home").exists()


def test_failed_copy_removes_partial_destination_and_staging(installer, source: Path, tmp_path: Path, monkeypatch):
    real_copyfile = shutil.copyfile
    calls = 0

    def fail_second_file(src, dst, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("fixture-only simulated disk error")
        return real_copyfile(src, dst, **kwargs)

    monkeypatch.setattr(installer.shutil, "copyfile", fail_second_file)
    home = tmp_path / "home"
    with pytest.raises(installer.InstallError) as error:
        installer.install_plugin(source=source, hermes_home=home)
    assert error.value.code == "copy_failed"
    assert not (home / "plugins" / "kubepilot").exists()
    assert list((home / "plugins").iterdir()) == []
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]


def test_cli_default_source_is_relative_to_script_not_working_directory(source: Path, tmp_path: Path):
    repository = tmp_path / "fixture-repository"
    (repository / "scripts").mkdir(parents=True)
    shutil.copyfile(INSTALLER, repository / "scripts" / INSTALLER.name)
    target_source = repository / "plugins" / "hermes" / "kubepilot"
    shutil.copytree(source, target_source)
    home = tmp_path / "home"
    result = subprocess.run(
        [sys.executable, str(repository / "scripts" / INSTALLER.name), "--hermes-home", str(home)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert (home / "plugins" / "kubepilot" / "plugin.yaml").read_bytes() == (source / "plugin.yaml").read_bytes()


def test_empty_source_file_is_rejected_before_writing(source: Path, tmp_path: Path):
    (source / "client.py").write_text("")
    home = tmp_path / "home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "invalid_source"
    assert not home.exists()


def test_refuses_source_destination_overlap(source: Path, tmp_path: Path):
    home = source / "nested-home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "unsafe_path"
    assert not home.exists()


def test_late_destination_is_preserved(installer, source: Path, tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    destination = home / "plugins" / "kubepilot"
    real_copyfile = shutil.copyfile

    def create_competing_destination(src, dst, **kwargs):
        result = real_copyfile(src, dst, **kwargs)
        if Path(src).name == "tools.py":
            destination.mkdir()
            (destination / "keep.txt").write_text("created by another installer")
        return result

    monkeypatch.setattr(installer.shutil, "copyfile", create_competing_destination)
    with pytest.raises(installer.InstallError) as error:
        installer.install_plugin(source=source, hermes_home=home)
    assert error.value.code == "destination_exists"
    assert (destination / "keep.txt").read_text() == "created by another installer"
    assert sorted(p.name for p in destination.parent.iterdir()) == ["kubepilot"]
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]


def test_failed_publication_removes_reservation(installer, source: Path, tmp_path: Path, monkeypatch):
    def fail_rename(self, target):
        raise OSError("fixture-only simulated publication failure")

    monkeypatch.setattr(installer.Path, "rename", fail_rename)
    home = tmp_path / "home"
    with pytest.raises(installer.InstallError) as error:
        installer.install_plugin(source=source, hermes_home=home)
    assert error.value.code == "copy_failed"
    assert list((home / "plugins").iterdir()) == []
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]


def test_cleanup_failure_still_returns_structured_error(installer, source: Path, tmp_path: Path, monkeypatch, capsys):
    def fail_copy(*args, **kwargs):
        raise OSError("fixture-only copy error")

    def fail_cleanup(*args, **kwargs):
        raise PermissionError("PRIVATE_PATH_SHOULD_NOT_APPEAR")

    monkeypatch.setattr(installer.shutil, "copyfile", fail_copy)
    monkeypatch.setattr(installer.shutil, "rmtree", fail_cleanup)
    home = tmp_path / "home"
    assert installer.main(["--source", str(source), "--hermes-home", str(home)]) == 1
    output = capsys.readouterr()
    payload = json.loads(output.out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "cleanup_failed"
    assert "PRIVATE_PATH_SHOULD_NOT_APPEAR" not in output.out + output.err
    assert not (home / "plugins" / "kubepilot").exists()


def test_disappearing_source_is_rejected_and_staging_cleaned(installer, source: Path, tmp_path: Path, monkeypatch):
    real_copyfile = shutil.copyfile

    def remove_next_file(src, dst, **kwargs):
        result = real_copyfile(src, dst, **kwargs)
        if Path(src).name == "plugin.yaml":
            (source / "client.py").unlink()
        return result

    monkeypatch.setattr(installer.shutil, "copyfile", remove_next_file)
    home = tmp_path / "home"
    with pytest.raises(installer.InstallError):
        installer.install_plugin(source=source, hermes_home=home)
    assert list((home / "plugins").iterdir()) == []
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]


@pytest.mark.parametrize("platform", ["nt", "other"])
def test_non_posix_platform_refused_by_explicit_support_guard(installer, platform):
    assert hasattr(installer, "require_supported_platform"), "Installer platform safety guard missing"
    with pytest.raises(installer.InstallError) as caught:
        installer.require_supported_platform(platform)
    assert caught.value.code == "unsupported_platform"


def test_platform_guard_runs_before_source_or_destination_access(installer, tmp_path, monkeypatch):
    def refuse(platform):
        raise installer.InstallError("unsupported_platform", "Fixture platform refusal")

    def forbidden(source):
        pytest.fail("Unsupported platform attempted source access")

    monkeypatch.setattr(installer, "require_supported_platform", refuse)
    monkeypatch.setattr(installer, "validate_source", forbidden)
    home = tmp_path / "untouched-home"
    with pytest.raises(installer.InstallError) as caught:
        installer.install_plugin(source=tmp_path / "missing", hermes_home=home)
    assert caught.value.code == "unsupported_platform"
    assert not home.exists()


def test_posix_is_accepted_by_explicit_support_guard(installer):
    assert hasattr(installer, "require_supported_platform"), "Installer platform safety guard missing"
    installer.require_supported_platform("posix")


def test_existing_enablement_allowlist_is_not_misrepresented_or_changed(source: Path, tmp_path: Path):
    home = tmp_path / "previously-enabled-home"
    home.mkdir()
    config = "plugins:\n  enabled: [kubepilot]\n"
    (home / "config.yaml").write_text(config)
    result = cli(source, home, tmp_path)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["enabled_by_installer"] is False
    assert payload["effective_enabled"] == "unknown"
    assert "enabled" not in payload
    assert (home / "config.yaml").read_text() == config
    assert (home / "plugins/kubepilot/plugin.yaml").is_file()


def test_bare_home_does_not_get_config_or_secret_files(source: Path, tmp_path: Path):
    home = tmp_path / "home"
    result = cli(source, home, tmp_path)
    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]
    assert not (home / "config.yaml").exists()
    assert not (home / ".env").exists()


def test_cli_failure_is_sanitized_for_non_directory_target(source: Path, tmp_path: Path):
    home = tmp_path / "home"
    home.write_text("not a directory")
    result = cli(source, home, tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "copy_failed"
    assert "Traceback" not in result.stdout + result.stderr
    assert home.read_text() == "not a directory"


def test_staging_is_outside_plugin_discovery_root(installer, source: Path, tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    real_copyfile = shutil.copyfile

    def inspect_during_copy(src, dst, **kwargs):
        result = real_copyfile(src, dst, **kwargs)
        assert not list((home / "plugins").rglob("plugin.yaml"))
        return result

    monkeypatch.setattr(installer.shutil, "copyfile", inspect_during_copy)
    result = installer.install_plugin(source=source, hermes_home=home)
    assert result["ok"] is True
    assert sorted(p.name for p in home.iterdir()) == ["plugins"]
    assert (home / "plugins" / "kubepilot" / "plugin.yaml").is_file()
