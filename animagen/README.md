# animagen

A Textual-based terminal UI that drives two companion scripts in a single
window. Jobs keep running while you switch views:

- **Generate** — batch-renders images from caption files (`.txt` with
  `POSITIVE` / `SETTINGS` blocks) through a local
  [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server, with a live
  progress bar, per-file status, the prompt in flight, and a
  [chafa](https://hpjansson.org/chafa/)-rendered preview of the most recent
  completed image next to its prompt.
- **Prompts** — sends rendered images to an OpenAI-compatible vision model
  and writes Anima-format caption files (`.txt`) next to each image, showing
  the source image and the generated prompt side by side while the next
  image is processed.
- **Settings** — ComfyUI URL, workflow, model, steps, CFG, output
  directories, vision endpoint, and theme; saved with `Ctrl+S`.

Both jobs run in worker threads inside the TUI process (no subprocesses), so
switching views never interrupts a running job.

## Requirements

- Python 3.10+
- [chafa](https://hpjansson.org/chafa/) on your `PATH` — renders image
  previews in the terminal. Without it, previews show a placeholder and
  everything else still works.
- For **Generate**: a running ComfyUI server (default `http://127.0.0.1:8189`)
  and a workflow JSON — `animagen/gen/image_anima_preview.json` is bundled
  and used by default.
- For **Prompts**: an OpenAI-compatible endpoint serving a thinking vision
  model (gemma or qwen family recommended — ollama, vLLM, LM Studio, …) and
  the `anima-prompting` skill installed at `~/.agents/skills/anima-prompting`.

## Install

With the installer from [tui-apps](../README.md):

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s animagen
```

From a checkout of this directory:

```bash
uv tool install .   # installs the `animagen` command globally, isolated
```

Or into the current environment / project:

```bash
uv pip install .
```

## Run

```bash
animagen
```

From a source checkout without installing:

```bash
python3 -m animagen.tui
```

## Keys

| Key | Action |
| --- | --- |
| `g` | Generate view |
| `p` | Prompts view |
| `s` | Settings view |
| `q` | Quit |
| `Ctrl+S` | Save settings (Settings view) |

Keys are not global-priority: while an input is focused, printable keys go to
the input instead of switching views. `Ctrl+C` / `Ctrl+Q` also quit; a running
job is cancelled cooperatively.

## Settings

Everything persists across restarts under `~/.config/animagen/`:

| File | Contents |
| --- | --- |
| `gen.json` | `comfy_url`, `workflow_path`, `model`, `steps`, `cfg`, `caption_dir`, `prompt_dir` |
| `config.json` | Prompt settings — vision endpoint, model, and output options (shared with the standalone `anima_prompt` CLI) |
| `tui.json` | Theme (`textual-dark` by default; `one-dark` and `tokyo-dark` are also available) |

Directories picked with the Browse buttons are saved immediately; typed
paths are saved when you press Start.

## Companion scripts

The two scripts the TUI drives also run standalone:

- [`gen/gen_all_images.py`](animagen/gen/README.md) — caption folder → images
  via ComfyUI
- [`prompt/anima_prompt.py`](animagen/prompt/README.md) — image folder →
  Anima caption files

Full TUI documentation (layout, previews, job control):
[`animagen/tui/README.md`](animagen/tui/README.md).

## Notes

- Image previews use truecolor braille symbols rendered by chafa.
- `anima_prompt.py` output feeds `gen_all_images.py` directly: point Generate
  at the folder Prompts wrote to and the images render.