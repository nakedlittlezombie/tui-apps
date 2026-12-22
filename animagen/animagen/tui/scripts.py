"""Load the standalone gen/prompt scripts as modules for in-process use.

Both scripts live outside the ``tui`` package and are not importable by name
from here, so they are loaded explicitly by path. Importing them must stay
side-effect free (the gen script's interactive prompts moved into ``main()``).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ANIMAGEN_ROOT = Path(__file__).resolve().parent.parent
GEN_DIR = ANIMAGEN_ROOT / "gen"
PROMPT_DIR = ANIMAGEN_ROOT / "prompt"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load module from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GEN = _load("animagen_gen_all_images", GEN_DIR / "gen_all_images.py")
PROMPT = _load("animagen_anima_prompt", PROMPT_DIR / "anima_prompt.py")