#!/usr/bin/env bash
# Кэшируем слои родного Buildah; сам smoke всегда запускаем через tester.sh.
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo 'Usage: podman-smoke.sh CACHE_DIR' >&2
    exit 2
fi
mkdir -p -- "$1"
cache_dir=$(cd -- "$1" && pwd)
scratch=$(mktemp -d)
registry_name="routerfw-ci-cache-$(basename "$scratch" | tr '[:upper:]' '[:lower:]')"
ib_pid=
sb_pid=
real_podman=$(command -v podman)

cleanup() {
    local pid
    for pid in "$ib_pid" "$sb_pid"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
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
# Podman Compose 1.0.x вызывает «podman build -f RECIPE ...». Передаём
# тот же реестр в настоящий build: одного предварительного импорта мало.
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
            exec "$ROUTERFW_PODMAN_REAL" build --layers --cache-from "$cache" "$@"
        fi
        prev=$arg
    done
fi
exec "$ROUTERFW_PODMAN_REAL" "$@"
SH
    chmod +x "$scratch/bin/podman" || return
}

warm() {
    local target="$1" recipe="$2" cache="$address/routerfw/$1"
    printf '[PODMAN CACHE] %s | warm layers\n' "$target"
    timeout --kill-after=5 8m "$real_podman" build --layers --cache-from "$cache" \
        --cache-to "$cache" -f "$recipe" .
}

if ! start_cache; then
    echo '[WARN] Podman cache unavailable; using the ordinary smoke build.' >&2
    bash ./tester.sh "Podman Smoke"
    exit
fi
export CONTAINERS_REGISTRIES_CONF="$scratch/registries.conf"
export ROUTERFW_PODMAN_REAL="$real_podman" ROUTERFW_PODMAN_CACHE_ADDR="$address"
warm ib system/dockerfile &
ib_pid=$!
warm sb system/src.dockerfile &
sb_pid=$!
status=0
wait "$ib_pid" || status=$?
ib_pid=
wait "$sb_pid" || status=$?
sb_pid=

if ((status == 0)); then
    PATH="$scratch/bin:$PATH" bash ./tester.sh "Podman Smoke"
    if [ -n "${GITHUB_OUTPUT:-}" ]; then printf 'cache-ready=true\n' >> "$GITHUB_OUTPUT"; fi
else
    echo '[WARN] Podman layer warm-up failed; running the ordinary smoke build.' >&2
    # CI smoke, а не прогрев, определяет итог. Не сохраняем частичный кэш.
    unset CONTAINERS_REGISTRIES_CONF
    bash ./tester.sh "Podman Smoke"
fi
