"""Modal directory picker used by the Browse buttons."""
from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, ListItem, ListView

# Cap the number of rows mounted at once; huge directories would otherwise
# block the UI thread while the picker opens.
MAX_LIST_ITEMS = 500


class DirectoryPicker(ModalScreen[str | None]):
    """Browse to a directory, or pick a file when *files* is true.

    Dismisses with the chosen absolute path as a string, or None when
    cancelled (Cancel button or Escape).
    """

    DEFAULT_CSS = """
    DirectoryPicker {
        align: center middle;
    }
    DirectoryPicker > Vertical {
        width: 72;
        max-width: 90%;
        height: auto;
        max-height: 90%;
        border: round $accent;
        padding: 1 2;
        background: $surface;
    }
    #dp-title {
        margin-bottom: 1;
    }
    #dp-path-row {
        height: 3;
        margin-bottom: 1;
    }
    #dp-path {
        width: 1fr;
        margin-right: 1;
    }
    #dp-go {
        min-width: 0;
    }
    #dp-list {
        height: 14;
        border: round $border;
    }
    #dp-buttons {
        height: 3;
        margin-top: 1;
        align: right middle;
    }
    #dp-buttons Button {
        margin-left: 1;
        min-width: 0;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", "Cancel", priority=True)]

    def __init__(self, start: str = "", *, files: bool = False,
                 title: str = "Choose directory") -> None:
        super().__init__()
        self._start = start
        self._files = files
        self._title = title

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self._title, id="dp-title")
            with Horizontal(id="dp-path-row"):
                yield Input(value=self._resolve(self._start), id="dp-path")
                yield Button("Go", id="dp-go")
            yield ListView(id="dp-list")
            with Horizontal(id="dp-buttons"):
                yield Button("Choose", id="dp-choose", variant="primary")
                yield Button("Cancel", id="dp-cancel", variant="error")

    @staticmethod
    def _resolve(raw: str) -> str:
        return str(Path(raw.strip() or "~").expanduser().resolve())

    def on_mount(self) -> None:
        self._populate(self._resolve(self._start))
        # Keyboard-first: arrows move through the listing, Enter navigates
        # into (or picks) the highlighted entry. The path input only takes
        # focus when there is nothing to list.
        listing = self.query_one("#dp-list", ListView)
        (listing if listing.children
         else self.query_one("#dp-path", Input)).focus()

    # ------------------------------------------------------------- listing

    def _populate(self, path_str: str) -> None:
        path = Path(path_str)
        self.query_one("#dp-path", Input).value = path_str
        if not path.is_dir():
            self.notify(f"Not a directory: {path_str}", severity="error")
            self.query_one("#dp-path", Input).focus()
            return
        view = self.query_one("#dp-list", ListView)
        view.clear()
        items: list[ListItem] = []
        if path.parent != path:
            items.append(ListItem(Label(".."), name=".."))
        entries = sorted(path.iterdir(),
                         key=lambda p: (not p.is_dir(), p.name.lower()))
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir() or self._files:
                if len(items) >= MAX_LIST_ITEMS:
                    break
                items.append(ListItem(Label(entry.name), name=str(entry)))
        if items:
            view.extend(items)
        if view.children:
            view.index = 0

    # ------------------------------------------------------------- events

    @on(ListView.Selected)
    def _selected(self, event: ListView.Selected) -> None:
        name = event.item.name or ""
        current = self.query_one("#dp-path", Input).value.strip()
        if name == "..":
            self._populate(str(Path(current).parent))
        elif name:
            path = Path(name)
            if path.is_dir():
                self._populate(str(Path(current) / path.name))
            else:
                self.query_one("#dp-path", Input).value = name

    @on(Button.Pressed, "#dp-go")
    def _go(self) -> None:
        self._populate(
            self._resolve(self.query_one("#dp-path", Input).value))

    @on(Input.Submitted, "#dp-path")
    def _submitted(self, event: Input.Submitted) -> None:
        self._go()

    @on(Button.Pressed, "#dp-choose")
    def _choose(self) -> None:
        self.dismiss(self.query_one("#dp-path", Input).value.strip())

    @on(Button.Pressed, "#dp-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)