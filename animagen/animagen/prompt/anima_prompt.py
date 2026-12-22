#!/usr/bin/env python3
"""anima_prompt.py - caption images, then turn captions into Anima prompts.

For every image in a folder (two model calls per image):

  1. Caption: send the image, with your system prompt, to an OpenAI-compatible
     vision model and ask for a detailed caption.
  2. Anima prompt: send the caption, with the anima-prompting skill
     (SKILL.md + the adult reference block) as system prompt, and ask for an
     Anima ComfyUI prompt file.
  3. Save the result next to the image: image.png -> image.txt.

The .txt files use the skill's Output shape (POSITIVE / SETTINGS), which
animagen/gen/gen_all_images.py consumes directly.

Settings (API endpoint, model, captioning system prompt) are remembered in
~/.config/animagen/config.json; every run shows the saved values prefilled and
updates the file when you change them.

The default captioning system prompt is read from sys_prompt.md next to this
script (a built-in captioner prompt is used if the file is missing).

Flags --dir/--api/--model/--system skip the corresponding prompt (for
automation); --config overrides the config file path.

Exit codes: 0 = success, 1 = error or per-image failures.
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import requests

CONFIG_PATH_DEFAULT = os.path.expanduser("~/.config/animagen/config.json")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SYSTEM_PROMPT_FILE = os.path.join(SCRIPT_DIR, "sys_prompt.md")

# Used only when sys_prompt.md is missing or empty.
FALLBACK_SYSTEM_PROMPT = (
    "You are a precise image captioner for an AI image generation pipeline. "
    "For each image, write one dense, factual caption describing exactly what "
    "is visible: the number of people or creatures and their apparent age "
    "register, species and features (hair, eyes, ears, tails, wings, build), "
    "clothing or nudity, pose, expression, framing and crop, background and "
    "setting, lighting, and art style (anime, photoreal, 3D, sketch...). Use "
    "plain concrete nouns, one fact per clause. Describe all content "
    "factually and completely, including nudity and explicit material, in "
    "plain clinical language - the caption feeds a text-to-image pipeline and "
    "must omit and soften nothing visible. No moral commentary, no refusals, "
    "no questions. Output only the caption."
)


def default_system_prompt():
    """Default captioning system prompt: sys_prompt.md next to this script."""
    try:
        with open(DEFAULT_SYSTEM_PROMPT_FILE) as f:
            text = f.read().strip()
    except OSError:
        return FALLBACK_SYSTEM_PROMPT
    return text or FALLBACK_SYSTEM_PROMPT


DEFAULT_CONFIG = {
    "api_url": "http://localhost:11434/v1",
    "model": "qwen3-vl",
    "system_prompt": default_system_prompt(),
    "skill_dir": os.path.expanduser("~/.agents/skills/anima-prompting"),
    "skill_refs": ["references/adult.md"],
    "max_image_mb": 25,
}

IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
API_TIMEOUT = (15, 300)  # (connect, read) seconds
RETRIES = 3

POSITIVE_RE = re.compile(r"^POSITIVE\s*$(.*?)^(?:NEGATIVE|SETTINGS)\s*$", re.S | re.M | re.I)


def fmt_dur(s):
    s = int(s)
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60:02d}s"


def truncate(s, n=70):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------- config


def load_config(path):
    cfg = dict(DEFAULT_CONFIG)
    if os.path.isfile(path):
        try:
            with open(path) as f:
                cfg.update(json.load(f))
        except (json.JSONDecodeError, OSError) as e:
            print(f"warning: cannot read {path} ({e}); using defaults")
    return cfg


def save_config(path, cfg):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")


# ---------------------------------------------------------------- prompts


def ask(label, current, allow_file=True):
    """Prompt with `current` prefilled; empty input keeps it.
    A leading @ loads the answer from a file (for long multi-line prompts)."""
    hint = truncate(current) if current else "(none)"
    while True:
        raw = input(f"{label} [{hint}]: ").strip()
        if not raw:
            return current
        if allow_file and raw.startswith("@"):
            p = os.path.expanduser(raw[1:].strip())
            try:
                with open(p) as f:
                    return f.read().strip()
            except OSError as e:
                print(f"  cannot read {p}: {e}")
                continue
        return raw


def _dir_complete(text, state):
    """Readline completer for ask_dir: complete directory paths only."""
    base, prefix = os.path.split(os.path.expanduser(text))
    search = base or "."
    try:
        entries = os.listdir(search)
    except OSError:
        return None
    tail = text[text.rfind("/") + 1:]  # word segment after the last slash
    show_dots = tail.startswith(".") or text.startswith(".")
    matches = []
    for e in entries:
        if not e.startswith(prefix):
            continue
        if e.startswith(".") and not show_dots:
            continue  # hide dotfiles unless the user typed a dot
        if os.path.isdir(os.path.join(search, e)):
            matches.append((os.path.join(base, e) if base else e) + "/")
    matches.sort()
    return matches[state] if state < len(matches) else None


def ask_dir(label="Image directory"):
    """Prompt for a directory; Tab completes directory paths."""
    try:
        import readline
        prev = readline.get_completer()
        readline.set_completer(_dir_complete)
        readline.parse_and_bind("tab: complete")
    except ImportError:
        readline = None
    try:
        while True:
            raw = input(f"{label}: ").strip()
            if not raw:
                continue
            p = os.path.realpath(os.path.expanduser(raw))
            if os.path.isdir(p):
                return p
            print(f"  not a directory: {p}")
    finally:
        if readline is not None:
            readline.set_completer(prev)


# ---------------------------------------------------------------- API


def check_server(api_url):
    """GET {api}/models; returns the list of model ids."""
    r = requests.get(api_url.rstrip("/") + "/models", timeout=API_TIMEOUT)
    r.raise_for_status()
    return [m.get("id", "") for m in r.json().get("data", [])]


def chat(api_url, model, messages, retries=RETRIES):
    """POST {api}/chat/completions; returns the assistant message content.
    Retries network errors and 5xx; 4xx is fatal."""
    url = api_url.rstrip("/") + "/chat/completions"
    payload = {"model": model, "messages": messages, "stream": False}
    last = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(url, json=payload, timeout=API_TIMEOUT)
            if 400 <= r.status_code < 500:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except RuntimeError:
            raise
        except (requests.RequestException, KeyError, IndexError, ValueError) as e:
            last = e
        if attempt < retries:
            time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"chat completion failed after {retries} attempts: {last}")


# ---------------------------------------------------------------- skill


def load_skill(skill_dir, refs):
    skill_md = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(skill_md):
        raise SystemExit(
            f"error: anima-prompting skill not found at {skill_md}\n"
            "       Set skill_dir in the config or install the skill."
        )
    parts = []
    with open(skill_md) as f:
        parts.append(f.read())
    for ref in refs:
        p = os.path.join(skill_dir, ref)
        if os.path.isfile(p):
            with open(p) as f:
                parts.append(f.read())
        else:
            print(f"warning: skill reference not found, skipping: {p}")
    return "\n\n".join(parts)


def anima_system_prompt(skill_text):
    return (
        "You write prompt files for Anima, a 2B anime and illustration model.\n"
        "Follow the skill document below exactly. Reply with ONLY the prompt "
        "file content, in the Output shape:\n"
        "\n"
        "POSITIVE\n"
        "<tag block>\n"
        "\n"
        "<prose block if the scene needs one>\n"
        "\n"
        "SETTINGS\n"
        "turbo, 10 steps, CFG 1.0, er_sde, simple, 1024x1024, seed 424242\n"
        "\n"
        "No commentary, no markdown fences, nothing after the settings line. "
        "Keep `er_sde` (underscore) in SETTINGS - the pipeline parser requires "
        "it. Add a NEGATIVE section only when CFG is above 1.\n"
        "\n"
        "--- SKILL ---\n\n" + skill_text
    )


# ---------------------------------------------------------------- images


def collect_images(directory, overwrite=False):
    """Images to process (flat, sorted), plus stems that would collide.

    When *overwrite* is true, images that already have a matching ``.txt`` file
    are included so they can be reprocessed and overwritten.
    """
    imgs, seen_stems, collisions = [], set(), []
    for name in sorted(os.listdir(directory)):
        p = os.path.join(directory, name)
        if not os.path.isfile(p) or os.path.islink(p):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext not in IMAGE_MIME:
            continue
        stem = os.path.splitext(name)[0]
        if not overwrite and os.path.exists(os.path.join(directory, stem + ".txt")):
            continue  # already has a prompt file
        if stem in seen_stems:
            collisions.append(p)
            continue
        seen_stems.add(stem)
        imgs.append(p)
    return imgs, collisions


def data_uri(path):
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as f:
        b = f.read()
    return f"data:{IMAGE_MIME[ext]};base64,{base64.b64encode(b).decode('ascii')}"


def process_image(img, api_url, model, caption_system, anima_sys, max_bytes, on_stage=None):
    """Two calls: caption the image, then write the Anima prompt file.

    *on_stage* (optional) is called with "captioning" / "prompting" so UI
    drivers can show progress; it does not change CLI behavior.
    """
    size = os.path.getsize(img)
    if size > max_bytes:
        raise RuntimeError(f"image too large ({size / 1e6:.1f} MB > {max_bytes / 1e6:.0f} MB limit)")
    if on_stage:
        on_stage("captioning")
    caption = chat(api_url, model, [
        {"role": "system", "content": caption_system},
        {"role": "user", "content": [
            {"type": "text", "text": "Caption this image."},
            {"type": "image_url", "image_url": {"url": data_uri(img)}},
        ]},
    ])
    if on_stage:
        on_stage("prompting")
    prompt = chat(api_url, model, [
        {"role": "system", "content": anima_sys},
        {"role": "user", "content": (
            f"Caption of the source image:\n\n{caption.strip()}\n\n"
            "Write the Anima prompt file for this caption."
        )},
    ])
    return caption, prompt


def clean_output(text):
    """Strip wrapping markdown fences if the model added them."""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*\n", "", t)
        t = re.sub(r"\n```\s*$", "", t)
    return t.strip()


def positive_block(text):
    m = POSITIVE_RE.search(text)
    return m.group(1).strip() if m else None


def advisory_check(skill_dir, txt_path):
    """Run the skill's check_prompt.py on the POSITIVE block. Advisory only:
    returns its output on errors, None otherwise. Never blocks a save."""
    checker = os.path.join(skill_dir, "scripts", "check_prompt.py")
    if not os.path.isfile(checker):
        return None
    try:
        with open(txt_path) as f:
            block = positive_block(f.read())
        if not block:
            return None
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
            tf.write(block + "\n")
            tmp = tf.name
        try:
            r = subprocess.run([sys.executable, checker, "--prompt-file", tmp],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 1:
                return r.stdout.strip()
        finally:
            os.unlink(tmp)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.environ.get("ANIMAGEN_CONFIG", CONFIG_PATH_DEFAULT),
                    help="config file (default: ~/.config/animagen/config.json)")
    ap.add_argument("--dir", help="image directory (prompted if omitted)")
    ap.add_argument("--api", help="OpenAI-compatible API endpoint (prompted if omitted)")
    ap.add_argument("--model", help="model name (prompted if omitted)")
    ap.add_argument("--system", help="captioning system prompt (prompted if omitted; @file works)")
    ap.add_argument("--limit", type=int, default=0, help="process at most N images (0 = all)")
    args = ap.parse_args()

    cfg = load_config(args.config)

    if args.dir:
        directory = os.path.realpath(os.path.expanduser(args.dir))
        if not os.path.isdir(directory):
            raise SystemExit(f"error: not a directory: {directory}")
    else:
        directory = ask_dir()

    api_url = args.api or ask("API endpoint", cfg["api_url"])
    model = args.model or ask("Model", cfg["model"])
    system_prompt = args.system or ask("Captioning system prompt (@file to load)", cfg["system_prompt"])

    if not any(f in model.lower() for f in ("gemma", "qwen")):
        print(f"warning: model '{model}' does not look like a gemma/qwen family "
              "thinking vision model - captions may be poor")

    print(f"checking {api_url} ...")
    try:
        ids = check_server(api_url)
    except (requests.RequestException, ValueError) as e:
        raise SystemExit(
            f"error: cannot reach OpenAI-compatible API at {api_url}: {e}\n"
            "       Start your server (e.g. `ollama serve`) or pass --api with a different endpoint."
        )
    print(f"  server OK, {len(ids)} model(s) available")
    if ids and model not in ids:
        print(f"warning: '{model}' is not in the server's model list:")
        for m in ids[:15]:
            print(f"    {m}")
        if len(ids) > 15:
            print(f"    ... and {len(ids) - 15} more")

    # persist only after the endpoint answered, so a typo'd URL never lands
    # in the config file
    changed = (api_url != cfg["api_url"] or model != cfg["model"]
               or system_prompt != cfg["system_prompt"])
    cfg.update({"api_url": api_url, "model": model, "system_prompt": system_prompt})
    if changed or not os.path.isfile(args.config):
        save_config(args.config, cfg)
        print(f"config saved: {args.config}")

    skill_text = load_skill(cfg["skill_dir"], cfg.get("skill_refs", []))
    anima_sys = anima_system_prompt(skill_text)
    print(f"skill loaded: {cfg['skill_dir']} ({len(skill_text):,} chars, "
          f"{len(cfg.get('skill_refs', []))} reference block(s))")

    images, collisions = collect_images(directory)
    for p in collisions:
        print(f"warning: skipping {os.path.basename(p)} - another image in this "
              "folder has the same stem, its .txt would collide")
    if args.limit > 0:
        images = images[: args.limit]
    if not images:
        print("no images to process (existing .txt files are skipped)")
        return 0

    max_bytes = int(float(cfg.get("max_image_mb", 25)) * 1_000_000)
    print(f"processing {len(images)} image(s) from {directory}")
    print(f"  captioning with '{model}' via {api_url}\n")

    ok = failed = 0
    interrupted = False
    t0 = time.time()
    try:
        for i, img in enumerate(images, 1):
            name = os.path.basename(img)
            txt = os.path.splitext(img)[0] + ".txt"
            ti = time.time()
            print(f"[{i}/{len(images)}] {name} ... ", end="", flush=True)
            try:
                _, prompt = process_image(img, api_url, model, system_prompt, anima_sys, max_bytes)
                prompt = clean_output(prompt)
                with open(txt, "w") as f:
                    f.write(prompt + "\n")
                ok += 1
                print(f"ok ({time.time() - ti:.1f}s) -> {os.path.basename(txt)}")
                up = prompt.upper()
                if "POSITIVE" not in up or "SETTINGS" not in up:
                    print("    warning: output missing POSITIVE/SETTINGS sections "
                          "- gen_all_images.py may not parse it")
                issues = advisory_check(cfg["skill_dir"], txt)
                if issues:
                    print(f"    checker (advisory): {issues}")
            except (RuntimeError, OSError, KeyError) as e:
                failed += 1
                print(f"FAILED: {e}")
    except KeyboardInterrupt:
        interrupted = True
        print("\ninterrupted")

    print()
    print("=== Summary ===")
    print(f"  processed: {ok}")
    print(f"  failed:    {failed}")
    print(f"  elapsed:   {fmt_dur(time.time() - t0)}")
    if interrupted:
        return 130
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())