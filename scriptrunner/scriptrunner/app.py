"""ScriptRunner Textual TUI application."""
from __future__ import annotations

import contextlib
import dataclasses
import threading
from pathlib import Path
from typing import ClassVar

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.theme import BUILTIN_THEMES, Theme
from textual.widgets import (
    Button,
    Checkbox,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    RichLog,
    Select,
    Static,
)

from . import config, sync
from .discovery import (
    SUPPORTED_EXTS,
    Requirement,
    ScriptInfo,
    _parse_header,
    check_requirements,
    discover_scripts,
    missing_requirements,
    resolve_scripts_dir,
)
from .runner import run_script_job

THEME_ALIASES = {"one-dark": "atom-one-dark", "tokyo-dark": "tokyo-night"}
THEME_CHOICES = [
    "textual-dark",
    "textual-light",
    "nord",
    "one-dark",
    "atom-one-light",
    "tokyo-dark",
    "gruvbox",
    "dracula",
    "catppuccin-mocha",
    "catppuccin-macchiato",
    "catppuccin-frappe",
    "catppuccin-latte",
    "rose-pine",
    "rose-pine-moon",
    "rose-pine-dawn",
    "monokai",
    "solarized-dark",
    "solarized-light",
    "flexoki",
]


def _alias_theme(source: str, alias: str) -> Theme:
    src = BUILTIN_THEMES[source]
    fields = {
        f.name: getattr(src, f.name)
        for f in dataclasses.fields(src)
        if f.name != "name"
    }
    return Theme(name=alias, **fields)


class SetupDirModal(ModalScreen[str | None]):
    """First-run modal asking the user where to store and download scripts."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, default_dir: str) -> None:
        super().__init__()
        self._default_dir = default_dir

    def compose(self) -> ComposeResult:
        with Vertical(id="setup-modal"):
            yield Label("Welcome to ScriptRunner", id="setup-title")
            yield Static(
                "Choose a folder for your scripts. Default scripts will be "
                "downloaded into this folder.",
                id="setup-subtitle",
            )
            yield Input(value=self._default_dir, id="setup-dir-input")
            with Horizontal(id="setup-buttons"):
                yield Button("Cancel", id="setup-cancel")
                yield Button("Set & Download", id="setup-save", variant="success")

    def on_mount(self) -> None:
        self.query_one("#setup-dir-input", Input).focus()

    def _submit(self) -> None:
        raw = self.query_one("#setup-dir-input", Input).value.strip()
        if not raw:
            self.notify("Enter a scripts directory path", severity="warning")
            return
        self.dismiss(str(Path(raw).expanduser().resolve()))

    @on(Button.Pressed, "#setup-save")
    def _save(self) -> None:
        self._submit()

    @on(Input.Submitted, "#setup-dir-input")
    def _submitted(self) -> None:
        self._submit()

    @on(Button.Pressed, "#setup-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MoveScriptsModal(ModalScreen[str]):
    """Prompt whether to move existing scripts when changing the scripts folder."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, old_dir: Path, new_dir: Path) -> None:
        super().__init__()
        self._old_dir = old_dir
        self._new_dir = new_dir

    def compose(self) -> ComposeResult:
        with Vertical(id="move-modal"):
            yield Label("Scripts folder changed", id="move-title")
            yield Static(
                f"Do you want to move existing scripts?\n\n"
                f"From: {self._old_dir}\n"
                f"To:   {self._new_dir}",
                id="move-body",
                markup=False,
            )
            with Horizontal(id="move-buttons"):
                yield Button("Cancel", id="move-cancel")
                yield Button("Keep in old", id="move-keep")
                yield Button("Move scripts", id="move-yes", variant="success")

    @on(Button.Pressed, "#move-yes")
    def _move(self) -> None:
        self.dismiss("move")

    @on(Button.Pressed, "#move-keep")
    def _keep(self) -> None:
        self.dismiss("keep")

    @on(Button.Pressed, "#move-cancel")
    def _cancel(self) -> None:
        self.dismiss("cancel")

    def action_cancel(self) -> None:
        self.dismiss("cancel")


class SettingsModal(ModalScreen[dict[str, str] | None]):
    """Settings modal for scripts directory, GitHub sync, theme, and transparency."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(
        self,
        current_dir: str,
        current_theme: str,
        transparent: bool,
        github_repo: str = "",
        github_token: str = "",
    ) -> None:
        super().__init__()
        self._current_dir = current_dir
        self._current_theme = current_theme if current_theme in THEME_CHOICES else "textual-dark"
        self._transparent = transparent
        self._github_repo = github_repo
        self._github_token = github_token
        self._loaded = False

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-modal"):
            yield Label("Settings", id="settings-title")
            with VerticalScroll(id="settings-fields"):
                yield Label("Scripts folder", classes="modal-label")
                yield Input(value=self._current_dir, id="settings-dir-input")
                yield Label("GitHub repository (owner/repo)", classes="modal-label")
                yield Input(
                    value=self._github_repo,
                    placeholder="owner/repo",
                    id="settings-github-repo",
                )
                yield Label("GitHub token (optional for public repos)", classes="modal-label")
                yield Input(
                    value=self._github_token,
                    placeholder="ghp_...",
                    password=True,
                    id="settings-github-token",
                )
                yield Label("Theme", classes="modal-label")
                yield Select(
                    [(t, t) for t in THEME_CHOICES],
                    value=self._current_theme,
                    id="settings-theme",
                    allow_blank=False,
                )
                yield Checkbox(
                    "Transparent background",
                    value=self._transparent,
                    id="settings-transparent",
                )
            with Horizontal(id="settings-buttons"):
                yield Button("Cancel", id="settings-cancel")
                yield Button("Save", id="settings-save", variant="success")

    def on_mount(self) -> None:
        self._loaded = True
        self.query_one("#settings-dir-input", Input).focus()

    @on(Select.Changed, "#settings-theme")
    def _theme_changed(self, event: Select.Changed) -> None:
        if not self._loaded or event.value is Select.NULL:
            return
        name = str(event.value)
        if name != self.app.theme and hasattr(self.app, "apply_theme"):
            self.app.apply_theme(name)

    @on(Checkbox.Changed, "#settings-transparent")
    def _transparent_changed(self, event: Checkbox.Changed) -> None:
        if not self._loaded:
            return
        if hasattr(self.app, "apply_transparent"):
            self.app.apply_transparent(bool(event.value))

    def _submit(self) -> None:
        raw = self.query_one("#settings-dir-input", Input).value.strip()
        if not raw:
            self.notify("Enter a scripts directory path", severity="warning")
            return
        raw_repo = self.query_one("#settings-github-repo", Input).value.strip()
        try:
            normalized_repo = sync.normalize_repo(raw_repo)
        except ValueError as e:
            self.notify(str(e), severity="warning")
            return
        token = self.query_one("#settings-github-token", Input).value.strip()
        self.dismiss({
            "scripts_dir": str(Path(raw).expanduser().resolve()),
            "github_repo": normalized_repo,
            "github_token": token,
        })

    @on(Button.Pressed, "#settings-save")
    def _save(self) -> None:
        self._submit()

    @on(Input.Submitted, "#settings-dir-input")
    def _submitted(self) -> None:
        self._submit()

    @on(Input.Submitted, "#settings-github-repo")
    def _repo_submitted(self) -> None:
        self._submit()

    @on(Input.Submitted, "#settings-github-token")
    def _token_submitted(self) -> None:
        self._submit()

    @on(Button.Pressed, "#settings-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ScriptFilePickerModal(ModalScreen[Path | None]):
    """Browse the filesystem to pick a ``.sh`` or ``.py`` script."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, start_dir: str = "~") -> None:
        super().__init__()
        self._start_dir = start_dir

    def compose(self) -> ComposeResult:
        with Vertical(id="fp-modal"):
            yield Label("Choose a script (.sh or .py)", id="fp-title")
            with Horizontal(id="fp-path-row"):
                yield Input(value=str(Path(self._start_dir).expanduser().resolve()), id="fp-path")
                yield Button("Go", id="fp-go")
            yield ListView(id="fp-list")
            with Horizontal(id="fp-buttons"):
                yield Button("Cancel", id="fp-cancel")
                yield Button("Select", id="fp-select", variant="success")

    def on_mount(self) -> None:
        self._populate(self.query_one("#fp-path", Input).value)
        listing = self.query_one("#fp-list", ListView)
        (listing if listing.children else self.query_one("#fp-path", Input)).focus()

    def _populate(self, raw_path: str) -> None:
        path = Path(raw_path.strip() or "~").expanduser().resolve()
        if not path.is_dir():
            self.notify(f"Not a directory: {path}", severity="error")
            return
        self.query_one("#fp-path", Input).value = str(path)
        view = self.query_one("#fp-list", ListView)
        view.clear()
        if path.parent != path:
            view.append(ListItem(Label(".."), name=".."))
        try:
            entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as e:
            self.notify(f"Cannot read directory: {e}", severity="error")
            return
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                view.append(ListItem(Label(f"{entry.name}/"), name=str(entry)))
            elif entry.suffix.lower() in SUPPORTED_EXTS:
                view.append(ListItem(Label(entry.name), name=str(entry)))
        if view.children:
            view.index = 0

    def _choose_current(self) -> None:
        val = self.query_one("#fp-path", Input).value.strip()
        if not val:
            return
        p = Path(val).expanduser().resolve()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            self.dismiss(p)
            return
        self.notify("Select a .sh or .py script file", severity="warning")

    @on(ListView.Selected, "#fp-list")
    def _selected(self, event: ListView.Selected) -> None:
        name = event.item.name or ""
        current = Path(self.query_one("#fp-path", Input).value.strip() or "~").expanduser()
        if name == "..":
            self._populate(str(current.parent))
            return
        if not name:
            return
        p = Path(name)
        if p.is_dir():
            self._populate(str(p))
        elif p.suffix.lower() in SUPPORTED_EXTS:
            self.dismiss(p)

    @on(ListView.Highlighted, "#fp-list")
    def _highlighted(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        name = event.item.name or ""
        if name and name != ".." and Path(name).is_file():
            self.query_one("#fp-path", Input).value = name

    @on(Button.Pressed, "#fp-go")
    def _go(self) -> None:
        self._populate(self.query_one("#fp-path", Input).value)

    @on(Input.Submitted, "#fp-path")
    def _submitted(self) -> None:
        p = Path(self.query_one("#fp-path", Input).value.strip() or "~").expanduser()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            self.dismiss(p)
        else:
            self._populate(str(p))

    @on(Button.Pressed, "#fp-select")
    def _select(self) -> None:
        self._choose_current()

    @on(Button.Pressed, "#fp-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class InstallScriptModal(ModalScreen[dict[str, str] | None]):
    """Prompt for script name, description, requirements, and filename."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, source_path: Path) -> None:
        super().__init__()
        self._source = source_path
        self._meta = _parse_header(source_path)

    def compose(self) -> ComposeResult:
        default_name = (
            self._meta.get("name")
            or self._source.stem.replace("_", " ").replace("-", " ").title()
        )
        default_desc = self._meta.get("description", "")
        default_reqs = self._meta.get("requires", "")
        default_runner = SUPPORTED_EXTS.get(self._source.suffix.lower(), "bash")

        with Vertical(id="install-modal"):
            yield Label(f"Install script: {self._source.name}", id="install-title")
            with VerticalScroll(id="install-fields"):
                yield Label("Name", classes="modal-label")
                yield Input(value=default_name, id="install-name")
                yield Label("Description", classes="modal-label")
                yield Input(
                    value=default_desc,
                    placeholder="Short description shown in ScriptRunner",
                    id="install-desc",
                )
                yield Label(
                    "Requirements (comma-separated, e.g. jq, pip:requests)",
                    classes="modal-label",
                )
                yield Input(
                    value=default_reqs,
                    placeholder="Leave blank if none",
                    id="install-reqs",
                )
                yield Label("Runner", classes="modal-label")
                yield Select(
                    [("bash (.sh)", "bash"), ("python (.py)", "python")],
                    value=default_runner,
                    id="install-runner",
                    allow_blank=False,
                )
                yield Label("Filename (saved in its own folder)", classes="modal-label")
                yield Input(value=self._source.name, id="install-filename")
            with Horizontal(id="install-buttons"):
                yield Button("Cancel", id="install-cancel")
                yield Button("Install", id="install-save", variant="success")

    def on_mount(self) -> None:
        self.query_one("#install-name", Input).focus()

    def _submit(self) -> None:
        name = self.query_one("#install-name", Input).value.strip()
        desc = self.query_one("#install-desc", Input).value.strip()
        reqs = self.query_one("#install-reqs", Input).value.strip()
        runner = str(self.query_one("#install-runner", Select).value)
        filename = self.query_one("#install-filename", Input).value.strip()
        if not name:
            self.notify("Enter a script name", severity="warning")
            return
        if not filename:
            self.notify("Enter a filename", severity="warning")
            return
        expected_ext = ".sh" if runner == "bash" else ".py"
        if Path(filename).suffix.lower() not in SUPPORTED_EXTS:
            filename = f"{filename}{expected_ext}"
        self.dismiss({
            "name": name,
            "description": desc,
            "requires": reqs,
            "filename": filename,
        })

    @on(Button.Pressed, "#install-save")
    def _save(self) -> None:
        self._submit()

    @on(Button.Pressed, "#install-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmInstallModal(ModalScreen[bool]):
    """Prompt the user before installing missing script requirements."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", priority=True),
    ]

    def __init__(self, script: ScriptInfo, missing: list[Requirement]) -> None:
        super().__init__()
        self._script = script
        self._missing = missing

    def compose(self) -> ComposeResult:
        with Vertical(id="req-modal"):
            yield Label(
                f"Missing requirements for {self._script.name}",
                id="req-title",
            )
            yield Static(
                "The following requirements are not installed:",
                id="req-subtitle",
            )
            with VerticalScroll(id="req-list"):
                for req in self._missing:
                    cmd_txt = (
                        " ".join(req.install_cmd)
                        if req.install_cmd
                        else "(no supported installer found)"
                    )
                    yield Static(
                        f"• {req.raw}\n  → {cmd_txt}",
                        classes="req-item",
                        markup=False,
                    )
            with Horizontal(id="req-buttons"):
                yield Button("Cancel", id="req-cancel")
                yield Button("Install & Run", id="req-install", variant="success")

    @on(Button.Pressed, "#req-install")
    def _install(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#req-cancel")
    def _cancel(self) -> None:
        self.dismiss(False)

    def action_cancel(self) -> None:
        self.dismiss(False)


class ScriptCard(Horizontal):
    """Row card showing a script's metadata and its Run button."""

    class RunRequested(Message):
        """Posted when the card's Run button is pressed."""

        def __init__(self, script: ScriptInfo) -> None:
            self.script = script
            super().__init__()

    def __init__(self, script: ScriptInfo, **kwargs) -> None:
        super().__init__(classes="script-card", **kwargs)
        self.script = script

    def compose(self) -> ComposeResult:
        reqs = check_requirements(self.script)
        missing = [r for r in reqs if not r.installed]
        if not reqs:
            req_note = "no extra requirements"
        elif missing:
            req_note = f"missing: {', '.join(r.raw for r in missing)}"
        else:
            req_note = f"requires: {', '.join(r.raw for r in reqs)} ✓"

        with Vertical(classes="script-meta"):
            yield Label(
                f"{self.script.name}  [{self.script.runner}]",
                classes="script-title",
                markup=False,
            )
            yield Static(
                self.script.description,
                classes="script-desc",
                markup=False,
            )
            yield Label(
                req_note,
                classes="script-reqs -missing" if missing else "script-reqs",
                markup=False,
            )
        yield Button("Run", classes="script-run", variant="success")

    @on(Button.Pressed, ".script-run")
    def _pressed(self) -> None:
        self.post_message(self.RunRequested(self.script))


class OutputLine(Message):
    """A single line streamed from the running script worker."""

    def __init__(self, line: str) -> None:
        self.line = line
        super().__init__()


class JobFinished(Message):
    """Posted when the running script worker exits."""

    def __init__(self, name: str, returncode: int) -> None:
        self.name = name
        self.returncode = returncode
        super().__init__()


class SyncFinished(Message):
    """Posted when initial script download completes."""

    def __init__(self, target_dir: Path, count: int, source: str) -> None:
        self.target_dir = target_dir
        self.count = count
        self.source = source
        super().__init__()


class RepoSyncFinished(Message):
    """Posted when GitHub repository sync completes."""

    def __init__(self, target_dir: Path, count: int, repo: str, error: str = "") -> None:
        self.target_dir = target_dir
        self.count = count
        self.repo = repo
        self.error = error
        super().__init__()


class ScriptRunnerApp(App):
    """Browse scripts in a configured folder, install reqs, and run them."""

    CSS_PATH = "styles/main.tcss"
    TITLE = "ScriptRunner"
    SUB_TITLE = "Bash & Python scripts"

    BINDINGS: ClassVar[list[Binding]] = [
        ("i", "install_script", "Install"),
        ("r", "scan_scripts", "Scan"),
        ("s", "open_settings", "Settings"),
        ("c", "clear_output", "Clear"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, scripts_dir: Path | None = None) -> None:
        super().__init__()
        self._explicit_dir = scripts_dir is not None
        if scripts_dir is not None:
            self._scripts_dir = scripts_dir.expanduser().resolve()
            self._needs_setup = False
        else:
            saved = (config.load_config().get("scripts_dir") or "").strip()
            if saved:
                self._scripts_dir = Path(saved).expanduser().resolve()
                self._needs_setup = False
            else:
                self._scripts_dir = resolve_scripts_dir()
                self._needs_setup = True
        self._scripts: list[ScriptInfo] = []
        self._busy = False
        self._syncing = False
        self._stop_event = threading.Event()

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="body"):
            with Vertical(id="scripts-pane", classes="pane"):
                with Horizontal(id="scripts-header"):
                    yield Label("Scripts", classes="pane-title")
                    yield Button("Install", id="btn-install", variant="success")
                    yield Button("Settings", id="btn-settings")
                with Horizontal(id="scripts-toolbar"):
                    yield Button("Scan", id="btn-scan")
                    yield Button("Sync", id="btn-sync")
                    yield Button("Download", id="btn-download")
                yield Label(str(self._scripts_dir), id="scripts-dir", classes="pane-sub")
                yield VerticalScroll(id="scripts-list")
            with Vertical(id="output-pane", classes="pane"):
                with Horizontal(id="output-header"):
                    yield Label("Output", classes="pane-title")
                    yield Label("idle", id="run-status")
                    yield Button("Stop", id="btn-stop", variant="error", disabled=True)
                    yield Button("Clear", id="btn-clear")
                yield RichLog(id="output-log", wrap=True, highlight=False, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        for alias, source in THEME_ALIASES.items():
            if alias not in BUILTIN_THEMES:
                self.register_theme(_alias_theme(source, alias))
        cfg = config.load_config()
        wanted = cfg.get("theme", "textual-dark")
        if wanted not in self.available_themes:
            wanted = "textual-dark"
        self.theme = wanted
        self._set_transparent_state(bool(cfg.get("transparent", False)))

        if self._needs_setup:
            self._prompt_first_run()
        else:
            self._load_scripts()

    def _set_transparent_state(self, enabled: bool) -> None:
        self.ansi_color = enabled
        self.set_class(enabled, "-transparent-bg")

    def apply_theme(self, name: str) -> None:
        """Apply *name* immediately and persist it."""
        if name not in self.available_themes:
            return
        self.theme = name
        cfg = config.load_config()
        cfg["theme"] = name
        config.save_config(cfg)

    def apply_transparent(self, enabled: bool) -> None:
        """Toggle transparent background over the active theme and persist it."""
        self._set_transparent_state(enabled)
        cfg = config.load_config()
        cfg["transparent"] = bool(enabled)
        config.save_config(cfg)

    def _set_syncing(self, syncing: bool) -> None:
        self._syncing = syncing
        self.query_one("#btn-sync", Button).disabled = syncing
        self.query_one("#btn-download", Button).disabled = syncing

    def _start_initial_download(self, target: Path) -> None:
        if self._syncing:
            self.notify("A sync or download is already running", severity="warning")
            return
        token = str(config.load_config().get("github_token", "") or "")
        self._set_syncing(True)
        self.query_one("#run-status", Label).update("downloading scripts ...")
        self.query_one("#output-log", RichLog).write(
            f"Downloading default scripts from {sync.DEFAULT_REPO} to {target} ..."
        )
        threading.Thread(
            target=self._download_worker,
            args=(target, token),
            name="scriptrunner-download",
            daemon=True,
        ).start()

    def _prompt_first_run(self) -> None:
        default_dir = str(config.DEFAULT_SCRIPTS_DIR)

        def after_setup(chosen: str | None) -> None:
            if not chosen:
                self._load_scripts()
                return
            target = Path(chosen).expanduser().resolve()
            self._save_scripts_dir(target)
            self._scripts_dir = target
            self._needs_setup = False
            self.query_one("#scripts-dir", Label).update(str(target))
            self._start_initial_download(target)

        self.push_screen(SetupDirModal(default_dir), after_setup)

    def _download_worker(self, target: Path, token: str = "") -> None:
        count, source = sync.download_scripts(target, token=token)
        with contextlib.suppress(Exception):
            self.post_message(SyncFinished(target, count, source))

    def _repo_sync_worker(self, target: Path, repo: str, token: str) -> None:
        count, normalized, err = sync.sync_github_repo(target, repo, token)
        with contextlib.suppress(Exception):
            self.post_message(RepoSyncFinished(target, count, normalized, err))

    @on(SyncFinished)
    def _on_sync_finished(self, event: SyncFinished) -> None:
        self._set_syncing(False)
        log = self.query_one("#output-log", RichLog)
        if event.count > 0:
            log.write(f"Downloaded {event.count} file(s) from {event.source}.")
            self.notify(
                f"Saved {event.count} script file(s) to {event.target_dir}",
                title="Download complete",
            )
        else:
            log.write("No default scripts were downloaded (folder may already be populated).")
        self.query_one("#run-status", Label).update("idle")
        self._load_scripts()

    @on(RepoSyncFinished)
    def _on_repo_sync_finished(self, event: RepoSyncFinished) -> None:
        self._set_syncing(False)
        log = self.query_one("#output-log", RichLog)
        if event.error:
            log.write(f"[sync error] {event.error}")
            self.notify(event.error, title="Sync failed", severity="error")
        else:
            log.write(f"Synced {event.count} file(s) from {event.repo} to {event.target_dir}.")
            self.notify(
                f"Synced {event.count} file(s) from {event.repo}",
                title="Sync complete",
            )
        self.query_one("#run-status", Label).update("idle")
        self._load_scripts()

    def _save_scripts_dir(self, path: Path) -> None:
        if self._explicit_dir:
            return
        cfg = config.load_config()
        cfg["scripts_dir"] = str(path)
        config.save_config(cfg)

    def _load_scripts(self) -> None:
        self._scripts = discover_scripts(self._scripts_dir)
        container = self.query_one("#scripts-list", VerticalScroll)
        container.remove_children()
        self.query_one("#scripts-dir", Label).update(str(self._scripts_dir))
        if not self._scripts:
            container.mount(
                Static(
                    f"No .sh or .py scripts found in:\n{self._scripts_dir}\n\n"
                    "Add scripts there and press Scan.",
                    id="empty-scripts",
                    markup=False,
                )
            )
            return
        for script in self._scripts:
            container.mount(ScriptCard(script))

    def _set_running(self, running: bool, status: str = "") -> None:
        self._busy = running
        self.query_one("#btn-stop", Button).disabled = not running
        for btn in self.query("Button.script-run"):
            btn.disabled = running
        if status:
            self.query_one("#run-status", Label).update(status)

    def _start_script(self, script: ScriptInfo, reqs: list[Requirement]) -> None:
        self._stop_event.clear()
        log = self.query_one("#output-log", RichLog)
        rel = f"{script.path.parent.name}/{script.path.name}" if script.path.parent != self._scripts_dir else script.path.name
        log.write(f"=== {script.name} ({rel}) ===")
        self._set_running(True, f"running: {script.name}")

        def worker() -> None:
            def emit_line(line: str) -> None:
                with contextlib.suppress(Exception):
                    self.post_message(OutputLine(line))

            try:
                rc = run_script_job(script, reqs, emit_line, self._stop_event)
            except Exception as e:  # noqa: BLE001 - surface any error to output log
                emit_line(f"[error] {type(e).__name__}: {e}")
                rc = 1
            with contextlib.suppress(Exception):
                self.post_message(JobFinished(script.name, rc))

        threading.Thread(
            target=worker,
            name="scriptrunner-job",
            daemon=True,
        ).start()

    @on(ScriptCard.RunRequested)
    def _on_run_requested(self, event: ScriptCard.RunRequested) -> None:
        if self._busy:
            self.notify("A script is already running", severity="warning")
            return
        script = event.script
        missing = missing_requirements(script)
        if not missing:
            self._start_script(script, [])
            return

        def after_modal(confirmed: bool | None) -> None:
            if confirmed:
                self._start_script(script, missing)

        self.push_screen(ConfirmInstallModal(script, missing), after_modal)

    @on(OutputLine)
    def _on_output_line(self, event: OutputLine) -> None:
        self.query_one("#output-log", RichLog).write(event.line)

    @on(JobFinished)
    def _on_job_finished(self, event: JobFinished) -> None:
        status = f"done: {event.name} (exit {event.returncode})"
        self._set_running(False, status)
        self._load_scripts()
        if event.returncode == 0:
            self.notify(f"{event.name} finished", title="ScriptRunner")
        elif event.returncode == 130:
            self.notify(f"{event.name} stopped", title="ScriptRunner", severity="warning")
        else:
            self.notify(
                f"{event.name} exited with code {event.returncode}",
                title="ScriptRunner",
                severity="error",
            )

    @on(Button.Pressed, "#btn-stop")
    def _stop_pressed(self) -> None:
        if self._busy:
            self._stop_event.set()
            self.query_one("#run-status", Label).update("stopping ...")
            self.query_one("#btn-stop", Button).disabled = True

    @on(Button.Pressed, "#btn-clear")
    def _clear_pressed(self) -> None:
        self.action_clear_output()

    @on(Button.Pressed, "#btn-install")
    def _install_pressed(self) -> None:
        self.action_install_script()

    @on(Button.Pressed, "#btn-scan")
    def _scan_pressed(self) -> None:
        self.action_scan_scripts()

    @on(Button.Pressed, "#btn-sync")
    def _sync_pressed(self) -> None:
        self.action_sync_repo()

    @on(Button.Pressed, "#btn-download")
    def _download_pressed(self) -> None:
        self.action_download_initial()

    @on(Button.Pressed, "#btn-settings")
    def _settings_pressed(self) -> None:
        self.action_open_settings()

    def action_sync_repo(self) -> None:
        if self._busy or self._syncing:
            self.notify("Wait for the current task to finish", severity="warning")
            return
        cfg = config.load_config()
        repo = str(cfg.get("github_repo", "") or "").strip()
        token = str(cfg.get("github_token", "") or "").strip()
        if not repo:
            self.notify(
                "Set a GitHub repository in Settings first",
                title="Sync",
                severity="warning",
            )
            self.action_open_settings()
            return
        self._set_syncing(True)
        self.query_one("#run-status", Label).update(f"syncing {repo} ...")
        self.query_one("#output-log", RichLog).write(
            f"Syncing scripts from {repo} to {self._scripts_dir} ..."
        )
        threading.Thread(
            target=self._repo_sync_worker,
            args=(self._scripts_dir, repo, token),
            name="scriptrunner-repo-sync",
            daemon=True,
        ).start()

    def action_download_initial(self) -> None:
        if self._busy or self._syncing:
            self.notify("Wait for the current task to finish", severity="warning")
            return
        self._start_initial_download(self._scripts_dir)

    def action_install_script(self) -> None:
        if self._busy:
            self.notify("Wait for the current script to finish", severity="warning")
            return

        def after_pick(picked: Path | None) -> None:
            if picked is None:
                return

            def after_meta(meta: dict[str, str] | None) -> None:
                if meta is None:
                    return
                try:
                    dest = sync.install_local_script(
                        picked,
                        self._scripts_dir,
                        filename=meta["filename"],
                        name=meta["name"],
                        description=meta["description"],
                        requires=meta["requires"],
                    )
                except OSError as e:
                    self.notify(f"Install failed: {e}", severity="error")
                    return
                self._load_scripts()
                self.notify(
                    f"Installed {dest.parent.name}/{dest.name}",
                    title="ScriptRunner",
                )

            self.push_screen(InstallScriptModal(picked), after_meta)

        self.push_screen(ScriptFilePickerModal("~"), after_pick)

    def action_clear_output(self) -> None:
        self.query_one("#output-log", RichLog).clear()
        if not self._busy:
            self.query_one("#run-status", Label).update("idle")

    def action_scan_scripts(self) -> None:
        if self._busy:
            return
        self._load_scripts()
        self.notify(
            f"Found {len(self._scripts)} script(s)",
            title="Scan complete",
        )

    def action_open_settings(self) -> None:
        if self._busy:
            self.notify("Wait for the current script to finish", severity="warning")
            return
        old_dir = self._scripts_dir

        def after_settings(result: dict[str, str] | None) -> None:
            if not result:
                return
            cfg_now = config.load_config()
            cfg_now["github_repo"] = result["github_repo"]
            cfg_now["github_token"] = result["github_token"]
            config.save_config(cfg_now)

            new_dir = Path(result["scripts_dir"]).expanduser().resolve()
            if new_dir == old_dir:
                self.notify("Settings saved", title="Settings")
                return

            def after_move_choice(choice: str | None) -> None:
                if choice not in ("move", "keep"):
                    return
                if choice == "move":
                    try:
                        moved, skipped = sync.move_scripts(old_dir, new_dir)
                    except OSError as e:
                        self.notify(f"Move failed: {e}", severity="error")
                        return
                    self.notify(
                        f"Moved {moved} item(s)"
                        + (f", skipped {skipped}" if skipped else ""),
                        title="Settings",
                    )
                else:
                    new_dir.mkdir(parents=True, exist_ok=True)
                    self.notify("Scripts folder updated", title="Settings")
                self._save_scripts_dir(new_dir)
                self._scripts_dir = new_dir
                self._needs_setup = False
                self._load_scripts()

            self.push_screen(MoveScriptsModal(old_dir, new_dir), after_move_choice)

        cfg = config.load_config()
        self.push_screen(
            SettingsModal(
                str(old_dir),
                str(cfg.get("theme", self.theme)),
                bool(cfg.get("transparent", False)),
                str(cfg.get("github_repo", "") or ""),
                str(cfg.get("github_token", "") or ""),
            ),
            after_settings,
        )
