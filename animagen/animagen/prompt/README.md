# anima_prompt

Generate Anima ComfyUI prompts for a folder of images:

```
image → (1) caption via your vision model
      → (2) Anima prompt via the anima-prompting skill
      → <stem>.txt next to the image   (image.png → image.txt)
```

The `.txt` files use the skill's Output shape (`POSITIVE` / `SETTINGS`),
which `animagen/gen/gen_all_images.py` consumes directly — point the gen
script at the folder and the images render.

## Requirements

- Python 3 + `requests`
- An OpenAI-compatible API server serving a **thinking vision model**
  (gemma or qwen family recommended): ollama (`/v1`), vLLM, LM Studio,
  llama.cpp, ...
- The anima-prompting skill installed at `~/.agents/skills/anima-prompting`
  (`SKILL.md` + `references/adult.md`, the adult block)

## Settings (saved, prefilled, updatable)

Stored in `~/.config/animagen/config.json`:

| key | default | meaning |
|---|---|---|
| `api_url` | `http://localhost:11434/v1` | OpenAI-compatible endpoint |
| `model` | `qwen3-vl` | model name (warns if not gemma/qwen family) |
| `system_prompt` | contents of `sys_prompt.md` next to the script | sent with the image for captioning |
| `skill_dir` | `~/.agents/skills/anima-prompting` | skill location |
| `skill_refs` | `["references/adult.md"]` | reference blocks embedded into the Anima system prompt |
| `max_image_mb` | `25` | larger images are skipped |

Every run prompts for endpoint, model, and system prompt with the saved
value prefilled: **Enter keeps it, typing a new value updates the saved
config.** The directory is always asked fresh. `ANIMAGEN_CONFIG` env var or
`--config` overrides the config path.

## Usage

```bash
python3 anima_prompt.py
```

Or as a module, from the repo root (or after `uv tool install .`):

```bash
python3 -m animagen.prompt.anima_prompt
```

Prompts for directory (Tab completes directory paths), then endpoint / model
/ system prompt (prefilled). Per image: two chat-completion calls (caption,
then Anima prompt), saved as `<stem>.txt`. Existing `.txt` files are skipped,
so the script is resumable.

For a long system prompt, type `@/path/to/prompt.txt` at the prompt.

| flag | meaning |
|---|---|
| `--dir DIR` | image directory (skips the prompt) |
| `--api URL` | API endpoint (skips the prompt) |
| `--model NAME` | model name (skips the prompt) |
| `--system TEXT` | system prompt (skips the prompt) |
| `--config PATH` | config file location |
| `--limit N` | process at most N images |

## Per image

1. `POST {api}/chat/completions` — the image as a base64 `image_url` plus
   your system prompt → caption.
2. Second call — the caption, with the skill document (`SKILL.md` + adult
   block) as system prompt → prompt file text.
3. Saved as `<stem>.txt` next to the image. Markdown fences are stripped;
   output is checked for `POSITIVE`/`SETTINGS` sections; the skill's
   `check_prompt.py` runs on the POSITIVE block (warnings are advisory —
   the file is saved either way).

Network errors and 5xx responses retry 3× with backoff; 4xx fails fast.
Images over `max_image_mb` are skipped with a warning.

## Troubleshooting

- **"cannot reach API"** — server down or wrong endpoint
  (`ollama serve` for the default).
- **"not in the server's model list"** — name mismatch; ollama models often
  need tags (e.g. `qwen3-vl:8b`). The script lists what the server has.
- **Checker warnings** are advisory; the `.txt` is still written.
- **Missing POSITIVE/SETTINGS warning** — the model ignored the output
  shape; re-run after deleting the bad `.txt`, or fix it by hand.