#!/usr/bin/env bash
# file: scripts/acceptance/observe_compilers.sh
# Sample live compiler processes without changing build files or their permissions.
set -u

usage() {
    printf 'Usage: %s --output FILE --run-id ID [--interval SECONDS] [--match ERE]\n' "$0" >&2
}

output=
run_id=
interval=0.05
pattern='(^|/)(ccache|clang[0-9.]*|gcc|g\+\+|[^/]*-openwrt-linux-(gcc|g\+\+)(\.bin)?|cc1(plus)?|as|ld(\.bfd|\.lld)?|llc|llvm-ar)$'
while (($#)); do
    case "$1" in
        --output) (($# >= 2)) || { usage; exit 2; }; output=$2; shift 2 ;;
        --run-id) (($# >= 2)) || { usage; exit 2; }; run_id=$2; shift 2 ;;
        --interval) (($# >= 2)) || { usage; exit 2; }; interval=$2; shift 2 ;;
        --match) (($# >= 2)) || { usage; exit 2; }; pattern=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

[[ -n $output && $run_id =~ ^[A-Za-z0-9._-]{1,80}$ ]] || { usage; exit 2; }
[[ $interval =~ ^[0-9]+([.][0-9]+)?$ ]] || { printf 'Invalid interval: %s\n' "$interval" >&2; exit 2; }
[[ ${#pattern} -le 200 && $pattern != *$'\n'* && $pattern != *$'\r'* ]] || {
    printf 'Invalid process match expression.\n' >&2
    exit 2
}
mkdir -p -- "${output%/*}"
(
    set -o noclobber
    printf 'run_id\tutc\tpid\tstart_ticks\tsha256\texecutable\tcommand\n' > "$output"
) || { printf 'Refusing to overwrite observer output: %s\n' "$output" >&2; exit 2; }

declare -A observed=()
observer_pid=$BASHPID
while :; do
    for proc in /proc/[0-9]*; do
        [[ -r $proc/cmdline && -r $proc/stat ]] || continue
        pid=${proc##*/}
        [[ $pid != "$observer_pid" ]] || continue
        command_line=$(tr '\0' ' ' < "$proc/cmdline" 2>/dev/null) || continue
        stat_line=$(<"$proc/stat") || continue
        stat_tail=${stat_line##*) }
        read -r -a fields <<< "$stat_tail"
        ((${#fields[@]} >= 20)) || continue
        start_ticks=${fields[19]}
        key="$pid:$start_ticks"
        [[ -z ${observed[$key]+x} ]] || continue
        executable=$(readlink "$proc/exe" 2>/dev/null) || continue
        [[ $executable =~ $pattern ]] || continue
        digest=$(sha256sum "$proc/exe" 2>/dev/null) || continue
        digest=${digest%% *}
        [[ $digest =~ ^[0-9a-f]{64}$ ]] || continue
        timestamp=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
            "$run_id" "$timestamp" "$pid" "$start_ticks" "$digest" "$executable" "$command_line" >> "$output"
        observed[$key]=1
    done
    sleep "$interval"
done
