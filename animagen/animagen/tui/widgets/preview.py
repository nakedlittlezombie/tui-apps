"""ImagePreview: Kitty-graphics or chafa symbol preview inside a Textual widget.

Renders on a worker thread (exclusive per widget, so superseded renders are
cancelled), re-renders on resize, and falls back to chafa braille symbols (or
a placeholder message) when Kitty graphics are unavailable or fail.
"""
from __future__ import annotations

import contextlib

from textual import events, work
from textual.widgets import Static

from .. import chafa


class ImagePreview(Static):
    """Shows a single image via Kitty Unicode placeholders or chafa symbols."""

    DEFAULT_CSS = """
    ImagePreview {
        width: 100%;
        height: 100%;
    }
    ImagePreview.-placeholder {
        color: $text-muted;
        text-align: center;
        padding: 1 2;
    }
    """

    def __init__(self, placeholder: str = "No image yet", **kwargs) -> None:
        super().__init__("", markup=False, **kwargs)
        self._placeholder = placeholder
        self._path: str | None = None
        self._last_size = (0, 0)
        self._kitty_id: int | None = None
        self._show_placeholder()

    # ------------------------------------------------------------------ API

    def show(self, path: str | None) -> None:
        """Queue a render of *path*; None/empty shows the placeholder."""
        if not path:
            self._show_placeholder()
            return
        self._path = path
        self._queue_render()

    @property
    def current_path(self) -> str | None:
        """Path of the image currently displayed, or None for placeholder."""
        return self._path

    def _show_placeholder(self, text: str | None = None) -> None:
        self._release_kitty_image()
        self._path = None
        self.add_class("-placeholder")
        self.update(text if text is not None else self._placeholder)

    # ------------------------------------------------------------- internals

    def on_mount(self) -> None:
        # Layout may not have happened yet; retry after first refresh.
        self.call_after_refresh(self._queue_render)

    def on_unmount(self) -> None:
        self._release_kitty_image()

    def _write_terminal(self, data: str) -> None:
        """Write raw escape data through Textual's active terminal driver."""
        if not data or self.app.is_headless:
            return
        driver = getattr(self.app, "_driver", None)
        if driver is not None and hasattr(driver, "write"):
            with contextlib.suppress(Exception):
                driver.write(data)
                if hasattr(driver, "flush"):
                    driver.flush()

    def _release_kitty_image(self) -> None:
        if self._kitty_id is not None:
            old_id = self._kitty_id
            self._kitty_id = None
            self._write_terminal(chafa.delete_kitty_image(old_id))

    def _use_kitty(self) -> bool:
        return (not self.app.is_headless) and chafa.kitty_supported()

    def _queue_render(self) -> None:
        if self._path is None:
            return
        w, h = self.size.width, self.size.height
        if w < 4 or h < 2:
            return  # on_resize will retry once laid out
        self._last_size = (w, h)
        self._render_worker(self._path, w, h, self._use_kitty())

    @work(thread=True, exclusive=True, group="preview")
    def _render_worker(self, path: str, w: int, h: int, use_kitty: bool) -> None:
        kitty_img = None
        contents = None
        if use_kitty:
            kitty_img = chafa.render_kitty(path, w, h)
        if kitty_img is None:
            contents = chafa.render_image(path, w, h)
        try:
            self.app.call_from_thread(self._apply, path, kitty_img, contents, w, h)
        except Exception:  # noqa: S110, BLE001 - app may be shutting down
            pass

    def _apply(self, path: str | None, kitty_img: chafa.KittyImage | None,
               contents: list | None, pane_width: int, pane_height: int) -> None:
        if self._path != path:
            return  # superseded by a newer render
        if kitty_img is not None:
            old_id = self._kitty_id
            self._write_terminal(kitty_img.transmit)
            self._kitty_id = kitty_img.image_id
            self.remove_class("-placeholder")
            self.update(
                chafa.build_placeholder_content(
                    kitty_img.image_id,
                    kitty_img.cols,
                    kitty_img.rows,
                    pane_width,
                    pane_height,
                )
            )
            if old_id is not None and old_id != kitty_img.image_id:
                self._write_terminal(chafa.delete_kitty_image(old_id))
            return
        if contents:
            self._release_kitty_image()
            self.remove_class("-placeholder")
            self.update(chafa.compose(contents, pane_width))
            return
        self._show_placeholder(
            "Preview unavailable (chafa missing or failed)"
            if chafa.chafa_available() else
            "Preview unavailable (chafa not installed)")

    def on_resize(self, event: events.Resize) -> None:
        if (self._path is not None
                and (event.size.width, event.size.height) != self._last_size):
            self._queue_render()
