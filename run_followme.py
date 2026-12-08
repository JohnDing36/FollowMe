"""Launch this local draft without installing the project."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from followme.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
