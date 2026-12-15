#!/bin/bash
# file: system/lang/helper.sh
# Non-executable UTF-8 data reader for user-facing helper messages.
declare -A HUI_MESSAGES=()

hui_init() {
    local language="${1:-EN}" domain="${2:-helper}" line key value file
    language="${language^^}"
    HUI_MESSAGES=()
    case "$language" in RU|EN|FA|ZH) ;; *) language=EN ;; esac
    file="${BASH_SOURCE[0]%/*}/$domain.${language,,}.env"
    [ -r "$file" ] || { printf '[i18n] %s\n' "$file" >&2; return 1; }
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        [[ "$line" != \#* && "$line" == *=* ]] || continue
        key="${line%%=*}"
        value="${line#*=}"
        [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && HUI_MESSAGES["$key"]="$value"
    done < "$file"
    # После частичного обновления старому словарю могут не хватать подписей
    # итогов. Не заменяем готовые переводы и не скрываем ошибки других ключей.
    if [[ "$domain" == helper ]]; then
        if [[ "$language" == RU ]]; then
            : "${HUI_MESSAGES[Result_Checked]:=ПРОВЕРЕНО}"
            : "${HUI_MESSAGES[Result_Imported]:=ИМПОРТИРОВАНО}"
            : "${HUI_MESSAGES[Result_Skipped]:=ПРОПУЩЕНО}"
            : "${HUI_MESSAGES[Result_Error]:=ОШИБКА}"
            : "${HUI_MESSAGES[Result_Warning]:=ПРЕДУПРЕЖДЕНИЕ}"
            : "${HUI_MESSAGES[Result_Pending]:=НЕ ОБРАБОТАНО}"
            : "${HUI_MESSAGES[Result_Declined]:=нет подтверждения}"
            : "${HUI_MESSAGES[Result_Interrupted]:=операция профиля прервана}"
        else
            : "${HUI_MESSAGES[Result_Checked]:=CHECKED}"
            : "${HUI_MESSAGES[Result_Imported]:=IMPORTED}"
            : "${HUI_MESSAGES[Result_Skipped]:=SKIPPED}"
            : "${HUI_MESSAGES[Result_Error]:=ERROR}"
            : "${HUI_MESSAGES[Result_Warning]:=WARNING}"
            : "${HUI_MESSAGES[Result_Pending]:=NOT PROCESSED}"
            : "${HUI_MESSAGES[Result_Declined]:=confirmation declined}"
            : "${HUI_MESSAGES[Result_Interrupted]:=profile operation interrupted}"
        fi
    fi
    # Catalogs shipped by the packers end with a checksum comment.
    # Successful loading must not depend on the last record.
    return 0
}

hui_format() {
    local value="$1" token index
    shift
    while [[ "$value" =~ @([1-9][0-9]*)@ ]]; do
        token="${BASH_REMATCH[0]}"
        index="${BASH_REMATCH[1]}"
        printf '%s' "${value%%"$token"*}"
        if [ "$index" -le "$#" ] 2>/dev/null; then
            printf '%s' "${!index}"
        else
            printf '%s' "$token"
        fi
        value="${value#*"$token"}"
    done
    printf '%s' "$value"
}

hui() {
    local key="$1"
    shift
    if [[ ! -v HUI_MESSAGES[$key] ]]; then
        printf '[i18n:%s]\n' "$key"
        return 1
    fi
    hui_format "${HUI_MESSAGES[$key]}" "$@"
}

# Общая рамка и поля для интерактивного вывода, без очистки истории.
hui_ui_width() {
    local columns=80 dimensions=''
    if [[ -t 1 ]] && dimensions=$(stty size 2>/dev/null <&3) &&
        [[ "$dimensions" =~ ^[0-9]+[[:blank:]]+([1-9][0-9]{0,3})$ ]]; then
        columns=${BASH_REMATCH[1]}
    fi
    HUI_UI_WIDTH=$((columns > 119 ? 118 : columns - 1))
} 3>&1

hui_ui_write() {
    if [[ -t 1 && "${TERM:-dumb}" != dumb && -z "${NO_COLOR+x}" && -n "${2:-}" ]]; then
        printf '\033[%sm%s\033[0m' "$2" "$1"
    else
        printf '%s' "$1"
    fi
}

hui_ui_rule() {
    local rail
    hui_ui_width
    printf -v rail '%*s' "$HUI_UI_WIDTH" ''
    hui_ui_write "${rail// /─}" 90; printf '\n'
}

hui_ui_frame() {
    local title="$1" language="${2:-${SYS_LANG:-EN}}" version='' line rail brand
    local url='https://github.com/iqubik/routerFW'
    case "${language^^}" in RU|EN|FA|ZH) ;; *) language=EN ;; esac
    if [[ -r "${BASH_SOURCE[0]%/*}/../version.env" ]]; then
        while IFS= read -r line; do
            if [[ "$line" == ROUTERFW_VERSION=* ]]; then
                version="${line#*=}"; version="${version%$'\r'}"; break
            fi
        done < "${BASH_SOURCE[0]%/*}/../version.env"
    fi
    brand="  OpenWrt FW Linux Builder${version:+ $version} [${language^^}]"
    hui_ui_width
    if ((HUI_UI_WIDTH>=${#brand})); then
        printf -v rail '%*s' "$((HUI_UI_WIDTH-2))" ''
        rail="${rail// /─}"
        hui_ui_write "┌$rail┐" 90; printf '\n'
        hui_ui_write "$brand" 92
        if ((HUI_UI_WIDTH>=${#brand}+${#url}+4)); then hui_ui_write "    $url" 36; fi
        printf '\n'
        hui_ui_write "└$rail┘" 90; printf '\n'
    else
        hui_ui_write RouterFW 92; printf '\n'
    fi
    hui_ui_write "   $title" 36; printf '\n'
}

# Нелокализованная строка для итогов массового запуска; обычный запуск не пишет файл.
hui_package_result() {
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || return 0
    local status name=$2 reason=${3:-}
    status=$(hui "$1")
    # Имя архива и причина — данные, ни один управляющий символ не попадает в сводку.
    name=${name//[[:cntrl:]]/?}
    reason=${reason//[[:cntrl:]]/?}
    printf '      [%s] %s%s\n' "$status" "$name" "${reason:+  ·  $reason}" >> "$ROUTERFW_PACKAGE_STATS.details"
}

hui_package_stats() {
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || return 0
    printf '%d %d %d %d\n' "$1" "$2" "$3" "$4" > "$ROUTERFW_PACKAGE_STATS"
}

hui_ui_field() {
    hui_ui_write "   $1 " 36
    hui_ui_write "$2" "${3:-39}"; printf '\n'
}
# checksum:MD5=f16c679b2c406405ad92c0c85d88d890