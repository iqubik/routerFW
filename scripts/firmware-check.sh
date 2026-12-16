#!/usr/bin/env bash
# Опциональная точка входа для разработчика; в архив поставки не входит.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
PYTHON_BIN="${PYTHON:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1 ||
   ! "$PYTHON_BIN" -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    # Читаем каталог как данные: Python в этой ветке недоступен.
    locale=
    for candidate in "${SYS_LANG:-}" "${ROUTERFW_LANG:-}" "${LC_ALL:-}" "${LC_MESSAGES:-}" "${LANG:-}"; do
        locale=${candidate%%[-_.@]*}
        case "${locale,,}" in ru|en|fa|zh) break ;; *) locale= ;; esac
    done
    expect_lang=0
    for arg in "$@"; do
        [[ "$arg" != -- ]] || break
        candidate=
        if ((expect_lang)); then candidate=$arg; fi
        if [[ "$arg" == --lang=* ]]; then candidate=${arg#*=}; fi
        case "${candidate,,}" in ru|en|fa|zh) locale=$candidate ;; esac
        expect_lang=0
        if [[ "$arg" == --lang ]]; then expect_lang=1; fi
    done
    locale=${locale:-ru}
    key=cli_boot_no_python
    message="routerFW:bootstrap:$key"
    catalog="$ROOT/system/lang/cli.${locale,,}.env"
    if [[ -r "$catalog" ]]; then
        mapfile -t lines < "$catalog"
        for line in "${lines[@]}"; do
            name=${line%%=*}
            value=${line#*=}
            if [[ "$name" == "$key" && -n "$value" ]]; then
                message=${value%$'\r'}
                break
            fi
        done
    fi
    printf '[ERROR] %s\n' "$message" >&2
    exit 2
fi
exec "$PYTHON_BIN" -B "$ROOT/scripts/firmware_checker.py" "$@"
