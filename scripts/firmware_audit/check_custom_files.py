#!/usr/bin/env python3
# file: scripts/firmware_audit/check_custom_files.py
"""Compare build-time overlay inventory to files present in extracted rootfs."""
import argparse
import json
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True

from common import check, sha256, tree_hash


def audit(rootfs, snapshot, custom_files, profile_id):
    if not isinstance(snapshot, dict):
        return check("custom files", False, "build snapshot must be a JSON object", "unverified")
    rootfs, custom_files = Path(rootfs), Path(custom_files) / profile_id
    overlay = snapshot.get("rootfs_overlay") if isinstance(snapshot, dict) else None
    if not isinstance(overlay, list):
        inputs = snapshot.get("inputs", {})
        if not isinstance(inputs, dict):
            return check("custom files", False, "build snapshot inputs must be a JSON object", "unverified")
        if inputs.get("custom_files") != tree_hash(custom_files):
            return check("custom files", False, "build snapshot has no effective rootfs overlay inventory and current inputs drifted; rebuild to enable exact check", "unverified")
        overlay = []
        for path in sorted(custom_files.rglob("*"), key=lambda item: item.relative_to(custom_files).as_posix()):
            if path.is_symlink():
                return check("custom files", False,
                             "legacy snapshot cannot reconstruct symlink overlay inventory; rebuild for exact check",
                             "unverified")
            if path.is_file() and not path.is_symlink() and path.name != "hooks.sh" and not (snapshot.get("mode") == "imagebuilder" and path.name == "README.md"):
                overlay.append({"path": path.relative_to(custom_files).as_posix(), "type": "file",
                                "sha256": sha256(path)})
    # Inspect each path component without following symlinks.  A matching hash
    # outside the extracted filesystem is not evidence that the firmware has it.
    def safe_target(rel):
        current = rootfs
        components = Path(rel).parts
        if rootfs.is_symlink() or not rootfs.is_dir():
            return None
        for component in components[:-1]:
            current = current / component
            try:
                mode = current.lstat().st_mode
            except (FileNotFoundError, NotADirectoryError):
                return None
            if not stat.S_ISDIR(mode):
                return None
        return current / components[-1]

    missing, mismatched = [], []
    for entry in overlay:
        rel = entry.get("path") if isinstance(entry, dict) else None
        if (not isinstance(rel, str) or not rel or "\\" in rel or Path(rel).is_absolute()
                or not Path(rel).parts or ".." in Path(rel).parts):
            mismatched.append(str(rel))
            continue
        target = safe_target(rel)
        if target is None:
            mismatched.append(rel)
            continue
        try:
            info = target.lstat()
        except (FileNotFoundError, NotADirectoryError):
            missing.append(rel)
            continue
        if entry.get("type") == "symlink":
            if not stat.S_ISLNK(info.st_mode):
                mismatched.append(rel)
            elif target.readlink().as_posix() != entry.get("target"):
                mismatched.append(rel)
        elif entry.get("type") == "file":
            if not stat.S_ISREG(info.st_mode):
                mismatched.append(rel)
            elif (sha256(target) != entry.get("sha256") or
                  ("mode" in entry and info.st_mode & 0o777 != entry["mode"])):
                mismatched.append(rel)
        else:
            mismatched.append(rel)
    detail = f"expected={len(overlay)} missing={missing[:30]} content-mismatch={mismatched[:30]}"
    if (not isinstance(snapshot.get("rootfs_overlay"), list) and snapshot.get("mode") == "sourcebuilder"
            and (custom_files / "hooks.sh").is_file()):
        return check("custom files", False, detail + "; legacy snapshot cannot prove hook-generated overlay files", "unverified")
    return check("custom files", not missing and not mismatched, detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("custom_files", type=Path)
    parser.add_argument("profile_id")
    args = parser.parse_args()
    try:
        result = audit(args.rootfs, json.loads(args.snapshot.read_text(encoding="utf-8")), args.custom_files, args.profile_id)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f"ERROR | custom files | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
