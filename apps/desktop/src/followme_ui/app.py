import argparse
import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from .composition import build_desktop
from .presentation.theme import STYLESHEET
from .demo_controls.instance import DemoInstanceGuard
from .application.runtime import console_python


def main(argv=None):
    parser = argparse.ArgumentParser(description="FollowMe isolated UI: DEMO or explicitly disconnected production shell.")
    parser.add_argument("--backend", choices=("demo", "production", "excel-demo"), default="demo")
    parser.add_argument("--workbook", help="Explicit synthetic .xlsx file for the bounded Excel exercise")
    parser.add_argument("--sheet", default="销售明细")
    parser.add_argument("--reader-python", help="Existing interpreter with pywin32; never installed automatically")
    parser.add_argument("--no-floating", action="store_true", help="Start with the floating panel hidden")
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("FollowMe UI Prototype")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    instance = None
    if args.backend in ("demo", "excel-demo"):
        instance = DemoInstanceGuard(Path(__file__).resolve().parents[2] / ".venv" / "runtime" / f"{args.backend}.lock")
        if not instance.acquire():
            QMessageBox.information(None, "FollowMe DEMO 已在运行", "请使用已经打开的 FollowMe 演示窗口。\n需要回到初始场景时，在演示控制台点击“重置全部 DEMO”。")
            return 0
    if args.backend == "excel-demo":
        root = Path(__file__).resolve().parents[2]
        workbook = args.workbook
        if not workbook:
            workbook, _ = QFileDialog.getOpenFileName(None, "选择已在 Excel 打开的合成演示文件（只读 B2:B5）", str(root / "samples"), "Excel 文件 (*.xlsx)")
        if not workbook:
            if instance:
                instance.release()
            return 0
        target = Path(workbook).resolve()
        if not target.is_file() or target.suffix.lower() != ".xlsx" or not args.sheet.strip() or len(args.sheet) > 31:
            QMessageBox.warning(None, "演示目标无效", "请选择明确存在的合成 .xlsx 演示文件和有效工作表名。")
            if instance:
                instance.release()
            return 2
        from .excel_demo.backend import ExcelDemoBackend
        from .excel_demo.process_reader import ProcessReader
        from .excel_demo.panel import ExcelExercisePanel
        reader_python = args.reader_python or console_python()
        port = ExcelDemoBackend(str(target), args.sheet, lambda: ProcessReader(target, args.sheet, reader_python))
        desktop = build_desktop(port=port, exercise_panel=ExcelExercisePanel(port))
    else:
        desktop = build_desktop(args.backend)
    area = app.primaryScreen().availableGeometry()
    desktop.main.resize(min(1320, area.width() - 80), min(880, area.height() - 70))
    desktop.main.move(area.x() + 30, area.y() + 25)
    desktop.floating.setMaximumHeight(max(360, area.height() - 80))
    desktop.floating.resize(380, min(500, area.height() - 80))
    desktop.floating.move(area.right() - desktop.floating.width() - 24, area.top() + 45)
    desktop.main.show()
    if not args.no_floating:
        desktop.floating.show()
    desktop.start()
    try:
        return app.exec()
    finally:
        desktop.close()
        if instance:
            instance.release()


if __name__ == "__main__":
    raise SystemExit(main())
