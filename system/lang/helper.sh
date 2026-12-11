#!/bin/bash
# file: system/lang/helper.sh
# Non-executable UTF-8 data reader for user-facing helper messages.

hui_init() {
    local language="${1:-EN}" domain="${2:-helper}" line key value file
    language="$(printf '%s' "$language" | LC_ALL=C tr 'a-z' 'A-Z')"
    for key in "${!HUI_MSG_@}"; do unset "$key"; done
    case "$language" in RU|EN|FA|ZH) ;; *) language=EN ;; esac
    file="${BASH_SOURCE[0]%/*}/$domain.$(printf '%s' "$language" | LC_ALL=C tr 'A-Z' 'a-z').env"
    [ -r "$file" ] || { printf '[i18n] %s\n' "$file" >&2; return 1; }
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        [[ "$line" != \#* && "$line" == *=* ]] || continue
        key="${line%%=*}"
        value="${line#*=}"
        [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && printf -v "HUI_MSG_$key" '%s' "$value"
    done < "$file"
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
    local key="$1" variable="HUI_MSG_$1"
    shift
    if [[ ! "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ || -z ${!variable+x} ]]; then
        printf '[i18n:%s]\n' "$key"
        return 1
    fi
    hui_format "${!variable}" "$@"
}
# checksum:MD5=f3050bdd64ae8e57bfda8e1ada884e75