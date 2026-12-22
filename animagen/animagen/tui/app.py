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
        ("b", "app_view('browser')", "Browser"),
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
        tui_cfg = config.load_tui_config()
        wanted = tui_cfg.get("theme", "textual-dark")
        if wanted not in self.available_themes:
            wanted = "textual-dark"
        transparent = bool(tui_cfg.get("transparent", False))
        self.theme = wanted
        self._set_transparent_state(transparent)
        self.push_screen(MainScreen())

    def action_app_view(self, name: str) -> None:
        screen = self.screen
        if isinstance(screen, MainScreen):
            screen.show_view(name)

    def _set_transparent_state(self, enabled: bool) -> None:
        # Disable Textual's ANSIToTruecolor filter when transparent so
        # ansi_default emits real SGR 49 instead of opaque #0c0c0c.
        self.ansi_color = enabled
        self.set_class(enabled, "-transparent-bg")

    def apply_theme(self, name: str) -> None:
        """Switch theme now and persist it for next launch."""
        if name not in self.available_themes:
            return
        self.theme = name
        cfg = config.load_tui_config()
        cfg["theme"] = name
        config.save_tui_config(cfg)

    def apply_transparent(self, enabled: bool) -> None:
        """Toggle transparent background over the active theme and persist it."""
        self._set_transparent_state(enabled)
        cfg = config.load_tui_config()
        cfg["transparent"] = bool(enabled)
        config.save_tui_config(cfg)