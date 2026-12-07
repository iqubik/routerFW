#!/usr/bin/env python3
# file: scripts/firmware_audit/check_runtime.py
"""Check dynamic ELF interpreters, runtime libraries, paths and permissions."""
import json
import os
import posixpath
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess

from rootfs_inventory import inventory_sha256, validate_inventory
from check_packages import installed_packages


def _resolve_with_trace(path, entries):
    raw = str(path)
    pending = raw.split("/")
    resolved = []
    traversed_directories = []
    links = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not resolved:
                return None
            traversed_directories.append("/".join(resolved))
            resolved.pop()
            continue
        traversed_directories.append("/".join(resolved))
        candidate = "/".join((*resolved, part))
        entry = entries.get(candidate)
        if entry is None:
            return None
        if entry["type"] == "symlink":
            links += 1
            if links > 40:
                return None
            target = entry.get("target")
            if not isinstance(target, str) or not target or "\0" in target:
                return None
            if target.startswith("/"):
                resolved = []
            pending = target.split("/") + pending
            continue
        if pending and entry["type"] != "directory":
            return None
        resolved.append(part)
    final = "/".join(resolved)
    entry = entries.get(final)
    return (final, entry, traversed_directories) if entry is not None else None


def _resolve(path, entries):
    """Resolve a rootfs path without exposing the traversal trace to callers."""
    result = _resolve_with_trace(path, entries)
    return result[:2] if result is not None else None


def _accessible(path, entries, required_bits):
    resolved = _resolve_with_trace(path, entries)
    if resolved is None:
        return False, "missing, dangling, looping, or escaping path"
    final, entry, traversed_directories = resolved
    for directory in traversed_directories:
        if not directory:
            continue
        parent = entries.get(directory)
        if parent is None or parent.get("type") != "directory":
            return False, "path has a non-directory ancestor"
        if int(parent.get("mode", 0)) & 0o001 == 0:
            return False, f"directory /{directory} lacks other-search permission"
    if entry.get("type") != "file":
        return False, "resolved path is not a regular file"
    mode = int(entry.get("mode", 0))
    if mode & required_bits != required_bits:
        return False, f"resolved file /{final} mode {mode:04o} lacks required other bits {required_bits:04o}"
    return True, f"/{final} is accessible (mode {mode:04o})"


def audit_inventory(inventory, elf_records):
    """Evaluate saved rootfs inventory plus readelf-derived ELF dependencies."""
    if isinstance(inventory, (str, Path)):
        inventory = json.loads(Path(inventory).read_text(encoding="utf-8"))
    if not isinstance(inventory, dict):
        raise ValueError("rootfs inventory must be an object")
    expected_hash = inventory.get("rootfs_tree_sha256")
    entries_list = validate_inventory(inventory, expected_hash)
    entries = {item["path"]: item for item in entries_list}
    if not isinstance(elf_records, list) or not elf_records:
        raise ValueError("ELF dependency evidence is missing")

    failures = []
    checked = 0
    for record in elf_records:
        if not isinstance(record, dict):
            failures.append("malformed ELF dependency record")
            continue
        elf_path = record.get("path")
        interpreter = record.get("interpreter")
        needed = record.get("needed", [])
        if (not isinstance(elf_path, str) or not isinstance(needed, list) or
                (interpreter is not None and not isinstance(interpreter, str))):
            failures.append("malformed ELF path/interpreter/needed fields")
            continue
        if interpreter:
            checked += 1
            executable = _resolve("/" + elf_path.lstrip("/"), entries)
            if executable is None or executable[1].get("type") != "file":
                failures.append(f"{elf_path}: executable is missing or not a regular file")
            elif int(executable[1].get("mode", 0)) & 0o111 == 0:
                failures.append(f"{elf_path}: ELF has no owner/group/other execute permission")
            checked += 1
            ok, detail = _accessible(interpreter, entries, 0o001)
            if not ok:
                failures.append(f"{elf_path}: interpreter {interpreter}: {detail}")
        for library in needed:
            if not isinstance(library, str) or not re.fullmatch(r"[^/\x00]+", library):
                failures.append(f"{elf_path}: invalid DT_NEEDED entry {library!r}")
                continue
            search_paths = record.get("search_paths", [])
            if not isinstance(search_paths, list) or not all(isinstance(item, str) for item in search_paths):
                failures.append(f"{elf_path}: malformed ELF search paths")
                continue
            candidates = [f"{directory.strip('/')}/{library}" for directory in search_paths]
            candidates.extend((f"lib/{library}", f"usr/lib/{library}"))
            resolved = next((candidate for candidate in candidates
                             if _resolve("/" + candidate, entries) is not None), None)
            checked += 1
            if resolved is None:
                failures.append(f"{elf_path}: DT_NEEDED {library} is absent from /lib and /usr/lib")
                continue
            ok, detail = _accessible("/" + resolved, entries, 0o004)
            if not ok:
                failures.append(f"{elf_path}: DT_NEEDED {library}: {detail}")

    dynamic_executables = [record for record in elf_records
                           if isinstance(record, dict) and record.get("interpreter")]
    not_applicable = not dynamic_executables and not failures
    return {
        "check": "runtime ELF dependencies",
        "ok": not failures,
        "status": "fail" if failures else "not_applicable" if not_applicable else "pass",
        "detail": ("no dynamically linked ELF executable; loader permission check is not applicable"
                   if not_applicable else
                   f"{len(elf_records)} ELF files; {checked} interpreter/library checks passed"
                   if not failures else "; ".join(failures[:20])),
        "evidence": {"rootfs_tree_sha256": expected_hash,
                     "elf_count": len(elf_records), "dependency_checks": checked,
                     "dynamic_executable_count": len(dynamic_executables),
                     "loader_check": "not_applicable" if not dynamic_executables else "applicable",
                     "elfs": elf_records, "failures": failures},
    }


def audit(rootfs, inventory):
    """Read ELF metadata without executing firmware binaries, then evaluate it."""
    rootfs = Path(rootfs)
    elf_records = []
    for directory, _dirs, files in os.walk(rootfs, followlinks=False):
        for name in files:
            path = Path(directory) / name
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_size < 4:
                    continue
                with path.open("rb") as stream:
                    if stream.read(4) != b"\x7fELF":
                        continue
            except OSError as error:
                return {"check": "runtime ELF dependencies", "ok": False, "status": "fail",
                        "detail": f"cannot inspect ELF candidate {path.relative_to(rootfs)}: {error}"}
            relative = path.relative_to(rootfs).as_posix()
            try:
                result = subprocess.run(["readelf", "-lW", "-dW", str(path)],
                                        capture_output=True, text=True, errors="replace", timeout=20)
            except (OSError, subprocess.TimeoutExpired) as error:
                return {"check": "runtime ELF dependencies", "ok": False, "status": "fail",
                        "detail": f"readelf failed for {relative}: {error}"}
            if result.returncode:
                return {"check": "runtime ELF dependencies", "ok": False, "status": "fail",
                        "detail": f"readelf rejected ELF {relative}: {result.stderr.strip()[:300]}"}
            interpreter_match = re.search(r"Requesting program interpreter:\s*([^\]]+)\]", result.stdout)
            needed = re.findall(r"\(NEEDED\).*?Shared library:\s*\[([^\]]+)\]", result.stdout)
            runpath = re.search(r"\(RUNPATH\).*?Library runpath:\s*\[([^\]]*)\]", result.stdout)
            rpath = re.search(r"\(RPATH\).*?Library rpath:\s*\[([^\]]*)\]", result.stdout)
            path_match = runpath or rpath
            search_paths = []
            if path_match:
                origin = "/" + PurePosixPath(relative).parent.as_posix()
                for item in path_match.group(1).split(":"):
                    item = item.replace("${ORIGIN}", origin).replace("$ORIGIN", origin)
                    item = item.replace("${LIB}", "lib").replace("$LIB", "lib")
                    if "$" in item:
                        continue
                    if not item.startswith("/"):
                        item = posixpath.join(origin, item)
                    item = posixpath.normpath(item)
                    if item.startswith("/") and ".." not in PurePosixPath(item).parts:
                        search_paths.append(item)
            elf_records.append({"path": relative,
                                "interpreter": interpreter_match.group(1).strip() if interpreter_match else None,
                                "needed": sorted(set(needed)),
                                "search_paths": search_paths})
    return audit_inventory(inventory, elf_records)


def audit_external_toolchain_package(rootfs, inventory):
    """Check APK database/list/rootfs agreement for OpenWrt's external libgcc package."""
    rootfs = Path(rootfs)
    entries = {item["path"]: item for item in inventory.get("entries", [])}
    packages, database = installed_packages(rootfs)
    package_list = rootfs / "lib/apk/packages/libgcc1.list"
    safe_root = rootfs.resolve()
    if database == "opkg":
        return {"check": "external GCC runtime package", "ok": True,
                "status": "not_applicable",
                "detail": "OPKG package databases do not use the APK libgcc1 file-list contract",
                "evidence": {"database": database}}
    if (database != "apk" or "libgcc1" not in packages or package_list.is_symlink()
            or not package_list.is_file() or not package_list.resolve().is_relative_to(safe_root)):
        return {"check": "external GCC runtime package", "ok": False, "status": "fail",
                "detail": "libgcc1 APK database entry or safe package file list is missing"}
    listed = []
    for raw in package_list.read_text(encoding="utf-8", errors="replace").splitlines():
        name = raw.strip()
        if name.startswith("/"):
            name = name.lstrip("/")
        while name.startswith("./"):
            name = name[2:]
        if not name or name.startswith("/") or ".." in PurePosixPath(name).parts:
            return {"check": "external GCC runtime package", "ok": False, "status": "fail",
                    "detail": f"libgcc1 APK file list has an unsafe path: {raw!r}"}
        listed.append(name)
    if len(listed) != len(set(listed)):
        return {"check": "external GCC runtime package", "ok": False, "status": "fail",
                "detail": "libgcc1 APK file list contains duplicate paths"}
    missing = sorted(set(listed) - entries.keys())
    runtime = "lib/libgcc_s.so.1"
    if missing:
        detail = f"libgcc1 package file list references missing rootfs entries: {missing[:20]}"
        return {"check": "external GCC runtime package", "ok": False, "status": "fail", "detail": detail}
    if runtime not in entries or runtime not in listed or entries[runtime].get("type") != "file":
        return {"check": "external GCC runtime package", "ok": False, "status": "fail",
                "detail": "versioned libgcc runtime is absent or not a regular file in rootfs/libgcc1.list"}
    if "lib/libgcc_s.so" in entries or "lib/libgcc_s.so" in listed:
        return {"check": "external GCC runtime package", "ok": False, "status": "fail",
                "detail": "unversioned libgcc_s.so linker script was packaged into the runtime rootfs"}
    return {"check": "external GCC runtime package", "ok": True, "status": "pass",
            "detail": f"APK libgcc1 {packages['libgcc1']} file list matches {len(listed)} rootfs entries; only versioned runtime is installed",
            "evidence": {"database": database, "package_version": packages["libgcc1"],
                         "listed_paths": sorted(set(listed)), "runtime": runtime}}
