#!/usr/bin/env python3
# file: scripts/firmware_audit/snapshot_rootfs.py
"""Create a deterministic file, mode, size, digest and symlink inventory of rootfs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True

from common import sha256


def snapshot(root, destination):
    root, destination = Path(root), Path(destination)
    entries = []
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        info = path.lstat()
        item = {"path": rel, "mode": stat.S_IMODE(info.st_mode), "uid": info.st_uid, "gid": info.st_gid}
        if path.is_symlink():
            item.update(type="symlink", target=os.readlink(path))
        elif path.is_file():
            item.update(type="file", size=info.st_size, sha256=sha256(path))
        elif path.is_dir():
            item["type"] = "directory"
        else:
            item["type"] = "special"
        entries.append(item)
    if not entries:
        raise ValueError("Cannot create a rootfs snapshot from an empty directory")
    tree = hashlib.sha256("".join(json.dumps(item, sort_keys=True, separators=(",", ":")) + "\n"
                                            for item in entries).encode()).hexdigest()
    result = {"schema": 1, "rootfs_tree_sha256": tree, "entry_count": len(entries), "entries": entries}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        result = snapshot(args.rootfs, args.snapshot)
        print(f"PASS | rootfs snapshot | {result['entry_count']} entries; sha256={result['rootfs_tree_sha256']}")
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f"FAIL | rootfs snapshot | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
