"""Animagen TUI application: theme handling and top-level bindings."""
from __future__ import annotations

import contextlib
import dataclasses
from typing import ClassVar

from textual import on
from textual.app import App
from textual.binding import Binding
from textual.message import Message
from textual.theme import BUILTIN_THEMES, Theme
from textual.widgets._toast import ToastHolder

from . import config
from .views.main import MainScreen

# User-facing theme names mapped onto built-in themes with different names.
THEME_ALIASES = {"one-dark": "atom-one-dark", "tokyo-dark": "tokyo-night"}

# True-transparency theme: keeps truecolor accents (so Kitty graphics stay
# crisp and Button borders stay rounded) while using ansi_default (SGR 49) for
# every background surface so the terminal's opacity/wallpaper shows through.
TRANSPARENT_THEME = Theme(
    name="transparent",
    primary="#88c0d0",
    secondary="#81a1c1",
    warning="#ebcb8b",
    error="#bf616a",
    success="#a3be8c",
    accent="#88c0d0",
    foreground="#e5e9f0",
    background="ansi_default",
    surface="ansi_default",
    panel="ansi_default",
    boost="ansi_default",
    dark=True,
    ansi=False,
    variables={
        "border": "#4c566a",
        "border-blurred": "#3b4252",
        "button-foreground": "#e5e9f0",
        "button-color-foreground": "#e5e9f0",
        "header-background": "ansi_default",
        "footer-background": "ansi_default",
        "footer-key-background": "ansi_default",
        "footer-description-background": "ansi_default",
        "scrollbar-background": "ansi_default",
        "scrollbar-background-hover": "ansi_default",
        "scrollbar-background-active": "ansi_default",
        "input-cursor-background": "#88c0d0",
        "input-cursor-foreground": "#1e222a",
    },
)


class _ClearNotifications(Message):
    """Internal: drop pending toasts so only the newest one is shown."""


def _alias_theme(source: str, alias: str) -> Theme:
    src = BUILTIN_THEMES[source]
    fields = {f.name: getattr(src, f.name)
              for f in dataclasses.fields(src) if f.name != "name"}
    return Theme(name=alias, **fields)


class AnimagenApp(App):
    """Textual TUI wrapping the animagen generation and prompting scripts."""

    CSS_PATH = "styles/main.tcss"
    TITLE = "Animagen"
    SUB_TITLE = "Generate images"

    BINDINGS: ClassVar[list[Binding]] = [
        ("g", "app_view('generate')", "Generate"),
        ("p", "app_view('prompts')", "Prompts"),
        ("s", "app_view('settings')", "Settings"),
        ("q", "quit", "Quit"),
    ]

    def notify(self, message: str, **kwargs) -> None:
        """Show at most one toast: older notifications are cleared first.

        Thread-safe: both the clear and the new notification travel through
        the message queue, so ordering is preserved.
        """
        self.post_message(_ClearNotifications())
        super().notify(message, **kwargs)

    @on(_ClearNotifications)
    def _on_clear_notifications(self, event: _ClearNotifications) -> None:
        self.clear_notifications()
        with contextlib.suppress(Exception):
            for holder in self.screen.query(ToastHolder):
                holder.remove()

    def on_mount(self) -> None:
        for alias, source in THEME_ALIASES.items():
            if alias not in BUILTIN_THEMES:
                self.register_theme(_alias_theme(source, alias))
        self.register_theme(TRANSPARENT_THEME)
        wanted = config.load_tui_config().get("theme", "textual-dark")
        if wanted not in self.available_themes:
            wanted = "textual-dark"
        self.ansi_color = wanted == "transparent"
        self.theme = wanted
        self.push_screen(MainScreen())

    def action_app_view(self, name: str) -> None:
        screen = self.screen
        if isinstance(screen, MainScreen):
            screen.show_view(name)

    def apply_theme(self, name: str) -> None:
        """Switch theme now and persist it for next launch."""
        if name not in self.available_themes:
            return
        # Disable Textual's ANSIToTruecolor filter for the transparent theme so
        # ansi_default emits real SGR 49 instead of opaque #0c0c0c (12, 12, 12).
        self.ansi_color = name == "transparent"
        self.theme = name
        cfg = config.load_tui_config()
        cfg["theme"] = name
        config.save_tui_config(cfg)