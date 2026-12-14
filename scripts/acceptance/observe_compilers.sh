#!/usr/bin/env bash
# file: scripts/acceptance/observe_compilers.sh
# Run in the build PID namespace as the same user as the compiler.
set -u
export LC_ALL=C

usage() {
    printf '[OBSERVER] syntax=%s --output <file> --run-id <id> [--interval <seconds>] [--match <ere>] [--expect-uid <uid>]\n' "$0" >&2
}

output=
run_id=
interval=0.05
expected_uid=$EUID
pattern='(^|/)(ccache|clang(-?[0-9][0-9.]*)?|gcc(-[0-9.]+)?|g\+\+|[^/]*-openwrt-linux(-[^/]+)?-(gcc|g\+\+)(\.bin)?|cc1(plus)?|as|ld(\.bfd|\.lld)?|llc|llvm-ar)$'
while (($#)); do
    case "$1" in
        --output|--run-id|--interval|--match|--expect-uid)
            (($# >= 2)) || { usage; exit 2; }
            case "$1" in
                --output) output=$2 ;;
                --run-id) run_id=$2 ;;
                --interval) interval=$2 ;;
                --match) pattern=$2 ;;
                --expect-uid) expected_uid=$2 ;;
            esac
            shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

[[ -n $output && $run_id =~ ^[A-Za-z0-9._-]{1,80}$ ]] || { usage; exit 2; }
[[ $interval =~ ^[0-9]+([.][0-9]+)?$ && $interval =~ [1-9] ]] || {
    printf '[OBSERVER] error=INVALID_INTERVAL;value=%s\n' "$interval" >&2; exit 2;
}
[[ -n $pattern && ${#pattern} -le 200 && $pattern != *$'\n'* && $pattern != *$'\r'* ]] || exit 2
if [[ '' =~ $pattern ]]; then
    :
elif [[ $? == 2 ]]; then
    printf '[OBSERVER] error=INVALID_REGEX\n' >&2
    exit 2
fi
if [[ $expected_uid != "$EUID" ]]; then
    printf '[OBSERVER] error=UID_MISMATCH;actual=%s;expected=%s\n' "$EUID" "$expected_uid" >&2
    exit 2
fi

observer_pid=$BASHPID
if ! namespace=$(readlink "/proc/$observer_pid/ns/pid") ||
   ! sha256sum "/proc/$observer_pid/exe" >/dev/null; then
    printf '[OBSERVER] error=PROC_PREFLIGHT_FAILED\n' >&2
    exit 2
fi
parent=.
[[ $output != */* ]] || parent=${output%/*}
mkdir -p -- "${parent:-/}" || exit 2
(
    umask 077
    set -o noclobber
    printf 'run_id\tutc\tpid\tstart_ticks\tsha256\texecutable\tcommand\n' > "$output"
) || { printf '[OBSERVER] error=OUTPUT_UNAVAILABLE;path=%s\n' "$output" >&2; exit 2; }

declare -A observed=()
records=0
exe_unavailable=0
hash_unavailable=0
changed=0
next_heartbeat=$((SECONDS + 30))
receipt() {
    printf '[OBSERVER] %s run=%s uid=%s namespace=%s records=%s exe_unavailable_samples=%s hash_unavailable_samples=%s changed_samples=%s\n' \
        "$1" "$run_id" "$EUID" "$namespace" "$records" "$exe_unavailable" "$hash_unavailable" "$changed" >&2
}
finish() {
    local status=$?
    if (( status != 0 )); then receipt ERROR; return; fi
    if (( records == 0 )); then receipt NO_RECORDS; exit 3; fi
    receipt COMPLETE
}
trap finish EXIT
trap 'exit 0' TERM INT
receipt READY

proc_start_ticks() {
    local stat_line stat_tail
    local -a fields
    stat_line=$(<"$1/stat") || return 1
    stat_tail=${stat_line##*) }
    read -r -a fields <<< "$stat_tail"
    [[ ${fields[19]:-} =~ ^[0-9]+$ ]] || return 1
    printf '%s' "${fields[19]}"
}

while :; do
    for proc in /proc/[0-9]*; do
        pid=${proc##*/}
        [[ $pid != "$observer_pid" && -r $proc/stat ]] || continue
        if ! executable=$(readlink "$proc/exe" 2>/dev/null); then
            # Count likely compiler candidates only; generic short-lived processes are normal.
            if { IFS= read -r -d '' argv0 < "$proc/cmdline"; } 2>/dev/null && [[ $argv0 =~ $pattern ]]; then
                ((exe_unavailable += 1))
            fi
            continue
        fi
        [[ $executable =~ $pattern ]] || continue
        start_ticks=$(proc_start_ticks "$proc" 2>/dev/null) || continue
        identity=$(stat -Lc '%d:%i' "$proc/exe" 2>/dev/null) || continue
        key="$pid:$start_ticks:$identity:$executable"
        [[ -z ${observed[$key]+x} ]] || continue
        command_line=$(tr '\0' ' ' < "$proc/cmdline" 2>/dev/null) || continue
        if ! digest=$(sha256sum "$proc/exe" 2>/dev/null); then
            ((hash_unavailable += 1))
            continue
        fi
        digest=${digest%% *}
        [[ $digest =~ ^[0-9a-f]{64}$ ]] || exit 2
        if [[ $(readlink "$proc/exe" 2>/dev/null) != "$executable" ||
              $(stat -Lc '%d:%i' "$proc/exe" 2>/dev/null) != "$identity" ||
              $(proc_start_ticks "$proc" 2>/dev/null) != "$start_ticks" ]]; then
            ((changed += 1))
            continue
        fi
        timestamp=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ) || exit 2
        # A compiler argument must not be able to create a spurious TSV row.
        executable=${executable//$'\t'/ }
        executable=${executable//$'\n'/ }
        executable=${executable//$'\r'/ }
        command_line=${command_line//$'\t'/ }
        command_line=${command_line//$'\n'/ }
        command_line=${command_line//$'\r'/ }
        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
            "$run_id" "$timestamp" "$pid" "$start_ticks" "$digest" "$executable" "$command_line" >> "$output" || exit 2
        observed[$key]=1
        ((records += 1))
    done
    if (( SECONDS >= next_heartbeat )); then
        receipt HEARTBEAT
        next_heartbeat=$((SECONDS + 30))
    fi
    sleep "$interval" || exit 2
done
