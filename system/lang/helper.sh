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

hui() {
    local key="$1" fallback="$2" i=1 arg value
    shift 2
    value="${HUI_MESSAGES[$key]:-$fallback}"
    if [[ -v HUI_MESSAGES[$key] ]]; then
        for arg in "$@"; do
            value="${value//@$i@/"$arg"}"
            ((i+=1))
        done
    fi
    printf '%s' "$value"
}
# checksum:MD5=c7c5c9161332467d4837f428889a5124