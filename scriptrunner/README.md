# ScriptRunner

A Textual TUI that lists Bash (`.sh`) and Python (`.py`) scripts from a
configurable scripts folder, shows each script's description and requirement
status, prompts to install missing requirements, and streams live execution
output.

## Requirements

- Python 3.10+ with `textual` (8.x)
- `bash` for `.sh` scripts
- Minimum terminal size: 80×24, UTF-8

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash
```

Select **scriptrunner** in the picker, or install directly:

```bash
curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s scriptrunner
```

## Run & First-Run Setup

```bash
scriptrunner
```

Or from a source checkout:

```bash
python3 -m scriptrunner
```

On first run, **ScriptRunner** asks you to choose a scripts folder (default:
`~/scriptrunner-scripts`), saves it to `~/.config/scriptrunner/config.json`, and
downloads the default scripts from GitHub into that folder (falling back to the
bundled copy if offline).

You can change the folder later via **Settings** (`s`). When you change it to a
different path, ScriptRunner asks whether you want to move existing scripts
(`.sh`, `.py`, and `README.md`) to the new folder or leave them in the old one.

Drop your own scripts into the folder at any time and click **Scan** (or press
`r`) to add them to the list.

## Scripts Folder Structure

ScriptRunner expects each script to live in its own subfolder inside your
configured scripts folder (dotfiles and dotfolders are ignored):

```text
~/scriptrunner-scripts/
├── system_info/
│   └── system_info.sh      # resolved as Bash script
├── hello_python/
│   └── hello_python.py     # resolved as Python script
└── my_custom_tool/
    └── my_custom_tool.sh   # your own script (picked up on Scan)
```

### How runner, name, description, and requirements are resolved

| Field | How it is resolved | Fallback if omitted |
| --- | --- | --- |
| **Runner** | By file extension: `.sh` → `bash`, `.py` → `python` (`sys.executable`) | Unsupported extensions are skipped |
| **Name** | `# @name: ...` header comment | Filename stem converted to Title Case (`my_tool.sh` → `My Tool`) |
| **Description** | `# @description: ...` header comment | `"Bash script (<filename>)"` or `"Python script (<filename>)"` |
| **Requirements** | Comma-separated `# @requires: ...` header comment | None required |

Metadata headers are scanned from the **first 40 lines** of each script using
the exact format `# @key: value`.

### Example Bash script

```bash
#!/usr/bin/env bash
# @name: Disk Summary
# @description: Show free space on mounted filesystems
# @requires: df, jq

set -euo pipefail
df -h
```

### Example Python script

```python
#!/usr/bin/env python3
# @name: Fetch JSON
# @description: Fetch and pretty-print JSON from a URL
# @requires: pip:requests

import requests
print(requests.get("https://httpbin.org/json", timeout=10).json())
```

### Requirement prefixes

- `command` (e.g. `df`, `jq`, `curl`) — checked on `PATH` with `shutil.which`
  and installed via the detected system package manager (`pacman`, `apt-get`,
  `dnf`, or `brew`).
- `pip:package` (e.g. `pip:requests`) — checked via `importlib.metadata` and
  installed with `uv pip install` (or `python3 -m pip install`).

When you click **Run**, any missing requirements open a confirmation modal
showing the exact install command(s). Confirming installs them first, streams
the output live, and then automatically runs the script.

## Configuration

| File | Contents |
| --- | --- |
| `~/.config/scriptrunner/config.json` | `scripts_dir`, `github_repo`, `github_token`, `theme`, and `transparent` background toggle |

Use **Download** to pull the initial scripts from this repo into your scripts
folder, and **Sync** to sync your configured GitHub repository (`github_repo`
and optional `github_token` in **Settings**).

## Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `i` | Install a script (browse & enter metadata) |
| `r` | Scan scripts folder |
| `s` | Open Settings (change scripts folder, theme, transparency) |
| `c` | Clear output log |
| `q` | Quit |
| `Esc` | Cancel open modal |
