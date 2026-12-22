# Image Generation Script for Anima Prompts

Generates images from Anima caption `.txt` files via ComfyUI. Each caption
`<stem>.txt` produces `<stem>.png` in the same directory.

Caption format:

```
POSITIVE
<prompt text ...>

SETTINGS
30 steps, CFG 4.5, er_sde, simple, 1024x1024, seed 12345
```

Files without a `POSITIVE` block are skipped. If a caption omits steps/CFG,
the command-line (or library) defaults are used.

## Prerequisites

1. Python 3 with `requests` installed
2. A running ComfyUI server (default `http://127.0.0.1:8189`)
3. A workflow JSON — `image_anima_preview.json` bundled next to this script
   is used by default

## Usage (standalone)

```bash
python3 gen_all_images.py                          # prompts for a directory
python3 gen_all_images.py --dir ~/pics             # non-interactive
python3 gen_all_images.py --dir ~/pics --workflow /path/to/wf.json \
    --steps 30 --cfg 4 --url http://host:8189
python3 gen_all_images.py --dir ~/pics --model "Anima/One obsession_animaV5turbo.safetensors"
```

From the repo root (or after `uv tool install .`), the same CLI is also
available as a module:

```bash
python3 -m animagen.gen.gen_all_images --dir ~/pics
```

| Flag | Meaning | Default |
|------|---------|---------|
| `--dir` | Directory of caption `.txt` files | prompted (if a TTY) |
| `--workflow` | ComfyUI workflow JSON | bundled `image_anima_preview.json`, else `./image_anima_preview.json` |
| `--steps` | Default step count for captions without one | `30` |
| `--cfg` | Default CFG for captions without one | `4.0` |
| `--url` | ComfyUI base URL | `http://127.0.0.1:8189` |
| `--model` | UNET model name; overrides the workflow's node `60:44` (`unet_name`) | the workflow's own value |

Exit codes: `0` all done, `1` some images failed or the run was cancelled,
`2` bad directory/workflow path.

## Usage (library — this is what the TUI uses)

```python
from gen_all_images import generate_all

summary = generate_all(
    caption_dir,
    workflow_path=None,        # None -> bundled default
    steps=30, cfg=4.0,
    comfy_url="http://127.0.0.1:8189",
    model="",                  # UNET model name; "" keeps the workflow's own
    on_event=lambda ev: ...,   # progress callbacks (see below)
    should_stop=lambda: False, # polled between files and during polling
)
# summary: {"ok": n, "failed": n, "skipped": n, "cancelled": bool}
```

`extract(filepath, default_steps, default_cfg)` parses one caption file and
returns `(positive, settings_dict)`; it is also importable.

When `on_event` is `None` (plain CLI runs), the script prints human-readable
progress lines. When a callback is supplied, no output is printed — the
callback receives event dicts instead:

| `type` | Extra keys |
|--------|-----------|
| `scan` | `files`, `workflow` |
| `file` | `index`, `total`, `name`, `path` |
| `stage` | `index`, `name`, `stage` (`submitting`/`sampling`/`downloading`) |
| `done` | `index`, `name`, `image`, `prompt`, `settings` |
| `fail` | `index`, `name`, `error` |
| `skip` | `index`, `name`, `reason` |
| `finished` | `ok`, `failed`, `skipped`, `cancelled` |

## Details

- The workflow JSON is updated per caption (positive text, steps, CFG, seed,
  size, and — when a model is configured — the UNET model via node `60:44`'s
  `unet_name`) and submitted via `POST /prompt`; `/history/{prompt_id}` is
  polled (1 s interval, 120 s timeout) until `status_str == "success"`; the
  image is downloaded from `/view` and saved beside the caption.
- `should_stop` is checked between files and inside the history poll; a
  cancelled file is reported as `skip` with `reason="cancelled"`.
- If ComfyUI returns HTTP 405, check the API endpoint and that the server is
  running.