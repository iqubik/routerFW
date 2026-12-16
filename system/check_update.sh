#!/usr/bin/env bash
# Сверяем локальную версию со стабильными тегами официального репозитория.
# Вывод — только ASCII-токены, чтобы обе шапки читали результат как данные.
set -u
stable='^[vV]?([0-9]{1,6})\.([0-9]{1,6})(\.([0-9]{1,6}))?$'
version_key() {
    [[ $1 =~ $stable ]] || return 1
    printf '%06d%06d%06d' "$((10#${BASH_REMATCH[1]}))" \
        "$((10#${BASH_REMATCH[2]}))" "$((10#${BASH_REMATCH[4]:-0}))"
}

compare_tags() {
    local LC_ALL=C current_key key tag latest='' latest_key=''
    current_key=$(version_key "$1") || { printf 'unknown\n'; return; }
    while IFS= read -r tag; do
        tag=${tag#\"}
        tag=${tag%\"}
        tag=${tag#refs/tags/}
        key=$(version_key "$tag") || continue
        if [[ $key > $latest_key ]]; then
            latest_key=$key
            latest=${tag#[vV]}
        fi
    done < <(grep -Eo '"ref"[[:space:]]*:[[:space:]]*"refs/tags/[vV]?[0-9]{1,6}\.[0-9]{1,6}(\.[0-9]{1,6})?"' |
        sed -E 's/^.*"(refs\/tags\/[^"]+)"$/\1/')
    if [[ -z $latest ]]; then printf 'unknown\n'
    elif [[ $latest_key > $current_key ]]; then printf 'new %s\n' "$latest"
    elif [[ $latest_key < $current_key ]]; then printf 'ahead %s\n' "$latest"
    else printf 'current\n'
    fi
}

if [[ ${1:-} == --compare && $# == 2 ]]; then
    compare_tags "$2"
    exit
fi
[[ $# == 2 ]] || exit 2
current=$1 cache=$2
[[ $current =~ $stable ]] || exit 2
# Повторное открытие меню не обращается к сети. Короткий backoff при сбое.
if [[ -f $cache ]] && IFS= read -r record < "$cache" && [[ ${record%% *} == "$current" ]]; then
    state=${record#* }
    minutes=60
    [[ $state != unknown ]] || minutes=5
    case $state in
        current|unknown|new\ *|ahead\ *)
            cached=$(find "$cache" -mmin "-$minutes" -print 2>/dev/null)
            [[ -z $cached ]] || exit 0 ;;
    esac
fi
result=unknown
if payload=$(curl -q --proto '=https' --connect-timeout 2 --max-time 4 \
        --max-filesize 1048576 --fail --silent \
        https://api.github.com/repos/iqubik/routerFW/git/matching-refs/tags/ 2>/dev/null) &&
        [[ $payload =~ ^[[:space:]]*\[ ]]; then
    result=$(compare_tags "$current" <<< "$payload")
fi
scratch=$(mktemp "${cache}.XXXXXXXX") || exit 1
trap 'rm -f -- "$scratch"' EXIT
printf '%s %s\n' "$current" "$result" > "$scratch" &&
    mv -f -- "$scratch" "$cache"
# checksum:MD5=ab234ee38fcf13f85eeda82c163ce0d1