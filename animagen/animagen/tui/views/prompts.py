"""Prompts view: run anima_prompt over a directory of images."""
from __future__ import annotations

import contextlib
import io
import os
import sys
import threading
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Checkbox, Input, Label, ProgressBar, Static

from .. import config
from ..scripts import PROMPT
from ..widgets import DirectoryPicker
from ..widgets.preview import ImagePreview


class PromptsView(Container):
    """Left pane: the last completed image. Right pane: its prompt text.

    Both panes keep showing the previous result while the next image is
    processed; they switch only when that image's job finishes.
    """

    class PromptEvent(Message):
        """A single event from the prompt-generation worker."""

        def __init__(self, ev: dict[str, Any]) -> None:
            self.ev = ev
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._busy = False
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    # ---------------------------------------------------------------- layout

    def compose(self):
        with Horizontal(classes="run-bar"):
            yield Label("Directory", classes="field-label")
            yield Input(placeholder="/path/to/images", id="prompt-dir")
            yield Button("Browse", id="prompt-browse")
            yield Button("Start", id="prompt-start", variant="success")
            yield Button("Stop", id="prompt-stop", variant="error", disabled=True)
        with Horizontal(classes="options-row"):
            yield Checkbox(
                "Overwrite existing .txt files",
                value=False,
                id="prompt-overwrite",
            )
        with Horizontal(classes="progress-row"):
            yield ProgressBar(total=100, show_eta=False, id="prompt-progress")
            yield Label("idle", id="prompt-status", classes="status")
        with Horizontal(classes="panes"):
            with Vertical(classes="pane pane-wide"):
                yield Label("Image", classes="pane-title")
                yield Label("", id="prompt-file", classes="pane-file")
                yield ImagePreview("No image selected yet", id="prompt-preview")
            with Vertical(classes="pane pane-right pane-text"):
                yield Label("Generated prompt", classes="pane-title")
                yield Label("", id="prompt-txt-file", classes="pane-file")
                yield VerticalScroll(
                    Static("", id="prompt-text", markup=False),
                    id="prompt-text-scroll",
                )

    def on_mount(self) -> None:
        inp = self.query_one("#prompt-dir", Input)
        inp.value = config.load_gen_config().get("prompt_dir") or ""
        self.call_after_refresh(inp.refresh, layout=True)

    # ---------------------------------------------------------------- running

    @property
    def job_running(self) -> bool:
        return self._busy

    def current_image(self) -> str | None:
        """Path of the image shown in the preview (for the 'o' binding)."""
        return self.query_one("#prompt-preview", ImagePreview).current_path

    def toggle_image_focus(self) -> None:
        """Toggle the image pane to full width, hiding the prompt pane."""
        self.query_one(".panes").toggle_class("-img-max")

    @on(Button.Pressed, "#prompt-browse")
    def _browse(self) -> None:
        inp = self.query_one("#prompt-dir", Input)
        current = inp.value.strip() or "~"

        def picked(path: str | None) -> None:
            if path:
                self.query_one("#prompt-dir", Input).value = path
                # Remember the directory right away: it must survive quit and
                # relaunch even when Start is never pressed.
                gcfg = config.load_gen_config()
                gcfg["prompt_dir"] = path
                config.save_gen_config(gcfg)

        self.app.push_screen(
            DirectoryPicker(current, title="Choose image directory"), picked)

    @on(Button.Pressed, "#prompt-start")
    def action_start(self) -> None:
        if self._busy:
            return
        directory = os.path.expanduser(
            self.query_one("#prompt-dir", Input).value.strip())
        if not directory:
            self.notify("Enter an image directory first", severity="warning")
            return
        if not os.path.isdir(directory):
            self.notify(f"Not a directory: {directory}", severity="error")
            return
        # Remember the directory for next time.
        gcfg = config.load_gen_config()
        gcfg["prompt_dir"] = directory
        config.save_gen_config(gcfg)

        overwrite = self.query_one("#prompt-overwrite", Checkbox).value
        self._set_running(True)
        bar = self.query_one("#prompt-progress", ProgressBar)
        bar.update(total=100, progress=0)
        self.query_one("#prompt-status", Label).update("starting ...")
        # Panes intentionally keep the previous image + text until the
        # first 'done' event arrives (feature: switch on completion).
        self._stop_event.clear()
        # Daemon thread: quitting the app never waits on a stuck API call.
        self._thread = threading.Thread(
            target=self._run,
            args=(directory, config.load_prompt_config(), overwrite),
            name="animagen-prompts", daemon=True)
        self._thread.start()

    def _run(self, directory: str, cfg: dict, overwrite: bool = False) -> None:
        """Runs on a daemon thread; posts events back to the app."""

        def emit(ev: dict) -> None:
            # The app may already be shutting down; posting must never crash.
            with contextlib.suppress(Exception):
                self.post_message(self.PromptEvent(ev))

        old_stdout = sys.stdout
        sys.stdout = io.StringIO()  # swallow CLI prints from the prompt script
        try:
            self._run_inner(directory, cfg, emit, overwrite=overwrite)
        except SystemExit as e:
            emit({"type": "fatal", "error": str(e.code)})
        except Exception as e:  # noqa: BLE001 - surface anything to the UI
            emit({"type": "fatal", "error": f"{type(e).__name__}: {e}"})
        finally:
            sys.stdout = old_stdout
            emit({"type": "worker_done"})

    def _run_inner(self, directory: str, cfg: dict, emit,
                   overwrite: bool = False) -> None:
        api_url = cfg.get("api_url", "")
        model = cfg.get("model", "")
        skill_dir = os.path.expanduser(cfg.get("skill_dir", ""))
        if not api_url:
            emit({"type": "fatal",
                  "error": "API URL not set - configure it in Settings"})
            return
        if not os.path.isfile(os.path.join(skill_dir, "SKILL.md")):
            emit({"type": "fatal",
                  "error": f"anima-prompting skill not found at "
                           f"{skill_dir or '(unset)'}/SKILL.md - set the "
                           f"Skill directory in Settings"})
            return
        emit({"type": "stage", "stage": "checking API"})
        ids = PROMPT.check_server(api_url)  # raises on unreachable
        if model and ids and model not in ids:
            emit({"type": "warn",
                  "text": f"model '{model}' not in server list "
                          f"({', '.join(ids[:5])})"})
        skill_text = PROMPT.load_skill(skill_dir, cfg.get("skill_refs") or [])
        anima_sys = PROMPT.anima_system_prompt(skill_text)
        images, collisions = PROMPT.collect_images(directory, overwrite=overwrite)
        if collisions:
            emit({"type": "warn",
                  "text": "stem collision skipped: "
                          + ", ".join(os.path.basename(c) for c in collisions)})
        if not images:
            msg = ("no images found in directory"
                   if overwrite else
                   "no images to process (all done or none found)")
            emit({"type": "warn", "text": msg})
        emit({"type": "scan", "files": [os.path.basename(p) for p in images]})
        max_bytes = int(float(cfg.get("max_image_mb", 25)) * 1_000_000)
        ok = failed = 0
        total = len(images)
        for index, img in enumerate(images, 1):
            if self._stop_event.is_set():
                emit({"type": "finished", "ok": ok, "failed": failed,
                      "skipped": 0, "cancelled": True})
                return
            name = os.path.basename(img)
            emit({"type": "file", "index": index, "total": total,
                  "name": name, "image": img})
            try:
                _, prompt = PROMPT.process_image(
                    img, api_url, model,
                    cfg.get("system_prompt", ""), anima_sys, max_bytes,
                    on_stage=lambda s, _i=index, _n=name: emit(
                        {"type": "stage", "index": _i, "name": _n,
                         "stage": s}))
                prompt = PROMPT.clean_output(prompt)
                txt_path = os.path.splitext(img)[0] + ".txt"
                with open(txt_path, "w", encoding="utf-8") as f:
                    f.write(prompt + "\n")
                issues = PROMPT.advisory_check(skill_dir, txt_path)
                ok += 1
                emit({"type": "done", "index": index, "name": name,
                      "image": img, "txt_path": txt_path,
                      "content": prompt, "issues": issues})
            except Exception as e:  # noqa: BLE001 - per-image isolation
                failed += 1
                emit({"type": "fail", "index": index, "name": name,
                      "error": f"{type(e).__name__}: {e}"})
        emit({"type": "finished", "ok": ok, "failed": failed,
              "skipped": len(collisions), "cancelled": False})

    def _set_running(self, running: bool) -> None:
        self._busy = running
        self.query_one("#prompt-start", Button).disabled = running
        self.query_one("#prompt-stop", Button).disabled = not running
        self.query_one("#prompt-dir", Input).disabled = running
        self.query_one("#prompt-overwrite", Checkbox).disabled = running

    @on(Button.Pressed, "#prompt-stop")
    def action_stop(self) -> None:
        if not self._busy:
            return
        self._stop_event.set()
        self.query_one("#prompt-stop", Button).disabled = True
        self.query_one("#prompt-status", Label).update(
            "stopping - the current image finishes first (this can take a "
            "while) ...")

    # ---------------------------------------------------------------- events

    @on(PromptEvent)
    def _on_event(self, message: PromptEvent) -> None:
        ev = message.ev
        kind = ev["type"]
        bar = self.query_one("#prompt-progress", ProgressBar)
        status = self.query_one("#prompt-status", Label)

        if kind == "scan":
            total = len(ev["files"])
            bar.update(total=max(total, 1), progress=0)
            status.update(f"{total} image(s) to process")
        elif kind == "file":
            # Progress only - the panes keep the previous result until
            # this image's 'done' event arrives.
            bar.update(progress=max(0, ev["index"] - 1))
            status.update(f"{ev['index']}/{ev['total']} · {ev['name']} "
                          f"(processing)")
        elif kind == "stage":
            if "index" in ev:
                status.update(
                    f"{ev['index']} · {ev['name']} · {ev['stage']}")
            else:
                status.update(ev["stage"])
        elif kind == "done":
            bar.update(progress=ev["index"])
            self.query_one("#prompt-file", Label).update(ev["name"])
            self.query_one("#prompt-preview", ImagePreview).show(ev["image"])
            self.query_one("#prompt-text", Static).update(ev["content"])
            self.query_one("#prompt-txt-file", Label).update(
                Path(ev["txt_path"]).name)
            issues = ev.get("issues")
            if isinstance(issues, str):
                # advisory_check returns the checker's raw output: a string
                # with one issue per line. Iterate its lines, not its chars.
                issues = [ln.strip() for ln in issues.splitlines() if ln.strip()]
            if issues:
                self.notify("\n".join(f"- {issue}" for issue in issues),
                            title=f"Prompt advisory: {ev['name']}",
                            severity="warning", markup=False)
        elif kind == "warn":
            self.notify(ev["text"], title="Prompt generation",
                        severity="warning", markup=False)
        elif kind == "fail":
            self.notify(f"{ev['name']}: {ev['error']}",
                        title="Prompt failed", severity="error",
                        markup=False)
        elif kind == "fatal":
            self.notify(ev["error"], title="Prompt error", severity="error",
                        markup=False)
        elif kind == "finished":
            self._set_running(False)
            if ev["cancelled"]:
                status.update("stopped")
            else:
                bar.update(progress=bar.total or 0)
                status.update(
                    f"done: {ev['ok']} prompts written, {ev['failed']} failed")
        elif kind == "worker_done":
            # Safety net: re-enable controls even if 'finished' never arrived
            # (e.g. after a fatal error). Suppressed during app teardown.
            with contextlib.suppress(Exception):
                self._set_running(False)