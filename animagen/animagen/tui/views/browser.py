"""Browser view: browse files, preview images/text, generate prompts, edit & generate."""
from __future__ import annotations

import contextlib
import copy
import io
import os
import sys
import threading
from pathlib import Path
from typing import Any

import requests
from textual import events, on
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import (
    Button,
    ContentSwitcher,
    Input,
    Label,
    ListItem,
    ListView,
    Static,
    TextArea,
)

from .. import config
from ..scripts import GEN, PROMPT
from ..widgets.preview import ImagePreview
from .preview_helper import open_external

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}
TEXT_EXTS = {".txt", ".md", ".json", ".yaml", ".yml", ".toml", ".csv", ".log"}
MAX_PREVIEW_BYTES = 200_000
# Cap the number of rows mounted at once: huge directories otherwise block
# the UI thread for minutes before the first frame is drawn.
MAX_LIST_ITEMS = 500


class VimTextArea(TextArea):
    """TextArea with modal Vim-like navigation and editing (NORMAL / INSERT)."""

    class ModeChanged(Message):
        """Posted whenever the editor switches between normal and insert."""

        def __init__(self, mode: str) -> None:
            self.mode = mode
            super().__init__()

    class SaveRequested(Message):
        """Posted on Ctrl+S inside the editor."""

    class QuitRequested(Message):
        """Posted on ``q`` in normal mode."""

    def __init__(self, text: str = "", **kwargs) -> None:
        super().__init__(text, **kwargs)
        self.vim_mode = "normal"
        self._pending_g = False

    def set_mode(self, mode: str) -> None:
        if mode == self.vim_mode:
            return
        self.vim_mode = mode
        self._pending_g = False
        self.set_class(mode == "insert", "-insert")
        self.post_message(self.ModeChanged(mode))

    def _move_cursor_col(self, col: int) -> None:
        row, _ = self.cursor_location
        line_len = len(self.document.get_line(row))
        self.move_cursor((row, max(0, min(col, line_len))))

    async def _on_key(self, event: events.Key) -> None:
        key = event.key
        if key == "ctrl+s":
            event.prevent_default()
            event.stop()
            self.post_message(self.SaveRequested())
            return

        if self.vim_mode == "insert":
            if key == "escape":
                event.prevent_default()
                event.stop()
                self.set_mode("normal")
                return
            await super()._on_key(event)
            return

        # ---------------- NORMAL mode ----------------
        if key == "escape":
            self._pending_g = False
            event.prevent_default()
            event.stop()
            return

        if self._pending_g:
            self._pending_g = False
            if key == "g":
                event.prevent_default()
                event.stop()
                self.move_cursor((0, 0))
                return

        if key == "g":
            self._pending_g = True
            event.prevent_default()
            event.stop()
            return

        # Movement
        if key in ("h", "left"):
            event.prevent_default()
            event.stop()
            self.action_cursor_left()
        elif key in ("j", "down"):
            event.prevent_default()
            event.stop()
            self.action_cursor_down()
        elif key in ("k", "up"):
            event.prevent_default()
            event.stop()
            self.action_cursor_up()
        elif key in ("l", "right"):
            event.prevent_default()
            event.stop()
            self.action_cursor_right()
        elif key == "w":
            event.prevent_default()
            event.stop()
            self.action_cursor_word_right()
        elif key == "b":
            event.prevent_default()
            event.stop()
            self.action_cursor_word_left()
        elif key in ("0", "caret", "home"):
            event.prevent_default()
            event.stop()
            self._move_cursor_col(0)
        elif key in ("dollar_sign", "end"):
            event.prevent_default()
            event.stop()
            row, _ = self.cursor_location
            self._move_cursor_col(len(self.document.get_line(row)))
        elif key == "G":
            event.prevent_default()
            event.stop()
            last_row = max(0, self.document.line_count - 1)
            self.move_cursor((last_row, 0))
        # Mode transitions
        elif key == "i":
            event.prevent_default()
            event.stop()
            self.set_mode("insert")
        elif key == "a":
            event.prevent_default()
            event.stop()
            row, col = self.cursor_location
            line_len = len(self.document.get_line(row))
            if col < line_len:
                self.move_cursor((row, col + 1))
            self.set_mode("insert")
        elif key == "I":
            event.prevent_default()
            event.stop()
            self._move_cursor_col(0)
            self.set_mode("insert")
        elif key == "A":
            event.prevent_default()
            event.stop()
            row, _ = self.cursor_location
            self._move_cursor_col(len(self.document.get_line(row)))
            self.set_mode("insert")
        elif key == "o":
            event.prevent_default()
            event.stop()
            row, _ = self.cursor_location
            line_len = len(self.document.get_line(row))
            self.insert("\n", location=(row, line_len))
            self.move_cursor((row + 1, 0))
            self.set_mode("insert")
        elif key == "O":
            event.prevent_default()
            event.stop()
            row, _ = self.cursor_location
            self.insert("\n", location=(row, 0))
            self.move_cursor((row, 0))
            self.set_mode("insert")
        # Editing helpers
        elif key == "x":
            event.prevent_default()
            event.stop()
            self.action_delete_right()
        elif key == "u":
            event.prevent_default()
            event.stop()
            self.undo()
        elif key == "q":
            event.prevent_default()
            event.stop()
            self.post_message(self.QuitRequested())
        elif key in ("pageup", "pagedown"):
            await super()._on_key(event)
        else:
            # Swallow printable keys in normal mode so they don't type text or
            # trigger global screen bindings like g/p/s/b unexpectedly.
            event.prevent_default()
            event.stop()


class BrowserView(Container):
    """Browse directories, preview images/text, generate prompts, edit & generate."""

    class JobEvent(Message):
        """Event from a single-file prompt or image generation worker."""

        def __init__(self, ev: dict[str, Any]) -> None:
            self.ev = ev
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._dir: str = ""
        self._selected_path: str | None = None
        self._active_image: str | None = None
        self._active_text: str | None = None
        self._busy = False
        self._mode = "browse"
        self._list_entries: list[tuple[str, str]] = []
        self._page = 0

    # ---------------------------------------------------------------- layout

    def compose(self):
        with ContentSwitcher(id="browser-switcher", initial="browser-mode-list"):
            # --- Mode 1: file browser + side-by-side preview ---
            with Vertical(id="browser-mode-list"):
                with Horizontal(classes="run-bar"):
                    yield Label("Directory", classes="field-label")
                    yield Input(placeholder="/path/to/browse", id="browser-path")
                    yield Button("Go", id="browser-go")
                    yield Button("Up", id="browser-up")
                with Horizontal(classes="panes"):
                    with Vertical(classes="pane browser-list-pane"):
                        yield Label("Files", classes="pane-title")
                        yield Label("", id="browser-dir-note", classes="pane-file")
                        yield ListView(id="browser-list")
                        with Horizontal(classes="pager"):
                            yield Button("◀", id="browser-prev",
                                         classes="pager-btn", disabled=True)
                            yield Label("", id="browser-page", classes="pager-label")
                            yield Button("▶", id="browser-next",
                                         classes="pager-btn", disabled=True)
                    with Vertical(classes="pane pane-right pane-wide"):
                        yield Label("Preview", classes="pane-title")
                        yield Label("", id="browser-preview-file", classes="pane-file")
                        with ContentSwitcher(
                            id="browser-preview-switch",
                            initial="browser-preview-empty",
                        ):
                            yield Static(
                                "Select an image or text file to preview",
                                id="browser-preview-empty",
                                classes="browser-empty",
                            )
                            yield ImagePreview(
                                "No image selected",
                                id="browser-preview-img",
                            )
                            yield VerticalScroll(
                                Static("", id="browser-preview-txt", markup=False),
                                id="browser-preview-txt-scroll",
                            )

            # --- Mode 2: opened image detail + Generate prompt button ---
            with Vertical(id="browser-mode-image"):
                with Horizontal(classes="browser-action-bar"):
                    yield Button("Back", id="browser-img-back")
                    yield Button("Open", id="browser-img-open")
                    yield Button(
                        "Generate prompt",
                        id="browser-img-prompt",
                        variant="success",
                    )
                    yield Label("", id="browser-img-status", classes="browser-status")
                with Vertical(classes="pane browser-detail-pane"):
                    yield Label("", id="browser-img-title", classes="pane-title")
                    yield ImagePreview("No image selected", id="browser-img-full")

            # --- Mode 3: Vim-like text editor + Save / Generate buttons ---
            with Vertical(id="browser-mode-editor"):
                with Horizontal(classes="browser-action-bar"):
                    yield Button("Back", id="browser-ed-back")
                    yield Button("Save", id="browser-ed-save", variant="primary")
                    yield Button(
                        "Generate",
                        id="browser-ed-gen",
                        variant="success",
                    )
                    yield Label("NORMAL", id="browser-ed-mode", classes="vim-mode")
                    yield Label("", id="browser-ed-status", classes="browser-status")
                yield Label(
                    "i/a/o: insert · Esc: normal · hjkl/w/b/0/$/gg/G: move · x: del · u: undo · Ctrl+S: save · q: back",
                    classes="pane-file browser-vim-hint",
                )
                with Vertical(classes="pane browser-detail-pane"):
                    yield Label("", id="browser-ed-title", classes="pane-title")
                    yield VimTextArea("", id="browser-editor", language="markdown")

    def on_mount(self) -> None:
        start = self._initial_dir()
        self._populate(start)

    def _initial_dir(self) -> str:
        tcfg = config.load_tui_config()
        gcfg = config.load_gen_config()
        for candidate in (
            tcfg.get("browse_dir"),
            gcfg.get("prompt_dir"),
            gcfg.get("caption_dir"),
            "~",
        ):
            if candidate:
                p = Path(candidate).expanduser()
                if p.is_dir():
                    return str(p.resolve())
        return str(Path.home())

    def current_image(self) -> str | None:
        """Path of the image currently previewed/open (for 'o' binding)."""
        if self._mode == "image":
            return self._active_image
        if self._selected_path and Path(self._selected_path).suffix.lower() in IMAGE_EXTS:
            return self._selected_path
        return None

    # ------------------------------------------------------------ directory

    def _populate(self, raw_path: str) -> None:
        path = Path(raw_path).expanduser().resolve()
        if not path.is_dir():
            self.notify(f"Not a directory: {path}", severity="error")
            return
        self._dir = str(path)
        self.query_one("#browser-path", Input).value = self._dir
        self.query_one("#browser-dir-note", Label).update(path.name or str(path))

        tcfg = config.load_tui_config()
        if tcfg.get("browse_dir") != self._dir:
            tcfg["browse_dir"] = self._dir
            config.save_tui_config(tcfg)

        entries_found: list[tuple[str, str]] = []
        if path.parent != path:
            entries_found.append(("..", ".."))
        try:
            entries = sorted(
                path.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except OSError as e:
            self.notify(f"Cannot read directory: {e}", severity="error")
            return

        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                label = f"{entry.name}/"
            else:
                ext = entry.suffix.lower()
                if ext not in IMAGE_EXTS and ext not in TEXT_EXTS:
                    continue
                label = entry.name
            entries_found.append((str(entry), label))
        self._list_entries = entries_found
        self._page = 0
        self._render_page()
        self._set_mode("browse")

    def _render_page(self) -> None:
        view = self.query_one("#browser-list", ListView)
        view.clear()
        entries = self._list_entries
        total = len(entries)
        pages = max(1, (total + MAX_LIST_ITEMS - 1) // MAX_LIST_ITEMS)
        self._page = max(0, min(self._page, pages - 1))
        start = self._page * MAX_LIST_ITEMS
        end = min(total, start + MAX_LIST_ITEMS)
        items = [ListItem(Label(label), name=name)
                 for name, label in entries[start:end]]
        if items:
            view.extend(items)
        if total > MAX_LIST_ITEMS:
            note = f"showing {start + 1}-{end} of {total} item(s)"
        else:
            note = f"{total} item(s)"
        self.query_one("#browser-dir-note", Label).update(note)
        self.query_one("#browser-page", Label).update(
            f"{self._page + 1}/{pages}" if pages > 1 else "")
        self.query_one("#browser-prev", Button).disabled = self._page == 0
        self.query_one("#browser-next", Button).disabled = self._page >= pages - 1
        if view.children:
            view.index = 0

    def _page_by(self, delta: int) -> None:
        pages = max(1, (len(self._list_entries) + MAX_LIST_ITEMS - 1)
                   // MAX_LIST_ITEMS)
        new_page = max(0, min(self._page + delta, pages - 1))
        if new_page == self._page:
            return
        self._page = new_page
        self._render_page()
        self.query_one("#browser-list", ListView).focus()

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        mapping = {
            "browse": "browser-mode-list",
            "image": "browser-mode-image",
            "editor": "browser-mode-editor",
        }
        self.query_one("#browser-switcher", ContentSwitcher).current = mapping[mode]

    # ------------------------------------------------------------- preview

    def _preview_path(self, name: str) -> None:
        switch = self.query_one("#browser-preview-switch", ContentSwitcher)
        label = self.query_one("#browser-preview-file", Label)
        empty = self.query_one("#browser-preview-empty", Static)

        if not name or name == "..":
            self._selected_path = None
            label.update("Parent directory" if name == ".." else "")
            empty.update("Press Enter to go to parent directory" if name == ".." else "Select a file to preview")
            switch.current = "browser-preview-empty"
            return

        p = Path(name)
        self._selected_path = str(p)
        label.update(p.name)

        if p.is_dir():
            try:
                count = sum(1 for e in p.iterdir() if not e.name.startswith("."))
                empty.update(f"Directory · {count} item(s)\n\nPress Enter to open.")
            except OSError:
                empty.update("Directory (unreadable)")
            switch.current = "browser-preview-empty"
            return

        ext = p.suffix.lower()
        if ext in IMAGE_EXTS:
            switch.current = "browser-preview-img"
            self.query_one("#browser-preview-img", ImagePreview).show(str(p))
            return

        if ext in TEXT_EXTS:
            try:
                raw = p.read_bytes()[:MAX_PREVIEW_BYTES]
                text = raw.decode("utf-8", errors="replace")
            except OSError as e:
                text = f"(could not read file: {e})"
            self.query_one("#browser-preview-txt", Static).update(text or "(empty file)")
            switch.current = "browser-preview-txt-scroll"
            return

        empty.update(f"No preview for {ext or 'file'}")
        switch.current = "browser-preview-empty"

    # ------------------------------------------------------------ open item

    def _open_image_view(self, path: str) -> None:
        self._active_image = path
        self.query_one("#browser-img-title", Label).update(os.path.basename(path))
        self.query_one("#browser-img-status", Label).update("")
        self._set_mode("image")
        preview = self.query_one("#browser-img-full", ImagePreview)
        preview.show(path)
        self.query_one("#browser-img-prompt", Button).focus()

    def _open_editor_view(self, path: str) -> None:
        self._active_text = path
        try:
            content = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            self.notify(f"Could not read {path}: {e}", severity="error")
            return
        self.query_one("#browser-ed-title", Label).update(os.path.basename(path))
        self.query_one("#browser-ed-status", Label).update("")
        editor = self.query_one("#browser-editor", VimTextArea)
        editor.load_text(content)
        editor.vim_mode = "normal"
        editor.remove_class("-insert")
        self.query_one("#browser-ed-mode", Label).update("NORMAL")
        self._set_mode("editor")
        editor.focus()

    def _save_editor_file(self) -> bool:
        if not self._active_text:
            return False
        text = self.query_one("#browser-editor", VimTextArea).text
        try:
            Path(self._active_text).write_text(text, encoding="utf-8")
        except OSError as e:
            self.notify(f"Could not save: {e}", severity="error")
            return False
        self.query_one("#browser-ed-status", Label).update("saved")
        return True

    # ------------------------------------------------------------- events

    @on(ListView.Highlighted, "#browser-list")
    def _highlighted(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        self._preview_path(event.item.name or "")

    @on(ListView.Selected, "#browser-list")
    def _selected(self, event: ListView.Selected) -> None:
        name = event.item.name or ""
        if name == "..":
            self._populate(str(Path(self._dir).parent))
            return
        if not name:
            return
        p = Path(name)
        if p.is_dir():
            self._populate(str(p))
        elif p.suffix.lower() in IMAGE_EXTS:
            self._open_image_view(str(p))
        elif p.suffix.lower() in TEXT_EXTS:
            self._open_editor_view(str(p))

    @on(Button.Pressed, "#browser-go")
    def _go(self) -> None:
        self._populate(self.query_one("#browser-path", Input).value.strip() or "~")

    @on(Input.Submitted, "#browser-path")
    def _path_submitted(self, event: Input.Submitted) -> None:
        self._go()

    @on(Button.Pressed, "#browser-up")
    def _up(self) -> None:
        if self._dir:
            self._populate(str(Path(self._dir).parent))

    @on(Button.Pressed, "#browser-prev")
    def _prev_page(self) -> None:
        self._page_by(-1)

    @on(Button.Pressed, "#browser-next")
    def _next_page(self) -> None:
        self._page_by(1)

    @on(Button.Pressed, "#browser-img-back")
    def _img_back(self) -> None:
        self._set_mode("browse")
        self.query_one("#browser-list", ListView).focus()

    @on(Button.Pressed, "#browser-img-open")
    def _img_open(self) -> None:
        if self._active_image:
            open_external(self, self._active_image)

    @on(Button.Pressed, "#browser-img-prompt")
    def _img_generate_prompt(self) -> None:
        if self._busy or not self._active_image:
            return
        self._busy = True
        self.query_one("#browser-img-prompt", Button).disabled = True
        self.query_one("#browser-img-status", Label).update("starting ...")
        img_path = self._active_image
        cfg = config.load_prompt_config()
        threading.Thread(
            target=self._run_single_prompt,
            args=(img_path, cfg),
            name="animagen-browser-prompt",
            daemon=True,
        ).start()

    @on(Button.Pressed, "#browser-ed-back")
    def _ed_back(self) -> None:
        self._set_mode("browse")
        self.query_one("#browser-list", ListView).focus()

    @on(Button.Pressed, "#browser-ed-save")
    def _ed_save(self) -> None:
        if self._save_editor_file():
            self.notify("File saved", title="Browser")

    @on(Button.Pressed, "#browser-ed-gen")
    def _ed_generate(self) -> None:
        if self._busy or not self._active_text:
            return
        if not self._save_editor_file():
            return
        self._busy = True
        self.query_one("#browser-ed-gen", Button).disabled = True
        self.query_one("#browser-ed-status", Label).update("starting ...")
        txt_path = self._active_text
        cfg = config.load_gen_config()
        threading.Thread(
            target=self._run_single_gen,
            args=(txt_path, cfg),
            name="animagen-browser-gen",
            daemon=True,
        ).start()

    @on(VimTextArea.ModeChanged)
    def _editor_mode_changed(self, event: VimTextArea.ModeChanged) -> None:
        lbl = self.query_one("#browser-ed-mode", Label)
        lbl.update(event.mode.upper())
        lbl.set_class(event.mode == "insert", "-insert")

    @on(VimTextArea.SaveRequested)
    def _editor_save_requested(self) -> None:
        if self._save_editor_file():
            self.notify("File saved", title="Browser")

    @on(VimTextArea.QuitRequested)
    def _editor_quit_requested(self) -> None:
        self._set_mode("browse")
        self.query_one("#browser-list", ListView).focus()

    # ------------------------------------------------------------- workers

    def _emit(self, ev: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            self.post_message(self.JobEvent(ev))

    def _run_single_prompt(self, img_path: str, cfg: dict) -> None:
        old_stdout = sys.stdout
        sys.stdout = io.StringIO()
        try:
            api_url = cfg.get("api_url", "")
            model = cfg.get("model", "")
            skill_dir = os.path.expanduser(cfg.get("skill_dir", ""))
            if not api_url:
                self._emit({"type": "prompt_fail", "error": "API URL not set in Settings"})
                return
            if not os.path.isfile(os.path.join(skill_dir, "SKILL.md")):
                self._emit({
                    "type": "prompt_fail",
                    "error": f"SKILL.md not found at {skill_dir or '(unset)'}",
                })
                return
            self._emit({"type": "prompt_stage", "stage": "checking API"})
            PROMPT.check_server(api_url)
            skill_text = PROMPT.load_skill(skill_dir, cfg.get("skill_refs") or [])
            anima_sys = PROMPT.anima_system_prompt(skill_text)
            max_bytes = int(float(cfg.get("max_image_mb", 25)) * 1_000_000)
            _, prompt = PROMPT.process_image(
                img_path,
                api_url,
                model,
                cfg.get("system_prompt", ""),
                anima_sys,
                max_bytes,
                on_stage=lambda s: self._emit({"type": "prompt_stage", "stage": s}),
            )
            prompt = PROMPT.clean_output(prompt)
            txt_path = os.path.splitext(img_path)[0] + ".txt"
            Path(txt_path).write_text(prompt + "\n", encoding="utf-8")
            issues = PROMPT.advisory_check(skill_dir, txt_path)
            self._emit({
                "type": "prompt_done",
                "txt_path": txt_path,
                "issues": issues,
            })
        except SystemExit as e:
            self._emit({"type": "prompt_fail", "error": str(e.code)})
        except Exception as e:  # noqa: BLE001 - report any failure to UI
            self._emit({"type": "prompt_fail", "error": f"{type(e).__name__}: {e}"})
        finally:
            sys.stdout = old_stdout

    def _run_single_gen(self, txt_path: str, cfg: dict) -> None:
        try:
            wf_path = GEN.resolve_workflow(cfg.get("workflow_path") or None)
            base_wf = GEN.load_workflow(wf_path)
            pos_prompt, settings = GEN.extract(
                txt_path,
                int(cfg.get("steps", 30)),
                float(cfg.get("cfg", 4.0)),
            )
            if not pos_prompt:
                self._emit({"type": "gen_fail", "error": "no POSITIVE block in file"})
                return
            fname = os.path.basename(txt_path)
            caption_dir = os.path.dirname(txt_path)
            comfy_url = (cfg.get("comfy_url") or GEN.DEFAULT_COMFY_URL).rstrip("/")
            wf = copy.deepcopy(base_wf)
            GEN.update_wf(wf, pos_prompt, settings, fname, model=cfg.get("model", ""))
            self._emit({"type": "gen_stage", "stage": "submitting"})
            resp = requests.post(f"{comfy_url}/prompt", json={"prompt": wf}, timeout=30)
            if resp.status_code != 200:
                self._emit({
                    "type": "gen_fail",
                    "error": f"POST failed: {resp.status_code} {resp.text[:200]}",
                })
                return
            prompt_id = (resp.json() or {}).get("prompt_id")
            if not prompt_id:
                self._emit({"type": "gen_fail", "error": "server returned no prompt_id"})
                return
            self._emit({"type": "gen_stage", "stage": "sampling"})
            entry = GEN._poll_history(comfy_url, prompt_id)
            if entry is None:
                self._emit({"type": "gen_fail", "error": "timed out waiting for ComfyUI"})
                return
            self._emit({"type": "gen_stage", "stage": "downloading"})
            out_path = GEN._save_output(comfy_url, entry, caption_dir, fname)
            if not out_path:
                self._emit({"type": "gen_fail", "error": "no image in server output"})
                return
            self._emit({"type": "gen_done", "image": out_path})
        except Exception as e:  # noqa: BLE001 - report any failure to UI
            self._emit({"type": "gen_fail", "error": f"{type(e).__name__}: {e}"})

    @on(JobEvent)
    def _on_job_event(self, message: JobEvent) -> None:
        ev = message.ev
        kind = ev["type"]

        if kind == "prompt_stage":
            self.query_one("#browser-img-status", Label).update(ev["stage"])
        elif kind == "prompt_done":
            self._busy = False
            self.query_one("#browser-img-prompt", Button).disabled = False
            txt_name = os.path.basename(ev["txt_path"])
            self.query_one("#browser-img-status", Label).update(f"wrote {txt_name}")
            self.notify(f"Prompt saved to {txt_name}", title="Browser")
            issues = ev.get("issues")
            if isinstance(issues, str):
                issues = [ln.strip() for ln in issues.splitlines() if ln.strip()]
            if issues:
                self.notify(
                    "\n".join(f"- {issue}" for issue in issues),
                    title=f"Prompt advisory: {txt_name}",
                    severity="warning",
                    markup=False,
                )
        elif kind == "prompt_fail":
            self._busy = False
            self.query_one("#browser-img-prompt", Button).disabled = False
            self.query_one("#browser-img-status", Label).update("failed")
            self.notify(ev["error"], title="Prompt failed", severity="error", markup=False)
        elif kind == "gen_stage":
            self.query_one("#browser-ed-status", Label).update(ev["stage"])
        elif kind == "gen_done":
            self._busy = False
            self.query_one("#browser-ed-gen", Button).disabled = False
            img_name = os.path.basename(ev["image"])
            self.query_one("#browser-ed-status", Label).update(f"wrote {img_name}")
            self.notify(f"Generated {img_name}", title="Browser")
            self._open_image_view(ev["image"])
        elif kind == "gen_fail":
            self._busy = False
            self.query_one("#browser-ed-gen", Button).disabled = False
            self.query_one("#browser-ed-status", Label).update("failed")
            self.notify(ev["error"], title="Generation failed", severity="error", markup=False)
