#!/bin/bash
# Non-executable UTF-8 data reader for user-facing helper messages.
declare -A HUI_MESSAGES=()

hui_init() {
    local language="${1^^}" line key value file
    HUI_MESSAGES=()
    case "$language" in FA|ZH) ;; *) return 0 ;; esac
    file="${BASH_SOURCE[0]%/*}/helper.${language,,}.env"
    [ -r "$file" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        [[ "$line" == *=* ]] || continue
        key="${line%%=*}"
        value="${line#*=}"
        [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && HUI_MESSAGES["$key"]="$value"
    done < "$file"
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
    local key="$1" fallback="$2"
    shift 2
    if [[ -v HUI_MESSAGES[$key] ]]; then
        hui_format "${HUI_MESSAGES[$key]}" "$@"
    else
        printf '%s' "$fallback"
    fi
}

hui_template() {
    local key="$1" fallback="$2"
    shift 2
    hui_format "${HUI_MESSAGES[$key]:-$fallback}" "$@"
}
# checksum:MD5=e6229472138eeae8fa9db0e9f3e50ccc