#!/usr/bin/env bash
# Run only from the isolated acceptance Compose job, not from released builders.
set -u
if (($# < 5)) || [[ $4 != -- || ! $2 =~ ^[A-Za-z0-9._-]{1,80}$ ]]; then
    printf '[OBSERVER] syntax=%s <observer> <run-id> <receipt-dir> -- <command> [arg...]\n' "$0" >&2
    exit 2
fi
observer=$1 run_id=$2 receipt_dir=$3
shift 4
observe_as=${ROUTERFW_OBSERVER_USER:-build}
uid=$(id -u "$observe_as") || exit 2
gid=$(id -g "$observe_as") || exit 2
local_dir=$(mktemp -d) || exit 2
if ((EUID != uid)); then
    if ((EUID != 0)) || ! command -v setpriv >/dev/null || ! chown "$uid:$gid" "$local_dir"; then
        rmdir -- "$local_dir"
        exit 2
    fi
    identity=(setpriv --reuid "$uid" --regid "$gid" --init-groups --)
else
    identity=()
fi
build_pid=
observer_pid=
# shellcheck disable=SC2317
cleanup() {
    local status=$? observation=2
    trap - EXIT INT TERM
    if [[ -n $observer_pid ]]; then
        kill -TERM "$observer_pid" 2>/dev/null || :
        wait "$observer_pid"
        observation=$?
    fi
    if [[ -d $receipt_dir && ! -L $receipt_dir ]]; then
        (
            set -e -o noclobber
            if [[ -f $local_dir/processes.tsv && ! -L $local_dir/processes.tsv ]]; then
                cat "$local_dir/processes.tsv" > "$receipt_dir/processes.tsv"
            fi
            printf '%s\n' "run_id=$run_id" "build_exit_code=$status" "observer_exit_code=$observation" > "$receipt_dir/status"
        ) || printf '[OBSERVER] error=RECEIPT_PUBLISH_FAILED\n' >&2
    fi
    rm -f -- "$local_dir/processes.tsv"
    rmdir -- "$local_dir" || :
    printf '[OBSERVER] event=WRAPPER_FINISHED;run=%s;build_exit_code=%s;observer_exit_code=%s\n' "$run_id" "$status" "$observation" >&2
    exit "$status"
}
# shellcheck disable=SC2317
interrupt() {
    if [[ -n $build_pid ]]; then kill -TERM "$build_pid" 2>/dev/null || :; fi
    exit "$1"
}
trap cleanup EXIT
trap 'interrupt 130' INT
trap 'interrupt 143' TERM
"${identity[@]}" bash "$observer" --run-id "$run_id" --expect-uid "$uid" \
    --output "$local_dir/processes.tsv" &
observer_pid=$!
# Keep builder status independent of the observational evidence.
for _ in {1..100}; do
    [[ -s $local_dir/processes.tsv ]] && break
    kill -0 "$observer_pid" 2>/dev/null || break
    sleep 0.05
done
"$@" &
build_pid=$!
wait "$build_pid"
status=$?
build_pid=
exit "$status"
