#!/usr/bin/env python3
"""Embed UTF-8 message tables in POSIX scripts that also run via wget | sh."""
# file: scripts/generate_posix_tools_i18n.py
import argparse
from collections import Counter
from pathlib import Path
import re
import shlex

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system" / "lang"
LOCALES = ("en", "ru", "fa", "zh")
TARGETS = {"diag": "ToolDiag_", "show_pkgs": "ToolPkgs_",
           "packager": "ToolPack_", "upgrade": "ToolUpgrade_"}
START = "# BEGIN GENERATED POSIX TOOL I18N"
END = "# END GENERATED POSIX TOOL I18N"
TOKEN = re.compile(r"@[1-3]@")
STARTUP = r'''
routerfw_tool_language=${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}
case "$routerfw_tool_language" in
    RU|ru|ru[_-]*|RU[_-]*) routerfw_tool_language=ru ;;
    FA|fa|fa[_-]*|FA[_-]*) routerfw_tool_language=fa ;;
    ZH|zh|zh[_-]*|ZH[_-]*) routerfw_tool_language=zh ;;
    *) routerfw_tool_language=en ;;
esac
routerfw_tool_text() {
    case "$routerfw_tool_language:$1" in
'''
ENDUP = r'''
        *) printf '[i18n:%s]\n' "$1" >&2; return 1 ;;
    esac
    shift
    # Substitute values literally. A value may itself contain @1@ or backslashes.
    while :; do
        case "$routerfw_tool_value" in
            *@[123]@*)
                routerfw_tool_prefix=${routerfw_tool_value%%@[123]@*}
                printf '%s' "$routerfw_tool_prefix"
                case "${routerfw_tool_value#"$routerfw_tool_prefix"}" in
                    @1@*) printf '%s' "${1-}" ;;
                    @2@*) printf '%s' "${2-}" ;;
                    @3@*) printf '%s' "${3-}" ;;
                esac
                routerfw_tool_value=${routerfw_tool_value#*@[123]@}
                ;;
            *) printf '%s\n' "$routerfw_tool_value"; return 0 ;;
        esac
    done
}
'''


def read_catalog(path):
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", key) or not value.strip() or key in result:
            raise ValueError(f"{path}: {key}")
        result[key] = value
    return result


def generate(check_only=False):
    catalogs = {loc: read_catalog(LANG / f"tools.{loc}.env") for loc in LOCALES}
    for path in catalogs.values():
        if set(path) != set(catalogs["en"]):
            raise ValueError("POSIX_I18N_KEY_PARITY")
        for key in path:
            if Counter(TOKEN.findall(path[key])) != Counter(TOKEN.findall(catalogs["en"][key])):
                raise ValueError(f"POSIX_I18N_PLACEHOLDER_PARITY: {key}")
    stale = []
    for filename, prefix in TARGETS.items():
        path = ROOT / "scripts" / f"{filename}.sh"
        source = path.read_text(encoding="utf-8")
        rows = []
        for loc, messages in catalogs.items():
            for key, value in messages.items():
                if key.startswith(prefix):
                    rows.append(f"        {loc}:{key}) routerfw_tool_value={shlex.quote(value)} ;;")
        generated = START + "\n# Generated from system/lang/tools.*.env.\n" + STARTUP.lstrip("\n")
        generated += "\n".join(rows) + "\n" + ENDUP.lstrip("\n") + END
        new, count = re.subn(re.escape(START) + r".*?" + re.escape(END),
                             lambda _: generated, source, flags=re.S)
        if count != 1:
            raise ValueError(f"POSIX_I18N_MARKERS: {path}")
        if new != source:
            stale.append(path.name)
            if not check_only:
                path.write_text(new, encoding="utf-8", newline="\n")
    return stale


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = generate(args.check)
    if args.check and stale:
        parser.exit(1, "POSIX_I18N_STALE: " + ", ".join(stale) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
