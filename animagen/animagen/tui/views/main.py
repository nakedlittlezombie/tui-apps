"""Main screen: sidebar navigation + view switcher."""
from __future__ import annotations

from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import Screen
from textual.widgets import Button, ContentSwitcher, Footer, Header, Label

VIEW_TITLES = {
    "generate": "Generate images",
    "prompts": "Generate prompts",
    "settings": "Settings",
}


class ShowView(Message):
    """Ask the main screen to switch views (posted by nav buttons)."""

    def __init__(self, view: str) -> None:
        self.view = view
        super().__init__()


class MainScreen(Screen):
    """Holds all views at once so running workers survive view switches."""

    BINDINGS: ClassVar[list[Binding]] = [
        ("g", "show('generate')", "Generate"),
        ("p", "show('prompts')", "Prompts"),
        ("s", "show('settings')", "Settings"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._current = "generate"

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Label("RUN", classes="section")
                yield Button("Generate", id="nav-generate", classes="nav")
                yield Button("Prompts", id="nav-prompts", classes="nav")
                yield Label("CONFIG", classes="section")
                yield Button("Settings", id="nav-settings", classes="nav")
            with ContentSwitcher(id="views", initial="view-generate"):
                from .generate import GenerateView
                from .prompts import PromptsView
                from .settings import SettingsView
                yield GenerateView(id="view-generate")
                yield PromptsView(id="view-prompts")
                yield SettingsView(id="view-settings")
        yield Footer()

    def on_mount(self) -> None:
        self._mark_active("generate")

    @on(ShowView)
    def _show(self, message: ShowView) -> None:
        self.show_view(message.view)

    def show_view(self, name: str) -> None:
        if name not in VIEW_TITLES:
            return
        self._current = name
        switcher = self.query_one("#views", ContentSwitcher)
        switcher.current = f"view-{name}"
        self.app.sub_title = VIEW_TITLES[name]
        self._mark_active(name)
        # Keep keyboard focus on the active view's nav button. A stale focus
        # (left on another view's controls after g/p/s navigation) would let
        # a stray Enter/Space trigger the wrong view or action.
        self.query_one(f"#nav-{name}", Button).focus()

    def _mark_active(self, name: str) -> None:
        for btn in self.query("Button.nav"):
            btn.set_class(btn.id == f"nav-{name}", "-active")

    @on(Button.Pressed)
    def _nav_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("nav-"):
            self.show_view(btn_id.removeprefix("nav-"))

    def action_show(self, name: str) -> None:
        self.show_view(name)