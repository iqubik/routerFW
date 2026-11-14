#!/usr/bin/env python3
# file: scripts/firmware_audit/common.py
"""Small shared helpers for firmware audit scripts."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

COLORS = {"cyan": "36", "green": "32", "yellow": "33", "red": "31", "blue": "34", "reset": "0"}


def color_enabled(stream=None):
    stream = stream or sys.stdout
    if "NO_COLOR" in os.environ or not stream.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes

        handle = ctypes.windll.kernel32.GetStdHandle(-12 if stream is sys.stderr else -11)
        mode = ctypes.c_uint()
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)) and
                    ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def paint(text, color, enabled=None):
    if enabled is None:
        enabled = color_enabled()
    return f"\x1b[{COLORS[color]}m{text}\x1b[0m" if enabled else str(text)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def tree_hash(path):
    digest = hashlib.sha256()
    path = Path(path)
    if not path.exists():
        return digest.hexdigest()
    for item in sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix()):
        rel = item.relative_to(path).as_posix()
        if item.is_symlink():
            digest.update(f"L\0{rel}\0{os.readlink(item)}\0".encode())
        elif item.is_file():
            digest.update(f"F\0{rel}\0{sha256(item)}\0".encode())
        elif item.is_dir():
            digest.update(f"D\0{rel}\0".encode())
    return digest.hexdigest()


def command(args):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


def check(name, ok, detail, status=None):
    return {"check": name, "ok": bool(ok), "status": status or ("pass" if ok else "fail"), "detail": detail}
