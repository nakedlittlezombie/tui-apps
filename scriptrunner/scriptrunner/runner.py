"""Execute scripts and install missing requirements with streaming output."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Callable

from .discovery import Requirement, ScriptInfo

OutputSink = Callable[[str], None]


def build_command(script: ScriptInfo) -> list[str]:
    """Build the command argv to execute *script*."""
    if script.runner == "bash":
        return ["bash", str(script.path)]
    if script.runner == "python":
        return [sys.executable, str(script.path)]
    raise ValueError(f"Unsupported runner: {script.runner}")


def _stream_process(
    cmd: list[str],
    on_line: OutputSink,
    stop_event: threading.Event,
    cwd: str | None = None,
) -> int:
    """Run *cmd*, forwarding merged stdout/stderr lines to *on_line*."""
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if stop_event.is_set():
                proc.terminate()
                break
            on_line(line.rstrip("\n"))
        if stop_event.is_set() and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        return proc.wait()
    finally:
        if proc.stdout is not None:
            proc.stdout.close()


def run_script_job(
    script: ScriptInfo,
    reqs_to_install: list[Requirement],
    on_line: OutputSink,
    stop_event: threading.Event,
) -> int:
    """Optionally install *reqs_to_install*, then run *script*.

    Returns 0 on success, non-zero on failure or cancellation.
    """
    for req in reqs_to_install:
        if stop_event.is_set():
            on_line("[cancelled before installing requirements]")
            return 130
        if req.install_cmd is None:
            on_line(f"[error] no supported installer found for '{req.raw}'")
            return 1
        on_line(f"[install] {' '.join(req.install_cmd)}")
        rc = _stream_process(list(req.install_cmd), on_line, stop_event)
        if rc != 0:
            on_line(f"[error] failed to install '{req.raw}' (exit {rc})")
            return rc
        on_line(f"[ok] installed {req.raw}")

    if stop_event.is_set():
        on_line("[cancelled]")
        return 130

    cmd = build_command(script)
    on_line(f"[run] {' '.join(cmd)}")
    on_line("-" * 50)
    rc = _stream_process(
        cmd,
        on_line,
        stop_event,
        cwd=str(script.path.parent),
    )
    on_line("-" * 50)
    if stop_event.is_set():
        on_line("[stopped by user]")
        return 130
    on_line(f"[done] exit code {rc}")
    return rc
