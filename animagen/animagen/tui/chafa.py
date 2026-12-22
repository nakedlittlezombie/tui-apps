"""Render images as Textual ``Content`` via chafa (symbol mode, truecolor).

chafa writes ANSI-styled half-block art; rich's ``AnsiDecoder`` turns that
into styled ``Text`` objects and ``Content.from_rich_text`` converts them to
Textual content, so truecolor survives and Textual adapts it to whatever
color depth the terminal supports.
"""
from __future__ import annotations

import os
import shutil
import subprocess

from rich.ansi import AnsiDecoder
from textual.content import Content, Span

CHAFA = shutil.which("chafa")


def chafa_available() -> bool:
    return CHAFA is not None


def render_image(path: str, max_w: int, max_h: int,
                 timeout: float = 60.0) -> list[Content] | None:
    """Return one ``Content`` per output line, or None if unavailable/failed."""
    if not CHAFA or not os.path.isfile(path) or max_w < 4 or max_h < 2:
        return None
    # Braille cells pack 2x4 subpixels (vs 1x2 for half-blocks), so the same
    # pane shows ~4x more image detail; U+2800..U+28FF is broadly fonted.
    cmd = [CHAFA, "-f", "symbols", "-s", f"{max_w}x{max_h}",
           "-c", "full", "--polite", "on", "--symbols=braille", path]
    try:
        proc = subprocess.run(  # noqa: PLW1510 - returncode checked below
            cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return [Content.from_rich_text(t) for t in AnsiDecoder().decode(proc.stdout)]
    except Exception:  # noqa: BLE001 - any decoder failure means no preview
        return None


def _line_width(c: Content) -> int:
    return max((len(line) for line in c.plain.split("\n")), default=0)


def compose(contents: list[Content], pane_width: int) -> Content:
    """Join decoded lines into one Content, centered horizontally in *pane_width*."""
    if not contents:
        return Content("")
    img_w = max(_line_width(c) for c in contents)
    pad = max(0, (pane_width - img_w) // 2)
    out: list[str] = []
    spans: list[Span] = []
    offset = 0
    for c in contents:
        text = c.plain
        if pad:
            out.append(" " * pad)
            offset += pad
        out.append(text)
        for s in c.spans:
            spans.append(Span(s.start + offset, s.end + offset, s.style))
        offset += len(text) + 1  # + newline
        out.append("\n")
    return Content("".join(out), spans=spans)