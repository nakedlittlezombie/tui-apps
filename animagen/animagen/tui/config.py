"""Config persistence for the TUI.

- Generation settings: ``~/.config/animagen/gen.json`` (TUI-only).
- Prompt settings:     ``~/.config/animagen/config.json`` (shared with the CLI,
  handled by ``anima_prompt.load_config`` / ``save_config``).
- TUI settings:        ``~/.config/animagen/tui.json`` (theme).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .scripts import GEN_DIR, PROMPT

CONFIG_DIR = Path.home() / ".config" / "animagen"
GEN_CONFIG_PATH = CONFIG_DIR / "gen.json"
TUI_CONFIG_PATH = CONFIG_DIR / "tui.json"
PROMPT_CONFIG_PATH = Path(PROMPT.CONFIG_PATH_DEFAULT)

GEN_DEFAULTS: dict[str, Any] = {
    "comfy_url": "http://127.0.0.1:8189",
    "workflow_path": str(GEN_DIR / "image_anima_preview.json"),
    "model": "",
    "steps": 30,
    "cfg": 4.0,
    "caption_dir": "",
    "prompt_dir": "",
}
TUI_DEFAULTS: dict[str, Any] = {
    "theme": "textual-dark",
    "viewer": "xdg-open",
    "transparent": False,
    "browse_dir": "",
}


def _read(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def load_gen_config() -> dict:
    cfg = dict(GEN_DEFAULTS)
    cfg.update({k: v for k, v in _read(GEN_CONFIG_PATH).items() if k in GEN_DEFAULTS})
    return cfg


def save_gen_config(cfg: dict) -> None:
    """Merge *cfg* into the stored config (unknown keys are dropped)."""
    stored = _read(GEN_CONFIG_PATH)
    stored.update({k: v for k, v in cfg.items() if k in GEN_DEFAULTS})
    _write(GEN_CONFIG_PATH, stored)


def load_tui_config() -> dict:
    cfg = dict(TUI_DEFAULTS)
    cfg.update({k: v for k, v in _read(TUI_CONFIG_PATH).items() if k in TUI_DEFAULTS})
    return cfg


def save_tui_config(cfg: dict) -> None:
    stored = _read(TUI_CONFIG_PATH)
    stored.update({k: v for k, v in cfg.items() if k in TUI_DEFAULTS})
    _write(TUI_CONFIG_PATH, stored)


def load_prompt_config() -> dict:
    return PROMPT.load_config(str(PROMPT_CONFIG_PATH))


def save_prompt_config(cfg: dict) -> None:
    PROMPT.save_config(str(PROMPT_CONFIG_PATH), cfg)