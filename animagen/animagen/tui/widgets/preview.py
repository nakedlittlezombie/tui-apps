"""ImagePreview: chafa-rendered image inside a Textual widget.

Renders on a worker thread (exclusive per widget, so superseded renders are
cancelled), re-renders on resize, and falls back to a placeholder message
when chafa is missing or fails.
"""
from __future__ import annotations

from textual import events, work
from textual.widgets import Static

from .. import chafa

try:  # Textual >= 8 wraps widget work in Worker; guard for older names
    from textual.worker import get_current_worker
except ImportError:  # pragma: no cover
    get_current_worker = None  # type: ignore[assignment]


class ImagePreview(Static):
    """Shows a single image rendered via chafa, centered in the widget."""

    DEFAULT_CSS = """
    ImagePreview {
        width: 100%;
        height: 100%;
        text-align: center;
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
        self._path = None
        self.add_class("-placeholder")
        self.update(text if text is not None else self._placeholder)

    # ------------------------------------------------------------- internals

    def on_mount(self) -> None:
        # Layout may not have happened yet; retry after first refresh.
        self.call_after_refresh(self._queue_render)

    def _queue_render(self) -> None:
        if self._path is None:
            return
        w, h = self.size.width, self.size.height
        if w < 4 or h < 2:
            return  # on_resize will retry once laid out
        self._last_size = (w, h)
        self._render_worker(self._path, w, h)

    @work(thread=True, exclusive=True, group="preview")
    def _render_worker(self, path: str, w: int, h: int) -> None:
        contents = chafa.render_image(path, w, h)
        try:
            self.app.call_from_thread(self._apply, path, contents, w)
        except Exception:  # noqa: S110, BLE001 - app may be shutting down
            pass

    def _apply(self, path: str | None,
               contents: list | None, pane_width: int) -> None:
        if self._path != path:
            return  # superseded by a newer render
        if contents:
            self.remove_class("-placeholder")
            self.update(chafa.compose(contents, pane_width))
        else:
            self._show_placeholder(
                "Preview unavailable (chafa missing or failed)"
                if chafa.chafa_available() else
                "Preview unavailable (chafa not installed)")

    def on_resize(self, event: events.Resize) -> None:
        if (self._path is not None
                and (event.size.width, event.size.height) != self._last_size):
            self._queue_render()