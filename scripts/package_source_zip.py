#!/usr/bin/env python3
# file: package_source_zip.py
"""Export the routerFW source tree for review without firmware/build artefacts.

Standalone optional tool (Python >=3.10); the routerFW builders do not require Python.
No Git index changes, no reads of excluded file contents and no private keys.
The optional directory inventory lists non-private excluded paths by name.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from system.lang.operator import (
    add_locale_option, configure_redirected_utf8, locale_option, text, using_locale,
)

# Prune before recursion. The six explicitly requested heavy directories are
# included here along with generated/test/cache environments.
EXCLUDED_DIRS = frozenset({
    ".git", "firmware_output", "builds", "bck", "nw_test", "nl_test",
    "artifacts", ".docker_tmp", "tmp_test_runtime", "temp_packer_sh",
    "tmp", "output", "dist", "build", "coverage", "__pycache__",
    ".venv", "venv", ".tox", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".cache", ".idea", ".vscode", "node_modules",
    "reverse", "temp", ".tmp",
})
# These are build-customization/user-data trees, not the routerFW core source.
# Opt-in is possible, but key material and local secrets are ALWAYS excluded.
CUSTOM_DIRS = frozenset({
    "custom_files", "custom_packages", "custom_patches", "src_packages",
})
CHECKER_SOURCES = frozenset({"checker.bat", "checker.py", "findsni.sh", "readme.md"})
SECRET_DIRS = frozenset({
    ".routerfw-update",  # Журнал и резервные копии пользовательской установки.
    "keys", ".ssh", ".gnupg", ".aws", ".azure", ".kube",
})
SECRET_FILENAMES = frozenset({
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials.json",
})
SECRET_SUFFIXES = frozenset({
    ".pem", ".key", ".p12", ".pfx", ".kdbx",
})
SAFE_DOTENV_NAMES = frozenset({
    ".env.example", ".env.sample", ".env.template",
})
# Generated distributables/firmware and archives are not source. In particular
# this excludes the resulting routerFW_source.zip on a subsequent run.
ARTIFACT_SUFFIXES = frozenset({
    ".zip", ".7z", ".rar", ".jpa", ".jps", ".gz", ".xz", ".zst",
    ".bz2", ".tgz", ".tar", ".iso", ".vhdx", ".qcow2", ".img",
    ".bin", ".ipk", ".apk", ".deb", ".rpm", ".o", ".obj",
    ".so", ".dll", ".exe", ".pyc", ".log", ".tmp",
})
# Keep scratch files/logs out; generated unpackers are part of the source distribution.
EXCLUDED_ROOT_FILES = frozenset({"debug.md", "active.diff.patch"})
TRASH_FILES = frozenset({"thumbs.db", "desktop.ini"})
PRIVATE_NAME_RE = re.compile(r"(?:^|[._-])(?:private|local|credentials|secrets?)(?:[._-]|$)", re.I)
GENERATED_DIR_RE = re.compile(r"^(?:temp_packer_|tester_tmp_|\.tmp_)", re.I)
GENERATED_FILE_RE = re.compile(r"^(?:tester_log_.*\.md|tester_tmp_.*|routerfw_(?:linux|win)dockerbuilder_.*)$", re.I)
DEFAULT_MAX_FILE_MIB = 4
TREE_INDEX_NAME = "SOURCE_TREE_INDEX.txt"
DEFAULT_TREE_MAX_ENTRIES = 250_000


class SourcePackagingError(RuntimeError):
    """Packaging failed; any existing output must remain untouched."""


def _is_secret_path(relative: Path) -> bool:
    parts = relative.parts
    if any(part.casefold() in SECRET_DIRS for part in parts[:-1]):
        return True
    name = relative.name.casefold()
    if name in SECRET_FILENAMES or relative.suffix.casefold() in SECRET_SUFFIXES:
        return True
    if (name == ".env" or name.startswith(".env.")) and name not in SAFE_DOTENV_NAMES:
        return True
    if name.startswith("~$") or name.endswith(".routerfw.bak"):
        return True
    return any(PRIVATE_NAME_RE.search(part) for part in parts)


def _is_checker_child(relative: Path) -> bool:
    return (len(relative.parts) > 2
            and relative.parts[0].casefold() == "scripts"
            and relative.parts[1].casefold() == "checker")


def _is_checker_asset(relative: Path) -> bool:
    return (_is_checker_child(relative)
            and (len(relative.parts) != 3 or relative.name.casefold() not in CHECKER_SOURCES))


def _skip_dir(name: str, relative: Path, include_custom: bool) -> bool:
    lower = name.casefold()
    if lower in EXCLUDED_DIRS or lower in SECRET_DIRS or GENERATED_DIR_RE.match(lower):
        return True
    if relative.as_posix().casefold() == "tools/runtime/python313" or _is_checker_child(relative):
        return True
    if not include_custom and len(relative.parts) == 1 and lower in CUSTOM_DIRS:
        return True
    return _is_secret_path(relative / "placeholder")


def _skip_file(relative: Path, file_size: int, max_bytes: int) -> str | None:
    name = relative.name.casefold()
    if name == ".git":
        return "git_metadata"
    if name in TRASH_FILES or (len(relative.parts) == 1 and name in EXCLUDED_ROOT_FILES) or GENERATED_FILE_RE.match(name):
        return "generated"
    if _is_checker_asset(relative) or relative.suffix.casefold() in ARTIFACT_SUFFIXES:
        return "artifact"
    if _is_secret_path(relative):
        return "secret"
    if file_size > max_bytes:
        return "large"
    return None


def collect_source_files(root: Path, *, include_custom: bool = False,
                         max_file_mib: int = DEFAULT_MAX_FILE_MIB) -> tuple[list[Path], collections.Counter[str]]:
    """Collect files without entering excluded directories or following symlinks."""
    root = root.resolve()
    if not root.is_dir():
        raise SourcePackagingError(text("zip_root_missing", path=root))
    if max_file_mib < 1:
        raise SourcePackagingError(text("zip_min_file_limit"))

    max_bytes = max_file_mib * 1024 * 1024
    files: list[Path] = []
    skipped: collections.Counter[str] = collections.Counter()
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as handle:
                entries = sorted(handle, key=lambda entry: (entry.name.casefold(), entry.name))
        except OSError as exc:
            raise SourcePackagingError(text("zip_directory_error", path=directory, error=exc)) from exc

        child_dirs: list[Path] = []
        for entry in entries:
            path = Path(entry.path)
            rel = path.relative_to(root)
            try:
                if entry.is_symlink():
                    skipped["symlink"] += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if _skip_dir(entry.name, rel, include_custom):
                        skipped["directory"] += 1
                    else:
                        child_dirs.append(path)
                elif entry.is_file(follow_symlinks=False):
                    reason = _skip_file(rel, entry.stat(follow_symlinks=False).st_size, max_bytes)
                    if reason:
                        skipped[reason] += 1
                    else:
                        files.append(path)
            except OSError as exc:
                raise SourcePackagingError(text("zip_check_error", path=rel, error=exc)) from exc
        stack.extend(reversed(child_dirs))

    files.sort(key=lambda p: (p.relative_to(root).as_posix().casefold(), p.relative_to(root).as_posix()))
    return files, skipped


def _iter_full_tree(root: Path, included: set[str], temporary: Path,
                    max_entries: int):
    """Stream project paths, including excluded payload names, but never .git.

    Symlinks are listed by name without following them. Git metadata is pruned
    before recursion and does not count towards the entry limit. Recognized
    private paths are omitted; other excluded paths are inventoried by name.
    """
    if max_entries < 1:
        raise SourcePackagingError(text("zip_min_tree_limit"))
    yield "# routerFW source-tree inventory (path names only; UTF-8; relative to repository root)\n"
    yield "# DIR=directory; FILE+=bytes included; FILE-=metadata only; LINK=symlink not followed\n"
    yield "# Excluded paths may be listed without contents; .git, recognized private paths and local checker data are omitted.\n"
    yield "# WARNING: path names can also reveal confidential information. Review before sharing.\n"
    yield "# Generated during export; this index and the output ZIP are not source files.\n"
    custom_parents = {
        "/".join(parts[:index])
        for name in included
        if (parts := name.split("/"))[0].casefold() in CUSTOM_DIRS
        for index in range(1, len(parts))
    }
    count = 0
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as scan:
                entries = sorted(scan, key=lambda entry: (entry.name.casefold(), entry.name))
        except OSError as exc:
            rel = directory.relative_to(root).as_posix()
            raise SourcePackagingError(
                text("zip_tree_read_error", path=rel, error=exc)
            ) from exc

        child_dirs = []
        for entry in entries:
            if entry.name.casefold() == ".git":
                continue
            path = Path(entry.path)
            if path == temporary:
                # The archive currently being built is not part of the input snapshot.
                continue
            relative = path.relative_to(root)
            rel = relative.as_posix()
            if (entry.name.casefold() in SECRET_DIRS or _is_secret_path(relative)
                    or _is_checker_asset(relative)
                    or (relative.parts[0].casefold() in CUSTOM_DIRS
                        and rel not in included and rel not in custom_parents)):
                continue
            count += 1
            if count > max_entries:
                raise SourcePackagingError(
                    text("zip_tree_limit_error", limit=max_entries)
                )
            try:
                if entry.is_symlink():
                    kind = "LINK"
                elif entry.is_dir(follow_symlinks=False):
                    kind = "DIR"
                    child_dirs.append(path)
                elif entry.is_file(follow_symlinks=False):
                    kind = "FILE+" if rel in included else "FILE-"
                else:
                    kind = "OTHER"
            except OSError as exc:
                raise SourcePackagingError(text("zip_path_type_error", path=rel, error=exc)) from exc
            # JSON string escapes tabs/newlines in unusual names without losing Unicode.
            yield f"{kind}\t{json.dumps(rel, ensure_ascii=False)}\n"
        stack.extend(reversed(child_dirs))


def _verify_archive(archive: Path, expected: list[str]) -> None:
    """Check CRC, exact paths, count, duplicate names, and exclusion policy."""
    try:
        with zipfile.ZipFile(archive, "r") as zf:
            bad = zf.testzip()
            if bad:
                raise SourcePackagingError(text("zip_crc_error", path=bad))
            actual = [info.filename for info in zf.infolist()]
    except (OSError, zipfile.BadZipFile) as exc:
        raise SourcePackagingError(text("zip_read_error", error=exc)) from exc

    if actual != expected or len(set(name.casefold() for name in actual)) != len(actual):
        raise SourcePackagingError(text("zip_contents_error"))
    for name in actual:
        relative = Path(name)
        if name.startswith("/") or "\\" in name or ".." in relative.parts:
            raise SourcePackagingError(text("zip_unsafe_member", path=name))
        if any(part.casefold() in EXCLUDED_DIRS | SECRET_DIRS for part in relative.parts[:-1]):
            raise SourcePackagingError(text("zip_blocked_directory", path=name))
        if _skip_file(relative, 0, 2**63) is not None:
            raise SourcePackagingError(text("zip_blocked_file", path=name))


def create_source_zip(root: Path, archive: Path, *, include_custom: bool = False,
                      max_file_mib: int = DEFAULT_MAX_FILE_MIB,
                      include_tree: bool = True,
                      tree_max_entries: int = DEFAULT_TREE_MAX_ENTRIES) -> dict[str, object]:
    """Write/verify a temporary .zip, then atomically replace the final output."""
    root = root.resolve()
    archive = archive.resolve()
    files, skipped = collect_source_files(root, include_custom=include_custom, max_file_mib=max_file_mib)
    if not files:
        raise SourcePackagingError(text("zip_sources_missing"))
    expected = [path.relative_to(root).as_posix() for path in files]
    if len({name.casefold() for name in expected}) != len(expected):
        raise SourcePackagingError(text("zip_case_collision"))
    if include_tree and TREE_INDEX_NAME.casefold() in {name.casefold() for name in expected}:
        raise SourcePackagingError(text("zip_reserved_file", path=TREE_INDEX_NAME))
    if include_tree and tree_max_entries < 1:
        raise SourcePackagingError(text("zip_min_tree_limit"))

    archive.parent.mkdir(parents=True, exist_ok=True)
    # The temporary file MUST have .zip extension. PowerShell/ZIP integrations
    # may reject an intermediate name ending in .new.
    temporary = archive.with_name(f".{archive.stem}.{uuid.uuid4().hex}.tmp.zip")
    total = sum(p.stat().st_size for p in files)
    print("[routerFW] " + text("zip_input_summary", count=len(files), size=total / 1048576), flush=True)
    if include_custom:
        print("[WARN] " + text("zip_custom_warning"), flush=True)

    try:
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as zf:
            for path, name in zip(files, expected):
                try:
                    zf.write(path, arcname=name)
                except OSError as exc:
                    raise SourcePackagingError(text("zip_source_error", path=name, error=exc)) from exc
            if include_tree:
                with zf.open(TREE_INDEX_NAME, "w", force_zip64=True) as index:
                    for line in _iter_full_tree(root, set(expected), temporary, tree_max_entries):
                        index.write(line.encode("utf-8"))
        _verify_archive(temporary, expected + ([TREE_INDEX_NAME] if include_tree else []))
        os.replace(temporary, archive)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    print("[routerFW] " + text("zip_verified", count=len(expected)), flush=True)
    if include_tree:
        print("[routerFW] " + text("zip_inventory"), flush=True)
        print("[WARN] " + text("zip_inventory_warning"), flush=True)
    print("[routerFW] " + text("zip_skipped", counts=", ".join(f"{k}={v}" for k, v in sorted(skipped.items()))
                              or text("zip_skip_none")), flush=True)
    if skipped["large"]:
        print("[WARN] " + text("zip_large", count=skipped["large"], limit=max_file_mib), flush=True)
    return {"archive": archive, "files": len(expected), "bytes": archive.stat().st_size,
            "tree": include_tree, "skipped": dict(skipped)}


def _ask_overwrite(archive: Path) -> bool:
    while True:
        try:
            answer = input("[WARN] " + text("zip_overwrite", path=archive) + " ").strip().casefold()
        except EOFError as exc:
            raise SourcePackagingError(text("zip_no_input")) from exc
        if answer in ("", "y", "yes", "д", "да"):
            return True
        if answer in ("n", "no", "н", "нет"):
            return False
        print(text("zip_overwrite_retry"))


def _print_green_archive(archive: Path) -> None:
    message = text("zip_archive", path=archive)
    if os.name == "nt" and sys.stdout.isatty():
        # Windows Console API supports colour even with VT sequences disabled.
        try:
            import ctypes
            from ctypes import wintypes

            class COORD(ctypes.Structure):
                _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

            class SMALL_RECT(ctypes.Structure):
                _fields_ = [("Left", wintypes.SHORT), ("Top", wintypes.SHORT),
                            ("Right", wintypes.SHORT), ("Bottom", wintypes.SHORT)]

            class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
                _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD),
                            ("wAttributes", wintypes.WORD), ("srWindow", SMALL_RECT),
                            ("dwMaximumWindowSize", COORD)]

            k32 = ctypes.windll.kernel32
            handle = k32.GetStdHandle(-11)
            info = CONSOLE_SCREEN_BUFFER_INFO()
            if k32.GetConsoleScreenBufferInfo(handle, ctypes.byref(info)):
                old = info.wAttributes
                try:
                    k32.SetConsoleTextAttribute(handle, 0x0A)
                    print(message, flush=True)
                finally:
                    k32.SetConsoleTextAttribute(handle, old)
                return
        except (OSError, AttributeError):
            pass
    if sys.stdout.isatty():
        print(f"\x1b[92m{message}\x1b[0m", flush=True)
    else:
        print(message, flush=True)


def _unique_filename(root: Path) -> Path:
    suffix = datetime.now().strftime("%Y%m%d_%H%M%S")
    return root / f"routerFW_source_{suffix}_{uuid.uuid4().hex[:6]}.zip"


def main(argv: list[str] | None = None) -> int:
    with using_locale(locale_option(argv)):
        return _run(argv)


def _run(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=text("zip_desc"))
    add_locale_option(parser)
    parser.add_argument("--root", type=Path, default=ROOT,
                        help=text("zip_help_root"))
    parser.add_argument("--output", type=Path, help=text("zip_help_output"))
    parser.add_argument("--unique", action="store_true", help=text("zip_help_unique"))
    parser.add_argument("--menu", action="store_true", help=text("zip_help_menu"))
    parser.add_argument("--include-custom", action="store_true",
                        help=text("zip_help_custom"))
    parser.add_argument("--max-file-mib", type=int, default=DEFAULT_MAX_FILE_MIB,
                        help=text("zip_help_limit", limit=DEFAULT_MAX_FILE_MIB))
    parser.add_argument("--yes", "-y", action="store_true", help=text("zip_help_yes"))
    parser.add_argument("--no-tree", action="store_true",
                        help=text("zip_help_no_tree"))
    parser.add_argument("--tree-max-entries", type=int, default=DEFAULT_TREE_MAX_ENTRIES,
                        help=text("zip_help_tree_limit", limit=DEFAULT_TREE_MAX_ENTRIES))
    args = parser.parse_args(argv)
    if args.menu:
        try:
            print(text("zip_menu_title"))
            print(text("zip_menu_unique"))
            print(text("zip_menu_regular"))
            print(text("zip_menu_exit"))
            choice = input(text("zip_menu_choice") + " ").strip().translate(str.maketrans("۰۱۲", "012"))
            if choice in {"", "0"}:
                return 0
            if choice not in {"1", "2"}:
                parser.error(text("zip_menu_invalid"))
            if not args.output:
                args.unique = choice == "1"
            args.no_tree = args.no_tree or input(text("zip_menu_tree") + " ").strip().lower() in {"y", "д"}
        except (EOFError, KeyboardInterrupt):
            return 130
    root = args.root.resolve()
    if args.output and args.unique:
        parser.error(text("zip_bad_combo"))
    output = args.output.resolve() if args.output else (_unique_filename(root) if args.unique else root / "routerFW_source.zip")
    if output.suffix.casefold() != ".zip":
        parser.error(text("zip_bad_suffix"))

    try:
        if output.exists() and not args.yes and not _ask_overwrite(output):
            print("[INFO] " + text("zip_cancelled"), flush=True)
            return 0
        result = create_source_zip(root, output, include_custom=args.include_custom,
                                   max_file_mib=args.max_file_mib,
                                   include_tree=not args.no_tree,
                                   tree_max_entries=args.tree_max_entries)
    except (SourcePackagingError, OSError, zipfile.BadZipFile) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 1

    print("[routerFW] " + text("zip_size", size=result["bytes"] / 1048576), flush=True)
    _print_green_archive(output)
    print("[WARN] " + text("zip_privacy"), flush=True)
    return 0


if __name__ == "__main__":
    configure_redirected_utf8()
    raise SystemExit(main())
