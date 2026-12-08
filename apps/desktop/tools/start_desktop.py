"""Trusted script entry for the optional demo/Excel-demo/production shell."""
from pathlib import Path
import sys

from followme_ui.application.runtime import console_python, require_local_source

ROOT = Path(__file__).resolve().parents[1]
require_local_source(ROOT)
console_python()

if sys.argv[1:] == ["--check"]:
    import PySide6.QtWidgets
    import pydantic
    print("This desktop source and UI dependencies are ready; no workbook read.")
    raise SystemExit(0)

from followme_ui.app import main

raise SystemExit(main())
