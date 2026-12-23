# tui-apps

Terminal user interfaces built with [Textual](https://textual.textualize.io/).
Each app installs with a single command as an isolated global tool via
[uv](https://docs.astral.sh/uv/).

## Apps

| App | Description |
| --- | --- |
| [animagen](animagen/README.md) | TUI for the Anima image pipeline: batch-render caption files through a local [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server with live previews and progress, and caption rendered images into Anima prompts with an OpenAI-compatible vision model. |
| [scriptrunner](scriptrunner/README.md) | TUI to browse Bash and Python scripts in `scriptrunner/scripts/`, check/install missing requirements with confirmation, and run them with live streaming output. |

## Install / Update / Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash
```

This opens an interactive selection window (installed apps start pre-ticked and
show `(update available)` when newer commits touch that app on GitHub).
Use `↑`/`↓` or `j`/`k` to move, `Space` to tick an app to install or untick it
to uninstall, `u` to toggle updating an installed app, `a` to toggle all,
`Enter` to apply, and `q`/`Esc` to cancel.

For non-interactive installs or updates, you can pass arguments:

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s animagen
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s -- --update
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s -- --update scriptrunner
```

The installer sets up `uv` for you if it is missing, then runs
`uv tool install` against the app's subdirectory, placing its console command
in `~/.local/bin`. Apps can have their own requirements — for example
animagen needs a running ComfyUI server and
[chafa](https://hpjansson.org/chafa/) for image previews — see the app's
README for details.
