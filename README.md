# tui-apps

Terminal user interfaces built with [Textual](https://textual.textualize.io/).
Each app installs with a single command as an isolated global tool via
[uv](https://docs.astral.sh/uv/).

## Apps

| App | Description | Install |
| --- | --- | --- |
| [animagen](animagen/README.md) | TUI for the Anima image pipeline: batch-render caption files through a local [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server with live previews and progress, and caption rendered images into Anima prompts with an OpenAI-compatible vision model. | `curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh \| bash -s animagen` |

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s <app>
```

The installer sets up `uv` for you if it is missing, then runs
`uv tool install` against the app's subdirectory, placing its console command
in `~/.local/bin`. Apps can have their own requirements — for example
animagen needs a running ComfyUI server and
[chafa](https://hpjansson.org/chafa/) for image previews — see the app's
README for details.