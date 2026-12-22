"""Download default scripts from GitHub or seed from bundled scripts."""
from __future__ import annotations

import json
import os
import shutil
import stat
import urllib.error
import urllib.request
from pathlib import Path

from .discovery import SUPPORTED_EXTS

GITHUB_API_URL = (
    "https://api.github.com/repos/nakedlittlezombie/tui-apps/contents/"
    "scriptrunner/scripts?ref=main"
)
TIMEOUT_S = 15


def _bundled_scripts_dir() -> Path | None:
    pkg_dir = Path(__file__).resolve().parent
    for candidate in (pkg_dir.parent / "scripts", pkg_dir / "bundled_scripts"):
        if candidate.is_dir():
            return candidate
    return None


def download_scripts(target_dir: Path) -> tuple[int, str]:
    """Populate *target_dir* with scripts from GitHub, falling back to bundled files.

    Returns ``(count, source_description)``.
    """
    target_dir = target_dir.expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    count = _download_from_github(target_dir)
    if count > 0:
        return (count, "GitHub")

    count = _copy_bundled(target_dir)
    if count > 0:
        return (count, "bundled copy (offline fallback)")

    return (0, "none")


def _download_from_github(target_dir: Path) -> int:
    req = urllib.request.Request(
        GITHUB_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "scriptrunner-tui",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            entries = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0

    if not isinstance(entries, list):
        return 0

    downloaded = 0
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "file":
            continue
        name = entry.get("name", "")
        dl_url = entry.get("download_url")
        if not name or not dl_url:
            continue
        dest = target_dir / name
        if dest.exists():
            continue
        try:
            file_req = urllib.request.Request(
                dl_url, headers={"User-Agent": "scriptrunner-tui"}
            )
            with urllib.request.urlopen(file_req, timeout=TIMEOUT_S) as fresp:
                dest.write_bytes(fresp.read())
            if dest.suffix.lower() in SUPPORTED_EXTS:
                os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR)
            downloaded += 1
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
    return downloaded


def _copy_bundled(target_dir: Path) -> int:
    src_dir = _bundled_scripts_dir()
    if src_dir is None:
        return 0
    copied = 0
    for entry in sorted(src_dir.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        dest = target_dir / entry.name
        if dest.exists():
            continue
        try:
            shutil.copy2(entry, dest)
            if dest.suffix.lower() in SUPPORTED_EXTS:
                os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR)
            copied += 1
        except OSError:
            continue
    return copied


def move_scripts(src_dir: Path, dst_dir: Path) -> tuple[int, int]:
    """Move script files (and ``README.md``) from *src_dir* to *dst_dir*.

    Skips files that already exist at the destination.
    Returns ``(moved_count, skipped_count)``.
    """
    src = src_dir.expanduser().resolve()
    dst = dst_dir.expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    if not src.is_dir() or src == dst:
        return (0, 0)

    moved = 0
    skipped = 0
    for entry in sorted(src.iterdir()):
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in SUPPORTED_EXTS and entry.name.lower() != "readme.md":
            continue
        target = dst / entry.name
        if target.exists():
            skipped += 1
            continue
        shutil.move(str(entry), str(target))
        moved += 1
    return (moved, skipped)
