#!/usr/bin/env python3
# @name: Python Environment
# @description: Print Python version, platform details, and installed tool check
# @requires: python3

import platform
import shutil
import sys


def main() -> None:
    print("=== Python Environment ===")
    print(f"Python:   {sys.version.split()[0]}")
    print(f"Exec:     {sys.executable}")
    print(f"Platform: {platform.platform()}")
    print(f"Arch:     {platform.machine()}")
    print()
    print("--- Common Tools ---")
    for tool in ("bash", "git", "uv", "curl", "python3"):
        found = shutil.which(tool)
        status = found if found else "not found"
        print(f"  {tool:10s} {status}")


if __name__ == "__main__":
    main()
