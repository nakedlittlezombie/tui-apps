#!/usr/bin/env bash
#
# Install or uninstall TUI apps from https://github.com/nakedlittlezombie/tui-apps
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash
#   ./install.sh              # open the interactive selection window
#   ./install.sh <app>        # non-interactive install of a single app
#
# Installed apps are pre-ticked. Tick an app to install it, or untick it to
# uninstall it, then press Enter to apply. Each app is managed as an isolated
# global tool with uv; console commands land in ~/.local/bin.

set -euo pipefail

REPO="nakedlittlezombie/tui-apps"
BRANCH="${BRANCH:-main}"

# App catalog: "name|description"
APPS=(
    "animagen|TUI for ComfyUI image generation and Anima prompt creation"
    "scriptrunner|TUI to browse, install requirements for, and run bash/Python scripts"
)

ensure_uv() {
    if ! command -v uv >/dev/null 2>&1; then
        echo "uv not found — installing uv from https://astral.sh"
        curl -LsSf https://astral.sh/uv/install.sh | sh
        export PATH="$HOME/.local/bin:$PATH"
    fi
}

check_path() {
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) echo "note: add ~/.local/bin to your PATH to run installed commands" >&2 ;;
    esac
}

is_installed() {
    local app="$1"
    if ! command -v uv >/dev/null 2>&1; then
        return 1
    fi
    uv tool list 2>/dev/null | grep -qE "^${app}([[:space:]]|$)"
}

install_app() {
    local app="$1"
    if ! curl -fsS -o /dev/null "https://raw.githubusercontent.com/$REPO/$BRANCH/$app/pyproject.toml"; then
        echo "error: no app '$app' in $REPO (branch: $BRANCH)" >&2
        return 1
    fi
    ensure_uv
    echo "installing $app from github.com/$REPO ($BRANCH) ..."
    # Git refs (branch/tag/commit) are selected with "@", not a URL path segment.
    uv tool install "git+https://github.com/$REPO@$BRANCH#subdirectory=$app"
}

uninstall_app() {
    local app="$1"
    if ! command -v uv >/dev/null 2>&1; then
        echo "error: uv not found; cannot uninstall '$app'" >&2
        return 1
    fi
    echo "uninstalling $app ..."
    uv tool uninstall "$app"
}

# Non-interactive shortcut: install.sh <app>
if [[ $# -ge 1 ]]; then
    install_app "$1"
    check_path
    exit 0
fi

# Interactive mode needs /dev/tty so it works even when piped via `curl | bash`.
if ! exec 3<>/dev/tty 2>/dev/null; then
    echo "error: interactive selection requires a terminal (/dev/tty)." >&2
    echo "pass an app name instead: install.sh <app>" >&2
    exit 1
fi

count="${#APPS[@]}"
names=()
descs=()
installed=()
selected=()

for entry in "${APPS[@]}"; do
    name="${entry%%|*}"
    desc="${entry#*|}"
    names+=("$name")
    descs+=("$desc")
    if is_installed "$name"; then
        installed+=(1)
        selected+=(1)
    else
        installed+=(0)
        selected+=(0)
    fi
done

cursor=0
orig_stty=""
cleaned=0

cleanup() {
    if [[ "$cleaned" -eq 1 ]]; then
        return
    fi
    cleaned=1
    if [[ -n "$orig_stty" ]]; then
        stty "$orig_stty" <&3 2>/dev/null || true
    fi
    # Show cursor, leave alt screen.
    printf '\033[?25h\033[?1049l' >&3 2>/dev/null || true
    exec 3>&- 2>/dev/null || true
}

trap cleanup EXIT INT TERM

orig_stty="$(stty -g <&3)"
# Enter alt screen, hide cursor, raw-ish non-echoing single-key reads.
printf '\033[?1049h\033[?25l' >&3
stty -echo -icanon min 1 time 0 <&3

repeat_char() {
    local ch="$1" n="$2" out="" i
    for ((i = 0; i < n; i++)); do
        out+="$ch"
    done
    printf '%s' "$out"
}

draw() {
    local box_w=72
    local inner_w=$((box_w - 2))
    local line i mark tag row_text pad_len
    local to_install=0 to_remove=0

    for ((i = 0; i < count; i++)); do
        if [[ "${installed[i]}" -eq 0 && "${selected[i]}" -eq 1 ]]; then
            ((to_install += 1))
        elif [[ "${installed[i]}" -eq 1 && "${selected[i]}" -eq 0 ]]; then
            ((to_remove += 1))
        fi
    done

    local border
    border="$(repeat_char '─' "$inner_w")"

    {
        printf '\033[H\033[2J'
        printf '╭%s╮\n' "$border"

        local title="  tui-apps · Select apps to install / uninstall"
        pad_len=$((inner_w - ${#title}))
        ((pad_len < 0)) && pad_len=0
        printf '│\033[1m%s\033[0m%s│\n' "$title" "$(repeat_char ' ' "$pad_len")"
        printf '├%s┤\n' "$border"

        for ((i = 0; i < count; i++)); do
            if [[ "${selected[i]}" -eq 1 ]]; then
                mark='✓'
            else
                mark=' '
            fi

            if [[ "${installed[i]}" -eq 0 && "${selected[i]}" -eq 1 ]]; then
                tag=' [+ install]'
            elif [[ "${installed[i]}" -eq 1 && "${selected[i]}" -eq 0 ]]; then
                tag=' [- uninstall]'
            elif [[ "${installed[i]}" -eq 1 ]]; then
                tag=' (installed)'
            else
                tag=''
            fi

            local prefix="  "
            [[ "$i" -eq "$cursor" ]] && prefix="❯ "

            row_text="${prefix}[${mark}] ${names[i]}${tag}"
            pad_len=$((inner_w - ${#row_text}))
            ((pad_len < 0)) && pad_len=0

            if [[ "$i" -eq "$cursor" ]]; then
                printf '│\033[7m%s%s\033[0m│\n' "$row_text" "$(repeat_char ' ' "$pad_len")"
            else
                printf '│%s%s│\n' "$row_text" "$(repeat_char ' ' "$pad_len")"
            fi

            local desc_line="      ${descs[i]}"
            if ((${#desc_line} > inner_w)); then
                desc_line="${desc_line:0:inner_w-1}…"
            fi
            pad_len=$((inner_w - ${#desc_line}))
            printf '│\033[2m%s%s\033[0m│\n' "$desc_line" "$(repeat_char ' ' "$pad_len")"
        done

        printf '├%s┤\n' "$border"
        local summary="  Changes: +${to_install} to install, -${to_remove} to uninstall"
        pad_len=$((inner_w - ${#summary}))
        ((pad_len < 0)) && pad_len=0
        printf '│%s%s│\n' "$summary" "$(repeat_char ' ' "$pad_len")"

        local hint="  ↑/↓ or j/k: move  Space: tick  a: all  Enter: apply  q/Esc: cancel"
        pad_len=$((inner_w - ${#hint}))
        ((pad_len < 0)) && pad_len=0
        printf '│\033[2m%s%s\033[0m│\n' "$hint" "$(repeat_char ' ' "$pad_len")"
        printf '╰%s╯\n' "$border"
    } >&3
}

apply=0
while true; do
    draw
    IFS= read -rsn1 key <&3 || break
    case "$key" in
        $'\x1b')
            # Read escape sequence suffix if present (arrows vs bare Esc).
            IFS= read -rsn1 -t 0.05 k2 <&3 || k2=""
            if [[ -z "$k2" ]]; then
                break
            fi
            if [[ "$k2" == "[" || "$k2" == "O" ]]; then
                IFS= read -rsn1 -t 0.05 k3 <&3 || k3=""
                case "$k3" in
                    A) ((cursor = (cursor - 1 + count) % count)) ;;
                    B) ((cursor = (cursor + 1) % count)) ;;
                esac
            fi
            ;;
        k|K) ((cursor = (cursor - 1 + count) % count)) ;;
        j|J) ((cursor = (cursor + 1) % count)) ;;
        " ")
            if [[ "${selected[cursor]}" -eq 1 ]]; then
                selected[cursor]=0
            else
                selected[cursor]=1
            fi
            ;;
        a|A)
            all_on=1
            for ((i = 0; i < count; i++)); do
                if [[ "${selected[i]}" -eq 0 ]]; then
                    all_on=0
                    break
                fi
            done
            target=$((1 - all_on))
            for ((i = 0; i < count; i++)); do
                selected[i]=$target
            done
            ;;
        ""|$'\n'|$'\r')
            apply=1
            break
            ;;
        q|Q)
            break
            ;;
    esac
done

cleanup
trap - EXIT INT TERM

if [[ "$apply" -eq 0 ]]; then
    echo "Cancelled."
    exit 0
fi

to_install=()
to_uninstall=()
for ((i = 0; i < count; i++)); do
    if [[ "${installed[i]}" -eq 0 && "${selected[i]}" -eq 1 ]]; then
        to_install+=("${names[i]}")
    elif [[ "${installed[i]}" -eq 1 && "${selected[i]}" -eq 0 ]]; then
        to_uninstall+=("${names[i]}")
    fi
done

if [[ "${#to_install[@]}" -eq 0 && "${#to_uninstall[@]}" -eq 0 ]]; then
    echo "No changes."
    exit 0
fi

for app in "${to_uninstall[@]}"; do
    uninstall_app "$app"
done

for app in "${to_install[@]}"; do
    install_app "$app"
done

if [[ "${#to_install[@]}" -gt 0 ]]; then
    check_path
fi
