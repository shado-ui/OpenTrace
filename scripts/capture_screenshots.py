"""Render the app offscreen and save documentation screenshots.

Usage:
    python scripts/capture_screenshots.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if not os.environ.get("QT_QPA_PLATFORM"):
    os.environ["QT_QPA_PLATFORM"] = "windows" if sys.platform == "win32" else "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEventLoop, QTimer

from opentrace.app import create_application
from opentrace.ui.main_window import MainWindow

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def wait(milliseconds: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    app = create_application(["opentrace-screenshots"])
    window = MainWindow()
    window.resize(1240, 840)
    window.show()

    ready = QEventLoop()
    window.static_ready.connect(ready.quit)
    QTimer.singleShot(15000, ready.quit)
    ready.exec()
    wait(1400)
    window._overview._set_system_value("Device", "STUDIO-PC")

    overview = window.grab()
    overview.save(str(OUTPUT / "overview.png"))
    print(f"saved {OUTPUT / 'overview.png'} ({overview.width()}x{overview.height()})")

    window.resize(1240, 1030)
    wait(400)
    window.analyze_error(
        "The application was unable to start correctly (0xc000007b). It crashes right after launch."
    )
    wait(600)
    analyzer = window.grab()
    analyzer.save(str(OUTPUT / "analyzer.png"))
    print(f"saved {OUTPUT / 'analyzer.png'} ({analyzer.width()}x{analyzer.height()})")

    window.close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
