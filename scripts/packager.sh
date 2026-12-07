#!/bin/sh
# file: scripts/packager.sh
# ==============================================================================
#  OpenWrt Package Manifest Generator
#  Version: v1.2
#  Description: Генератор "чистого" списка установленных пакетов.
#               Фильтрует базу OPKG, исключая автоматические зависимости.
# ==============================================================================
#
#  НАЗНАЧЕНИЕ:
#    Создает список пакетов, установленных пользователем вручную.
#    Исключает пакеты с флагом 'Auto-Installed: yes' (зависимости).
#    Идеально подходит для переноса конфигурации в 'profiles/*.conf'
#    или создания резервной копии списка софта перед обновлением.
#
#  РЕЖИМЫ РАБОТЫ:
#    1. Live Mode (На роутере, без аргументов):
#       Вход:  /usr/lib/opkg/status
#       Выход: /etc/config/status (полное инфо) и status_lite (список имен).
#
#    2. Offline Mode (На ПК, с аргументом):
#       Вход:  Указанный файл (напр: ./packager.sh ./my_router_status)
#       Выход: *_filtered и *_lite в папке исходного файла.
# ==============================================================================

# BEGIN GENERATED POSIX TOOL I18N
# Generated from system/lang/tools.*.env.
routerfw_tool_language=${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}
case "$routerfw_tool_language" in
    RU|ru|ru[_-]*|RU[_-]*) routerfw_tool_language=ru ;;
    FA|fa|fa[_-]*|FA[_-]*) routerfw_tool_language=fa ;;
    ZH|zh|zh[_-]*|ZH[_-]*) routerfw_tool_language=zh ;;
    *) routerfw_tool_language=en ;;
esac
routerfw_tool_text() {
    case "$routerfw_tool_language:$1" in
        en:ToolPack_title) routerfw_tool_value='Package manifest generator v1.2' ;;
        en:ToolPack_missing) routerfw_tool_value='Input file not found: @1@' ;;
        en:ToolPack_full) routerfw_tool_value='Full package manifest: @1@' ;;
        en:ToolPack_short) routerfw_tool_value='Package names only: @1@' ;;
        ru:ToolPack_title) routerfw_tool_value='Генератор списка пакетов v1.2' ;;
        ru:ToolPack_missing) routerfw_tool_value='Входной файл не найден: @1@' ;;
        ru:ToolPack_full) routerfw_tool_value='Полный список пакетов: @1@' ;;
        ru:ToolPack_short) routerfw_tool_value='Только имена пакетов: @1@' ;;
        fa:ToolPack_title) routerfw_tool_value='سازندهٔ فهرست بسته‌ها v1.2' ;;
        fa:ToolPack_missing) routerfw_tool_value='پروندهٔ ورودی پیدا نشد: @1@' ;;
        fa:ToolPack_full) routerfw_tool_value='فهرست کامل بسته‌ها: @1@' ;;
        fa:ToolPack_short) routerfw_tool_value='فقط نام بسته‌ها: @1@' ;;
        zh:ToolPack_title) routerfw_tool_value='软件包清单生成器 v1.2' ;;
        zh:ToolPack_missing) routerfw_tool_value='找不到输入文件：@1@' ;;
        zh:ToolPack_full) routerfw_tool_value='完整软件包清单：@1@' ;;
        zh:ToolPack_short) routerfw_tool_value='仅含软件包名称：@1@' ;;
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
# END GENERATED POSIX TOOL I18N

printf '====== %s ======\n' "$(routerfw_tool_text ToolPack_title)"
# Проверяем, передан ли аргумент (путь к файлу)
if [ -z "${1-}" ]; then
    # --- Режим без аргументов (по умолчанию) ---
    INPUT_FILE="/usr/lib/opkg/status"
    # Куда кладем результаты
    OUT_FULL="/etc/config/status"
    OUT_LITE="/etc/config/status_lite"
else
    # --- Режим с аргументом ---
    INPUT_FILE="$1"
    
    # Проверка существования файла
    if [ ! -f "$INPUT_FILE" ]; then
        routerfw_tool_text ToolPack_missing "$INPUT_FILE" >&2
        exit 1
    fi

    # Получаем путь к папке, где лежит файл
    WORK_DIR=$(dirname "$INPUT_FILE")
    
    # Формируем пути для вывода в ту же папку
    # Используем имя status_filtered, чтобы не перезатереть исходник, если он называется status
    OUT_FULL="${WORK_DIR}/status_filtered"
    OUT_LITE="${WORK_DIR}/status_lite"
fi

# 1. Формируем фильтрованный полный список установленных пакетов
# (Убрал cat, так как awk умеет читать файлы напрямую - это быстрее и правильнее)
awk -v RS="" -v ORS="\n\n" '!/Auto-Installed: yes/' "$INPUT_FILE" > "$OUT_FULL" || exit $?
routerfw_tool_text ToolPack_full "$OUT_FULL"

# 2. Формируем краткий список
awk -v RS="" '!/Auto-Installed: yes/ {print $2}' "$INPUT_FILE" > "$OUT_LITE" || exit $?
routerfw_tool_text ToolPack_short "$OUT_LITE"
# checksum:MD5=5bd7e2ee0fd45e3541fd8e911b03f5e8