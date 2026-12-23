#!/usr/bin/env bash
#
# Install, update, or uninstall TUI apps from https://github.com/nakedlittlezombie/tui-apps
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/nakedlittlezombie/tui-apps/main/install.sh | bash
#   ./install.sh                  # open the interactive selection window
#   ./install.sh <app>            # non-interactive install of a single app
#   ./install.sh --update [app]   # non-interactive update of one or all installed apps
#
# Installed apps are pre-ticked. Tick an app to install it, untick it to
# uninstall it, or press 'u' on an installed app to update it, then press Enter
# to apply. Each app is managed as an isolated global tool with uv; console
# commands land in ~/.local/bin.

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

get_installed_commit() {
    local app="$1"
    if ! command -v uv >/dev/null 2>&1; then
        return 0
    fi
    local tool_dir
    tool_dir="$(uv tool dir 2>/dev/null || true)"
    [[ -n "$tool_dir" && -d "$tool_dir/$app" ]] || return 0

    local direct_url=""
    local candidate
    for candidate in "$tool_dir/$app"/lib/*/site-packages/"${app}"-*.dist-info/direct_url.json; do
        if [[ -f "$candidate" ]]; then
            direct_url="$candidate"
            break
        fi
    done
    [[ -n "$direct_url" ]] || return 0

    sed -n 's/.*"commit_id"[[:space:]]*:[[:space:]]*"\([0-9a-fA-F]\{7,40\}\)".*/\1/p' "$direct_url" | head -n1
}

# Echoes "1" if <app>/ has commits between <commit> and $BRANCH, "0" otherwise.
# Returns non-zero if the remote check fails (offline / rate limit).
check_app_update() {
    local app="$1"
    local commit="$2"
    [[ -n "$commit" ]] || return 1

    local resp
    resp="$(curl -fsSL --max-time 5 \
        -H "Accept: application/vnd.github+json" \
        -H "User-Agent: tui-apps-installer" \
        "https://api.github.com/repos/$REPO/compare/${commit}...${BRANCH}" 2>/dev/null)" || return 1

    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$resp" | python3 -c '
import json, sys
app = sys.argv[1]
data = json.load(sys.stdin)
if data.get("ahead_by", 0) == 0:
    print("0")
    raise SystemExit(0)
prefix = app + "/"
changed = any((f.get("filename") or "").startswith(prefix) for f in data.get("files", []))
print("1" if changed else "0")
' "$app" 2>/dev/null || return 1
    else
        # Fallback without python3: check if ahead_by > 0 and filename mentions "<app>/".
        if printf '%s' "$resp" | grep -qE '"ahead_by"[[:space:]]*:[[:space:]]*0([^0-9]|$)'; then
            printf '0\n'
        elif printf '%s' "$resp" | grep -qE "\"filename\"[[:space:]]*:[[:space:]]*\"${app}/"; then
            printf '1\n'
        else
            printf '0\n'
        fi
    fi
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

update_app() {
    local app="$1"
    if ! curl -fsS -o /dev/null "https://raw.githubusercontent.com/$REPO/$BRANCH/$app/pyproject.toml"; then
        echo "error: no app '$app' in $REPO (branch: $BRANCH)" >&2
        return 1
    fi
    ensure_uv
    echo "updating $app from github.com/$REPO ($BRANCH) ..."
    uv tool install --reinstall --force "git+https://github.com/$REPO@$BRANCH#subdirectory=$app"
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

# Non-interactive shortcuts:
#   install.sh --update [app]
#   install.sh <app>
if [[ $# -ge 1 ]]; then
    if [[ "$1" == "--update" || "$1" == "update" ]]; then
        if [[ $# -ge 2 ]]; then
            update_app "$2"
            check_path
            exit 0
        fi
        updated=0
        for entry in "${APPS[@]}"; do
            name="${entry%%|*}"
            if is_installed "$name"; then
                commit="$(get_installed_commit "$name")"
                status="$(check_app_update "$name" "$commit" 2>/dev/null || echo "unknown")"
                if [[ "$status" == "1" ]]; then
                    update_app "$name"
                    ((updated += 1))
                elif [[ "$status" == "0" ]]; then
                    echo "$name is up to date."
                else
                    echo "could not check updates for $name; skipping (pass '$name' to force update)."
                fi
            fi
        done
        if [[ "$updated" -eq 0 ]]; then
            echo "No updates applied."
        else
            check_path
        fi
        exit 0
    fi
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
has_update=()
updating=()

for entry in "${APPS[@]}"; do
    name="${entry%%|*}"
    desc="${entry#*|}"
    names+=("$name")
    descs+=("$desc")
    if is_installed "$name"; then
        installed+=(1)
        selected+=(1)
        commit="$(get_installed_commit "$name")"
        upd="$(check_app_update "$name" "$commit" 2>/dev/null || echo "0")"
        if [[ "$upd" == "1" ]]; then
            has_update+=(1)
        else
            has_update+=(0)
        fi
        updating+=(0)
    else
        installed+=(0)
        selected+=(0)
        has_update+=(0)
        updating+=(0)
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
    local box_w=76
    local inner_w=$((box_w - 2))
    local i mark tag row_text pad_len
    local to_install=0 to_update=0 to_remove=0

    for ((i = 0; i < count; i++)); do
        if [[ "${installed[i]}" -eq 0 && "${selected[i]}" -eq 1 ]]; then
            ((to_install += 1))
        elif [[ "${installed[i]}" -eq 1 && "${selected[i]}" -eq 0 ]]; then
            ((to_remove += 1))
        elif [[ "${installed[i]}" -eq 1 && "${updating[i]}" -eq 1 ]]; then
            ((to_update += 1))
        fi
    done

    local border
    border="$(repeat_char '─' "$inner_w")"

    {
        printf '\033[H\033[2J'
        printf '╭%s╮\n' "$border"

        local title="  tui-apps · Select apps to install / update / uninstall"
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
            elif [[ "${installed[i]}" -eq 1 && "${updating[i]}" -eq 1 ]]; then
                tag=' [↑ update]'
            elif [[ "${installed[i]}" -eq 1 && "${has_update[i]}" -eq 1 ]]; then
                tag=' (update available)'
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
        local summary="  Changes: +${to_install} install, ↑${to_update} update, -${to_remove} uninstall"
        pad_len=$((inner_w - ${#summary}))
        ((pad_len < 0)) && pad_len=0
        printf '│%s%s│\n' "$summary" "$(repeat_char ' ' "$pad_len")"

        local hint="  ↑/↓ j/k: move  Space: tick  u: update  a: all  Enter: apply  q: quit"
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
                updating[cursor]=0
            else
                selected[cursor]=1
            fi
            ;;
        u|U)
            if [[ "${installed[cursor]}" -eq 1 ]]; then
                if [[ "${updating[cursor]}" -eq 1 ]]; then
                    updating[cursor]=0
                else
                    selected[cursor]=1
                    updating[cursor]=1
                fi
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
                if [[ "$target" -eq 0 ]]; then
                    updating[i]=0
                fi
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
to_update=()
to_uninstall=()
for ((i = 0; i < count; i++)); do
    if [[ "${installed[i]}" -eq 0 && "${selected[i]}" -eq 1 ]]; then
        to_install+=("${names[i]}")
    elif [[ "${installed[i]}" -eq 1 && "${selected[i]}" -eq 0 ]]; then
        to_uninstall+=("${names[i]}")
    elif [[ "${installed[i]}" -eq 1 && "${updating[i]}" -eq 1 ]]; then
        to_update+=("${names[i]}")
    fi
done

if [[ "${#to_install[@]}" -eq 0 && "${#to_update[@]}" -eq 0 && "${#to_uninstall[@]}" -eq 0 ]]; then
    echo "No changes."
    exit 0
fi

for app in "${to_uninstall[@]}"; do
    uninstall_app "$app"
done

for app in "${to_update[@]}"; do
    update_app "$app"
done

for app in "${to_install[@]}"; do
    install_app "$app"
done

if [[ "${#to_install[@]}" -gt 0 || "${#to_update[@]}" -gt 0 ]]; then
    check_path
fi
