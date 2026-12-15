#!/usr/bin/env python3
# file: scripts/firmware_audit/check_packages.py
"""Compare package database inside rootfs with the builder's package manifest."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

from common import check


def _record(packages, name, version, conflicts):
    # Две разные версии одного пакета не должны превращаться в совпадение по последней строке.
    if name in packages and packages[name] != version and conflicts is not None:
        conflicts.add(name)
    packages[name] = version


def installed_packages(rootfs, *, conflicts=None):
    rootfs = Path(rootfs)
    apk_db = rootfs / "lib/apk/db/installed"
    # Do not read a host-mounted file through a symlink inside untrusted rootfs.
    safe_root = rootfs.resolve()
    def safe_file(path):
        return (not rootfs.is_symlink() and path.is_file()
                and path.resolve().is_relative_to(safe_root))
    if safe_file(apk_db):
        records = re.split(r"\n\s*\n", apk_db.read_text(encoding="utf-8", errors="replace"))
        packages = {}
        for record in records:
            name = re.search(r"(?m)^P:(\S+)", record)
            version = re.search(r"(?m)^V:(\S+)", record)
            if name and conflicts is not None and (len(re.findall(r"(?m)^P:", record)) != 1
                                                   or len(re.findall(r"(?m)^V:", record)) != 1):
                conflicts.add(name.group(1))
            if name:
                _record(packages, name.group(1), version.group(1) if version else "", conflicts)
        return packages, "apk"
    opkg_db = rootfs / "usr/lib/opkg/status"
    if safe_file(opkg_db):
        records = re.split(r"\n\s*\n", opkg_db.read_text(encoding="utf-8", errors="replace"))
        packages = {}
        for record in records:
            name = re.search(r"(?m)^Package:[ \t]*(\S+)", record)
            version = re.search(r"(?m)^Version:[ \t]*(\S+)", record)
            status = re.search(r"(?m)^Status:[ \t]*(.+)$", record)
            if name and status and "installed" in status.group(1).split():
                if conflicts is not None and any(len(re.findall(r"(?m)^" + key + ":", record)) != 1
                                                 for key in ("Package", "Version", "Status")):
                    conflicts.add(name.group(1))
                _record(packages, name.group(1), version.group(1) if version else "", conflicts)
        return packages, "opkg"
    return {}, "missing"


def installed_providers(rootfs, manifest):
    """Return opkg virtual names backed by the exact installed/manifest package and version."""
    if manifest is None or not Path(manifest).is_file():
        return {}
    rootfs = Path(rootfs)
    conflicts = set()
    actual, database = installed_packages(rootfs, conflicts=conflicts)
    if database != "opkg" or not actual or conflicts:
        return {}
    expected = {}
    for line in Path(manifest).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            name, sep, version = line.partition(" - ")
            if not sep or not name.strip() or not version.strip() or name.strip() in expected:
                return {}
            expected[name.strip()] = version.strip()
    # Нельзя доказывать Provides по чужому манифесту даже при совпадении одного пакета.
    if expected != actual:
        return {}
    status_file = rootfs / "usr/lib/opkg/status"
    if rootfs.is_symlink() or not status_file.resolve().is_relative_to(rootfs.resolve()):
        return {}
    result = {}
    seen = set()
    for record in re.split(r"\n\s*\n", status_file.read_text(encoding="utf-8", errors="replace")):
        name = re.findall(r"(?m)^Package:[ \t]*(\S+)[ \t]*$", record)
        if len(name) != 1 or name[0] not in actual:
            continue
        name = name[0]
        if name in seen:
            return {}
        seen.add(name)
        status = re.findall(r"(?m)^Status:[ \t]*(.+)$", record)
        versions = re.findall(r"(?m)^Version:[ \t]*(\S+)[ \t]*$", record)
        provides = re.findall(r"(?m)^Provides:[ \t]*(.+)$", record)
        if (len(status) != 1 or status[0].split() != ["install", "ok", "installed"]
                or versions != [actual[name]] or len(provides) != 1):
            continue
        for item in provides[0].split(","):
            # Только явно объявленное имя; сходство имени/суффикса не является доказательством.
            match = re.fullmatch(r"([a-z0-9][a-z0-9+._-]*)(?:[ \t]*\(=[ \t]*[^ \t()]+\))?",
                                 item.strip())
            if match:
                result.setdefault(match[1], set()).add(name)
    return result


def audit(rootfs, manifest):
    conflicts = set()
    actual, database = installed_packages(rootfs, conflicts=conflicts)
    if database == "missing":
        return check("installed packages", False, "rootfs has neither APK nor opkg installed-package database")
    if not Path(manifest).is_file():
        return check("installed packages", False, f"{database} database found, build package manifest is missing")
    expected = {}
    for line in Path(manifest).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            name, separator, version = line.partition(" - ")
            _record(expected, name.strip(), version.strip() if separator else "", conflicts)
    if not expected or not actual:
        return check("installed packages", False, f"{database} database or build manifest has no installed-package records")
    if conflicts:
        return check("installed packages", False,
                     f"conflicting package versions in manifest or {database} database: {sorted(conflicts)[:40]}")
    missing, extra = sorted(expected.keys() - actual.keys()), sorted(actual.keys() - expected.keys())
    versions = sorted((name, expected[name], actual[name]) for name in expected.keys() & actual.keys()
                      if expected[name] and expected[name] != actual[name])
    return check("installed packages", not missing and not extra and not versions,
                 f"database={database} installed={len(actual)} manifest={len(expected)} missing={missing[:40]} extra={extra[:40]} version-mismatch={versions[:40]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.rootfs, args.manifest)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    except OSError as error:
        parser.exit(2, f"ERROR | packages | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
