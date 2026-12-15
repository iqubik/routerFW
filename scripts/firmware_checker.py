#!/usr/bin/env python3
"""Interactive RouterFW front end for read-only firmware checks."""
from functools import partial
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import audit_firmware as audit
import validate_build as validate
from system.lang.operator import (add_locale_option, configure_redirected_utf8, locale_option,
                                  print_frame, text, using_locale)

tr = partial(text, domain="audit")
MODES = {"imagebuilder": "Image Builder", "sourcebuilder": "Source Builder"}
RESET = "\033[0m"


def safe_text(value):
    # Не даём имени файла или отчёту вставлять свои команды терминала.
    # ZWNJ/ZWJ нужны для корректной записи фарси; они не отдают управление терминалу.
    return "".join(char if char in "\u200c\u200d" or not unicodedata.category(char).startswith("C") else "?"
                   for char in str(value))


def cells(value):
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF"
               else 1 for ch in value)


def fit(value, width, *, keep_suffix=False):
    clean = safe_text(value)
    if cells(clean) <= width:
        return clean
    room = max(0, width - 1)
    tail = []
    tail_width = 0
    if keep_suffix:
        # factory/sysupgrade, вариант файловой системы и дата должны остаться в кадре.
        tail_limit = min(32, room // 2)
        for ch in reversed(clean):
            size = cells(ch)
            if tail_width + size > tail_limit:
                break
            tail.append(ch)
            tail_width += size
        room -= tail_width
    used = 0
    chars = []
    for ch in clean:
        used += cells(ch)
        if used > room:
            break
        chars.append(ch)
    return "".join(chars) + "…" + "".join(reversed(tail))


def style(value, color, enabled):
    return f"\033[{color}m{value}{RESET}" if enabled else value


def viewport():
    size = shutil.get_terminal_size((105, 25))
    return max(28, size.columns - 3), max(1, min(12, size.lines - 12))


def color_enabled():
    return (os.environ.get("TERM") != "dumb" and not os.getenv("ROUTERFW_NO_COLOR")
            and audit.color_enabled())


def redraw(title, *, color):
    # Та же очистка видимой области, что в меню Builder; историю и пайпы не трогаем.
    if (sys.stdout.isatty() and sys.stdin.isatty() and os.environ.get("TERM") != "dumb"
            and not (os.environ.get("ROUTERFW_NO_CLEAR") or os.environ.get("ROUTERFW_NO_CLS"))):
        if os.name == "nt" and not color:
            subprocess.run(["cmd.exe", "/d", "/c", "cls"], check=False)
        else:
            print("\033[2J\033[H", end="", flush=True)
    print_frame(title, color=color)
    print()


def option(key, label, detail, color, width, *, keep_suffix=False):
    prefix = f"[{key}] "
    print("  " + style(prefix, "96", color) + fit(label, width - cells(prefix), keep_suffix=keep_suffix))
    if detail:
        print("      " + style(fit(detail, width - 4), "90", color))


def prompt(key):
    try:
        return input("  " + tr(key) + " ").strip().lower()
    except EOFError:
        raise SystemExit(0) from None


def wait():
    prompt("checker_continue")


def choose(title, items, *, label, color, info=None):
    if not items:
        print("  " + style(tr("checker_empty"), "93", color))
        wait()
        return None
    page = 0
    while True:
        width, per_page = viewport()
        count = (len(items) + per_page - 1) // per_page
        page = min(page, count - 1)
        first = page * per_page
        redraw(title, color=color)
        if info:
            print("  " + style(fit(info, width), "90", color))
        print("  " + style(tr("checker_page", page=page + 1, total=count, count=len(items)), "90", color))
        print("  " + style("─" * min(56, width), "90", color))
        for index in range(first, min(first + per_page, len(items))):
            option(str(index + 1), label(items[index]), None, color, width, keep_suffix=True)
        print()
        print("  " + tr("checker_page_keys" if count > 1 else "checker_back_key"))
        answer = prompt("checker_number")
        if answer in {"0", "b", "q"}:
            return None
        if not answer:
            return items[first]
        if answer in {"p", "n"} and count > 1:
            page = min(max(page + (1 if answer == "n" else -1), 0), count - 1)
            continue
        if re.fullmatch(r"[0-9]{1,9}", answer):
            selection = int(answer) - 1
            if first <= selection < first + per_page and selection < len(items):
                return items[selection]
        print("  " + style(tr("bad_choice"), "91", color))
        wait()


def local_item(path, base, *, directory=False):
    # Запрещаем редирект пути за рабочее дерево и reparse points в Windows.
    try:
        marker = getattr(path.lstat(), "st_file_attributes", 0)
        if path.is_symlink() or marker & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            return False
        return path.resolve().is_relative_to(base.resolve()) and (
            path.is_dir() if directory else path.is_file())
    except (OSError, RuntimeError):
        return False


def collections(root):
    output = root / "firmware_output"
    result = []
    if not local_item(output, root, directory=True):
        return result
    for mode in MODES:
        folder = output / mode
        if not local_item(folder, output, directory=True):
            continue
        for profile in folder.iterdir():
            if not local_item(profile, folder, directory=True):
                continue
            for collection in profile.iterdir():
                if local_item(collection, profile, directory=True):
                    result.append(collection)
    return sorted(result, key=lambda x: (x.stat().st_mtime_ns, x.as_posix()), reverse=True)


def profile_for(collection, root):
    snapshot = collection / validate.SNAPSHOT
    if local_item(snapshot, collection):
        data = json.loads(snapshot.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            profile = data.get("profile_id")
            target = data.get("target_profile")
            if (isinstance(profile, str) and re.fullmatch(r"[A-Za-z0-9._-]+", profile)
                    and ".." not in profile and profile not in {".", ".."}):
                # Снимок является источником ID даже при отсутствии текущего файла профиля.
                return profile, target if isinstance(target, str) else None
        raise ValueError(tr("audit_invalid_profile"))
    profile = collection.parent.name
    if (re.fullmatch(r"[A-Za-z0-9._-]+", profile) and ".." not in profile
            and local_item(root / "profiles" / f"{profile}.conf", root)):
        return profile, None
    raise ValueError(tr("audit_invalid_profile"))


def images_for(collection, target):
    metadata = collection / "profiles.json"
    if metadata.exists() and not local_item(metadata, collection):
        raise ValueError(tr("audit_invalid_image"))
    candidates = audit.image_candidates(collection, target, prefer_sysupgrade=False)
    # Отдельные загрузчики, таблицы разделов и голые ядра не являются образами для проверки rootfs.
    exclude = re.compile(r"(?:^|[-_])(?:gpt|preloader|u-boot|bl31|kernel)(?:[-_.]|$)", re.I)
    allowed = (".itb", ".bin", ".img", ".img.gz", ".tar", ".tar.gz", ".trx", ".ubi", ".fit")
    return [p for p in candidates if p.name.lower().endswith(allowed) and not exclude.search(p.name)
            and local_item(p, collection)]


def docker_for():
    candidates = ["docker"]
    if sys.platform == "linux" and (os.getenv("WSL_INTEROP") or os.getenv("WSL_DISTRO_NAME")):
        candidates.append("docker.exe")
    for candidate in candidates:
        if not shutil.which(candidate):
            continue
        try:
            result = subprocess.run([candidate, "info", "--format", "{{.ServerVersion}}"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=8, check=False)
            if result.returncode == 0:
                return candidate
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise ValueError(tr("checker_docker_unavailable"))


def report_dir(root):
    artifacts = root / "artifacts"
    folder = artifacts / "firmware_audit"
    for path in (artifacts, folder):
        if path.exists() or path.is_symlink():
            if not local_item(path, root, directory=True):
                raise ValueError(tr("checker_bad_report_dir"))
    return folder


def report_items(root):
    folder = report_dir(root)
    if not folder.is_dir():
        return []
    entries = [p for p in folder.glob("*.json") if not p.name.endswith(".rootfs-tree.json")
               and local_item(p, folder)]
    return sorted(entries, key=lambda x: (x.stat().st_mtime_ns, x.name), reverse=True)


def read_report(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError(tr("audit_report_failed"))
    status, results = data.get("status"), data.get("results")
    if status not in ("pass", "fail", "partial", "warning") or not isinstance(results, list) or not results:
        raise ValueError(tr("audit_report_failed"))
    # Пустой либо несовместимый отчёт нельзя показать как успешно пройденный аудит.
    accepted = {"pass": True, "fail": False, "unverified": False, "not_applicable": True}
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("check"), str):
            raise ValueError(tr("audit_report_failed"))
        outcome = item.get("status")
        if outcome == "warning":
            if type(item.get("ok")) is not bool:
                raise ValueError(tr("audit_report_failed"))
        elif not isinstance(outcome, str) or outcome not in accepted or item.get("ok") is not accepted[outcome]:
            raise ValueError(tr("audit_report_failed"))
    outcomes = {item["status"] for item in results}
    expected = ("fail" if "fail" in outcomes else "partial" if "unverified" in outcomes else "pass")
    if status != expected and not (expected == "pass" and status == "warning" and "warning" in outcomes):
        raise ValueError(tr("audit_report_failed"))
    return data


def quick(collection, profile, color):
    results = validate.verify(collection, profile, strict_profile=True, metadata_only=True)
    errors = unverified = 0
    for name, ok, detail in results:
        errors += ok is False
        unverified += ok is None
        if ok is None:
            status = style("[UNVERIFIED]", "93", color)
            detail = (tr("checker_ambiguous_manifests", manifests=detail) if name == "package manifest"
                      else tr("checker_missing_provides", packages=detail))
        else:
            status = style("[OK]" if ok else "[FAIL]", "92" if ok else "91", color)
        print(f"  {status} {safe_text(audit.check_label(name))}: {safe_text(detail)}")
    print()
    print("  " + tr("checker_summary", total=len(results), passed=len(results) - errors - unverified,
                     failed=errors, unverified=unverified))
    print("  " + style(tr("checker_quick_hint"), "90", color))


def operate(root=ROOT):
    color = color_enabled()
    width, _ = viewport()
    notice = ""
    while True:
        redraw(tr("checker_title"), color=color)
        print("  " + fit(tr("checker_intro"), width))
        print()
        option("1", tr("checker_quick"), tr("checker_quick_desc"), color, width)
        option("2", tr("checker_full"), tr("checker_full_desc"), color, width)
        option("3", tr("checker_history"), tr("checker_history_desc"), color, width)
        option("0", tr("checker_back"), None, color, width)
        if notice:
            print("\n  " + style(notice, "91", color))
            notice = ""
        print()
        answer = prompt("checker_command")
        if answer in {"0", "b", "q", ""}:
            return 0
        if answer not in {"1", "2", "3"}:
            notice = tr("bad_choice")
            continue
        try:
            if answer == "3":
                report = choose(tr("checker_history"), report_items(root), label=lambda x: x.name, color=color)
                if report is None:
                    continue
                data = read_report(report)
                redraw(tr("checker_history"), color=color)
                for index, line in enumerate(audit.audit_summary(data)):
                    safe = safe_text(line)
                    tone = {"pass": "92", "fail": "91"}.get(data.get("status"), "93")
                    print(style(safe, tone, color) if index == 0 else safe)
                print("\n  " + safe_text(report.relative_to(root).as_posix()))
            else:
                collection = choose(tr("checker_choose_collection"), collections(root),
                                    label=lambda p: MODES[p.parent.parent.name] + " | "
                                                    + p.parent.name + " / " + p.name, color=color)
                if collection is None:
                    continue
                profile, target = profile_for(collection, root)
                image = None
                if answer == "2":
                    image = choose(tr("checker_choose_image"), images_for(collection, target),
                                   label=lambda p: p.name, color=color, info=profile)
                    if image is None:
                        continue
                redraw(tr("checker_quick" if image is None else "checker_full"), color=color)
                print("  " + tr("summary_profile", profile=safe_text(profile)))
                print("  " + style(safe_text(collection.relative_to(root).as_posix()), "90", color))
                print()
                if image is None:
                    quick(collection, profile, color)
                else:
                    sys.stdout.flush()
                    audit.run(collection, image, profile, audit.CHECKS, report_dir(root),
                              strict_profile=True, docker_cli=docker_for())
        except (OSError, ValueError, RuntimeError, TypeError, AttributeError,
                subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print("\n  " + style(tr("checker_error"), "91", color) + " " + safe_text(error))
            if isinstance(error, subprocess.CalledProcessError) and error.stderr:
                print("  " + fit(error.stderr.strip(), width))
        print()
        wait()


def main(argv=None):
    configure_redirected_utf8()
    with using_locale(locale_option(argv)):
        parser = argparse.ArgumentParser(description=tr("checker_intro"), allow_abbrev=False)
        add_locale_option(parser)
        parser.parse_args(argv)
        try:
            return operate()
        except KeyboardInterrupt:
            print()
            return 130


if __name__ == "__main__":
    raise SystemExit(main())
