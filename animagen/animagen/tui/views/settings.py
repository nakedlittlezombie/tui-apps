"""Settings view: generation, prompt, and appearance configuration."""
from __future__ import annotations

import contextlib
from typing import ClassVar

import requests
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Checkbox, Input, Label, Select, TextArea

from .. import config
from ..scripts import GEN, PROMPT
from ..widgets import DirectoryPicker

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


class SettingsSaved(Message):
    """Posted after a successful settings save."""

    def __init__(self, problems: int) -> None:
        self.problems = problems
        super().__init__()


class SettingsView(VerticalScroll):
    """Form-backed settings; values are loaded on mount and saved on demand."""

    BINDINGS: ClassVar[list[Binding]] = [Binding("ctrl+s", "save", "Save")]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._loaded = False
        self._models_url = ""
        self._prompt_models_url = ""

    # ---------------------------------------------------------------- layout

    def compose(self) -> ComposeResult:
        with Vertical(classes="section-box"):
            yield Label("Generation", classes="section-title")
            with Horizontal(classes="field"):
                yield Label("ComfyUI URL", classes="field-label")
                yield Input(placeholder="http://127.0.0.1:8189", id="set-comfy")
                yield Button("Test", id="set-comfy-test")
            with Horizontal(classes="field"):
                yield Label("Workflow file", classes="field-label")
                yield Input(placeholder=".../image_anima_preview.json",
                            id="set-workflow")
                yield Button("Browse", id="set-workflow-browse")
            with Horizontal(classes="field"):
                yield Label("Model", classes="field-label")
                yield Select([], id="set-gen-model", allow_blank=True,
                             prompt="workflow default")
            with Horizontal(classes="field"):
                yield Label("Steps", classes="field-label")
                yield Input(placeholder="30", id="set-steps")
                yield Label("CFG", classes="field-label")
                yield Input(placeholder="4", id="set-cfg")
        with Vertical(classes="section-box"):
            yield Label("Prompt generation", classes="section-title")
            with Horizontal(classes="field"):
                yield Label("API URL", classes="field-label")
                yield Input(placeholder="http://127.0.0.1:1234/v1", id="set-api")
                yield Button("Test", id="set-api-test")
            with Horizontal(classes="field"):
                yield Label("Model", classes="field-label")
                yield Select([], id="set-model", allow_blank=True,
                             prompt="choose a model")
            with Horizontal(classes="field"):
                yield Label("Max image MB", classes="field-label")
                yield Input(placeholder="25", id="set-maxmb")
                yield Label("Skill refs (comma-sep)", classes="field-label")
                yield Input(placeholder="", id="set-refs")
            with Horizontal(classes="field"):
                yield Label("Skill directory", classes="field-label")
                yield Input(placeholder="~/.config/anima-skill", id="set-skilldir")
                yield Button("Browse", id="set-skilldir-browse")
            yield Label("Captioning system prompt", classes="field-label")
            yield TextArea("", id="set-system", language="markdown")
        with Vertical(classes="section-box"):
            yield Label("Appearance", classes="section-title")
            with Horizontal(classes="field"):
                yield Label("Theme", classes="field-label")
                yield Select([(t, t) for t in THEME_CHOICES],
                             id="set-theme", allow_blank=False)
            with Horizontal(classes="field"):
                yield Label("Background", classes="field-label")
                yield Checkbox("Transparent background", value=False,
                               id="set-transparent")
            with Horizontal(classes="field"):
                yield Label("Image viewer", classes="field-label")
                yield Input(placeholder="xdg-open", id="set-viewer")
        with Horizontal(classes="save-bar"):
            yield Button("Save", id="settings-save", variant="success")
            yield Button("Reload", id="settings-reload")
            yield Label("", id="settings-note", classes="status")

    # ---------------------------------------------------------------- loading

    def on_mount(self) -> None:
        self.load_values()
        self._loaded = True

    def load_values(self) -> None:
        gen = config.load_gen_config()
        prompt = config.load_prompt_config()
        tui_cfg = config.load_tui_config()
        theme = tui_cfg.get("theme", "textual-dark")

        self.query_one("#set-comfy", Input).value = gen["comfy_url"]
        self.query_one("#set-workflow", Input).value = gen["workflow_path"]
        gmodel = gen.get("model", "")
        gsel = self.query_one("#set-gen-model", Select)
        gsel.set_options([(gmodel, gmodel)] if gmodel else [])
        gsel.value = gmodel or Select.NULL
        self.query_one("#set-steps", Input).value = str(gen["steps"])
        self.query_one("#set-cfg", Input).value = str(gen["cfg"])
        self.query_one("#set-api", Input).value = prompt.get("api_url", "")
        pmodel = prompt.get("model", "")
        psel = self.query_one("#set-model", Select)
        psel.set_options([(pmodel, pmodel)] if pmodel else [])
        psel.value = pmodel or Select.NULL
        self.query_one("#set-maxmb", Input).value = str(
            prompt.get("max_image_mb", 25))
        refs = prompt.get("skill_refs") or []
        self.query_one("#set-refs", Input).value = ",".join(refs)
        self.query_one("#set-skilldir", Input).value = prompt.get("skill_dir", "")
        self.query_one("#set-system", TextArea).load_text(
            prompt.get("system_prompt", ""))
        self.query_one("#set-theme", Select).value = (
            theme if theme in THEME_CHOICES else "textual-dark")
        self.query_one("#set-transparent", Checkbox).value = bool(
            tui_cfg.get("transparent", False))
        self.query_one("#set-viewer", Input).value = tui_cfg.get(
            "viewer", config.TUI_DEFAULTS["viewer"])
        self.query_one("#settings-note", Label).update("")
        self._fetch_models(self.query_one("#set-comfy", Input).value.strip())
        self._fetch_prompt_models(
            self.query_one("#set-api", Input).value.strip())

    # ------------------------------------------------------ connection test

    @on(Button.Pressed, "#set-comfy-test")
    def _test_comfy(self) -> None:
        url = self.query_one("#set-comfy", Input).value.strip()
        if not url:
            self.notify("Enter a ComfyUI URL first", severity="warning")
            return
        self._test_connection("ComfyUI", url.rstrip("/") + "/system_stats",
                              comfy=True)

    @on(Button.Pressed, "#set-api-test")
    def _test_api(self) -> None:
        url = self.query_one("#set-api", Input).value.strip()
        if not url:
            self.notify("Enter an API URL first", severity="warning")
            return
        self._test_connection("Prompt API", url, comfy=False)

    @work(thread=True, exclusive=True, group="connection-test")
    def _test_connection(self, what: str, target: str, *,
                         comfy: bool) -> None:
        """Probe a server URL on a worker thread; report via one toast."""
        try:
            if comfy:
                resp = requests.get(target, timeout=5)
                resp.raise_for_status()
                info = resp.json().get("system") or {}
                version = info.get("comfyui_version")
                detail = f" (ComfyUI v{version})" if version else ""
                self.notify(f"{what} reachable{detail}",
                            title="Connection test")
            else:
                ids = PROMPT.check_server(target)
                self._prompt_models_url = target
                with contextlib.suppress(Exception):
                    self.app.call_from_thread(
                        self._apply_prompt_model_options, target, ids)
                self.notify(f"{what} reachable - {len(ids)} model(s)",
                            title="Connection test")
        except Exception as e:  # noqa: BLE001 - report any failure
            self.notify(f"{what} unreachable: {type(e).__name__}: {e}",
                        title="Connection test", severity="error")

    # ------------------------------------------------------------- browsing

    @on(Button.Pressed, "#set-workflow-browse")
    def _browse_workflow(self) -> None:
        self._open_picker("#set-workflow", files=True,
                          title="Choose workflow JSON file")

    @on(Button.Pressed, "#set-skilldir-browse")
    def _browse_skilldir(self) -> None:
        self._open_picker("#set-skilldir", title="Choose skill directory")

    def _open_picker(self, input_id: str, *, files: bool = False,
                     title: str = "Choose directory") -> None:
        inp = self.query_one(input_id, Input)
        current = inp.value.strip() or "~"

        def picked(path: str | None) -> None:
            if path:
                self.query_one(input_id, Input).value = path

        self.app.push_screen(
            DirectoryPicker(current, files=files, title=title), picked)

    # --------------------------------------------------------- model choices

    @work(thread=True)
    def _fetch_models(self, url: str) -> None:
        """Populate the model dropdown from ComfyUI's UNETLoader list."""
        self._models_url = url
        names: list[str] = []
        try:
            resp = requests.get(f"{url.rstrip('/')}/object_info/UNETLoader",
                                timeout=5)
            if resp.status_code == 200:
                info = resp.json().get("UNETLoader", {})
                req = info.get("input", {}).get("required", {})
                names = [str(n) for n in (req.get("unet_name") or [[]])[0]]
        except Exception:  # noqa: BLE001 - dropdown is enrichment; keep saved value
            names = []
        self.app.call_from_thread(self._apply_model_options, names)

    def _apply_model_options(self, names: list[str]) -> None:
        sel = self.query_one("#set-gen-model", Select)
        current = sel.value
        opts = [(n, n) for n in names]
        if current is not Select.NULL and str(current) not in names:
            opts.insert(0, (str(current), str(current)))
        sel.set_options(opts)
        if current is not Select.NULL:
            sel.value = current

    @work(thread=True, exclusive=True, group="prompt-models")
    def _fetch_prompt_models(self, url: str) -> None:
        """Populate the prompt model dropdown from the API's model list."""
        url = url.strip()
        self._prompt_models_url = url
        names: list[str] = []
        if url:
            try:
                resp = requests.get(f"{url.rstrip('/')}/models", timeout=5)
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    names = [str(m.get("id", "")) for m in data
                             if isinstance(m, dict) and m.get("id")]
            except Exception:  # noqa: BLE001 - keep current options on failure
                names = []
        with contextlib.suppress(Exception):
            self.app.call_from_thread(
                self._apply_prompt_model_options, url, names)

    def _apply_prompt_model_options(self, url: str, names: list[str]) -> None:
        if url != self._prompt_models_url:
            return
        sel = self.query_one("#set-model", Select)
        current = sel.value
        opts = [(n, n) for n in names]
        if current is not Select.NULL and str(current) not in names:
            opts.insert(0, (str(current), str(current)))
        sel.set_options(opts)
        if current is not Select.NULL:
            sel.value = current

    # ---------------------------------------------------------------- saving

    @on(Button.Pressed, "#settings-save")
    def _save_pressed(self) -> None:
        self.save_settings()

    def action_save(self) -> None:
        self.save_settings()

    def save_settings(self) -> None:
        problems: list[str] = []

        # --- generation ---
        gen = config.load_gen_config()
        gen["comfy_url"] = self.query_one("#set-comfy", Input).value.strip()
        if not gen["comfy_url"].startswith(("http://", "https://")):
            problems.append("ComfyUI URL must start with http(s)://")
        workflow = self.query_one("#set-workflow", Input).value.strip()
        if workflow:
            try:
                GEN.resolve_workflow(workflow)
            except (FileNotFoundError, OSError) as e:
                problems.append(str(e))
        gen["workflow_path"] = workflow or config.GEN_DEFAULTS["workflow_path"]
        try:
            steps = int(self.query_one("#set-steps", Input).value or 30)
            if not 1 <= steps <= 999:
                raise ValueError
            gen["steps"] = steps
        except ValueError:
            problems.append("Steps must be an integer 1-999")
        try:
            cfg_scale = float(self.query_one("#set-cfg", Input).value or 4)
            if not 0 < cfg_scale <= 100:
                raise ValueError
            gen["cfg"] = cfg_scale
        except ValueError:
            problems.append("CFG must be a number between 0 and 100")
        mval = self.query_one("#set-gen-model", Select).value
        gen["model"] = "" if mval is Select.NULL else str(mval)

        # --- prompts ---
        prompt = config.load_prompt_config()
        prompt["api_url"] = self.query_one("#set-api", Input).value.strip()
        if not prompt["api_url"].startswith(("http://", "https://")):
            problems.append("API URL must start with http(s)://")
        pmodel = self.query_one("#set-model", Select).value
        prompt["model"] = "" if pmodel is Select.NULL else str(pmodel)
        try:
            maxmb = float(self.query_one("#set-maxmb", Input).value or 25)
            if maxmb <= 0:
                raise ValueError
            prompt["max_image_mb"] = maxmb
        except ValueError:
            problems.append("Max image MB must be a positive number")
        prompt["skill_refs"] = [
            r.strip() for r in
            self.query_one("#set-refs", Input).value.split(",") if r.strip()]
        prompt["skill_dir"] = self.query_one(
            "#set-skilldir", Input).value.strip()
        prompt["system_prompt"] = self.query_one("#set-system", TextArea).text

        # --- appearance (TUI) ---
        tui_cfg = config.load_tui_config()
        tui_cfg["viewer"] = self.query_one("#set-viewer", Input).value.strip()
        tui_cfg["transparent"] = self.query_one(
            "#set-transparent", Checkbox).value
        config.save_tui_config(tui_cfg)

        # --- apply what parsed ---
        config.save_gen_config(gen)
        config.save_prompt_config(prompt)
        if gen["comfy_url"] != self._models_url:
            self._fetch_models(gen["comfy_url"])
        if prompt["api_url"] != self._prompt_models_url:
            self._fetch_prompt_models(prompt["api_url"])

        note = self.query_one("#settings-note", Label)
        if problems:
            note.update("; ".join(problems))
            self.notify("\n".join(problems), title="Settings problems",
                        severity="error")
        else:
            note.update("saved")
            self.notify("Settings saved", title="Settings")
        self.post_message(SettingsSaved(len(problems)))

    @on(Button.Pressed, "#settings-reload")
    def _reload_pressed(self) -> None:
        self.load_values()
        self.notify("Settings reloaded from disk", title="Settings")

    @on(Select.Changed, "#set-theme")
    def _theme_changed(self, event: Select.Changed) -> None:
        if not self._loaded or event.value is Select.NULL:
            return
        name = str(event.value)
        app = self.app
        if name == app.theme:
            return
        if hasattr(app, "apply_theme"):
            app.apply_theme(name)

    @on(Checkbox.Changed, "#set-transparent")
    def _transparent_changed(self, event: Checkbox.Changed) -> None:
        if not self._loaded:
            return
        app = self.app
        if hasattr(app, "apply_transparent"):
            app.apply_transparent(bool(event.value))