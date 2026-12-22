#!/usr/bin/env python3
"""Generate Anima images for every caption .txt in a directory via ComfyUI.

Each caption file is expected to look like::

    POSITIVE
    <prompt text ...>

    SETTINGS
    30 steps, CFG 4.5, er_sde, simple, 1024x1024, seed 12345

The workflow JSON (``image_anima_preview.json`` by default, resolved next to
this script) is configurable via ``--workflow``; the ComfyUI endpoint via
``--url``. For each caption ``<stem>.png`` is written next to the ``.txt``.

Standalone (interactive)::

    python3 gen_all_images.py
    python3 gen_all_images.py --dir ~/pics --steps 30 --cfg 4 --url http://host:8189

As a library (used by the TUI)::

    from gen_all_images import generate_all
    summary = generate_all(caption_dir, workflow_path=..., steps=30, cfg=4.0,
                           comfy_url="http://127.0.0.1:8189",
                           on_event=lambda ev: ...,      # progress callbacks
                           should_stop=lambda: False)    # cooperative cancel
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

import requests

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_WORKFLOW_NAME = "image_anima_preview.json"
DEFAULT_COMFY_URL = "http://127.0.0.1:8189"
DEFAULT_STEPS = 30
DEFAULT_CFG = 4.0
POLL_INTERVAL = 1.0
POLL_TIMEOUT_S = 120

EventSink = Callable[[dict], None] | None
StopCheck = Callable[[], bool] | None


class _Cancelled(Exception):
    """Raised internally when the caller asked us to stop."""


def default_workflow_path() -> str:
    """Path of the workflow bundled next to this script."""
    return str(SCRIPT_DIR / DEFAULT_WORKFLOW_NAME)


def resolve_workflow(path: str | None = None) -> str:
    """Resolve the workflow file to use.

    An explicit *path* must exist (FileNotFoundError otherwise); without one,
    fall back to the bundled workflow, then to ``./image_anima_preview.json``
    (the historical behavior).
    """
    if path:
        p = Path(path).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"workflow file not found: {p}")
        return str(p)
    bundled = SCRIPT_DIR / DEFAULT_WORKFLOW_NAME
    if bundled.is_file():
        return str(bundled)
    return str(Path.cwd() / DEFAULT_WORKFLOW_NAME)


def load_workflow(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def extract(filepath: str, default_steps: int = DEFAULT_STEPS,
            default_cfg: float = DEFAULT_CFG) -> tuple:
    """Parse a caption file into ``(pos_prompt, settings)``.

    *settings* is a dict with steps/cfg/sampler/width/height/seed. When the
    file has no parseable SETTINGS line, *default_steps*/*default_cfg* are
    used and a random seed is generated (same fallback as the CLI).
    """
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        lines = [l.rstrip("\n") for l in f]
    pos_idx = None
    for i, line in enumerate(lines):
        if line.strip().upper() == "POSITIVE":
            pos_idx = i
            break
    if pos_idx is None:
        return "", {}
    pos_lines = []
    for j in range(pos_idx + 1, len(lines)):
        s = lines[j].strip()
        if s.lower() == "setsettings" or s.startswith("SETTINGS"):
            break
        pos_lines.append(lines[j])
    pos_prompt = " ".join(pos_lines).strip()
    settings = {}
    for line in lines[pos_idx + 1:]:
        m = re.match(r"(?:turbo,\s*)?(\d+)\s*steps,\s*CFG\s*([\d.]+),\s*(\S+),\s*simple,\s*(\d+)x(\d+),\s*seed\s*(\d+)", line)
        if m:
            settings = {
                "steps": int(m.group(1)),
                "cfg": float(m.group(2)),
                "sampler": m.group(3),
                "width": int(m.group(4)),
                "height": int(m.group(5)),
                "seed": int(m.group(6)),
            }
            break
    if not settings:
        settings = {
            "steps": default_steps,
            "cfg": default_cfg,
            "sampler": "er_sde",
            "width": 1024,
            "height": 1024,
            "seed": random.randint(1, 1125899906842624),
        }
    return pos_prompt, settings


def update_wf(wf: dict, pos_prompt: str, settings: dict, fname: str,
              model: str = "") -> dict:
    """Fill the Anima workflow template for one caption file (in place)."""
    wf["46"]["inputs"]["filename_prefix"] = os.path.splitext(fname)[0]
    wf["60:11"]["inputs"]["text"] = pos_prompt
    wf["60:19"]["inputs"]["steps"] = settings["steps"]
    wf["60:19"]["inputs"]["cfg"] = settings["cfg"]
    wf["60:19"]["inputs"]["sampler_name"] = settings["sampler"]
    wf["60:19"]["inputs"]["scheduler"] = "simple"
    wf["60:19"]["inputs"]["denoise"] = 1
    wf["60:19"]["inputs"]["seed"] = settings["seed"]
    wf["60:15"]["inputs"]["vae_name"] = "Anima/qwen_image_vae_anima_obsession.safetensors"
    if model:
        wf["60:44"]["inputs"]["unet_name"] = model
    wf["60:12"]["inputs"]["text"] = ""
    wf["60:28"]["inputs"]["width"] = settings["width"]
    wf["60:28"]["inputs"]["height"] = settings["height"]
    wf["60:28"]["inputs"]["batch_size"] = 1
    return wf


def _poll_history(comfy_url: str, prompt_id: str, stop: StopCheck = None) -> dict | None:
    """Wait for a queued prompt to succeed. Returns the history entry or None."""
    deadline = time.monotonic() + POLL_TIMEOUT_S
    while time.monotonic() < deadline:
        if stop and stop():
            raise _Cancelled()
        try:
            hr = requests.get(f"{comfy_url}/history/{prompt_id}", timeout=5)
            if hr.status_code == 200:
                entry = hr.json().get(prompt_id)
                if entry and entry.get("status", {}).get("status_str") == "success":
                    return entry
        except (requests.RequestException, ValueError):
            pass
        time.sleep(POLL_INTERVAL)
    return None


def _save_output(comfy_url: str, entry: dict, caption_dir: str, fname: str) -> str | None:
    """Download the first image of a successful history entry; return its path."""
    out_path = os.path.join(caption_dir, f"{os.path.splitext(fname)[0]}.png")
    for node_out in (entry.get("outputs") or {}).values():
        for img in node_out.get("images", []) or []:
            r = requests.get(
                f"{comfy_url}/view",
                params={"filename": img.get("filename"),
                        "subfolder": img.get("subfolder", ""),
                        "type": "output"},
                timeout=10,
            )
            if r.status_code == 200:
                with open(out_path, "wb") as fout:
                    fout.write(r.content)
                return out_path
    return None


def generate_all(caption_dir: str,
                 workflow_path: str | None = None,
                 steps: int = DEFAULT_STEPS,
                 cfg: float = DEFAULT_CFG,
                 comfy_url: str = DEFAULT_COMFY_URL,
                 model: str = "",
                 overwrite: bool = False,
                 on_event: EventSink = None,
                 should_stop: StopCheck = None) -> dict:
    """Generate images for every ``.txt`` in *caption_dir*.

    When *overwrite* is False, any ``.txt`` that already has a matching
    ``<stem>.png`` file in *caption_dir* is skipped.

    Progress is reported through *on_event* (dicts with a ``type`` key):
    ``scan``, ``file``, ``stage`` (submitting/sampling/downloading),
    ``done``, ``fail``, ``skip``, ``finished``. Without *on_event*, events
    are printed for CLI use. *should_stop* is polled between files and while
    waiting on ComfyUI; returning True aborts gracefully.

    Returns ``{"ok", "failed", "skipped", "cancelled"}``.
    """
    wf_path = resolve_workflow(workflow_path)
    base_wf = load_workflow(wf_path)

    def emit(etype: str, **payload):
        ev = {"type": etype, **payload}
        if on_event is not None:
            on_event(ev)
        else:
            _print_event(ev)

    caption_dir = os.path.realpath(os.path.expanduser(caption_dir))
    if not os.path.isdir(caption_dir):
        raise NotADirectoryError(f"not a directory: {caption_dir}")
    files = sorted(
        f for f in os.listdir(caption_dir)
        if f.endswith(".txt") and os.path.isfile(os.path.join(caption_dir, f))
    )
    emit("scan", files=list(files), workflow=wf_path)

    ok = failed = skipped = 0
    cancelled = False
    for index, fname in enumerate(files, 1):
        if should_stop and should_stop():
            cancelled = True
            break
        path = os.path.join(caption_dir, fname)
        out_path = os.path.join(caption_dir, f"{os.path.splitext(fname)[0]}.png")
        emit("file", index=index, total=len(files), name=fname, path=path)
        if not overwrite and os.path.exists(out_path):
            skipped += 1
            emit("skip", index=index, name=fname, reason="image already exists")
            continue
        try:
            pos_prompt, settings = extract(path, steps, cfg)
            if not pos_prompt:
                skipped += 1
                emit("skip", index=index, name=fname, reason="no POSITIVE block")
                continue
            wf = copy.deepcopy(base_wf)
            update_wf(wf, pos_prompt, settings, fname, model=model)
            emit("stage", index=index, name=fname, stage="submitting")
            resp = requests.post(f"{comfy_url}/prompt", json={"prompt": wf}, timeout=30)
            if resp.status_code != 200:
                failed += 1
                emit("fail", index=index, name=fname,
                     error=f"POST failed: {resp.status_code} {resp.text[:200]}")
                continue
            prompt_id = (resp.json() or {}).get("prompt_id")
            if not prompt_id:
                failed += 1
                emit("fail", index=index, name=fname, error="server returned no prompt_id")
                continue
            emit("stage", index=index, name=fname, stage="sampling")
            entry = _poll_history(comfy_url, prompt_id, should_stop)
            if entry is None:
                failed += 1
                emit("fail", index=index, name=fname,
                     error=f"timed out after {POLL_TIMEOUT_S}s of sampling")
                continue
            emit("stage", index=index, name=fname, stage="downloading")
            out_path = _save_output(comfy_url, entry, caption_dir, fname)
            if out_path:
                ok += 1
                emit("done", index=index, name=fname, image=out_path,
                     prompt=pos_prompt, settings=settings)
            else:
                failed += 1
                emit("fail", index=index, name=fname, error="no image in server output")
        except _Cancelled:
            cancelled = True
            emit("skip", index=index, name=fname, reason="cancelled")
            break
        except (requests.RequestException, OSError, ValueError) as e:
            failed += 1
            emit("fail", index=index, name=fname, error=str(e))
    emit("finished", ok=ok, failed=failed, skipped=skipped, cancelled=cancelled)
    return {"ok": ok, "failed": failed, "skipped": skipped, "cancelled": cancelled}


def _print_event(ev: dict):
    """Human-readable CLI output for an event (used when no on_event sink)."""
    t = ev["type"]
    if t == "scan":
        print(f"workflow: {ev['workflow']}")
        print(f"{len(ev['files'])} caption file(s) found")
    elif t == "file":
        print(f"[{ev['index']}/{ev['total']}] {ev['name']}")
    elif t == "stage":
        print(f"  {ev['stage']} ...", flush=True)
    elif t == "done":
        print(f"  {ev['name']} -> {ev['image']}")
    elif t == "fail":
        print(f"  FAILED {ev['name']}: {ev['error']}")
    elif t == "skip":
        print(f"  skip {ev['name']}: {ev['reason']}")
    elif t == "finished":
        print(f"done: {ev['ok']} generated, {ev['failed']} failed, {ev['skipped']} skipped"
              + (" (cancelled)" if ev["cancelled"] else ""))


def _dir_completer(text, state):
    base, prefix = os.path.split(text)
    try:
        entries = os.listdir(base or ".")
    except OSError:
        return None
    matches = []
    for e in entries:
        if e.startswith(prefix):
            p = os.path.join(base, e)
            if os.path.isdir(p):
                matches.append(p + os.sep)
    matches.sort()
    return matches[state] if state < len(matches) else None


def _setup_readline():
    try:
        import readline
        readline.set_completer(_dir_completer)
        readline.parse_and_bind("tab: complete")
    except ImportError:
        pass


def _ask(prompt: str, cast, default=None):
    while True:
        raw = input(f"{prompt} (default {default}): " if default is not None else f"{prompt}: ").strip()
        if not raw and default is not None:
            return default
        try:
            return cast(raw)
        except ValueError:
            print("  invalid value, try again")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", help="directory of caption .txt files (prompted if omitted)")
    ap.add_argument("--workflow", help="ComfyUI workflow JSON (default: bundled image_anima_preview.json)")
    ap.add_argument("--steps", type=int, help=f"default steps when a caption has no SETTINGS (default {DEFAULT_STEPS})")
    ap.add_argument("--cfg", type=float, help=f"default CFG when a caption has no SETTINGS (default {DEFAULT_CFG})")
    ap.add_argument("--url", help=f"ComfyUI base URL (default {DEFAULT_COMFY_URL})")
    ap.add_argument("--model", help="UNET model name; overrides the workflow's own (node 60:44)")
    ap.add_argument("--overwrite", action="store_true",
                    help="regenerate images even when <stem>.png already exists")
    args = ap.parse_args(argv)

    interactive = sys.stdin.isatty()
    if args.dir:
        caption_dir = args.dir
    elif interactive:
        _setup_readline()
        caption_dir = input("Enter the directory to process: ").strip()
    else:
        ap.error("--dir is required when stdin is not a terminal")
    if not os.path.isdir(os.path.expanduser(caption_dir)):
        ap.error(f"not a directory: {caption_dir}")

    if args.steps is not None:
        steps = args.steps
    elif interactive:
        steps = _ask("Enter steps", int, DEFAULT_STEPS)
    else:
        steps = DEFAULT_STEPS
    if args.cfg is not None:
        cfg = args.cfg
    elif interactive:
        cfg = _ask("Enter CFG", float, DEFAULT_CFG)
    else:
        cfg = DEFAULT_CFG

    try:
        summary = generate_all(caption_dir, workflow_path=args.workflow,
                               steps=steps, cfg=cfg,
                               comfy_url=(args.url or DEFAULT_COMFY_URL).rstrip("/"),
                               model=args.model or "",
                               overwrite=args.overwrite)
    except (FileNotFoundError, NotADirectoryError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0 if summary["failed"] == 0 and not summary["cancelled"] else 1


if __name__ == "__main__":
    sys.exit(main())