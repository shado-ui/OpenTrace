"""Generate assets/opentrace.ico from the in-app logo."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

from opentrace.app import build_icon

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    pixmap = build_icon(size).pixmap(size, size)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    return bytes(buffer.data())


def main() -> int:
    app = QApplication.instance() or QApplication(["opentrace-icon"])
    images = [(size, png_bytes(size)) for size in SIZES]

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    directory = bytearray()
    payload = bytearray()
    for size, data in images:
        dimension = 0 if size >= 256 else size
        directory += struct.pack(
            "<BBBBHHII",
            dimension,
            dimension,
            0,
            0,
            1,
            32,
            len(data),
            offset,
        )
        offset += len(data)
        payload += data

    output = Path(__file__).resolve().parents[1] / "assets" / "opentrace.ico"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(header + directory + payload)
    print(f"wrote {output} ({len(header + directory + payload)} bytes)")
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
