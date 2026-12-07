#!/bin/bash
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
# checksum:MD5=8f7d980fa8fa13fb979bbc1801b1f5ed