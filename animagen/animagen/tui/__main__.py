"""Entry point: ``python3 -m animagen.tui``, or the ``animagen`` console script."""
from __future__ import annotations

import sys


def main() -> int:
    from .app import AnimagenApp

    return AnimagenApp().run()


if __name__ == "__main__":
    sys.exit(main())