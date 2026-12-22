# tui-apps

Terminal user interfaces built with [Textual](https://textual.textualize.io/).
Each app installs with a single command as an isolated global tool via
[uv](https://docs.astral.sh/uv/).

## Apps

| App | Description |
| --- | --- |
| [animagen](animagen/README.md) | TUI for the Anima image pipeline: batch-render caption files through a local [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server with live previews and progress, and caption rendered images into Anima prompts with an OpenAI-compatible vision model. |
| [scriptrunner](scriptrunner/README.md) | TUI to browse Bash and Python scripts in `scriptrunner/scripts/`, check/install missing requirements with confirmation, and run them with live streaming output. |

## Install / Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash
```

This opens an interactive selection window (installed apps start pre-ticked).
Use `↑`/`↓` or `j`/`k` to move, `Space` to tick an app to install or untick it
to uninstall, `a` to toggle all, `Enter` to apply, and `q`/`Esc` to cancel.

For non-interactive installs, you can still pass an app name:

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s animagen
```

The installer sets up `uv` for you if it is missing, then runs
`uv tool install` against the app's subdirectory, placing its console command
in `~/.local/bin`. Apps can have their own requirements — for example
animagen needs a running ComfyUI server and
[chafa](https://hpjansson.org/chafa/) for image previews — see the app's
README for details.
