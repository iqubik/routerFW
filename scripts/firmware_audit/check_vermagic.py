#!/usr/bin/env python3
# file: scripts/firmware_audit/check_vermagic.py
"""Inspect vermagic embedded in kernel modules and compare kernel release."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

from common import check, command


def audit(rootfs, profiles_json):
    rootfs = Path(rootfs)
    if rootfs.is_symlink():
        return check("module vermagic", False, "extracted rootfs is a symlink")
    root = rootfs.resolve()
    modules_root = rootfs / "lib/modules"
    modules = [path for path in modules_root.rglob("*") if path.is_file() and
               (path.name.endswith(".ko") or path.name.endswith(".ko.gz") or path.name.endswith(".ko.zst") or path.name.endswith(".ko.xz"))] if modules_root.is_dir() else []
    if not modules:
        return check("module vermagic", False, "no kernel modules found in /lib/modules")
    if any(not path.resolve().is_relative_to(root) for path in modules):
        return check("module vermagic", False, "kernel module path escapes extracted rootfs")
    values = {}
    for path in modules:
        try:
            value = command(["modinfo", "-F", "vermagic", str(path)]).strip()
            if not value:
                section = command(["readelf", "-p", ".modinfo", str(path)])
                value = next((match.group(1).strip() for line in section.splitlines()
                              if (match := re.search(r"\bvermagic=(.+)$", line))), "")
        except RuntimeError as error:
            return check("module vermagic", False, str(error))
        if value:
            values.setdefault(value, 0)
            values[value] += 1
    if not values:
        return check("module vermagic", False,
                     f"{len(modules)} modules found, but none contains vermagic metadata; "
                     "module-to-kernel ABI compatibility cannot be verified", "unverified")

    def verdict(ok, detail):
        # Подтверждённое несовпадение важнее пробела в данных по другому модулю.
        verified = sum(values.values())
        if ok and verified != len(modules):
            return check("module vermagic", False,
                         f"vermagic metadata available for only {verified}/{len(modules)} modules; {detail}",
                         "unverified")
        return check("module vermagic", ok, detail)

    releases = {p.relative_to(modules_root).parts[0] for p in modules}
    expected = None
    metadata = json.loads(Path(profiles_json).read_text(encoding="utf-8")) if Path(profiles_json).is_file() else {}
    kernel_info = metadata.get("linux_kernel", {}) if isinstance(metadata, dict) else {}
    if not isinstance(kernel_info, dict):
        kernel_info = {}
    expected = kernel_info.get("version")
    kernel_hash = kernel_info.get("vermagic")
    databases = (rootfs / "lib/apk/db/installed", rootfs / "usr/lib/opkg/status")
    db = next((path for path in databases
               if path.is_file() and path.resolve().is_relative_to(root)), None)
    kernel_versions = []
    if db is not None:
        text = db.read_text(encoding="utf-8", errors="replace")
        for record in re.split(r"\n\s*\n", text):
            fields = {}
            for line in record.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    fields[key.strip()] = value.strip()
            package = fields.get("P", fields.get("Package"))
            if package == "kernel":
                kernel_versions.append(fields.get("V", fields.get("Version", "")))
    if not expected or not kernel_hash:
        # Legacy OpenWrt IB images can omit profiles.json kernel metadata while
        # their exact kernel package still carries the release and ABI digest.
        legacy = (re.fullmatch(r"(\d+(?:\.\d+)+)-\d+-([0-9a-f]{32})",
                               kernel_versions[0], re.IGNORECASE)
                  if len(kernel_versions) == 1 else None)
        if not legacy:
            return check("module vermagic", False,
                         f"modules={len(modules)} build metadata is missing kernel version or vermagic",
                         "unverified")
        expected = legacy.group(1)
        kernel_hash = legacy.group(2).lower()
        mismatched = sorted(value for value in values
                            if not value.startswith(str(expected) + " ") and value != str(expected))
        path_mismatch = releases != {str(expected)}
        ok = len(values) == 1 and not mismatched and not path_mismatch
        detail = (f"modules={sum(values.values())} vermagic={values} module_dirs={sorted(releases)} "
                  f"expected_release={expected} kernel_package_hash={kernel_hash} "
                  "profiles_json_kernel_metadata=unavailable; release_verified=True")
        return verdict(ok, detail)
    mismatched = sorted(value for value in values if expected and not value.startswith(str(expected) + " ") and value != str(expected))
    path_mismatch = releases != {str(expected)}
    # A kernel-like package (kernel-extra, kernel-mod) or a hash elsewhere
    # in the record must never stand in for the exact kernel package.
    hash_mismatch = not (len(kernel_versions) == 1 and
                         kernel_versions[0].startswith((str(expected) + "~", str(expected) + "-")) and
                         re.search(r"(?<![A-Za-z0-9])" + re.escape(str(kernel_hash)) +
                                   r"(?![A-Za-z0-9])", kernel_versions[0], re.IGNORECASE))
    ok = len(values) == 1 and not mismatched and not path_mismatch and not hash_mismatch
    detail = f"modules={sum(values.values())} vermagic={values} module_dirs={sorted(releases)} expected_release={expected or 'unknown'} build_hash={kernel_hash or 'unknown'} hash_matches_kernel_package={not hash_mismatch}"
    return verdict(ok, detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("profiles_json", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.rootfs, args.profiles_json)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f"ERROR | vermagic | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
