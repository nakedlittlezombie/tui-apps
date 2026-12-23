"""Configuration persistence for ScriptRunner (~/.config/scriptrunner/config.json)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "scriptrunner"
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_SCRIPTS_DIR = Path.home() / "scriptrunner-scripts"

DEFAULTS: dict[str, Any] = {
    "scripts_dir": "",
    "theme": "textual-dark",
    "transparent": False,
    "github_token": "",
    "github_repo": "",
}


def load_config() -> dict[str, Any]:
    """Load persisted settings, falling back to defaults."""
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    """Atomically write known settings keys to ``CONFIG_PATH``."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    stored = {k: v for k, v in cfg.items() if k in DEFAULTS}
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stored, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)
