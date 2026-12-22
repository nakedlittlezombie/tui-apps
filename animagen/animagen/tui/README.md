# Animagen TUI

A Textual-based terminal UI that wraps the two scripts in this repo:

- **Generate** — drives `gen/gen_all_images.py` (ComfyUI image generation from
  caption `.txt` files) with a live progress bar and a preview of the most
  recent image (native Kitty graphics on Kitty/Ghostty, or chafa braille
  symbols elsewhere), side by side with its positive prompt.
- **Prompts** — drives `prompt/anima_prompt.py` (Anima prompt generation via
  an OpenAI-compatible vision endpoint) with the source image and the
  generated prompt text side by side while the next image is processed.
- **Browser** — browse the filesystem with live image/text previews; opening
  an image shows it full-width with a **Generate prompt** button, and opening a
  text file launches a modal Vim-like editor (`NORMAL`/`INSERT`) with **Save**
  and **Generate** buttons.
- **Settings** — per-script settings plus a theme selector.

Both jobs run in worker threads inside the TUI process (no subprocesses), so
switching views never interrupts a running job.

## Requirements

- Python 3.10+ with `textual` (8.x) and `requests`
- [`chafa`](https://hpjansson.org/chafa/) on `PATH` for image previews
  (without it the app runs and shows a "Preview unavailable" placeholder)
- For **Generate**: a reachable ComfyUI server and a workflow JSON
  (`gen/image_anima_preview.json` is bundled and used by default)
- For **Prompts**: an OpenAI-compatible endpoint, and the `anima-prompting`
  skill directory containing `SKILL.md`

## Running

Install the package from the repo root (see the root `README.md`), then run
the console command:

```bash
uv tool install .
animagen
```

Or run from a source checkout without installing:

```bash
python3 -m animagen.tui
```

## Keys

| Key | Action |
|-----|--------|
| `g` | Generate view |
| `p` | Prompts view |
| `b` | Browser view |
| `s` | Settings view |
| `q` | Quit |

Keys are not global-priority: while an input is focused, printable keys go to
the input instead of switching views. `Ctrl+C` / `Ctrl+Q` also quit (Textual
defaults); a running job is cancelled cooperatively on quit.

## Layout

- **Generate**: left pane shows the positive prompt + settings of the file
  currently being processed; right pane shows the most recently completed
  image (chafa) with its prompt beneath, at twice the width of the text pane
  so previews stay sharp. The **Overwrite existing images** checkbox controls
  whether `.txt` files that already have a matching `.png` are regenerated
  (skipped when unticked). Progress bar + status line at the bottom of the
  pane.
- **Prompts**: left pane shows the image currently being prompted; right pane
  shows the prompt text of the most recently completed image. Both panes keep
  the previous result on screen while the next image is processed and switch
  only when that image finishes. The **Overwrite existing .txt files** checkbox
  reprocesses images that already have a matching `.txt` file instead of
  skipping them. Same progress bar/status arrangement.
- **Browse** buttons next to every path field open a directory picker
  (`Esc` cancels; the workflow field picks a `.json` file). The Generate
  caption directory and the Prompts image directory are remembered across
  restarts.
- **Stop** cancels the job after the current image finishes; the status line
  reports this immediately, and the cancelled file is shown as skipped.
- Notifications appear one at a time: each new message replaces the previous
  toast.

## Themes

Settings → Theme offers `textual-dark`, `textual-light`, `nord`, `one-dark`,
`atom-one-light`, `tokyo-dark`, `gruvbox`, `dracula`, `catppuccin-mocha`,
`catppuccin-macchiato`, `catppuccin-frappe`, `catppuccin-latte`, `rose-pine`,
`rose-pine-moon`, `rose-pine-dawn`, `monokai`, `solarized-dark`,
`solarized-light`, and `flexoki`. The choice is applied immediately and
persisted to `~/.config/animagen/tui.json`. (`one-dark` and `tokyo-dark` are
aliases registered over Textual's built-in `atom-one-dark` / `tokyo-night`.)
Toggle **Transparent background** in Settings → Appearance to keep the selected
theme's colors while using `ansi_default` (SGR 49) backgrounds so your
terminal's transparency and wallpaper show through.

## Configuration files

| File | Contents |
|------|----------|
| `~/.config/animagen/gen.json` | Generate settings: `comfy_url`, `workflow_path`, `model`, `steps`, `cfg`, `caption_dir`, `prompt_dir` (TUI-only) |
| `~/.config/animagen/config.json` | Prompt settings — shared with the `anima_prompt.py` CLI (`api_url`, `model`, `skill_dir`, `system_prompt`, …) |
| `~/.config/animagen/tui.json` | Theme |

Writes are atomic (temp file + `os.replace`) and unknown keys are dropped.
Steps/CFG live in **Settings**, not on the run bars; the run bars only carry
the directory (Generate) / image directory (Prompts). Settings are validated
on save with problems listed inline (e.g. steps must be an integer 1–999).
All settings — including the theme and the selected model — persist across
restarts.

The **Model** dropdown (Generate settings) lists the UNET models offered by
the configured ComfyUI server (`GET /object_info/UNETLoader`) and overrides
node `60:44` (`unet_name`) in the workflow for every generated image; leaving
it blank ("workflow default") keeps the workflow's own model. The list is
refetched when the ComfyUI URL changes on save.

Both URL fields in **Settings** have a **Test** button that contacts the
server and reports the result as a toast — the ComfyUI version on success,
the model count for the prompt API, or the connection error — without
saving or changing anything.

## Limitations

- One job at a time per view; starting a run while another is active in the
  same view is refused (the button is disabled while running).
- Cancellation is cooperative: the in-flight image finishes before stopping.
  For Prompts this means the current vision request runs to completion — the
  API client allows up to 300 s of read time per request, so stopping can
  take that long; interrupting a request mid-flight would require changing
  the CLI script.
- On Kitty and Ghostty, previews use Kitty graphics Unicode placeholders
  (`U+10EEEE`) — full resolution direct PNG for `.png` files and `chafa -f kitty`
  with zlib compression for other formats — so toasts, modals, and view switches
  clip cleanly. Other terminals fall back to `chafa` truecolor braille symbols,
  and very small sizes (below ~4×2 cells) are skipped until the next resize.
  `chafa` is always invoked with `--probe=off` and detached from `/dev/tty`.
- Prompt generation requires the `anima-prompting` skill; a missing
  `SKILL.md` surfaces as an error event in the status line, not a crash.
- The Generate view reads prompt/settings text from the caption file on the
  UI thread; huge caption files could briefly stall rendering.