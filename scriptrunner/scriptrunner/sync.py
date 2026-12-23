"""Download default scripts from GitHub, sync a configured repo, and install scripts."""
from __future__ import annotations

import io
import os
import shutil
import stat
import tarfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

from .discovery import SUPPORTED_EXTS

DEFAULT_REPO = "nakedlittlezombie/tui-apps"
DEFAULT_SUBPATH = "scriptrunner/scripts"
DEFAULT_REF = "main"
TIMEOUT_S = 30


def _bundled_scripts_dir() -> Path | None:
    pkg_dir = Path(__file__).resolve().parent
    for candidate in (pkg_dir.parent / "scripts", pkg_dir / "bundled_scripts"):
        if candidate.is_dir():
            return candidate
    return None


def _safe_folder_name(raw: str) -> str:
    """Return a single safe folder name derived from *raw*."""
    name = Path(raw.strip()).name
    if not name or name in (".", ".."):
        raise ValueError("Invalid script folder name")
    return name


def normalize_repo(repo: str) -> str:
    """Normalize a GitHub repository string to ``owner/repo`` format.

    Accepts ``owner/repo``, ``https://github.com/owner/repo(.git)``, or
    ``git@github.com:owner/repo(.git)``. Returns ``""`` if empty.
    """
    value = repo.strip()
    if not value:
        return ""
    for prefix in (
        "https://github.com/",
        "http://github.com/",
        "github.com/",
        "git@github.com:",
    ):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    value = value.strip("/").removesuffix(".git")
    parts = [p for p in value.split("/") if p]
    if len(parts) != 2 or any(p in (".", "..") for p in parts):
        raise ValueError(f"Expected 'owner/repo', got: {repo!r}")
    return f"{parts[0]}/{parts[1]}"


def _fetch_repo_tarball(repo: str, token: str = "", ref: str = "") -> tuple[bytes, str]:
    """Download a GitHub repository tarball. Returns ``(bytes, error_message)``."""
    url = f"https://api.github.com/repos/{repo}/tarball"
    if ref:
        url = f"{url}/{ref}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "scriptrunner-tui",
    }
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return (resp.read(), "")
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return (b"", "HTTP 401: Invalid or expired GitHub token")
        if e.code == 403:
            return (b"", "HTTP 403: Access denied or GitHub rate limit exceeded")
        if e.code == 404:
            return (b"", f"HTTP 404: Repository '{repo}' not found (or token lacks access)")
        return (b"", f"HTTP {e.code}: {e.reason}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return (b"", f"Network error: {e}")


def _extract_scripts_from_tarball(
    data: bytes,
    target_dir: Path,
    *,
    subpath: str = "",
    overwrite: bool = True,
) -> int:
    """Extract files from a GitHub tarball into *target_dir*.

    Any top-level ``.sh`` or ``.py`` file is placed inside its own folder
    (``<target_dir>/<stem>/<filename>``). Returns the number of files written.
    """
    prefix_parts = [p for p in PurePosixPath(subpath).parts if p not in ("", ".")]
    root_resolved = target_dir.resolve()
    written = 0

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = PurePosixPath(member.name).parts
            if len(parts) < 2:
                continue
            # Strip GitHub's single top-level "<owner>-<repo>-<sha>" folder.
            rel_parts = parts[1:]
            if prefix_parts:
                if list(rel_parts[: len(prefix_parts)]) != prefix_parts:
                    continue
                rel_parts = rel_parts[len(prefix_parts) :]
            if not rel_parts:
                continue
            if any(p in ("", ".", "..") or p.startswith(".") for p in rel_parts):
                continue

            # Place loose top-level scripts into their own folder.
            if (
                len(rel_parts) == 1
                and Path(rel_parts[0]).suffix.lower() in SUPPORTED_EXTS
            ):
                stem = Path(rel_parts[0]).stem
                if stem and stem not in (".", ".."):
                    rel_parts = (stem, rel_parts[0])

            dest = (target_dir.joinpath(*rel_parts)).resolve()
            try:
                dest.relative_to(root_resolved)
            except ValueError:
                continue

            if dest.exists() and not overwrite:
                continue

            src_file = tf.extractfile(member)
            if src_file is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with src_file:
                dest.write_bytes(src_file.read())
            if dest.suffix.lower() in SUPPORTED_EXTS:
                os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR)
            written += 1

    return written


def download_scripts(target_dir: Path, *, token: str = "") -> tuple[int, str]:
    """Populate *target_dir* with initial scripts from this GitHub repo.

    Falls back to the bundled copy if offline.
    Returns ``(count, source_description)``.
    """
    target_dir = target_dir.expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    data, err = _fetch_repo_tarball(DEFAULT_REPO, token=token, ref=DEFAULT_REF)
    if data:
        try:
            count = _extract_scripts_from_tarball(
                data,
                target_dir,
                subpath=DEFAULT_SUBPATH,
                overwrite=False,
            )
            return (count, f"GitHub ({DEFAULT_REPO})")
        except (tarfile.TarError, OSError):
            pass

    count = _copy_bundled(target_dir)
    if count > 0:
        return (count, "bundled copy (offline fallback)")

    return (0, err or "none")


def sync_github_repo(
    target_dir: Path,
    repo: str,
    token: str = "",
) -> tuple[int, str, str]:
    """Sync scripts from a configured GitHub repository into *target_dir*.

    Returns ``(file_count, normalized_repo, error_message)``.
    """
    try:
        normalized = normalize_repo(repo)
    except ValueError as e:
        return (0, repo.strip(), str(e))
    if not normalized:
        return (0, "", "No GitHub repository configured in Settings")

    target_dir = target_dir.expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    data, err = _fetch_repo_tarball(normalized, token=token)
    if err:
        return (0, normalized, err)

    try:
        count = _extract_scripts_from_tarball(
            data,
            target_dir,
            subpath="",
            overwrite=True,
        )
    except (tarfile.TarError, OSError) as e:
        return (0, normalized, f"Failed to extract archive: {e}")

    return (count, normalized, "")


def _copy_bundled(target_dir: Path) -> int:
    src_dir = _bundled_scripts_dir()
    if src_dir is None:
        return 0
    copied = 0
    for entry in sorted(src_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            dest_dir = target_dir / entry.name
            for root, dirs, files in os.walk(entry):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                rel = Path(root).relative_to(entry)
                for fname in files:
                    if fname.startswith("."):
                        continue
                    src_file = Path(root) / fname
                    dest_file = dest_dir / rel / fname
                    if dest_file.exists():
                        continue
                    try:
                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, dest_file)
                        if dest_file.suffix.lower() in SUPPORTED_EXTS:
                            os.chmod(dest_file, os.stat(dest_file).st_mode | stat.S_IXUSR)
                        copied += 1
                    except OSError:
                        continue
        elif entry.is_file():
            if entry.suffix.lower() in SUPPORTED_EXTS:
                dest = target_dir / entry.stem / entry.name
            else:
                dest = target_dir / entry.name
            if dest.exists():
                continue
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(entry, dest)
                if dest.suffix.lower() in SUPPORTED_EXTS:
                    os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR)
                copied += 1
            except OSError:
                continue
    return copied


def _upsert_metadata_header(
    text: str,
    *,
    name: str,
    description: str,
    requires: str,
) -> str:
    """Insert or replace ``# @name:``, ``# @description:``, ``# @requires:`` lines.

    Preserves a leading shebang line if present.
    """
    lines = text.splitlines()
    shebang = ""
    if lines and lines[0].startswith("#!"):
        shebang = lines[0]
        lines = lines[1:]

    meta_keys = ("@name:", "@description:", "@requires:")
    cleaned = [
        ln for ln in lines
        if not any(ln.lstrip().startswith(f"# {k}") or ln.lstrip().startswith(f"#{k}") for k in meta_keys)
    ]

    header: list[str] = []
    if shebang:
        header.append(shebang)
    if name.strip():
        header.append(f"# @name: {name.strip()}")
    if description.strip():
        header.append(f"# @description: {description.strip()}")
    if requires.strip():
        header.append(f"# @requires: {requires.strip()}")

    combined = header + cleaned
    return "\n".join(combined) + "\n"


def install_local_script(
    source_path: Path,
    target_dir: Path,
    *,
    filename: str,
    name: str,
    description: str,
    requires: str,
) -> Path:
    """Copy a user-selected script into its own folder inside *target_dir* with metadata headers."""
    src = source_path.expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Script not found: {src}")
    dst_dir = target_dir.expanduser().resolve()
    clean_name = Path(filename.strip()).name
    if not clean_name:
        raise ValueError("Filename cannot be empty")
    folder_name = _safe_folder_name(Path(clean_name).stem)
    script_dir = dst_dir / folder_name
    script_dir.mkdir(parents=True, exist_ok=True)
    dest = script_dir / clean_name

    content = src.read_text(encoding="utf-8", errors="replace")
    updated = _upsert_metadata_header(
        content,
        name=name,
        description=description,
        requires=requires,
    )
    dest.write_text(updated, encoding="utf-8")
    os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR)
    return dest


def move_scripts(src_dir: Path, dst_dir: Path) -> tuple[int, int]:
    """Move script folders and top-level scripts (plus ``README.md``) from *src_dir* to *dst_dir*.

    Skips entries that already exist at the destination.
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
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            target = dst / entry.name
            if target.exists():
                skipped += 1
                continue
            shutil.move(str(entry), str(target))
            moved += 1
        elif entry.is_file():
            if entry.suffix.lower() not in SUPPORTED_EXTS and entry.name.lower() != "readme.md":
                continue
            target = dst / entry.name
            if target.exists():
                skipped += 1
                continue
            shutil.move(str(entry), str(target))
            moved += 1
    return (moved, skipped)
