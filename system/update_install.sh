#!/usr/bin/env bash
# file: system/update_install.sh
# Linux: отдельная распакованная поставка -> рабочая установка. Никакого
# source/eval из старого дерева, профилей, конфигов или журнала транзакции.
set -euo pipefail
umask 077
language=${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}
export LC_ALL=C

die() { printf '[UPDATE] %s\n' "$2" >&2; exit "$1"; }
[[ $# == 2 && $1 =~ ^(plan|apply|recover)$ ]] || die 2 'usage: update_install.sh {plan|apply|recover} DIRECTORY'
operation=$1
[[ $2 && $2 != *[[:cntrl:]]* && -d $2 ]] || die 2 'invalid target'
script=$(realpath -es -- "$0")
payload=${script%/system/update_install.sh}
root=$(realpath -es -- "$2")
[[ "$script" != "$payload" && "$script" == "$(realpath -e -- "$0")" &&
   "$root" != / && "$root" == "$(realpath -e -- "$2")" &&
   "$root/" != "$payload/"* && "$payload/" != "$root/"* &&
   ! "$root" -ef "$payload" ]] || die 2 'separate, non-linked source and target required'
state="$root/.routerfw-update"
marker="$state/pending.json"
manifest=system/update_managed.sh.txt
catalog=system/update_baseline.sh.tsv
version=system/version.env
device=$(stat -c %d -- "$root")
sha_re='^[0-9a-f]{64}$'
version_re='^[0-9]+([.][0-9]+)+$'
footer_re='^# checksum:MD5=([0-9a-fA-F]{32})$'

exists() { [[ -e "$1" || -L "$1" ]]; }
# Поля TSV читаются буквально: это данные, а не интерактивный запрос.
tsv_fields() { IFS=$'\t' read -r "$@"; }
check_dir() {
    [[ ! -L "$1" && -d "$1" && $(stat -c %d -- "$1") == "$device" ]] || die 2 "unsafe directory: $1"
}
# SHA читает stdin: имена с пробелами и обратной косой чертой не меняют формат.
# Проверяем также число ссылок и устройство: mv не должен незаметно стать копированием.
inspect() {
    local meta sum
    found=-; perm=-
    if ! exists "$1"; then return 0; fi
    [[ -f "$1" && ! -L "$1" ]] || die 2 "unsafe file: $1"
    meta=$(stat -c '%h:%d:%a' -- "$1")
    [[ "$meta" == 1:* && ( "$1" != "$root/"* || "$meta" == "1:$device:"* ) ]] || die 2 "linked file: $1"
    perm=${meta##*:}
    [[ "$perm" =~ ^[0-7]{1,3}$ ]] || die 2 "unsafe mode: $1"
    sum=$(sha256sum < "$1")
    found=${sum%% *}
}

# Считаем MD5 по исходным байтам до футера, включая LF/CRLF. Никакой
# нормализации каталога: допустима одна конечная подпись. SHA-256 для
# файлов и квитанции по-прежнему учитывает файл целиком.
verify_catalog_footer() {
    local input=$1 path="$payload/$1" line ended size=0 prefix=0 hash expected=''
    while :; do
        ended=1
        if ! IFS= read -r line; then
            ended=0
            [[ -n "$line" ]] || break
        fi
        [[ -z "$expected" ]] || die 2 "data after checksum: $input"
        if [[ "${line%$'\r'}" =~ $footer_re ]]; then
            if (( ! ended )) && [[ "$line" == *$'\r' ]]; then die 2 "invalid footer EOL: $input"; fi
            expected=${BASH_REMATCH[1],,}
            prefix=$size
        elif [[ "$line" == '#'* ]]; then
            die 2 "invalid checksum footer: $input"
        fi
        size=$((size + ${#line} + ended))
        (( ended )) || break
    done < "$path"
    # Bash read пропускает NUL; число байт должно совпасть и без подписи.
    [[ "$size" == "$(stat -c %s -- "$path")" ]] || die 2 "invalid catalogue bytes: $input"
    [[ -n "$expected" ]] || return 0
    hash=$(head -c "$prefix" -- "$path" | md5sum)
    [[ "${hash%% *}" == "$expected" ]] || die 2 "checksum mismatch: $input"
}
guard_tree() {
    local sub
    for sub in system system/lang profiles; do
        if exists "$root/$sub"; then check_dir "$root/$sub"; fi
    done
    for sub in _Builder.bat system/update_install.ps1 system/update_managed.bat.txt; do
        if exists "$root/$sub"; then die 2 "mixed platforms: $sub"; fi
    done
}
valid_path() {
    [[ "$1" == _Builder.sh || "$1" == .dockerignore ||
       ( "$1" =~ ^system/(lang/)?[A-Za-z0-9_][A-Za-z0-9_.-]*$ && "$1" != *. &&
         "${1,,}" != *.bat && "${1,,}" != *.ps1 && "${1,,}" != *.bat.* ) ]]
}
version_of() {
    local result
    result=$(sed -n 's/^ROUTERFW_VERSION=//p' "$1" | tr -d '\r')
    [[ "$result" =~ $version_re ]] || die 2 "invalid version: $1"
    printf %s "$result"
}

# Блокировка каталога работает и до создания служебной папки (plan не пишет).
exec 8<"$root"
flock -xn 8 || die 4 'busy'
guard_tree
if exists "$state"; then
    check_dir "$state"
    if exists "$state/lock"; then
        inspect "$state/lock"
        exec 9<"$state/lock"
        flock -xn 9 || die 4 'busy'
    fi
fi
if ! exists "$marker" && [[ "$operation" == recover ]]; then
    printf '[UPDATE] NO_PENDING\n'
    exit 0
fi

declare -a paths=() before=() after=() action=() old_mode=() new_mode=()
declare -A known=() baseline=()
for input in "$manifest" "$catalog"; do
    inspect "$payload/$input"
    [[ "$found" != - ]] || die 2 "missing: $input"
    verify_catalog_footer "$input"
done
[[ ! -L "$payload/system/lang" ]] || die 2 'linked payload directory'
while IFS= read -r path || [[ "$path" ]]; do
    path=${path%$'\r'}
    [[ "$path" =~ $footer_re ]] && continue
    valid_path "$path" || die 2 "invalid path: $path"
    [[ ! ${known[${path,,}]+exists} ]] || die 2 "duplicate: $path"
    known[${path,,}]=$path
    inspect "$payload/$path"
    [[ "$found" != - ]] || die 2 "missing payload: $path"
    paths+=("$path"); after+=("$found")
done < "$payload/$manifest"
for required in _Builder.sh .dockerignore "$manifest" "$catalog" system/update_install.sh "$version"; do
    [[ ${known[${required,,}]:-} == "$required" ]] || die 2 "incomplete manifest: $required"
done
last=$((${#paths[@]} - 1))
[[ ${paths[0]} == _Builder.sh && ${paths[last]} == "$version" ]] || die 2 'invalid activation order'
service_last=$last; version_hash=${after[last]}
next=$(version_of "$payload/$version")
[[ ${known[system/lang/helper.sh]:-} == system/lang/helper.sh ]] || die 2 'missing helper'
# shellcheck source=system/lang/helper.sh
source "$payload/system/lang/helper.sh"
hui_init "${language%%[-_.@]*}" release
if exists "$marker" && [[ "$operation" != recover ]]; then
    die 4 "$(hui Unpack_UpdatePending "$root")"
fi


profile_path() {
    [[ "$1" =~ ^profiles/[A-Za-z0-9_][A-Za-z0-9_.-]*[.]conf$ &&
       ! "${1^^}" =~ /(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])[.] ]]
}

# Не запускаем даже "bash -n" над пользовательским файлом. Разбираем только
# декларативные присваивания. Внутри многострочного SRC_EXTRA_CONFIG строка
# вида SRC_PREBUILT=... не является настройкой профиля. Нестандартный shell-код
# пропускаем целиком, не пытаясь угадать его поведение.
profile_suffix() {
    local file=$1 metadata eol name value
    suffix=''; migration_eol=''
    [[ $(stat -c %s -- "$file") -le 1048576 && $(tail -c 1 -- "$file") != $'\r' ]] || return 1
    iconv -f UTF-8 -t UTF-8 < "$file" >/dev/null || return 1
    metadata=$(awk '
        BEGIN { single = sprintf("%c", 39) }
        function reject() { bad=1; exit }
        {
            if (NR == 1) { crlf = ($0 ~ /\r$/); sub(/^\357\273\277/, "") }
            sub(/\r$/, "")
            if ($0 ~ /[\000-\010\013-\037]/) reject()
            if (!quote && !continued) {
                if (/^[ \t]*(#|$)/) next
                sub(/^[ \t]*(export[ \t]+)?/, "")
                if (!/^[A-Za-z_][A-Za-z0-9_]*\+?=/) reject()
                key = substr($0, 1, index($0, "=") - 1); sub(/\+$/, "", key)
                seen[key] = 1
                sub(/^[^=]*=/, "")
            }
            continued = 0
            for (i=1; i<=length($0); i++) {
                c = substr($0, i, 1)
                if (quote == single) { if (c == single) quote=""; continue }
                if (c == "\\") { if (++i > length($0)) continued = 1; continue }
                if (c == "$" && substr($0,i+1,1) == "(") reject()
                if (c == sprintf("%c",96)) reject()
                if (quote) { if (quote == c) quote=""; continue }
                if (c == single || c == "\"") { quote=c; continue }
                if (c ~ /[ \t]/ && substr($0,i) ~ /^[ \t]+(#.*)?$/) break
                if (c ~ /[ \t;&|<>()]/) reject()
            }
        }
        END {
            if (bad || quote || continued || !(seen["PROFILE_NAME"] || seen["TARGET_PROFILE"])) exit 1
            printf "%s", (crlf ? "CRLF" : "LF")
            split("SRC_PREBUILT SRC_PREBUILT_HOST_TOOLS SRC_PREBUILT_TOOLCHAIN SRC_PREBUILT_LLVM", names, " ")
            for (i=1; i<=4; i++) {
                if (!seen[names[i]]) {
                    if (seen["SRC_PREBUILT_SOURCE_COMMIT"]) exit 1
                    printf " %s", names[i]
                }
            }
        }' "$file") || return 1
    [[ "$metadata" == *' '* ]] || return 0
    eol=$'\n'; [[ "$metadata" != CRLF* ]] || eol=$'\r\n'
    migration_eol=$eol
    if [[ $(tail -c 1 -- "$file") ]]; then suffix=$eol; fi
    for name in ${metadata#* }; do
        value=auto; [[ "$name" != SRC_PREBUILT ]] || value=off
        suffix+="$name=\"$value\"$eol"
    done
}

# F-футер меняем только если он действительно соответствует исходным байтам.
# Произвольный или устаревший комментарий не удаляем.
render_profile_migration() {
    local input=$1 tail_line expected prefix size has_lf=0 old_hash hash options
    tail_line=$(tail -n 1 -- "$input") || return 1
    if [[ "${tail_line%$'\r'}" =~ $footer_re ]]; then
        expected=${BASH_REMATCH[1],,}
        size=$(stat -c %s -- "$input") || return 1
        [[ $(tail -c 1 -- "$input") ]] || has_lf=1
        prefix=$((size - ${#tail_line} - has_lf))
        old_hash=$(head -c "$prefix" -- "$input" | md5sum) || return 1
        if [[ "${old_hash%% *}" == "$expected" ]]; then
            options=${suffix#"$migration_eol"}
            hash=$( { head -c "$prefix" -- "$input" && printf %s "$options"; } | md5sum ) || return 1
            head -c "$prefix" -- "$input" && printf '%s# checksum:MD5=%s' "$options" "${hash%% *}"
            return
        fi
    fi
    cat -- "$input" && printf %s "$suffix"
}

# И в плане, и при восстановлении ожидаемый SHA выводится из исходных байт.
add_migration() {
    local path=$1 input=$2 sum
    sum=$(render_profile_migration "$input" | sha256sum) || die 3 "profile changed: $path"
    paths[last]=$path; after[last]=${sum%% *}
    before[last]=$found; old_mode[last]=$perm; action[last]=MIGRATE
    ((++last))
    paths[last]=$version; after[last]=$version_hash
}

plan_profiles() {
    local path profile
    local -A selected=()
    if ! exists "$root/profiles"; then return 0; fi
    [[ -r "$root/profiles" && -x "$root/profiles" ]] || die 2 'unreadable profiles'
    for profile in "$root"/profiles/*.conf; do
        if ! exists "$profile"; then continue; fi
        path="profiles/${profile##*/}"
        if ! profile_path "$path" || [[ -L "$profile" || ! -f "$profile" || ! -w "$profile" ||
             ! -r "$profile" || $(stat -c %h -- "$profile") != 1 ]]; then
            printf '[UPDATE] SKIP %q\n' "$path" >&2
            continue
        fi
        inspect "$profile"
        if ! profile_suffix "$profile"; then
            printf '[UPDATE] SKIP %s\n' "$path" >&2
        elif [[ "$suffix" ]]; then
            [[ ! ${selected[${path,,}]+seen} ]] || die 3 "profile alias: $path"
            selected[${path,,}]=1
            add_migration "$path" "$profile"
            printf '[UPDATE] MIGRATE %s\n' "$path"
        fi
    done
}

# Точный отпечаток распакованного Builder определяет старые релизы без version.env.
plan() {
    local line ver file hash current inferred='' conflicts=0 i choice
    inspect "$root/_Builder.sh"
    [[ "$found" != - ]] || die 2 'not a Linux installation'
    local launcher=$found
    if [[ "$operation" == apply && "$launcher" == "${after[0]}" ]] && ! exists "$root/$version"; then
        printf '[UPDATE] UPDATE_REPAIR_CURRENT\n'
        exit 11
    fi
    while IFS= read -r line || [[ "$line" ]]; do
        line=${line%$'\r'}
        [[ "$line" =~ $footer_re ]] && continue
        tsv_fields ver file hash <<< "$line"
        [[ "$ver" =~ $version_re && "$hash" =~ $sha_re ]] || die 2 'invalid baseline'
        valid_path "$file" || die 2 'invalid baseline path'
        [[ "$line" == "$ver"$'\t'"$file"$'\t'"$hash" ]] || die 2 'invalid baseline fields'
        baseline[$ver:$file:$hash]=1
        if [[ "$file" == _Builder.sh && "$hash" == "$launcher" ]]; then
            if [[ "$inferred" && "$inferred" != "$ver" ]]; then inferred=ambiguous; else inferred=$ver; fi
        fi
    done < "$payload/$catalog"
    inspect "$root/$version"
    if [[ "$found" != - ]]; then current=$(version_of "$root/$version"); else current=$inferred; fi
    [[ "$current" =~ $version_re ]] || die 3 'unknown legacy version'
    if ! printf '%s\n%s\n' "$current" "$next" | sort -VCu; then
        die 2 "not an upgrade: $current -> $next"
    fi

    plan_profiles
    printf '%s\n' "$(hui Unpack_UpdateProfileCount "$((last - service_last))")"
    for i in "${!paths[@]}"; do
        file=${paths[i]}
        [[ ${action[i]:-} != MIGRATE ]] || continue
        inspect "$root/$file"
        before[i]=$found; old_mode[i]=$perm
        if [[ "$found" == - ]]; then action[i]=ADD
        elif [[ "$found" == "${after[i]}" ]]; then
            action[i]=KEEP
            if [[ "$file" == *.sh && ! -x "$root/$file" ]]; then action[i]=UPDATE; fi
        elif [[ ${baseline[$current:$file:$found]+exists} ]]; then action[i]=UPDATE
        else
            action[i]=CONFLICT
            if (( conflicts == 0 )); then printf '%s\n' "$(hui Unpack_UpdateConflictPaths)" >&2; fi
            ((++conflicts))
            printf '[UPDATE] CONFLICT %s\n' "$file" >&2
        fi
        if [[ "$operation" == plan ]]; then printf '%-9s %s\n' "${action[i]}" "$file"; fi
    done
    printf '[UPDATE] %s -> %s | files=%d conflicts=%d\n' "$current" "$next" "${#paths[@]}" "$conflicts"
    if (( conflicts )); then
        [[ "$operation" == apply && -t 0 ]] || die 3 "$(hui Unpack_UpdateCancelled)"
        printf '%s ' "$(hui Unpack_UpdateConflictChoice)" >&2
        if ! read -r choice || [[ "$choice" != [Bb] ]]; then
            die 3 "$(hui Unpack_UpdateCancelled)"
        fi
    fi
}

# В квитанции один снимок исходного состояния для каждого пути, в том числе
# KEEP. Атомарный status указывает последнюю РАЗРЕШЁННУЮ замену, не обязательно
# состоявшуюся. После SIGKILL решение принимает не счётчик, а сравнение SHA и прав.
write_atomic() {
    local path=$1 text=$2 temp
    temp=$(mktemp -- "${path%/*}/.write-XXXXXXXX")
    printf '%s\n' "$text" > "$temp"
    sync -- "$temp"
    mv -fT -- "$temp" "$path"
    sync -- "${path%/*}"
}
progress() { write_atomic "$tx/status" "$1 $2"; }
finish() {
    progress "$1" "$last"
    rm -- "$marker"
    sync -- "$state"
}

# Пока пользователь выбирал ответ или шло резервирование, файлы могли
# измениться. Проверяем весь набор ещё раз до первой замены и перед фиксацией.
verify_tree() {
    local i file expected
    guard_tree
    for i in "${!paths[@]}"; do
        file=${paths[i]}
        inspect "$root/$file"
        if [[ "$1" == before ]]; then expected="${before[i]}:${old_mode[i]}"
        else expected="${after[i]}:${new_mode[i]}"; fi
        [[ "$found:$perm" == "$expected" ]] || die 3 "changed: $file"
    done
}
prepare() {
    local i file dirs=0 mode
    guard_tree
    if ! exists "$state"; then mkdir -- "$state"; fi
    check_dir "$state"
    if ! exists "$state/lock"; then
        (set -C; : > "$state/lock")
        exec 9<"$state/lock"
        flock -xn 9 || die 4 'busy'
    fi
    tx=$(mktemp -d -- "$state/txn-XXXXXXXXXX")
    mkdir -p -- "$tx/backup/system/lang" "$tx/backup/profiles" "$tx/stage"
    if [[ ! -d "$root/system" ]]; then dirs=2
    elif [[ ! -d "$root/system/lang" ]]; then dirs=1; fi
    printf '%s\n' "$dirs" > "$tx/receipt.tsv"
    for i in "${!paths[@]}"; do
        file=${paths[i]}
        if [[ ${action[i]} != KEEP ]]; then
            if [[ ${action[i]} == MIGRATE ]]; then
                profile_suffix "$root/$file" && [[ "$suffix" ]] || die 3 "profile changed: $file"
                cp -p -- "$root/$file" "$tx/stage/$i"
                render_profile_migration "$root/$file" > "$tx/stage/$i" || die 3 "profile changed: $file"
            else
                cp -- "$payload/$file" "$tx/stage/$i"
                mode=644; [[ "$file" != *.sh ]] || mode=755
                chmod "$mode" -- "$tx/stage/$i"
            fi
            inspect "$tx/stage/$i"
            [[ "$found" == "${after[i]}" ]] || die 2 "payload changed: $file"
            new_mode[i]=$perm
            if [[ ${before[i]} != - ]]; then
                cp -p -- "$root/$file" "$tx/backup/$file"
                inspect "$tx/backup/$file"
                [[ "$found:$perm" == "${before[i]}:${old_mode[i]}" ]] || die 3 "backup failed: $file"
            fi
        else
            new_mode[i]=${old_mode[i]}
        fi
        printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$file" "${action[i]}" "${before[i]}" "${after[i]}" \
            "${old_mode[i]}" "${new_mode[i]}" >> "$tx/receipt.tsv"
    done
    # Транзакция видна только после записи ВСЕХ резервных копий и плана.
    verify_tree before
    inspect "$tx/receipt.tsv"
    progress PREPARED 0
    sync -f -- "$tx"
    write_atomic "$marker" "{\"format\":\"routerfw-sh-1\",\"transaction\":\"${tx##*/}\",\"receipt\":\"$found\"}"
    trap on_exit EXIT
    if (( dirs >= 2 )); then mkdir -m 755 -- "$root/system"; fi
    if (( dirs >= 1 )); then mkdir -m 755 -- "$root/system/lang"; fi
    sync -- "$root" "$root/system"
}
apply() {
    local i file
    for i in "${!paths[@]}"; do
        file=${paths[i]}
        guard_tree
        inspect "$root/$file"
        [[ "$found:$perm" == "${before[i]}:${old_mode[i]}" ]] || die 3 "changed: $file"
        [[ ${action[i]} != KEEP ]] || continue
        progress APPLYING "$i"
        mv -fT -- "$tx/stage/$i" "$root/$file"
        sync -- "${root}/$(dirname -- "$file")"
        inspect "$root/$file"
        [[ "$found:$perm" == "${after[i]}:${new_mode[i]}" ]] || die 3 "activation failed: $file"
    done
    verify_tree after
    finish COMMITTED
    trap - EXIT
    printf '[UPDATE] COMMITTED\n'
    printf '%s %s\n' "$(hui Unpack_UpdateBackup)" "$tx/backup"
}
read_receipt() {
    local line field digest file op old new prev mode i=0
    local re='^\{"format":"routerfw-sh-1","transaction":"(txn-[a-zA-Z0-9]{10})","receipt":"([0-9a-f]{64})"\}$'
    inspect "$marker"
    line=$(< "$marker")
    [[ "$line" =~ $re ]] || die 4 'invalid pending marker'
    tx="$state/${BASH_REMATCH[1]}"; digest=${BASH_REMATCH[2]}
    for field in "$tx" "$tx/backup" "$tx/backup/system" "$tx/backup/system/lang"; do check_dir "$field"; done
    inspect "$tx/receipt.tsv"
    [[ "$found" == "$digest" ]] || die 4 'invalid receipt'
    inspect "$tx/status"
    [[ "$found" != - ]] || die 4 'missing status'
    line=$(< "$tx/status")
    [[ "$line" =~ ^(PREPARED|APPLYING|RECOVERING|COMMITTED|ROLLED_BACK)\ (0|[1-9][0-9]{0,5})$ ]] || die 4 'invalid status'
    phase=${BASH_REMATCH[1]}; cursor=${BASH_REMATCH[2]}
    local -A migrated=()
    last=$service_last
    paths[last]=$version; after[last]=$version_hash
    {
        read -r dirs
        [[ "$dirs" =~ ^[012]$ ]] || die 4 'invalid directories'
        while tsv_fields file op old new prev mode; do
            if (( i == last )) && [[ "$file" != "$version" ]]; then
                profile_path "$file" || die 4 'unexpected profile'
                [[ "$op" == MIGRATE && ! ${migrated[${file,,}]+seen} && "$prev" == "$mode" ]] ||
                    die 4 'invalid migration'
                migrated[${file,,}]=1
                check_dir "$tx/backup/profiles"
                inspect "$tx/backup/$file"
                [[ "$found:$perm" == "$old:$prev" && "$old" != - ]] || die 4 "invalid backup: $file"
                profile_suffix "$tx/backup/$file" && [[ "$suffix" ]] || die 4 "invalid profile: $file"
                add_migration "$file" "$tx/backup/$file"
            fi
            (( i <= last )) || die 4 'extra receipt rows'
            [[ "$file" == "${paths[i]}" && "$new" == "${after[i]}" &&
                "$mode" =~ ^[0-7]{1,3}$ ]] || die 4 "different payload: $file"
            case "$op" in
                MIGRATE) profile_path "$file" || die 4 'invalid migration' ;;
                KEEP) [[ "$old:$prev" == "$new:$mode" ]] || die 4 'invalid KEEP' ;;
                ADD) [[ "$old:$prev" == -:- ]] || die 4 'invalid ADD' ;;
                UPDATE|CONFLICT)
                    [[ "$old" =~ $sha_re && "$prev" =~ ^[0-7]{1,3}$ ]] || die 4 'invalid SHA/mode'
                    inspect "$tx/backup/$file"
                    [[ "$found:$perm" == "$old:$prev" ]] || die 4 "invalid backup: $file"
                    ;;
                *) die 4 'invalid action' ;;
            esac
            before[i]=$old; old_mode[i]=$prev; new_mode[i]=$mode; action[i]=$op
            ((++i))
        done
    } < "$tx/receipt.tsv"
    (( cursor <= last )) || die 4 'invalid index'
    (( i == last + 1 )) || die 4 'incomplete receipt'
}
recover() {
    local i file temp dir
    guard_tree
    read_receipt
    # До первой записи перепроверяем весь набор, включая ещё не затронутые
    # пути. Чужие изменения не затираем даже при автоматическом откате.
    for i in "${!paths[@]}"; do
        file=${paths[i]}
        inspect "$root/$file"
        if [[ "$phase" != COMMITTED && "$found:$perm" == "${before[i]}:${old_mode[i]}" ]]; then continue; fi
        [[ "$phase" != PREPARED && "$phase" != ROLLED_BACK && i -le cursor &&
           "$found:$perm" == "${after[i]}:${new_mode[i]}" ]] ||
            die 4 "CONFLICT $file: $(hui Unpack_UpdateRecoverConflict) $tx/backup/$file"
    done
    if [[ "$phase" == COMMITTED ]]; then
        finish COMMITTED
        printf '[UPDATE] COMMITTED\n'
        return 0
    fi
    for ((i=last; i>=0; i--)); do
        file=${paths[i]}
        guard_tree
        inspect "$root/$file"
        if [[ "$found:$perm" == "${before[i]}:${old_mode[i]}" ]]; then continue; fi
        [[ "$found:$perm" == "${after[i]}:${new_mode[i]}" ]] || die 4 "changed: $file"
        progress RECOVERING "$i"
        if [[ ${action[i]} == ADD ]]; then
            rm -- "$root/$file"
        else
            temp=$(mktemp -- "$tx/.restore-XXXXXXXX")
            cp -p -- "$tx/backup/$file" "$temp"
            inspect "$temp"
            [[ "$found:$perm" == "${before[i]}:${old_mode[i]}" ]] || die 4 "restore failed: $file"
            sync -- "$temp"
            mv -fT -- "$temp" "$root/$file"
        fi
        sync -- "$root/$(dirname -- "$file")"
    done
    for dir in system/lang system; do
        if (( dirs > 0 )) && exists "$root/$dir"; then
            check_dir "$root/$dir"
            rmdir --ignore-fail-on-non-empty -- "$root/$dir"
        fi
        dirs=$((dirs - 1))
    done
    sync -f -- "$root"
    finish ROLLED_BACK
    printf '[UPDATE] ROLLED_BACK\n'
}
on_exit() {
    local rc=$?
    trap - EXIT
    printf '[UPDATE] %s\n' "$(hui Unpack_UpdatePending "$root")" >&2
    # Повторный запуск recover безопасен и при прерывании самого отката.
    if exists "$marker"; then recover; fi
    exit "$rc"
}

case "$operation" in
    plan) plan ;;
    apply) printf '%s\n' "$(hui Unpack_UpdateCloseBuilder)"; plan; prepare; apply ;;
    recover) recover ;;
esac
# checksum:MD5=7d4507db702b5c869e74ff63fb204b87