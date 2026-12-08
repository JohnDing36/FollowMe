"""Only a non-sensitive help-intensity preference; no task or conversation log."""
import json
import os
from pathlib import Path
import stat
from uuid import uuid4

LEVELS = {"quiet": "安静", "moderate": "适中", "active": "积极"}


def _path(root):
    # .local.json is already ignored by the repository. Reject link/reparse targets.
    root = Path(root)
    path = root / "ui-preferences.local.json"
    for target in (root, path):
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Linked preferences are not supported")
    return path


def load_level(root):
    try:
        path = _path(root)
        if path.stat().st_size > 4096:
            raise ValueError()
        value = json.loads(path.read_text(encoding="utf-8"))
        if type(value) is not dict or set(value) != {"help_level"} or value["help_level"] not in LEVELS:
            raise ValueError()
        return value["help_level"]
    except (OSError, ValueError, TypeError):
        return "moderate"


def save_level(root, level):
    if level not in LEVELS:
        raise ValueError("Invalid help level")
    path = _path(root)
    temp = path.with_name("ui-preferences-" + uuid4().hex + ".local.json")
    try:
        with temp.open("x", encoding="utf-8") as stream:
            json.dump({"help_level": level}, stream)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
