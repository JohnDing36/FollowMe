"""Generate multi-resolution followme.ico directly from FollowMe's Ribbon-F vector emblem."""
from pathlib import Path
import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from followme_ui.design_system import paint_ribbon_f  # noqa: E402


def render_png_bytes(size: int) -> bytes:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    paint_ribbon_f(painter, QRectF(0.0, 0.0, float(size), float(size)), theme="light")
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(sizes: tuple[int, ...], out_path: Path) -> None:
    pngs = [(sz, render_png_bytes(sz)) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    entries = []
    offset = 6 + 16 * len(pngs)
    for sz, data in pngs:
        dim = 0 if sz >= 256 else sz
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + b"".join(entries) + b"".join(d for _, d in pngs))


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])
    out = ROOT / "assets" / "followme.ico"
    build_ico((16, 24, 32, 48, 64, 128, 256), out)
    # Also save 256px PNG preview in assets for docs/packaging
    (ROOT / "assets" / "followme-icon-256.png").write_bytes(render_png_bytes(256))
    print(f"GENERATED_ICON: {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
