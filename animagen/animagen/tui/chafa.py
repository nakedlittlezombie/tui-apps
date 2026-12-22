"""Render images inside Textual via Kitty graphics placeholders or chafa symbols.

When running in a Kitty-graphics-capable terminal (Kitty, Ghostty), images are
transmitted once using the Kitty graphics protocol (``U=1`` virtual placement)
and displayed via ``U+10EEEE`` Unicode placeholder cells so Textual's
compositor cleanly clips them under toasts, modals, and view switches.

On other terminals (or headless / ``TERM=dumb``), falls back to ``chafa``
truecolor braille symbol art decoded via ``rich.ansi.AnsiDecoder``.

Every ``chafa`` invocation passes ``--probe=off`` with ``stdin=DEVNULL`` and
``start_new_session=True`` so chafa never writes terminal queries to ``/dev/tty``
(whose replies—such as ``\\x1b]10;rgb:...``—would otherwise be read by Textual
as literal keystrokes like ``g``).
"""
from __future__ import annotations

import base64
import dataclasses
import fcntl
import os
import re
import shutil
import struct
import subprocess
import sys
import termios
import threading
import zlib

from rich.ansi import AnsiDecoder
from textual.color import Color
from textual.content import Content, Span
from textual.style import Style

CHAFA = shutil.which("chafa")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_DIRECT_PNG_BYTES = 8 * 1024 * 1024
_KITTY_CHUNK_SIZE = 4096
_PLACEHOLDER = "\U0010eeee"

# Official Kitty row/column diacritics table (297 entries, rowcolumn-diacritics.txt).
_DIACRITICS: tuple[str, ...] = tuple(
    chr(cp)
    for cp in (
        0x0305, 0x030D, 0x030E, 0x0310, 0x0312, 0x033D, 0x033E, 0x033F, 0x0346, 0x034A, 0x034B, 0x034C,
        0x0350, 0x0351, 0x0352, 0x0357, 0x035B, 0x0363, 0x0364, 0x0365, 0x0366, 0x0367, 0x0368, 0x0369,
        0x036A, 0x036B, 0x036C, 0x036D, 0x036E, 0x036F, 0x0483, 0x0484, 0x0485, 0x0486, 0x0487, 0x0592,
        0x0593, 0x0594, 0x0595, 0x0597, 0x0598, 0x0599, 0x059C, 0x059D, 0x059E, 0x059F, 0x05A0, 0x05A1,
        0x05A8, 0x05A9, 0x05AB, 0x05AC, 0x05AF, 0x05C4, 0x0610, 0x0611, 0x0612, 0x0613, 0x0614, 0x0615,
        0x0616, 0x0617, 0x0657, 0x0658, 0x0659, 0x065A, 0x065B, 0x065D, 0x065E, 0x06D6, 0x06D7, 0x06D8,
        0x06D9, 0x06DA, 0x06DB, 0x06DC, 0x06DF, 0x06E0, 0x06E1, 0x06E2, 0x06E4, 0x06E7, 0x06E8, 0x06EB,
        0x06EC, 0x0730, 0x0732, 0x0733, 0x0735, 0x0736, 0x073A, 0x073D, 0x073F, 0x0740, 0x0741, 0x0743,
        0x0745, 0x0747, 0x0749, 0x074A, 0x07EB, 0x07EC, 0x07ED, 0x07EE, 0x07EF, 0x07F0, 0x07F1, 0x07F3,
        0x0816, 0x0817, 0x0818, 0x0819, 0x081B, 0x081C, 0x081D, 0x081E, 0x081F, 0x0820, 0x0821, 0x0822,
        0x0823, 0x0825, 0x0826, 0x0827, 0x0829, 0x082A, 0x082B, 0x082C, 0x082D, 0x0951, 0x0953, 0x0954,
        0x0F82, 0x0F83, 0x0F86, 0x0F87, 0x135D, 0x135E, 0x135F, 0x17DD, 0x193A, 0x1A17, 0x1A75, 0x1A76,
        0x1A77, 0x1A78, 0x1A79, 0x1A7A, 0x1A7B, 0x1A7C, 0x1B6B, 0x1B6D, 0x1B6E, 0x1B6F, 0x1B70, 0x1B71,
        0x1B72, 0x1B73, 0x1CD0, 0x1CD1, 0x1CD2, 0x1CDA, 0x1CDB, 0x1CE0, 0x1DC0, 0x1DC1, 0x1DC3, 0x1DC4,
        0x1DC5, 0x1DC6, 0x1DC7, 0x1DC8, 0x1DC9, 0x1DCB, 0x1DCC, 0x1DD1, 0x1DD2, 0x1DD3, 0x1DD4, 0x1DD5,
        0x1DD6, 0x1DD7, 0x1DD8, 0x1DD9, 0x1DDA, 0x1DDB, 0x1DDC, 0x1DDD, 0x1DDE, 0x1DDF, 0x1DE0, 0x1DE1,
        0x1DE2, 0x1DE3, 0x1DE4, 0x1DE5, 0x1DE6, 0x1DFE, 0x20D0, 0x20D1, 0x20D4, 0x20D5, 0x20D6, 0x20D7,
        0x20DB, 0x20DC, 0x20E1, 0x20E7, 0x20E9, 0x20F0, 0x2CEF, 0x2CF0, 0x2CF1, 0x2DE0, 0x2DE1, 0x2DE2,
        0x2DE3, 0x2DE4, 0x2DE5, 0x2DE6, 0x2DE7, 0x2DE8, 0x2DE9, 0x2DEA, 0x2DEB, 0x2DEC, 0x2DED, 0x2DEE,
        0x2DEF, 0x2DF0, 0x2DF1, 0x2DF2, 0x2DF3, 0x2DF4, 0x2DF5, 0x2DF6, 0x2DF7, 0x2DF8, 0x2DF9, 0x2DFA,
        0x2DFB, 0x2DFC, 0x2DFD, 0x2DFE, 0x2DFF, 0xA66F, 0xA67C, 0xA67D, 0xA6F0, 0xA6F1, 0xA8E0, 0xA8E1,
        0xA8E2, 0xA8E3, 0xA8E4, 0xA8E5, 0xA8E6, 0xA8E7, 0xA8E8, 0xA8E9, 0xA8EA, 0xA8EB, 0xA8EC, 0xA8ED,
        0xA8EE, 0xA8EF, 0xA8F0, 0xA8F1, 0xAAB0, 0xAAB2, 0xAAB3, 0xAAB7, 0xAAB8, 0xAABE, 0xAABF, 0xAAC1,
        0xFE20, 0xFE21, 0xFE22, 0xFE23, 0xFE24, 0xFE25, 0xFE26, 0x10A0F, 0x10A38, 0x1D185, 0x1D186, 0x1D187,
        0x1D188, 0x1D189, 0x1D1AA, 0x1D1AB, 0x1D1AC, 0x1D1AD, 0x1D242, 0x1D243, 0x1D244,
    )
)

_id_lock = threading.Lock()
_next_id = 0


@dataclasses.dataclass(frozen=True)
class KittyImage:
    """Prepared Kitty graphics transmission payload and placement geometry."""

    image_id: int
    cols: int
    rows: int
    transmit: str


def chafa_available() -> bool:
    return CHAFA is not None


def _real_stdout():
    """Return the original process stdout even if ``sys.stdout`` is redirected."""
    return sys.__stdout__ if sys.__stdout__ is not None else sys.stdout


def kitty_supported() -> bool:
    """Return True when the attached terminal supports Kitty Unicode placeholders."""
    out = _real_stdout()
    if out is None or not out.isatty():
        return False
    if os.environ.get("KITTY_WINDOW_ID") or os.environ.get("KITTY_PID"):
        return True
    term = os.environ.get("TERM", "").lower()
    if term == "dumb":
        return False
    if "kitty" in term or "ghostty" in term:
        return True
    term_program = os.environ.get("TERM_PROGRAM", "").lower()
    return term_program in ("kitty", "ghostty")


def next_image_id() -> int:
    """Return a unique 24-bit Kitty image ID in ``1..0xFFFFFE``."""
    global _next_id
    with _id_lock:
        _next_id = (_next_id % 0xFFFFFE) + 1
        return _next_id


def _wrap_apc(seq: str) -> str:
    """Wrap an APC escape sequence for tmux passthrough when inside tmux."""
    if os.environ.get("TMUX"):
        return "\x1bPtmux;" + seq.replace("\x1b", "\x1b\x1b") + "\x1b\\"
    return seq


def _cell_aspect_ratio() -> float:
    """Return terminal cell width/height ratio from ``TIOCGWINSZ`` (default 0.5)."""
    try:
        out = _real_stdout()
        packed = fcntl.ioctl(out.fileno(), termios.TIOCGWINSZ, b"\x00" * 8)
        ws_row, ws_col, ws_xpixel, ws_ypixel = struct.unpack("HHHH", packed)
        if ws_row > 0 and ws_col > 0 and ws_xpixel > 0 and ws_ypixel > 0:
            return (ws_xpixel / ws_col) / (ws_ypixel / ws_row)
    except (OSError, ValueError, AttributeError):
        pass
    return 0.5


def _fit_cells(img_w: int, img_h: int, max_w: int, max_h: int,
               cell_ratio: float) -> tuple[int, int]:
    """Fit ``img_w x img_h`` pixels into ``max_w x max_h`` cells preserving aspect."""
    max_w = min(max_w, len(_DIACRITICS))
    max_h = min(max_h, len(_DIACRITICS))
    if img_w <= 0 or img_h <= 0 or max_w < 1 or max_h < 1:
        return (1, 1)
    img_ratio = img_w / img_h
    box_ratio = (max_w * cell_ratio) / max_h
    if img_ratio >= box_ratio:
        cols = max_w
        rows = max(1, min(max_h, round((cols * cell_ratio) / img_ratio)))
    else:
        rows = max_h
        cols = max(1, min(max_w, round((rows * img_ratio) / cell_ratio)))
    return (cols, rows)


def _chunked_transmit(header_params: str, b64_data: bytes) -> str:
    """Build chunked Kitty graphics APC escape sequences (4096-byte chunks)."""
    parts: list[str] = []
    total = len(b64_data)
    if total == 0:
        return ""
    for offset in range(0, total, _KITTY_CHUNK_SIZE):
        chunk = b64_data[offset:offset + _KITTY_CHUNK_SIZE].decode("ascii")
        more = 1 if offset + _KITTY_CHUNK_SIZE < total else 0
        if offset == 0:
            seq = f"\x1b_G{header_params},m={more};{chunk}\x1b\\"
        else:
            seq = f"\x1b_Gm={more};{chunk}\x1b\\"
        parts.append(_wrap_apc(seq))
    return "".join(parts)


def _read_png(path: str) -> tuple[int, int, bytes] | None:
    """Read PNG bytes and IHDR dimensions if *path* is a reasonably sized PNG."""
    try:
        if os.path.getsize(path) > _MAX_DIRECT_PNG_BYTES:
            return None
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if len(data) < 24 or data[:8] != _PNG_MAGIC or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    if w <= 0 or h <= 0:
        return None
    return (w, h, data)


def _chafa_run(args: list[str], timeout: float, *, text: bool = False):
    """Run chafa completely detached from ``/dev/tty`` with probing disabled."""
    return subprocess.run(  # noqa: PLW1510 - callers check returncode
        [CHAFA, "--probe=off", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=text,
        timeout=timeout,
        start_new_session=True,
    )


def _parse_kv(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in header.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            out[k] = v
    return out


def render_kitty(path: str, max_w: int, max_h: int,
                 image_id: int | None = None,
                 timeout: float = 60.0) -> KittyImage | None:
    """Prepare a Kitty graphics virtual placement for *path*, or None on failure.

    Uses direct PNG transmission (``f=100``) for full native resolution on PNG
    files, and falls back to ``chafa -f kitty`` (zlib-compressed ``f=32,o=z``)
    for all other image formats (JPEG, WebP, GIF, AVIF, SVG, TIFF, large PNGs).
    """
    if not os.path.isfile(path) or max_w < 4 or max_h < 2:
        return None
    img_id = image_id if image_id is not None else next_image_id()
    cell_ratio = _cell_aspect_ratio()

    # Fast native-resolution path for PNGs (every ComfyUI output is PNG).
    png = _read_png(path)
    if png is not None:
        img_w, img_h, raw_png = png
        cols, rows = _fit_cells(img_w, img_h, max_w, max_h, cell_ratio)
        b64 = base64.b64encode(raw_png)
        header = f"a=T,f=100,U=1,i={img_id},c={cols},r={rows},q=2"
        return KittyImage(img_id, cols, rows, _chunked_transmit(header, b64))

    # General path: decode any format chafa supports into Kitty RGBA + zlib.
    if not CHAFA:
        return None
    ratio_w = max(1, round(cell_ratio * 100))
    ratio_h = 100
    try:
        proc = _chafa_run(
            ["-f", "kitty", "--polite=on", "--animate=off",
             f"--font-ratio={ratio_w}/{ratio_h}",
             "-s", f"{min(max_w, len(_DIACRITICS))}x{min(max_h, len(_DIACRITICS))}",
             path],
            timeout=timeout,
            text=True,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None

    # Accept both multi-chunk (\x1b_G<hdr>\x1b\\\x1b_Gm=1;<b64>\x1b\\...)
    # and single-chunk (\x1b_G<hdr>;<b64>\x1b\\) chafa kitty responses.
    m = re.match(r"^\x1b_G([^;]*?)(?:;([A-Za-z0-9+/=]*))?\x1b\\", proc.stdout)
    if not m:
        return None
    kv = _parse_kv(m.group(1))
    try:
        px_w = int(kv["s"])
        px_h = int(kv["v"])
        cols = min(int(kv.get("c", max_w)), len(_DIACRITICS))
        rows = min(int(kv.get("r", max_h)), len(_DIACRITICS))
    except (KeyError, ValueError):
        return None
    if px_w <= 0 or px_h <= 0 or cols < 1 or rows < 1:
        return None

    chunks = [m.group(2)] if m.group(2) else []
    chunks.extend(re.findall(r"\x1b_Gm=[01];([A-Za-z0-9+/=]*)\x1b\\", proc.stdout))
    if not chunks:
        return None
    try:
        raw_rgba = base64.b64decode("".join(chunks))
        compressed = zlib.compress(raw_rgba, level=1)
    except (ValueError, zlib.error):
        return None
    b64 = base64.b64encode(compressed)
    header = f"a=T,f=32,o=z,s={px_w},v={px_h},U=1,i={img_id},c={cols},r={rows},q=2"
    return KittyImage(img_id, cols, rows, _chunked_transmit(header, b64))


def delete_kitty_image(image_id: int) -> str:
    """Return the escape sequence that deletes a Kitty image by ID."""
    return _wrap_apc(f"\x1b_Ga=d,d=I,i={image_id},q=2\x1b\\")


def build_placeholder_content(image_id: int, cols: int, rows: int,
                              pane_width: int, pane_height: int) -> Content:
    """Build centered ``U+10EEEE`` placeholder cells encoding *image_id*."""
    cols = max(0, min(cols, len(_DIACRITICS)))
    rows = max(0, min(rows, len(_DIACRITICS)))
    if cols == 0 or rows == 0:
        return Content("")

    r = (image_id >> 16) & 0xFF
    g = (image_id >> 8) & 0xFF
    b = image_id & 0xFF
    # Foreground carries the image ID; leave background unset so terminal
    # transparency and transparent PNG alpha show straight through.
    style = Style(foreground=Color(r, g, b))

    pad_x = max(0, (pane_width - cols) // 2)
    pad_y = max(0, (pane_height - rows) // 2)
    left_pad = " " * pad_x

    out: list[str] = ["\n"] * pad_y
    spans: list[Span] = []
    offset = pad_y
    for row in range(rows):
        row_d = _DIACRITICS[row]
        if pad_x:
            out.append(left_pad)
            offset += pad_x
        row_text = "".join(_PLACEHOLDER + row_d + _DIACRITICS[col] for col in range(cols))
        out.append(row_text)
        spans.append(Span(offset, offset + len(row_text), style))
        offset += len(row_text)
        if row + 1 < rows:
            out.append("\n")
            offset += 1
    return Content("".join(out), spans=spans)


# ------------------------------------------------------------ symbol fallback


def render_image(path: str, max_w: int, max_h: int,
                 timeout: float = 60.0) -> list[Content] | None:
    """Return one ``Content`` per output line, or None if unavailable/failed."""
    if not CHAFA or not os.path.isfile(path) or max_w < 4 or max_h < 2:
        return None
    # Half-block / full-block symbols give clean truecolor coverage (vs
    # speckled braille dots) on terminals without Kitty graphics support.
    try:
        proc = _chafa_run(
            ["-f", "symbols", "-s", f"{max_w}x{max_h}",
             "-c", "full", "--polite", "on", "--symbols=block", path],
            timeout=timeout,
            text=True,
        )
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
