#!/usr/bin/env python3
# file: scripts/firmware_audit/check_hooks.py
"""Check hook execution evidence captured by the builder."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

from common import check, sha256
from common import tree_hash


def audit(snapshot, mode, hook_file=None, strict_profile=False):
    if mode not in {"imagebuilder", "sourcebuilder"}:
        return check("hooks", False, f"unsupported builder mode: {mode!r}", "unverified")
    hook = snapshot.get("hooks") if isinstance(snapshot, dict) else None
    if not isinstance(hook, dict):
        if not isinstance(snapshot, dict):
            return check("hooks", False, "build snapshot must be a JSON object", "unverified")
        current = Path(hook_file) if hook_file else None
        inputs = snapshot.get("inputs", {}) if isinstance(snapshot, dict) else {}
        if not isinstance(inputs, dict):
            return check("hooks", False, "build snapshot inputs must be a JSON object", "unverified")
        root = current.parent if current else None
        if root and inputs.get("custom_files") == tree_hash(root):
            if not current.is_file():
                return check("hooks", True, "no hooks.sh configured at build time")
            if mode == "imagebuilder":
                return check("hooks", True, "Image Builder does not execute hooks.sh", "warning")
        return check("hooks", False, "legacy build snapshot cannot prove whether hooks.sh ran; rebuild to enable this check", "unverified")
    present, executed = hook.get("present") is True, hook.get("executed") is True
    if (not isinstance(hook.get("present"), bool) or not isinstance(hook.get("executed"), bool)
            or (executed and not present)
            or (present and not re.fullmatch(r"[0-9a-f]{64}", str(hook.get("sha256", ""))))):
        return check("hooks", False, "invalid hook provenance in build snapshot")
    if mode == "imagebuilder":
        if executed:
            return check("hooks", False, "Image Builder snapshot incorrectly records hooks.sh execution")
        return check("hooks", True,
                     "Image Builder does not execute hooks.sh" if present else "no hooks.sh configured",
                     "warning" if present else None)
    if hook_file and present:
        current = Path(hook_file)
        if not current.is_file() or hook.get("sha256") != sha256(current):
            if strict_profile:
                return check("hooks", False, "current hooks.sh differs from build-time hook")
            if mode == "sourcebuilder" and not executed:
                return check("hooks", False, "build-time hook was not recorded as executed")
            return check("hooks", True, "input drift: current hooks.sh differs from build-time hook", "warning")
    return check("hooks", not present or executed,
                 "hooks.sh executed successfully" if present and executed else
                 "hooks.sh was not present" if not present else "hooks.sh was not recorded as executed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("mode", choices=("imagebuilder", "sourcebuilder"))
    parser.add_argument("--hook", type=Path)
    args = parser.parse_args()
    try:
        result = audit(json.loads(args.snapshot.read_text(encoding="utf-8")), args.mode, args.hook)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f"ERROR | hooks | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
