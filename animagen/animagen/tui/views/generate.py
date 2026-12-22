"""Generate view: run gen_all_images over a caption directory."""
from __future__ import annotations

import contextlib
import os
import threading
from typing import Any

from textual import on
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Checkbox, Input, Label, ProgressBar, Static

from .. import config
from ..scripts import GEN
from ..widgets import DirectoryPicker
from ..widgets.preview import ImagePreview


class GenerateView(Container):
    """Left pane: the prompt being generated. Right pane: the last image."""

    class GenEvent(Message):
        """A single event from the generation worker."""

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
            yield Input(placeholder="/path/to/captions", id="gen-dir")
            yield Button("Browse", id="gen-browse")
            yield Button("Start", id="gen-start", variant="success")
            yield Button("Stop", id="gen-stop", variant="error", disabled=True)
        with Horizontal(classes="options-row"):
            yield Checkbox(
                "Overwrite existing images",
                value=False,
                id="gen-overwrite",
            )
        with Horizontal(classes="progress-row"):
            yield ProgressBar(total=100, show_eta=False, id="gen-progress")
            yield Label("idle", id="gen-status", classes="status")
        with Horizontal(classes="panes"):
            with Vertical(classes="pane pane-text"):
                yield Label("Prompt", classes="pane-title")
                yield Label("", id="gen-file", classes="pane-file")
                yield VerticalScroll(
                    Static("", id="gen-prompt-text", markup=False),
                    id="gen-prompt-scroll",
                )
            with Vertical(classes="pane pane-right pane-wide"):
                yield Label("Image", classes="pane-title")
                yield Label("", id="gen-image-file", classes="pane-file")
                yield ImagePreview("No image generated yet", id="gen-preview")

    def on_mount(self) -> None:
        inp = self.query_one("#gen-dir", Input)
        inp.value = config.load_gen_config().get("caption_dir") or ""
        self.call_after_refresh(inp.refresh, layout=True)

    # ---------------------------------------------------------------- running

    @property
    def job_running(self) -> bool:
        return self._busy

    def current_image(self) -> str | None:
        """Path of the image shown in the preview (for the 'o' binding)."""
        return self.query_one("#gen-preview", ImagePreview).current_path

    def toggle_image_focus(self) -> None:
        """Toggle the image pane to full width, hiding the prompt pane."""
        self.query_one(".panes").toggle_class("-img-max")

    @on(Button.Pressed, "#gen-browse")
    def _browse(self) -> None:
        inp = self.query_one("#gen-dir", Input)
        current = inp.value.strip() or "~"

        def picked(path: str | None) -> None:
            if path:
                self.query_one("#gen-dir", Input).value = path
                # Remember the directory right away: it must survive quit and
                # relaunch even when Start is never pressed.
                gcfg = config.load_gen_config()
                gcfg["caption_dir"] = path
                config.save_gen_config(gcfg)

        self.app.push_screen(
            DirectoryPicker(current, title="Choose caption directory"), picked)

    @on(Button.Pressed, "#gen-start")
    def action_start(self) -> None:
        if self._busy:
            return
        directory = os.path.expanduser(
            self.query_one("#gen-dir", Input).value.strip())
        if not directory:
            self.notify("Enter a caption directory first", severity="warning")
            return
        if not os.path.isdir(directory):
            self.notify(f"Not a directory: {directory}", severity="error")
            return
        # Remember the directory for next time.
        gcfg = config.load_gen_config()
        gcfg["caption_dir"] = directory
        config.save_gen_config(gcfg)

        overwrite = self.query_one("#gen-overwrite", Checkbox).value
        self._set_running(True)
        bar = self.query_one("#gen-progress", ProgressBar)
        bar.update(total=100, progress=0)
        self.query_one("#gen-status", Label).update("starting ...")
        self.query_one("#gen-file", Label).update("")
        self.query_one("#gen-image-file", Label).update("")
        self.query_one("#gen-prompt-text", Static).update("")
        self.query_one("#gen-preview", ImagePreview).show(None)
        self._stop_event.clear()
        # Daemon thread: quitting the app never waits on a stuck job.
        self._thread = threading.Thread(
            target=self._run,
            args=(directory, config.load_gen_config(), overwrite),
            name="animagen-generate", daemon=True)
        self._thread.start()

    def _run(self, directory: str, cfg: dict, overwrite: bool = False) -> None:
        """Runs on a daemon thread; posts events back to the app."""

        def emit(ev: dict) -> None:
            # The app may already be shutting down; posting must never crash.
            with contextlib.suppress(Exception):
                self.post_message(self.GenEvent(ev))

        try:
            GEN.generate_all(
                directory,
                workflow_path=cfg.get("workflow_path") or None,
                steps=int(cfg.get("steps", 30)),
                cfg=float(cfg.get("cfg", 4.0)),
                comfy_url=(cfg.get("comfy_url") or GEN.DEFAULT_COMFY_URL).rstrip("/"),
                model=cfg.get("model", ""),
                overwrite=overwrite,
                on_event=emit,
                should_stop=self._stop_event.is_set,
            )
        except Exception as e:  # noqa: BLE001 - surface anything to the UI
            emit({"type": "fatal", "error": f"{type(e).__name__}: {e}"})
        finally:
            emit({"type": "worker_done"})

    def _set_running(self, running: bool) -> None:
        self._busy = running
        self.query_one("#gen-start", Button).disabled = running
        self.query_one("#gen-stop", Button).disabled = not running
        self.query_one("#gen-dir", Input).disabled = running
        self.query_one("#gen-overwrite", Checkbox).disabled = running

    @on(Button.Pressed, "#gen-stop")
    def action_stop(self) -> None:
        if not self._busy:
            return
        self._stop_event.set()
        self.query_one("#gen-stop", Button).disabled = True
        self.query_one("#gen-status", Label).update(
            "stopping - the current image finishes first ...")

    # ---------------------------------------------------------------- events

    @on(GenEvent)
    def _on_event(self, message: GenEvent) -> None:
        ev = message.ev
        kind = ev["type"]
        bar = self.query_one("#gen-progress", ProgressBar)
        status = self.query_one("#gen-status", Label)

        if kind == "scan":
            total = len(ev["files"])
            bar.update(total=max(total, 1), progress=0)
            status.update(f"{total} caption file(s)")
        elif kind == "file":
            bar.update(progress=max(0, ev["index"] - 1))
            status.update(f"{ev['index']}/{ev['total']} · {ev['name']}")
            self.query_one("#gen-file", Label).update(ev["name"])
            self._show_prompt_for(ev.get("path"))
        elif kind == "stage":
            status.update(f"{ev['index']} · {ev['name']} · {ev['stage']}")
        elif kind == "done":
            bar.update(progress=ev["index"])
            self.query_one("#gen-image-file", Label).update(ev["name"])
            self.query_one("#gen-preview", ImagePreview).show(ev["image"])
        elif kind == "fail":
            self.notify(f"{ev['name']}: {ev['error']}",
                        title="Generation failed", severity="error")
        elif kind == "skip":
            status.update(f"{ev['name']}: {ev['reason']}")
        elif kind == "fatal":
            self.notify(ev["error"], title="Generation error", severity="error")
        elif kind == "finished":
            self._set_running(False)
            if ev["cancelled"]:
                status.update("stopped")
            else:
                bar.update(progress=bar.total or 0)
                status.update(
                    f"done: {ev['ok']} generated, {ev['failed']} failed, "
                    f"{ev['skipped']} skipped")
        elif kind == "worker_done":
            # Safety net: re-enable controls even if 'finished' never arrived
            # (e.g. after a fatal error). Suppressed during app teardown.
            with contextlib.suppress(Exception):
                self._set_running(False)

    def _show_prompt_for(self, path: str | None) -> None:
        """Read the caption file and show its POSITIVE block + settings."""
        widget = self.query_one("#gen-prompt-text", Static)
        if not path:
            widget.update("")
            return
        try:
            pos, settings = GEN.extract(path)
        except OSError:
            widget.update("(could not read caption file)")
            return
        text = pos or "(no POSITIVE block)"
        if settings:
            text += (f"\n\n— {settings['steps']} steps, CFG {settings['cfg']}, "
                     f"{settings['sampler']}, {settings['width']}x"
                     f"{settings['height']}, seed {settings['seed']}")
        widget.update(text)