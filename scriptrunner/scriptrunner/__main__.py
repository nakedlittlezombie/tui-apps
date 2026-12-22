"""CLI entry point for ``scriptrunner`` / ``python -m scriptrunner``."""
from __future__ import annotations

from .app import ScriptRunnerApp


def main() -> None:
    ScriptRunnerApp().run()


if __name__ == "__main__":
    main()
