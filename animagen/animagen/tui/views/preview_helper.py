"""Shared helper to open an image in the configured external viewer."""
from __future__ import annotations

import shlex
import shutil
import subprocess

from .. import config


def open_external(widget, path: str) -> None:
    """Launch the configured external image viewer on *path*."""
    viewer = (config.load_tui_config().get("viewer") or "xdg-open").strip()
    cmd = shlex.split(viewer)
    if not cmd or shutil.which(cmd[0]) is None:
        widget.notify(
            f"Image viewer not found: {viewer or '(empty)'}",
            severity="error",
        )
        return
    try:
        subprocess.Popen(
            [*cmd, path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:
        widget.notify(f"Could not open image: {e}", severity="error")
