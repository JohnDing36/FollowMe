from pathlib import Path
import argparse
import sys
from followme_ui.local_setup import run
from followme_ui.application.runtime import console_python, require_local_source

root = Path(__file__).resolve().parents[1]
require_local_source(root)
parser=argparse.ArgumentParser()
parser.add_argument("--with-model",action="store_true")
args=parser.parse_args()
config=Path.home()/".followme/server.env" if args.with_model else None
# The GUI starts with pythonw; the pipe worker needs the console interpreter
# from the same venv so JSON stdin/stdout are available.
worker=console_python()
raise SystemExit(run(root, worker, model_config=config))
