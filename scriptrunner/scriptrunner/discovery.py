"""Script discovery, metadata parsing, and requirement checking."""
from __future__ import annotations

import dataclasses
import importlib.metadata
import os
import re
import shutil
import sys
from pathlib import Path

SUPPORTED_EXTS = {".sh": "bash", ".py": "python"}
_META_RE = re.compile(r"^\s*#\s*@([a-zA-Z_-]+)\s*:\s*(.+?)\s*$")
_MAX_HEADER_LINES = 40


@dataclasses.dataclass(frozen=True)
class Requirement:
    """A single declared requirement for a script."""

    raw: str
    kind: str  # "pip" or "cmd"
    name: str
    installed: bool
    install_cmd: tuple[str, ...] | None


@dataclasses.dataclass(frozen=True)
class ScriptInfo:
    """Discovered script entry and its parsed metadata."""

    path: Path
    name: str
    description: str
    runner: str  # "bash" or "python"
    requires: tuple[str, ...]


def resolve_scripts_dir() -> Path:
    """Locate the ``scriptrunner/scripts`` directory.

    Search order:
    1. ``$SCRIPTRUNNER_DIR`` if set and a directory
    2. ``./scriptrunner/scripts`` or ``./scripts`` (source checkout)
    3. ``<package>/../scripts`` (editable / repo layout)
    4. ``<package>/bundled_scripts`` (installed wheel)
    """
    env = os.environ.get("SCRIPTRUNNER_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if p.is_dir():
            return p

    pkg_dir = Path(__file__).resolve().parent
    candidates = [
        Path.cwd() / "scriptrunner" / "scripts",
        Path.cwd() / "scripts",
        pkg_dir.parent / "scripts",
        pkg_dir / "bundled_scripts",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    return (pkg_dir.parent / "scripts").resolve()


def _parse_header(path: Path) -> dict[str, str]:
    meta: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for idx, line in enumerate(f):
                if idx >= _MAX_HEADER_LINES:
                    break
                m = _META_RE.match(line)
                if m:
                    meta[m.group(1).lower()] = m.group(2).strip()
    except OSError:
        pass
    return meta


def _script_from_file(entry: Path, *, root: Path) -> ScriptInfo | None:
    runner = SUPPORTED_EXTS.get(entry.suffix.lower())
    if runner is None:
        return None
    meta = _parse_header(entry)
    default_stem = entry.stem
    if entry.parent != root and default_stem.lower() in ("main", "app", "script", "run"):
        default_stem = entry.parent.name
    name = meta.get("name") or default_stem.replace("_", " ").replace("-", " ").title()
    description = meta.get("description") or f"{runner.title()} script ({entry.name})"
    req_raw = meta.get("requires", "")
    requires = tuple(r.strip() for r in req_raw.split(",") if r.strip())
    return ScriptInfo(
        path=entry,
        name=name,
        description=description,
        runner=runner,
        requires=requires,
    )


def discover_scripts(directory: Path | None = None) -> list[ScriptInfo]:
    """Return sorted ``ScriptInfo`` items for supported scripts in *directory*.

    Scripts are expected in their own subfolder (``<dir>/<name>/<script>.sh`` or
    ``.py``). Loose top-level scripts are also discovered for backwards compatibility.
    """
    root = directory if directory is not None else resolve_scripts_dir()
    if not root.is_dir():
        return []
    items: list[ScriptInfo] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            try:
                children = sorted(entry.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for child in children:
                if not child.is_file() or child.name.startswith("."):
                    continue
                info = _script_from_file(child, root=root)
                if info is not None:
                    items.append(info)
        elif entry.is_file():
            info = _script_from_file(entry, root=root)
            if info is not None:
                items.append(info)
    items.sort(key=lambda s: (s.name.lower(), str(s.path).lower()))
    return items


def _system_install_cmd(pkg: str) -> tuple[str, ...] | None:
    if shutil.which("pacman"):
        return ("sudo", "pacman", "-S", "--needed", "--noconfirm", pkg)
    if shutil.which("apt-get"):
        return ("sudo", "apt-get", "install", "-y", pkg)
    if shutil.which("dnf"):
        return ("sudo", "dnf", "install", "-y", pkg)
    if shutil.which("brew"):
        return ("brew", "install", pkg)
    return None


def _pip_install_cmd(pkg: str) -> tuple[str, ...]:
    if shutil.which("uv"):
        return ("uv", "pip", "install", "--python", sys.executable, pkg)
    return (sys.executable, "-m", "pip", "install", pkg)


def _is_pip_installed(pkg: str) -> bool:
    # Strip version specifiers (e.g. requests>=2.31 -> requests).
    base = re.split(r"[<>=!~;\[]", pkg, maxsplit=1)[0].strip()
    if not base:
        return True
    try:
        importlib.metadata.version(base)
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


def check_requirements(script: ScriptInfo) -> list[Requirement]:
    """Check every requirement declared by *script*."""
    results: list[Requirement] = []
    for raw in script.requires:
        if raw.startswith("pip:"):
            pkg = raw[4:].strip()
            results.append(
                Requirement(
                    raw=raw,
                    kind="pip",
                    name=pkg,
                    installed=_is_pip_installed(pkg),
                    install_cmd=_pip_install_cmd(pkg),
                )
            )
        else:
            cmd = raw.strip()
            results.append(
                Requirement(
                    raw=raw,
                    kind="cmd",
                    name=cmd,
                    installed=shutil.which(cmd) is not None,
                    install_cmd=_system_install_cmd(cmd),
                )
            )
    return results


def missing_requirements(script: ScriptInfo) -> list[Requirement]:
    """Return only requirements of *script* that are not yet installed."""
    return [r for r in check_requirements(script) if not r.installed]
