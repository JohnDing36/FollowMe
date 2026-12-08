import argparse
import json
import sys

from .controller import Controller
from .excel_client import ExcelConnection


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only Excel listener draft; use a NEW test workbook.")
    parser.add_argument("--workbook", required=True, help="Exact name of the user-confirmed NEW test workbook")
    parser.add_argument("--seconds", type=float, default=300, help="Maximum listening time, default 300 seconds")
    args = parser.parse_args(argv)
    if not args.workbook.strip():
        parser.error("--workbook cannot be empty")
    if not 0 < args.seconds <= 3600:
        parser.error("--seconds must be greater than 0 and no more than 3600")
    controller = Controller(ExcelConnection(), lambda event: print(json.dumps(event, ensure_ascii=False), flush=True))
    result = controller.run(args.workbook, args.seconds)
    if controller.output_failed:
        print(json.dumps(controller.last_error, ensure_ascii=True), file=sys.stderr)
    print("FollowMe stopped. This draft does not automatically restart.", file=sys.stderr)
    return result
