#!/usr/bin/env bash
#
# Install a TUI app from https://github.com/nakedlittlezombie/tui-apps
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash -s <app>
#
# Apps: animagen
#
# The app is installed as an isolated global tool with uv; its console
# command lands in ~/.local/bin.

set -euo pipefail

REPO="nakedlittlezombie/tui-apps"
BRANCH="${BRANCH:-main}"

app="${1:-}"
if [[ -z "$app" ]]; then
    echo "usage: install.sh <app>" >&2
    echo "available apps: animagen" >&2
    exit 2
fi

# Fail early with a clear message if the app does not exist in the repo.
if ! curl -fsS -o /dev/null "https://raw.githubusercontent.com/$REPO/$BRANCH/$app/pyproject.toml"; then
    echo "error: no app '$app' in $REPO (branch: $BRANCH)" >&2
    exit 1
fi

# uv installs the app as an isolated global tool.
if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found — installing uv from https://astral.sh"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "installing $app from github.com/$REPO ($BRANCH) ..."
# Git refs (branch/tag/commit) are selected with "@", not a URL path segment.
uv tool install "git+https://github.com/$REPO@$BRANCH#subdirectory=$app"

case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "note: add ~/.local/bin to your PATH to run the installed command" >&2 ;;
esac