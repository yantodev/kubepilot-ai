#!/usr/bin/env python3
"""Copy the reviewed KubePilot connector; never import, configure or enable Hermes."""

import argparse
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

PLUGIN_FILES = (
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
# Kept as a compatibility alias for callers that inspected the old inventory.
CONNECTOR_FILES = PLUGIN_FILES
DEFAULT_SOURCE = Path(__file__).absolute().parents[1] / "plugins" / "hermes" / "kubepilot"


class InstallError(Exception):
    """An expected, structured installer refusal."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def require_supported_platform(platform: str) -> None:
    """The reservation/rename publication contract is supported on POSIX only."""
    if platform != "posix":
        raise InstallError(
            "unsupported_platform",
            "This local-copy installer requires POSIX (Linux/WSL/macOS); native Windows is not supported."
        )


def checked_path(path: Path) -> Path:
    """Reject links before normalization, including links in any existing ancestor."""
    expanded = path.expanduser()
    absolute = expanded if expanded.is_absolute() else Path.cwd() / expanded
    for component in (*reversed(absolute.parents), absolute):
        if component.is_symlink():
            raise InstallError("unsafe_path", "Symlinked paths are not supported; use a real directory.")
    return Path(os.path.abspath(absolute))


def validate_source(source: Path) -> Path:
    """Require the complete explicit inventory without executing plugin source."""
    root = checked_path(source)
    if not root.is_dir():
        raise InstallError("invalid_source", "Connector source must be a complete directory.")
    for name in PLUGIN_FILES:
        path = checked_path(root / name)
        try:
            info = path.stat(follow_symlinks=False)
        except OSError as exc:
            raise InstallError("invalid_source", f"Missing connector file: {name}.") from exc
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            raise InstallError("invalid_source", f"Expected a nonempty regular connector file: {name}.")
    try:
        manifest = json.loads((root / "dashboard/manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InstallError("invalid_source", "Dashboard manifest must be valid JSON.") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("name") != "kubepilot"
        or manifest.get("entry") != "dist/index.js"
        or manifest.get("css") != "dist/style.css"
        or manifest.get("api") != "plugin_api.py"
        or not isinstance(manifest.get("tab"), dict)
        or bool(manifest["tab"].get("hidden"))
    ):
        raise InstallError("invalid_source", "Dashboard manifest does not match the KubePilot sidebar contract.")
    return root


def install_plugin(*, source: Path = DEFAULT_SOURCE, hermes_home: Path | None = None) -> dict[str, Any]:
    """Install only allowlisted files, refusing links and any existing destination.

    Copy into private staging first, reserve the final name exclusively, then
    atomically replace our own empty reservation. A failed copy never publishes
    a partial plugin. The home/plugins containers may remain after a failure.
    """
    require_supported_platform(os.name)
    root = validate_source(source)
    selected_home = hermes_home if hermes_home is not None else Path(os.environ.get("HERMES_HOME") or "~/.hermes")
    home = checked_path(selected_home)
    plugins = checked_path(home / "plugins")
    destination = plugins / "kubepilot"
    # lexists also detects broken links; do not normalize the final destination.
    if os.path.lexists(destination):
        raise InstallError("destination_exists", "KubePilot destination already exists; review it before reinstalling.")
    if home.is_relative_to(root) or root.is_relative_to(destination):
        raise InstallError("unsafe_path", "Source and destination must not overlap.")

    staging: Path | None = None
    reserved = False
    try:
        plugins.mkdir(parents=True, exist_ok=True)
        checked_path(plugins)
        staging = Path(tempfile.mkdtemp(prefix=".kubepilot-install-", dir=home))
        for name in PLUGIN_FILES:
            original = checked_path(root / name)
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target, follow_symlinks=False)
            if target.is_symlink() or not target.is_file() or target.stat().st_size == 0:
                raise InstallError("invalid_source", "Source changed while copying; retry from a stable checkout.")
        checked_path(plugins)
        try:
            destination.mkdir()
        except FileExistsError as exc:
            raise InstallError("destination_exists", "KubePilot destination appeared during installation; nothing overwritten.") from exc
        reserved = True
        staging.rename(destination)
        staging = None
        reserved = False
    except OSError as exc:
        raise InstallError("copy_failed", "Unable to copy connector files; check paths, permissions and free space.") from exc
    finally:
        cleanup_failed = False
        if staging is not None:
            try:
                shutil.rmtree(staging)
            except OSError:
                cleanup_failed = True
        if reserved:
            try:
                # Only remove our empty reservation, never an externally populated tree.
                destination.rmdir()
            except OSError:
                cleanup_failed = True
        if cleanup_failed:
            raise InstallError(
                "cleanup_failed",
                "Installation failed and cleanup was incomplete; inspect the selected home for staging or reservation remnants before retrying.",
            )

    return {
        "ok": True, "plugin": "kubepilot", "destination": str(destination),
        "enabled_by_installer": False, "effective_enabled": "unknown",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-home", type=Path, help="Target profile home (else HERMES_HOME, else ~/.hermes).")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Reviewed connector directory (defaults to this checkout).")
    args = parser.parse_args(argv)
    try:
        result = install_plugin(source=args.source, hermes_home=args.hermes_home)
    except InstallError as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": str(exc)}}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
