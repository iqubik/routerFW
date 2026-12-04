"""Canonical digest and structural checks for saved rootfs inventories."""

import hashlib
import json
from pathlib import PurePosixPath


def inventory_sha256(entries):
    digest = hashlib.sha256()
    for entry in entries:
        digest.update((json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode())
    return digest.hexdigest()


def validate_inventory(report, audit_digest):
    if not isinstance(report, dict) or type(report.get("schema")) is not int or report["schema"] != 1:
        raise ValueError("rootfs tree must be a schema 1 object")
    entries = report.get("entries")
    count = report.get("entry_count")
    if not isinstance(entries, list) or not entries or type(count) is not int or count != len(entries):
        raise ValueError("rootfs tree entry count does not match inventory")
    paths = set()
    for entry in entries:
        name = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name or "\0" in name:
            raise ValueError("invalid rootfs tree entry path")
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != name or name == "." or name in paths:
            raise ValueError("unsafe or duplicate rootfs tree entry path")
        paths.add(name)
    digest = inventory_sha256(entries)
    if digest != report.get("rootfs_tree_sha256") or digest != audit_digest:
        raise ValueError("rootfs inventory SHA256 does not match saved digests")
    return entries
