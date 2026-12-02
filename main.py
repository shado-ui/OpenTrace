"""Convenience entry point for `python main.py` and PyInstaller."""

from opentrace.app import main

if __name__ == "__main__":
    raise SystemExit(main())
