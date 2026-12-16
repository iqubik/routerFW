#!/usr/bin/env bash
# Кэшируем родные слои Buildah прямо из сборок, которые проверяет scripts/tester.sh.
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo 'Usage: podman-smoke.sh CACHE_DIR' >&2
    exit 2
fi
mkdir -p -- "$1"
cache_dir=$(cd -- "$1" && pwd)
scratch=$(mktemp -d)
registry_name="routerfw-ci-cache-$(basename "$scratch" | tr '[:upper:]' '[:lower:]')"
real_podman=$(command -v podman)

cleanup() {
    "$real_podman" rm -f "$registry_name" >/dev/null 2>&1 || true
    rm -rf -- "$scratch"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start_cache() {
    # Реестр виден только внутри runner, а порт выбирается автоматически.
    "$real_podman" run -d --name "$registry_name" -p 127.0.0.1::5000 \
        -v "$cache_dir:/var/lib/registry:Z" docker.io/library/registry:2.8.3 >/dev/null || return
    address=$("$real_podman" port "$registry_name" 5000/tcp) || return
    [[ "$address" =~ ^127\.0\.0\.1:[0-9]+$ ]] || return 1

    local i
    for ((i=0;i<15;i++)); do
        if curl --fail --silent --max-time 1 "http://$address/v2/" >/dev/null; then
            break
        fi
        sleep 1
    done
    if ((i == 15)); then
        echo '[WARN] Local Podman cache registry did not become ready.' >&2
        return 1
    fi

    # HTTP разрешён только нашему loopback-реестру; остальные используют TLS.
    cat > "$scratch/registries.conf" <<EOF || return
unqualified-search-registries = ["docker.io"]
[[registry]]
location = "$address"
insecure = true
EOF
    mkdir -- "$scratch/bin" || return
    cat > "$scratch/bin/podman" <<'SH' || return
#!/usr/bin/env bash
set -euo pipefail
# Podman Compose 1.0.x вызывает «podman build -f RECIPE ...». Кэш читаем
# и пишем в этом же build, чтобы не скачивать пакеты в отдельном прогреве.
if [ "${1:-}" = build ]; then
    prev=
    for arg in "$@"; do
        if [ "$prev" = -f ] || [ "$prev" = --file ]; then
            case "$arg" in
                system/dockerfile|*/system/dockerfile) scope=ib ;;
                system/src.dockerfile|*/system/src.dockerfile) scope=sb ;;
                *) break ;;
            esac
            shift
            cache="$ROUTERFW_PODMAN_CACHE_ADDR/routerfw/$scope"
            log="$ROUTERFW_PODMAN_SCRATCH/$scope.build.log"
            printf '[SMOKE] podman | %s: import/export native layers\n' "$scope"
            if "$ROUTERFW_PODMAN_REAL" build --layers --cache-from "$cache" \
                --cache-to "$cache" "$@" 2>&1 | tee "$log"; then
                : > "$ROUTERFW_PODMAN_SCRATCH/$scope.ok"
                exit 0
            else
                rc=$?
            fi
            # Только сбой записи кэша допускает повтор без экспорта.
            # Ошибка Dockerfile или apt остаётся ошибкой smoke.
            if grep -Fq 'failed pushing cache to ' "$log"; then
                echo "[WARN] $scope: cache export failed; retrying without export." >&2
                exec "$ROUTERFW_PODMAN_REAL" build --layers --cache-from "$cache" "$@"
            fi
            exit "$rc"
        fi
        prev=$arg
    done
fi
exec "$ROUTERFW_PODMAN_REAL" "$@"
SH
    chmod +x "$scratch/bin/podman" || return
}

if ! start_cache; then
    echo '[WARN] Podman cache unavailable; using the ordinary smoke build.' >&2
    bash ./scripts/tester.sh "Podman Smoke"
    exit
fi
export CONTAINERS_REGISTRIES_CONF="$scratch/registries.conf"
export ROUTERFW_PODMAN_REAL="$real_podman" ROUTERFW_PODMAN_CACHE_ADDR="$address"
export ROUTERFW_PODMAN_SCRATCH="$scratch"
PATH="$scratch/bin:$PATH" bash ./scripts/tester.sh "Podman Smoke"
if [ -n "${GITHUB_OUTPUT:-}" ] && [ -f "$scratch/ib.ok" ] && [ -f "$scratch/sb.ok" ]; then
    printf 'cache-ready=true\n' >> "$GITHUB_OUTPUT"
fi
