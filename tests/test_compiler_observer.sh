#!/usr/bin/env bash
# file: tests/test_compiler_observer.sh
# Linux only. Exercises real /proc, optionally with a different build UID under Compose.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
wrapper=$repo/scripts/acceptance/run_observed_build.sh
observer=$repo/scripts/acceptance/observe_compilers.sh
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
chmod 0755 "$scratch"
export ROUTERFW_OBSERVER_USER="${ROUTERFW_OBSERVER_USER:-$(id -un)}"
uid=$(id -u "$ROUTERFW_OBSERVER_USER")
gid=$(id -g "$ROUTERFW_OBSERVER_USER")
identity=()
if ((EUID != uid)); then
    identity=(setpriv --reuid "$uid" --regid "$gid" --init-groups --)
fi
mkdir "$scratch/ok" "$scratch/no-records" "$scratch/failed-build"
for tool in clang-21 aarch64-openwrt-linux-musl-gcc.bin; do
    cp -- "$(type -P sleep)" "$scratch/$tool"
    chmod 0755 "$scratch/$tool"
done
bash "$wrapper" "$observer" smoke-ok "$scratch/ok" -- "${identity[@]}" bash -c '
    "$1/clang-21" 2 & first=$!
    "$1/aarch64-openwrt-linux-musl-gcc.bin" 2 & second=$!
    wait "$first" "$second"
' bash "$scratch"
grep -Fxq 'build_exit_code=0' "$scratch/ok/status"
grep -Fxq 'observer_exit_code=0' "$scratch/ok/status"
for tool in clang-21 aarch64-openwrt-linux-musl-gcc.bin; do
    digest=$(sha256sum "$scratch/$tool")
    digest=${digest%% *}
    awk -F '\t' -v hash="$digest" -v exe="$scratch/$tool" '
        $1=="smoke-ok" && $5==hash && $6==exe { matched++ }
        END { exit(matched != 1) }
    ' "$scratch/ok/processes.tsv"
done
bash "$wrapper" "$observer" smoke-empty "$scratch/no-records" -- sleep 0.2
grep -Fxq 'build_exit_code=0' "$scratch/no-records/status"
grep -Fxq 'observer_exit_code=3' "$scratch/no-records/status"
exit_code=0
bash "$wrapper" "$observer" smoke-failed "$scratch/failed-build" -- bash -c 'exit 23' || exit_code=$?
[[ $exit_code == 23 ]]
grep -Fxq 'build_exit_code=23' "$scratch/failed-build/status"
if bash "$observer" --run-id invalid --expect-uid "$((EUID+1))" --output "$scratch/no.tsv"; then exit 1; fi
[[ ! -e $scratch/no.tsv ]]
printf 'Compiler observer smoke passed (runner uid=%s, build uid=%s).\n' "$EUID" "$uid"
