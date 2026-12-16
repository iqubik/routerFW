#!/bin/bash
# file: system/src_builder.sh v2.5

i18n_base="${BASH_SOURCE[0]%/*}/lang"
[ ! -r /routerfw-lang/helper.sh ] || i18n_base=/routerfw-lang
# shellcheck source=system/lang/helper.sh
source "$i18n_base/helper.sh" || exit 1
hui_init "${SYS_LANG:-EN}" build || exit 1

set -e

# BEGIN SOURCE ROOT WORKDIR
# Держим одну блокировку от проверки владельцев до завершения дочерней команды.
source_lock_workdir() {
    cd -- "$1" || return 1
    exec 9<.
    flock -n 9 || { echo "[SOURCE ERROR] $(hui Sb_InUse)" >&2; return 1; }
    [[ ! -L .git ]] || { echo "[SOURCE SAFETY] $(hui Sb_OriginHint)" >&2; return 1; }
}
source_fix_permissions() {
    local ccache=$1 changed=0
    # chown даже с тем же владельцем меняет ctime. Тёплое дерево не обходим.
    if [[ ! -d .git || ! -f .git/HEAD || $(stat -c '%U:%G' -- .) != build:build ]]; then
        find . \( ! -user build -o ! -group build \) -exec chown -h build:build -- {} + || return 1
        changed=1
    fi
    if [[ $(stat -c '%U:%G' -- "$ccache") != build:build ]]; then
        find "$ccache" \( ! -user build -o ! -group build \) -exec chown -h build:build -- {} + || return 1
        changed=1
    fi
    if (( changed )); then echo "[INIT] $(hui Sb_SetPerms)"; else echo "[INIT] $(hui Sb_PermsFine)"; fi
}
# END SOURCE ROOT WORKDIR

echo "[INIT] $(hui Sb_Init)"
source_lock_workdir /home/build/openwrt || exit 1
source_fix_permissions /ccache || exit 1

if [[ "${1:-}" == --menuconfig ]]; then
    chown build:build /output
    tr -d '\r' < /output/_menuconfig_runner.sh > /tmp/r.sh
    sudo -E -u build bash /tmp/r.sh
    exit $?
fi

# Provision the prebuilt namespace independently of the optional make-download cache.
if [[ -z "${ROUTERFW_BUILD_RUN_ID:-}" && -z "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" &&
      -d /sb-download-cache && ! -L /sb-download-cache ]]; then
    for cache_namespace in prebuilt-v1 v1 source-v1; do
        if [[ "$cache_namespace" == v1 && "${ROUTERFW_SB_SHARED_DL:-0}" != 1 ]]; then
            continue
        fi
        cache_directory="/sb-download-cache/$cache_namespace"
        if [[ ! -e "$cache_directory" && ! -L "$cache_directory" ]]; then
            install -d -m 0755 -o build -g build "$cache_directory" || true
        fi
    done
fi

# 2. Основная логика от пользователя build
sudo -E -u build bash -s -- "$i18n_base" "${SYS_LANG:-EN}" << 'EOF'
set -e
export HOME=/home/build
# sudo starts a new Bash: initialize its catalog as the build user too.
source "$1/helper.sh"
hui_init "$2" build
shift 2

snapshot_runtime() {
python3 -B - "$@" <<'PY_ROUTERFW_SNAPSHOT'
import hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def tree_hash(path):
    digest = hashlib.sha256()
    if not path.exists():
        return digest.hexdigest()
    for item in sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix()):
        rel = item.relative_to(path).as_posix()
        if item.is_symlink():
            digest.update(f"L\0{rel}\0{os.readlink(item)}\0".encode())
        elif item.is_file():
            digest.update(f"F\0{rel}\0{sha256(item)}\0".encode())
        elif item.is_dir():
            digest.update(f"D\0{rel}\0".encode())
    return digest.hexdigest()

def overlay_inventory(path):
    root = Path(path)
    entries = []
    if root.is_dir():
        for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            if item.is_symlink():
                entries.append({"path": item.relative_to(root).as_posix(), "type": "symlink",
                                "target": os.readlink(item), "mode": item.lstat().st_mode & 0o777})
            elif item.is_file():
                entries.append({"path": item.relative_to(root).as_posix(), "type": "file",
                                "sha256": sha256(item), "size": item.stat().st_size,
                                "mode": item.stat().st_mode & 0o777})
    return entries

action, *args = sys.argv[1:]
if action == "capture":
    profile, profile_id, destination, *inputs = args
    snapshot = {"schema": 1, "profile_id": profile_id, "profile_sha256": sha256(profile),
                "inputs": {label: tree_hash(Path(path)) for label, path in
                           (value.split("=", 1) for value in inputs)}}
    # При сборке берём уже вычисленное значение из Bash, не исполняя профиль
    # повторно. Автономный capture допускает только последнее буквальное значение.
    target_id = os.environ.get("ROUTERFW_CAPTURE_TARGET_PROFILE")
    if target_id is None:
        for line in reversed(Path(profile).read_text(encoding="utf-8-sig").splitlines()):
            assignment = re.match(r"^\s*(?:export\s+)?TARGET_PROFILE\s*=\s*(.*)$", line)
            if assignment:
                literal = re.fullmatch(r'(["\']?)([A-Za-z0-9._-]+)\1\s*(?:#.*)?', assignment.group(1))
                target_id = literal.group(2) if literal else None
                break
    if target_id and re.fullmatch(r"[A-Za-z0-9._-]+", target_id):
        snapshot["target_profile"] = target_id
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
elif action == "verify":
    capture_file, profile, *inputs = args
    snapshot = json.loads(Path(capture_file).read_text(encoding="utf-8"))
    observed = {label: tree_hash(Path(path)) for label, path in
                (value.split("=", 1) for value in inputs)}
    if snapshot["profile_sha256"] != sha256(profile):
        raise SystemExit("SOURCE_INPUTS_CHANGED: profile")
    for label in sorted(observed.keys() | snapshot["inputs"].keys()):
        if observed.get(label) != snapshot["inputs"].get(label):
            raise SystemExit(f"SOURCE_INPUTS_CHANGED: {label}")
elif action == "finalize":
    capture_file, output, mode, config, overlay, hook_file, hooks_executed, *provenance = args
    output = Path(output)
    snapshot = json.loads(Path(capture_file).read_text(encoding="utf-8"))
    config = Path(config)
    hook_file = Path(hook_file)
    snapshot.update({"mode": mode, "config_sha256": sha256(config) if config.is_file() else None,
                     "rootfs_overlay": overlay_inventory(overlay),
                     "hooks": {"present": hook_file.is_file(),
                               "sha256": sha256(hook_file) if hook_file.is_file() else None,
                               "executed": hooks_executed == "1"}})
    if mode == "sourcebuilder":
        build_config = output / "build.config"
        snapshot["build_config_sha256"] = sha256(build_config) if build_config.is_file() else None
        source_commit, feed_lock, prebuilt_mode, prebuilt_result = (provenance + [None] * 4)[:4]
        feeds = []
        feed_root = Path("feeds")
        if feed_root.is_dir():
            for path in sorted(feed_root.iterdir()):
                if not path.is_dir() or not (path / ".git").exists():
                    continue
                commit = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        universal_newlines=True, check=False)
                remote = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        universal_newlines=True, check=False)
                if commit.returncode == 0 and remote.returncode == 0:
                    feeds.append({"name": path.name, "url": remote.stdout.strip(),
                                  "commit": commit.stdout.strip()})
        snapshot["source"] = {"repository": os.environ.get("SRC_REPO"),
                              "ref": os.environ.get("SRC_BRANCH"), "commit": source_commit}
        snapshot["feeds"] = {"locked": bool(feed_lock and Path(feed_lock).is_file()),
                             "lock_sha256": sha256(feed_lock) if feed_lock and Path(feed_lock).is_file() else None,
                             "revisions": feeds}
        if prebuilt_mode and prebuilt_mode != "off":
            acceleration = {"requested": prebuilt_mode, "result": prebuilt_result}
            if prebuilt_result == "prepared":
                acceleration.update(json.loads(Path(".routerfw-prebuilt-build/evidence.json").read_text()))
                acceleration["consumption"] = "UNVERIFIED"
                acceleration["run_id"] = os.environ.get("ROUTERFW_BUILD_RUN_ID") or None
                release = Path(".routerfw-prebuilt-build/release-evidence")
                if release.is_dir():
                    shutil.copytree(release, output / "routerfw-prebuilt-release")
            snapshot["acceleration"] = acceleration
    (output / "routerfw-build-snapshot.json").write_text(
        json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums, upstream = output / "sha256sums", output / ".routerfw-upstream.sha256sums"
    if checksums.is_file() and not upstream.exists():
        checksums.replace(upstream)
    entries = [path for path in output.rglob("*") if path.is_file() and path != checksums]
    checksums.write_text("".join(
        f"{sha256(path)} *{path.relative_to(output).as_posix()}\n"
        for path in sorted(entries, key=lambda item: item.relative_to(output).as_posix())
    ), encoding="utf-8")
else:
    raise SystemExit(f"unknown snapshot action: {action}")
PY_ROUTERFW_SNAPSHOT
}

[ -f /overlay_permissions.sh ] || { echo "[PERMISSIONS ERROR] $(hui Sb_PermsModule)" >&2; exit 1; }
# shellcheck source=system/overlay_permissions.sh
source /overlay_permissions.sh
PROFILE_ID=$(basename "$CONF_FILE" .conf)

# FIX: Разрешаем Git работать с папкой, даже если owner UID отличается (актуально для Docker)
git config --global --add safe.directory '*'

# Цвета
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

# 0. Подготовка конфига
[ -f "/profiles/$CONF_FILE" ] || { echo "FATAL: $(hui Sb_Profile "$CONF_FILE")"; exit 1; }
BUILD_PROFILE_SOURCE="/profiles/$CONF_FILE"
BUILD_PROFILE_COPY=$(mktemp /tmp/routerfw-profile.XXXXXX)
cp -- "$BUILD_PROFILE_SOURCE" "$BUILD_PROFILE_COPY"
sed '1s/^\xEF\xBB\xBF//' "$BUILD_PROFILE_COPY" | tr -d '\r' > /tmp/clean_config.env
source /tmp/clean_config.env

PREBUILT_MODE=${ROUTERFW_SRC_PREBUILT:-${SRC_PREBUILT:-off}}
PREBUILT_RESULT=source
case "$PREBUILT_MODE" in
    off|auto|required) ;;
    *) printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Choose)" >&2; exit 1 ;;
esac
PREBUILT_RESUME=0
SOURCE_INPUT_ACTION=''
if [[ "$PREBUILT_MODE" == off &&
      ( -e .git/routerfw-source-refresh.json || -L .git/routerfw-source-refresh.json ) ]]; then
    printf '[SOURCE SAFETY] %s\n' "$(hui Pb_Prior)" >&2
    exit 1
fi
# Идентичность не включает список пакетов и содержимое файлового overlay.
PREBUILT_IDENTITY=(
    "$PROFILE_ID" "$SRC_REPO" "$SRC_BRANCH" "$SRC_TARGET" "$SRC_SUBTARGET" "$TARGET_PROFILE" "$PREBUILT_MODE"
    "${ROUTERFW_SRC_PREBUILT_HOST_TOOLS:-${SRC_PREBUILT_HOST_TOOLS:-}}"
    "${ROUTERFW_SRC_PREBUILT_TOOLCHAIN:-${SRC_PREBUILT_TOOLCHAIN:-}}"
    "${ROUTERFW_SRC_PREBUILT_LLVM:-${SRC_PREBUILT_LLVM:-}}"
    "${SRC_PREBUILT_SOURCE_COMMIT:-}" "${SRC_PREBUILT_HOST_IMAGE:-}"
    "${SRC_PREBUILT_TOOLCHAIN_FILE:-}" "${SRC_PREBUILT_TOOLCHAIN_SHA256:-}"
    "${SRC_PREBUILT_LLVM_FILE:-}" "${SRC_PREBUILT_LLVM_SHA256:-}"
)
# Для смены входов нужен подтверждённый Git checkout; свежий том обрабатываем после checkout.
if [[ "$PREBUILT_MODE" != off && -d .git && ! -L .git ]] &&
   git rev-parse --verify HEAD >/dev/null 2>&1; then
    if [[ "$(git remote get-url origin 2>/dev/null)" != "$SRC_REPO" ]]; then
        printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Prior)" >&2
        exit 1
    fi
    SOURCE_INPUT_ACTION=$(python3 -B /src_workdir.py source-inputs -- \
        /overlay_files/hooks.sh "${ROUTERFW_PATCH_SOURCE:-/patches}" workdir-50-gib "${PREBUILT_IDENTITY[@]}") || exit 1
fi
if [[ -e .routerfw-prebuilt-build || -L .routerfw-prebuilt-build ]]; then
    if [[ "$PREBUILT_MODE" == off ]] ||
        ! python3 -B /src_workdir.py prebuilt-check -- "${PREBUILT_IDENTITY[@]}"; then
        printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Prior)" >&2
        exit 1
    fi
    PREBUILT_RESUME=1
fi

#  BUILD CACHING CONFIGURATION
echo "[CACHE] $(hui Sb_CacheOptimize)"
export RUSTC_WRAPPER="ccache"
export CCACHE_MAXSIZE="20G"
export CCACHE_COMPRESS="true"

export SRC_REPO SRC_BRANCH SRC_TARGET SRC_SUBTARGET SRC_DEVICE PROFILE_NAME SRC_PACKAGES

echo "=================================================="
echo "   $(hui Sb_Name "$PROFILE_NAME")"
echo "=================================================="

BUILD_START_MS=$(($(date +%s%N) / 1000000))
SOURCE_PHASE_ROWS=()
TIMESTAMP=$(TZ='UTC-3' date +%d%m%y-%H%M%S)
if [ -n "${ROUTERFW_BUILD_RUN_ID:-}" ]; then
    if [[ ! "$ROUTERFW_BUILD_RUN_ID" =~ ^[0-9a-f]{32}$ ]]; then
        printf '[ERROR] %s\n' "$(hui Ib_BuildRunId)" >&2
        exit 1
    fi
    TIMESTAMP="run-$ROUTERFW_BUILD_RUN_ID"
fi
BUILD_CAPTURE="/tmp/routerfw-build-${PROFILE_ID}-$$.json"

# BEGIN SOURCE BUILD PROFILE HELPERS
source_now_ms() {
    local now
    now=$(date +%s%N) || return 1
    [[ "$now" =~ ^[0-9]+$ ]] || return 1
    printf '%s' "$((now / 1000000))"
}

source_record_phase() {
    SOURCE_PHASE_ROWS+=("$1"$'\t'"$2")
    printf '[TIME] %s ms | %s\n' "$1" "$2"
}

source_measure() {
    local name="$1" start end status
    shift
    start=$(source_now_ms) || return 1
    if "$@"; then status=0; else status=$?; fi
    end=$(source_now_ms) || return 1
    source_record_phase "$((end - start))" "$name"
    return "$status"
}

source_cache_snapshot() {
    LC_ALL=C ccache -s 2>/dev/null | awk '
        /^Cacheable calls:/ { value=$0; sub(/^[^:]*:[[:space:]]*/, "", value); sub(/[[:space:]].*$/, "", value); cacheable=value }
        /^[[:space:]]+Hits:/ && !hits_seen { value=$0; sub(/^[^:]*:[[:space:]]*/, "", value); sub(/[[:space:]].*$/, "", value); hits=value; hits_seen=1 }
        /^[[:space:]]+Misses:/ && !misses_seen { value=$0; sub(/^[^:]*:[[:space:]]*/, "", value); sub(/[[:space:]].*$/, "", value); misses=value; misses_seen=1 }
        /^Uncacheable calls:/ { value=$0; sub(/^[^:]*:[[:space:]]*/, "", value); sub(/[[:space:]].*$/, "", value); uncacheable=value }
        END { if (cacheable == "" || hits == "" || misses == "" || uncacheable == "") exit 1; print cacheable, hits, misses, uncacheable }
    '
}

source_cache_report_delta() {
    local before="$1" after="$2" label="$3"
    local bc bh bm bu ac ah am au cacheable hits misses uncacheable percent
    if [[ -z "$before" || -z "$after" ]]; then
        printf '[CACHE DELTA WARN] %s\n' "$(hui Sb_CacheUnavail "$label")"
        return 0
    fi
    read -r bc bh bm bu <<< "$before"
    read -r ac ah am au <<< "$after"
    cacheable=$((ac - bc)); hits=$((ah - bh)); misses=$((am - bm)); uncacheable=$((au - bu))
    if (( cacheable < 0 || hits < 0 || misses < 0 || uncacheable < 0 )); then
        printf '[CACHE DELTA WARN] %s\n' "$(hui Sb_CacheReset "$label")"
        return 0
    fi
    percent=0
    (( cacheable == 0 )) || percent=$((hits * 10000 / cacheable))
    printf '[CACHE DELTA] %s: cacheable +%s, hits +%s, misses +%s, uncacheable +%s, hit rate %d.%02d%%\n' \
        "$label" "$cacheable" "$hits" "$misses" "$uncacheable" "$((percent / 100))" "$((percent % 100))"
}

source_print_slowest_phases() {
    (( ${#SOURCE_PHASE_ROWS[@]} > 0 )) || return 0
    printf '\n[PROFILE] %s\n' "$(hui Sb_ProfileSlow)"
    printf '%s\n' "${SOURCE_PHASE_ROWS[@]}" | LC_ALL=C sort -t $'\t' -k1,1nr | head -n 5 |
        while IFS=$'\t' read -r elapsed name; do printf '[TOP] %s ms | %s\n' "$elapsed" "$name"; done
}
# END SOURCE BUILD PROFILE HELPERS

# BEGIN SOURCE REPRODUCIBILITY HELPERS
source_repro_kernel_host() {
    # OpenWrt passes this Kconfig string explicitly to Kbuild. An empty value
    # falls back to the container hostname in Linux's mkcompile_h.
    local value
    SOURCE_REPRO_KERNEL_DEFAULT=0
    grep -Eq '^[[:space:]]*config[[:space:]]+KERNEL_BUILD_DOMAIN([[:space:]]|$)' config/Config-kernel.in 2>/dev/null || return 0
    value=$(sed -n 's/^CONFIG_KERNEL_BUILD_DOMAIN=//p; /^# CONFIG_KERNEL_BUILD_DOMAIN is not set$/s/.*/""/p' .config | tail -n 1)
    [[ -z "$value" || "$value" == '""' ]] || return 0
    sed -i -e '/^CONFIG_KERNEL_BUILD_DOMAIN=/d' -e '/^# CONFIG_KERNEL_BUILD_DOMAIN is not set$/d' .config || return 1
    printf '%s\n' 'CONFIG_KERNEL_BUILD_DOMAIN="routerfw"' >> .config || return 1
    SOURCE_REPRO_KERNEL_DEFAULT=1
}

source_repro_ca_restore() {
    if [[ -n "${SOURCE_REPRO_CA_BACKUP:-}" ]]; then
        mv -fT -- "$SOURCE_REPRO_CA_BACKUP" package/system/ca-certificates/Makefile || return 1
        SOURCE_REPRO_CA_BACKUP=
    fi
}

source_repro_ca_prepare() {
    local recipe=package/system/ca-certificates/Makefile updated rollback
    # Match the audited generator, and leave explicitly customized recipes alone.
    [[ -f "$recipe" && ! -L "$recipe" && ! -L "${recipe%/*}" ]] || return 0
    grep -qx 'PKG_HASH:=33b44ef78653ecd3f0f2f13e5bba6be466be2e7da72182f737912b81798ba5d2' "$recipe" || return 0
    grep -qx 'PKG_NAME:=ca-certificates' "$recipe" || return 0
    grep -Eq '^CONFIG_PACKAGE_ca-(bundle|certificates)=[ym]$' .config || return 0
    grep -qx 'define Build/Install' "$recipe" || return 0
    if grep -Eq '^[[:space:]]*(define[[:space:]]+Build/Compile([[:space:]]|$)|Build/Compile[[:space:]]*[:?+]?=|Hooks/Compile/Pre[[:space:]]*[:?+]?=)' "$recipe"; then
        return 0
    fi
    updated=$(mktemp -- "${recipe%/*}/.routerfw-ca-recipe.XXXXXX") || return 1
    # Keep temporary files out of the package directory while make hashes it.
    # Store the rollback copy inside Git metadata on the same filesystem.
    rollback=$(mktemp -- .git/routerfw-ca-original.XXXXXX) || {
        rm -f -- "$updated"; return 1;
    }
    if ! cp -p -- "$recipe" "$rollback" ||
       ! awk '
           /^define Build\/Install$/ {
               count++
               print "define RouterFW/CleanMozillaCertificates"
               print "\t+$(MAKE) -C \"$(PKG_BUILD_DIR)/mozilla\" clean"
               print "\tif [ -n \"$(PKG_INSTALL_DIR)\" ]; then rm -f -- \"$(PKG_INSTALL_DIR)/usr/share/ca-certificates/mozilla/\"*.crt; fi"
               print "endef"
               print "Hooks/Compile/Pre += RouterFW/CleanMozillaCertificates"
           }
           { print }
           END { if (count != 1) exit 1 }
       ' "$rollback" > "$updated" ||
       ! chmod --reference="$rollback" "$updated"; then
        rm -f -- "$rollback" "$updated"
        return 1
    fi
    SOURCE_REPRO_CA_BACKUP=$rollback
    if ! mv -fT -- "$updated" "$recipe"; then
        rm -f -- "$updated"
        return 1
    fi
    printf '%s\n' '[ROUTERFW_SB_REPRO] ca_bundle=clean_before_compile'
}
# Old OpenWrt sets CCACHE_DIR in per-target make exports instead of Kconfig.
# Recognize the actual upstream wiring, not a profile name or release number.
source_ccache_legacy_supported() {
    [[ -f config/Config-devel.in ]] || return 1
    ! grep -Eq '^[[:space:]]*config[[:space:]]+CCACHE_DIR([[:space:]]|$)' config/Config-devel.in || return 1
    grep -Fq ': export CCACHE_DIR:=$(STAGING_DIR)/ccache)' include/package.mk &&
        grep -Fq ': export CCACHE_DIR:=$(STAGING_DIR_HOST)/ccache)' include/host-build.mk
}

source_ccache_legacy_restore() {
    local state="${SOURCE_CCACHE_BACKUP:-}" file
    [[ -n "$state" ]] || return 0
    for file in package.mk host-build.mk; do
        if [[ -f "$state/$file" ]]; then
            mv -fT -- "$state/$file" "include/$file" || return 1
        fi
    done
    rmdir -- "$state" || return 1
    SOURCE_CCACHE_BACKUP=
}

source_ccache_legacy_patch() {
    local state file slot
    source_ccache_legacy_supported || return 1
    state=$(mktemp -d -- .git/routerfw-ccache.XXXXXX) || return 1
    SOURCE_CCACHE_BACKUP=$state
    for file in package.mk host-build.mk; do
        case "$file" in
            package.mk) slot='STAGING_DIR' ;;
            host-build.mk) slot='STAGING_DIR_HOST' ;;
        esac
        [[ -f "include/$file" && ! -L "include/$file" ]] || return 1
        if ! cp -p -- "include/$file" "$state/$file.copy" ||
            ! mv -fT -- "$state/$file.copy" "$state/$file"; then
            rm -f -- "$state/$file.copy"
            return 1
        fi
        if ! sed 's@\(: export CCACHE_DIR:=\)\$('"$slot"')/ccache)@\1/ccache)@' \
                "$state/$file" > "$state/$file.new" ||
            ! grep -Fq ': export CCACHE_DIR:=/ccache)' "$state/$file.new" ||
            ! chmod --reference="$state/$file" "$state/$file.new" ||
            ! mv -fT -- "$state/$file.new" "include/$file"; then
            rm -f -- "$state/$file.new"
            return 1
        fi
    done
    printf '%s\n' '[ROUTERFW_SB_CCACHE] legacy_dir=/ccache'
}
# END SOURCE REPRODUCIBILITY HELPERS

# BEGIN SOURCE DOWNLOAD CACHE HELPERS
source_download_cache_restore() {
    if [[ -n "${SOURCE_DOWNLOAD_MK_BACKUP:-}" ]]; then
        mv -f -- "$SOURCE_DOWNLOAD_MK_BACKUP" include/download.mk || return 1
        SOURCE_DOWNLOAD_MK_BACKUP=
    fi
}

source_download_cache_enable() {
    [[ "${ROUTERFW_SB_SHARED_DL:-0}" == 1 && -z "${ROUTERFW_BUILD_RUN_ID:-}" &&
       -z "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" ]] || return 0
    local original=include/download.mk changed backup
    local needle='$(SCRIPT_DIR)/download.pl'
    if [[ ! -w /sb-download-cache/v1 || -L /sb-download-cache/v1 ||
          ! -r /sb_download_cache.py || ! -f "$original" || -L "$original" ]] ||
       ! grep -Fq "$needle" "$original"; then
        printf '%s\n' '[ROUTERFW_SB_DOWNLOAD_CACHE] result=unavailable' >&2
        return 0
    fi
    backup=$(mktemp include/.routerfw-download-original.XXXXXX) || return 0
    changed=$(mktemp include/.routerfw-download-wrapper.XXXXXX) || {
        rm -f -- "$backup"; return 0;
    }
    if ! cp -p -- "$original" "$backup" ||
       ! sed 's@$(SCRIPT_DIR)/download[.]pl@python3 -B /sb_download_cache.py "$(SCRIPT_DIR)/download.pl"@g' "$backup" > "$changed" ||
       ! chmod --reference="$backup" "$changed" ||
       ! mv -f -- "$changed" "$original"; then
        rm -f -- "$backup" "$changed"
        printf '%s\n' '[ROUTERFW_SB_DOWNLOAD_CACHE] result=unavailable' >&2
        return 0
    fi
    SOURCE_DOWNLOAD_MK_BACKUP=$backup
    export ROUTERFW_SB_CACHE_ROOT=/sb-download-cache/v1 ROUTERFW_SB_DL_DIR="$PWD/dl"
    printf '%s\n' '[ROUTERFW_SB_DOWNLOAD_CACHE] result=enabled'
}

# END SOURCE DOWNLOAD CACHE HELPERS

source_profile_exit() {
    local status=$? end_ms elapsed_ms
    if [[ -n "${SOURCE_CCACHE_BACKUP:-}" ]] && ! source_ccache_legacy_restore; then
        printf '%s\n' '[ROUTERFW_SB_CCACHE] legacy_restore_failed' >&2
        status=1
    fi
    if [[ -n "${SOURCE_REPRO_CA_BACKUP:-}" ]] && ! source_repro_ca_restore; then
        printf '%s\n' '[ROUTERFW_SB_REPRO] ca_bundle=restore_failed' >&2
        status=1
    fi
    if ! source_download_cache_restore; then
        printf '%s\n' '[ROUTERFW_SB_DOWNLOAD_CACHE] result=restore_failed' >&2
        status=1
    fi
    rm -f -- "$BUILD_CAPTURE" "$BUILD_PROFILE_COPY"
    if (( status != 0 && ${SOURCE_PROFILE_SUMMARY_DONE:-0} != 1 )); then
        end_ms=$(source_now_ms 2>/dev/null || true)
        if [[ "$end_ms" =~ ^[0-9]+$ ]]; then
            elapsed_ms=$((end_ms - BUILD_START_MS))
            printf '[TIME] %s ms | SB build total (failed)\n' "$elapsed_ms"
        fi
        source_print_slowest_phases
    fi
    return "$status"
}
trap source_profile_exit EXIT

BUILD_INPUTS=("custom_files=/overlay_files" "custom_patches=/patches" "src_packages=/input_packages")
ROUTERFW_CAPTURE_TARGET_PROFILE="${TARGET_PROFILE:-}" snapshot_runtime capture "$BUILD_PROFILE_COPY" "$PROFILE_ID" "$BUILD_CAPTURE" "${BUILD_INPUTS[@]}"
source_witness_verify() {
    snapshot_runtime verify "$BUILD_CAPTURE" "$BUILD_PROFILE_SOURCE" "${BUILD_INPUTS[@]}" ||
        { printf '[SOURCE SAFETY] %s\n' "$(hui Sb_InputsChanged)" >&2; return 1; }
}

# 1. GIT / FEEDS
# BEGIN SOURCE GIT AND FEEDS HELPERS (isolated regression tests extract this block)
# Сохраняем persistent workdir, но не допускаем смешивания содержимого разных upstream.
# Храним только объекты upstream, без .config, feeds, патчей и данных профиля.
# tar.gz переносит bundle целиком; Linux checkout восстанавливает биты и ссылки из Git.
source_cache_problem() {
    local cache_event='SOURCE CACHE'
    printf '[%s] %s %s reason=%s\n' "$cache_event" "$1" "$2" "$3" >&2
}
source_fetch_cached() (
    local cache="${ROUTERFW_SB_SOURCE_CACHE_ROOT:-/sb-download-cache/source-v1}"
    local ref="$1" repo="$2" commit key archive tmp resolved kind spec upstream_tag='' branch_tracking='' publish='' clean='' objects pack bundle_header='# v2 git bundle'
    [[ -z "${ROUTERFW_BUILD_RUN_ID:-}" && -z "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" ]] || exit 1
    [[ -d "$cache" && ! -L "$cache" && -w "$cache" ]] || exit 1
    if [[ "$ref" =~ ^[0-9a-f]{40}$ ]]; then
        commit="$ref"
    else
        case "$ref" in
            refs/heads/*|refs/tags/*) spec="$ref" ;;
            refs/*) exit 1 ;;
            *) spec='' ;;
        esac
        if [[ -n "$spec" ]]; then
            resolved=$(git ls-remote -- origin "$spec" "$spec^{}") || exit 1
        else
            resolved=$(git ls-remote -- origin "refs/heads/$ref" "refs/tags/$ref" "refs/tags/$ref^{}") || exit 1
        fi
        local branch='' tag='' peeled=''
        while read -r commit kind; do
            case "$kind" in
                "refs/heads/$ref"|"$spec")
                    if [[ "$kind" == refs/heads/* ]]; then branch="$commit"; branch_tracking="refs/remotes/origin/${kind#refs/heads/}"; else tag="$commit"; upstream_tag="$kind"; fi ;;
                "refs/tags/$ref") tag="$commit"; upstream_tag="$kind" ;;
                "refs/tags/$ref^{}"|"$spec^{}") peeled="$commit" ;;
            esac
        done <<< "$resolved"
        # Не угадываем, если upstream объявил одноимённые ветку и тег.
        [[ -z "$branch" || -z "$tag" ]] || exit 1
        # Для нестандартной схемы tracking обычный fetch сам применяет refspec.
        if [[ -n "$branch_tracking" ]]; then
            [[ "$(git config --get-all remote.origin.fetch)" == '+refs/heads/*:refs/remotes/origin/*' ]] || exit 1
        fi
        commit="${branch:-${peeled:-$tag}}"
        [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || exit 1
    fi
    # Для тёплого дерева хватает уже имеющегося объекта. Для нового профиля
    # общий архив заменяет сетевую передачу всего packfile.
    if git cat-file -e "$commit^{commit}" 2>/dev/null &&
        { [[ -z "$upstream_tag" ]] ||
            { [[ "$(git rev-parse --verify "$upstream_tag" 2>/dev/null)" == "$tag" ]] &&
              [[ "$(git rev-parse --verify "$upstream_tag^{commit}" 2>/dev/null)" == "$commit" ]]; }; }; then
        git fetch --no-tags . "$commit" || exit 1
        if [[ -n "$branch_tracking" ]]; then git update-ref "$branch_tracking" "$commit" || exit 1; fi
        exit 0
    fi
    key=$(printf '%s\n%s\n' "$repo" "$commit" | sha256sum) || exit 1
    key="${key%% *}"
    archive="$cache/$key.tar.gz"
    [[ ! -L "$cache/$key.lock" ]] || exit 1
    exec 8>>"$cache/$key.lock" || exit 1
    # Первый fetch большого upstream может идти несколько минут.
    if ! flock -x -w 600 8; then
        source_cache_problem WAIT_TIMEOUT "$commit" lock_timeout_falling_back_to_origin
        exit 1
    fi
    tmp=$(mktemp -d) || exit 1
    trap 'rm -rf -- "$tmp"; if [[ -n "$publish" ]]; then rm -f -- "$publish"; fi' EXIT
    if [[ -f "$archive" && ! -L "$archive" ]] &&
        tar -xOzf "$archive" -- source.bundle > "$tmp/source.bundle" &&
        [[ "$(git bundle list-heads "$tmp/source.bundle" refs/heads/routerfw-source)" == "$commit refs/heads/routerfw-source" ]] &&
        { [[ -z "$upstream_tag" ]] || [[ "$(git bundle list-heads "$tmp/source.bundle" "$upstream_tag")" == "$tag $upstream_tag" ]]; } &&
        git -c fetch.fsckObjects=true fetch --tags "$tmp/source.bundle" refs/heads/routerfw-source &&
        [[ "$(git rev-parse --verify "FETCH_HEAD^{commit}")" == "$commit" ]]; then
        if [[ -n "$branch_tracking" ]]; then git update-ref "$branch_tracking" "$commit" || exit 1; fi
        printf '[SOURCE CACHE] HIT %s\n' "$commit"
        exit 0
    fi
    if [[ -e "$archive" ]]; then
        printf '[SOURCE CACHE] REPAIR %s\n' "$commit"
    fi
    objects="$PWD/.git/objects"
    if [[ ! -s "$objects/info/alternates" && ! -e .git/shallow && -z "${GIT_ALTERNATE_OBJECT_DIRECTORIES:-}" ]] &&
        [[ -z "$(find "$objects" -type f -print -quit)" ]]; then clean=1; fi
    if [[ -n "$upstream_tag" ]]; then
        git -c fetch.unpackLimit=1 fetch origin "$upstream_tag:$upstream_tag" || exit 1
    else
        git -c fetch.unpackLimit=1 fetch origin "$ref" || exit 1
    fi
    [[ "$(git rev-parse --verify "FETCH_HEAD^{commit}")" == "$commit" ]] || exit 1
    # Холодный fetch уже получил самодостаточный pack от Git. Сохраняем его,
    # не перепаковывая всю историю. Для другого формата/нескольких pack/loose
    # успешная сборка продолжается без публикации кэша.
    [[ "$clean" == 1 ]] || exit 0
    if [[ -e .git/shallow || "${#commit}" != 40 ]]; then
        source_cache_problem SKIP "$commit" shallow_or_unknown_format
        exit 0
    fi
    local -a packs=("$objects"/pack/*.pack)
    if [[ "${#packs[@]}" != 1 || ! -f "${packs[0]}" ||
        -n "$(find "$objects" -mindepth 2 -maxdepth 2 -type f ! -path "$objects/pack/*" -print -quit)" ]]; then
        source_cache_problem SKIP "$commit" non_single_pack
        exit 0
    fi
    pack="${packs[0]}"
    # Заголовок стандартного Git bundle v2, перед исходным pack без prerequisite.
    # Ref-ы получены от Git в пустой репозиторий; рабочие файлы в архив не входят.
    {
        printf '%s\n%s refs/heads/routerfw-source\n' "$bundle_header" "$commit" &&
        git for-each-ref --format='%(objectname) %(refname)' refs/tags &&
        printf '\n' &&
        cat "$pack"
    } > "$tmp/source.bundle" || { source_cache_problem SKIP "$commit" container_temp_write_failed; exit 0; }
    publish=$(mktemp "$cache/.source.XXXXXXXX") || { source_cache_problem SKIP "$commit" cache_temp_write_failed; exit 0; }
    if git bundle verify "$tmp/source.bundle" >/dev/null 2>&1 &&
        tar -C "$tmp" -I 'gzip -1' -cf "$publish" -- source.bundle &&
        mv -fT -- "$publish" "$archive"; then
        publish=''
        printf '[SOURCE CACHE] STORE %s\n' "$commit"
    else
        source_cache_problem SKIP "$commit" verify_or_publish_failed
    fi
    exit 0
)
source_sync_git() {
    local old_url='' target_commit=''
    if [[ -z "${SRC_REPO:-}" || -z "${SRC_BRANCH:-}" ]]; then
        echo "[SOURCE ERROR] $(hui Sb_RepoRequired)" >&2
        return 1
    fi
    if ! git check-ref-format --branch "$SRC_BRANCH" >/dev/null 2>&1; then
        echo "[SOURCE ERROR] $(hui Sb_RefInvalid)" >&2
        return 1
    fi
    if [[ -e .git && ! -d .git ]]; then
        echo "[SOURCE SAFETY] $(hui Sb_UnexpectedDotGit)" >&2
        return 1
    fi
    if [[ ! -d .git ]]; then
        # The separately mounted download cache (dl/) exists even in a fresh workdir.
        # All OTHER non-Git data must be protected against accidental checkout/overwrite.
        if [[ -n "$(find . -mindepth 1 -maxdepth 1 ! -name dl -print -quit)" ]]; then
            echo "[SOURCE SAFETY] $(hui Sb_Nonempty)" >&2
            return 1
        fi
        # Preserve the existing Git compatibility settings for the first initialization.
        git config --global init.defaultBranch master
        git config --global http.postBuffer 524288000
        git config --global http.version HTTP/1.1
        git init || return 1
        git remote add origin "$SRC_REPO" || return 1
    else
        # An unborn Git directory must not be treated as an empty checkout if it
        # contains unrelated files. dl/ is an independent, persistent mount.
        if ! git rev-parse --verify HEAD >/dev/null 2>&1 &&
           [[ -n "$(find . -mindepth 1 -maxdepth 1 ! -name .git ! -name dl -print -quit)" ]]; then
            echo "[SOURCE SAFETY] $(hui Sb_Unborn)" >&2
            return 1
        fi
        if old_url=$(git remote get-url origin 2>/dev/null); then
            if [[ "$old_url" != "$SRC_REPO" ]]; then
                if git rev-parse --verify HEAD >/dev/null 2>&1; then
                    echo "[SOURCE SAFETY] $(hui Sb_OriginChanged)" >&2
                    echo "[SOURCE SAFETY] $(hui Sb_OriginHint)" >&2
                    return 1
                fi
                # Only an unpopulated repository may safely acquire a new origin.
                git remote set-url origin "$SRC_REPO" || return 1
            fi
        else
            if git rev-parse --verify HEAD >/dev/null 2>&1; then
                echo "[SOURCE SAFETY] $(hui Sb_NoOrigin)" >&2
                return 1
            fi
            git remote add origin "$SRC_REPO" || return 1
        fi
    fi

    source_kernel_pending || return 1

    echo "[GIT] $(hui Sb_FetchRef)"
    source_fetch_cached "$SRC_BRANCH" "$SRC_REPO" || git fetch origin "$SRC_BRANCH" || return 1
    target_commit=$(git rev-parse --verify 'FETCH_HEAD^{commit}') || return 1
    if (( ${PREBUILT_RESUME:-0} )) && [[ "$target_commit" != "$(git rev-parse --verify HEAD)" ]]; then
        printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Prior)" >&2
        return 1
    fi
    # Upstream не должен перезаписать наше незакоммиченное дерево пакетов.
    local reserved
    reserved=$(git ls-tree "$target_commit" -- package/custom-imports) || return 1
    if [[ -n "$reserved" ]]; then
        echo "[SOURCE SAFETY] package/custom-imports" >&2
        return 1
    fi
    if (( ${PREBUILT_RESUME:-0} )) &&
        ! python3 -B /src_workdir.py prebuilt-begin -- "${PREBUILT_IDENTITY[@]}"; then
        printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Prior)" >&2
        return 1
    fi
    git checkout --detach -f "$target_commit" || return 1
    git reset --hard "$target_commit" || return 1
    if [[ "$(git rev-parse --verify HEAD)" != "$target_commit" ]]; then
        echo "[SOURCE ERROR] $(hui Sb_HeadMismatch)" >&2
        return 1
    fi
    echo "[GIT] $(hui Sb_RefVerified "$target_commit")"
    SOURCE_COMMIT="$target_commit"
}

# Наличие соседнего feed или его .tmp не подтверждает целостность остальных.
# Проверяем только прямые Git-записи OpenWrt. Флаги (--root), include и
# нестандартные методы могут иметь другое размещение; их разбирает scripts/feeds.
source_check_git_feeds() {
    local method name url
    while read -r method name url || [[ -n "$method" ]]; do
        case "$method" in src-git|src-git-full) ;; *) continue ;; esac
        [[ "$name" =~ ^[a-zA-Z0-9_]+$ && -n "$url" && "$url" != \#* ]] || continue
        if [[ ! -d "feeds/$name" || ! -f "feeds/$name.index" ||
              -z "$(find -H "feeds/$name" -mindepth 1 -maxdepth 1 ! -name .git -print -quit)" ]]; then
            hui Sb_FeedIncomplete "$name"
            return 1
        fi
    done < "$1"
}

source_sync_feeds() {
    local state_dir="${ROUTERFW_FEEDS_STATE_DIR:-/ccache}" state_file stamp_file incomplete
    local config_file='' feeds_config_hash='' feeds_lock_hash='' fingerprint='' now last_version last_fingerprint last_update
    local age_seconds max_age_hours="${SRC_FEEDS_MAX_AGE_HOURS:-24}" refresh_reason=''
    state_file="$state_dir/.routerfw_feeds_state_v2"
    if [[ ! "$max_age_hours" =~ ^[0-9]{1,5}$ ]]; then
        echo "[FEEDS ERROR] $(hui Sb_FeedsAgeInteger)" >&2
        return 1
    fi
    # Convert base-10 even when the profile uses a leading zero (bash would use octal).
    max_age_hours=$((10#$max_age_hours))
    if (( max_age_hours > 8760 )); then
        echo "[FEEDS ERROR] $(hui Sb_FeedsAgeLimit)" >&2
        return 1
    fi
    if [[ -n "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" ]]; then
        [ -f "$ROUTERFW_ACCEPTANCE_FEEDS_LOCK" ] || {
            echo "[FEEDS ERROR] $(hui Sb_FeedsLock)" >&2
            return 1
        }
        python3 -B - "$ROUTERFW_ACCEPTANCE_FEEDS_LOCK" \
            "$(hui Sb_FeedLockArray)"  "$(hui Sb_FeedLockObject)"  "$(hui Sb_FeedLockEntry)" <<'PY_ROUTERFW_FEEDS_LOCK' || return 1
import json, re, sys
from pathlib import Path
lock = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not isinstance(lock, dict) or lock.get("schema") != 1 or not isinstance(lock.get("feeds"), list) or not lock["feeds"]:
    raise SystemExit(sys.argv[2])
seen, lines = set(), []
for item in lock["feeds"]:
    if not isinstance(item, dict):
        raise SystemExit(sys.argv[3])
    name, url, commit = item.get("name"), item.get("url"), item.get("commit")
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in seen or
            not isinstance(url, str) or not url.startswith("https://") or any(c.isspace() for c in url) or
            not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)):
        raise SystemExit(sys.argv[4])
    seen.add(name)
    lines.append(f"src-git {name} {url}\n")
Path("feeds.conf").write_text("".join(lines), encoding="utf-8")
PY_ROUTERFW_FEEDS_LOCK
        config_file=feeds.conf
        feeds_lock_hash=$(sha256sum -- "$ROUTERFW_ACCEPTANCE_FEEDS_LOCK" | awk '{print $1}') || return 1
    elif [[ -f feeds.conf ]]; then
        config_file=feeds.conf
    elif [[ -f feeds.conf.default ]]; then
        config_file=feeds.conf.default
    else
        echo "[FEEDS ERROR] $(hui Sb_NoFeeds)" >&2
        return 1
    fi
    feeds_config_hash=$(sha256sum -- "$config_file" | awk '{print $1}') || return 1
    fingerprint=$(printf '%s\0' "$SRC_REPO" "$SRC_BRANCH" "$SOURCE_COMMIT" "$feeds_config_hash" "$feeds_lock_hash" | sha256sum | awk '{print $1}') || return 1
    now=$(date +%s) || return 1
    if [[ ! -d feeds || -z "$(find feeds -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
        refresh_reason=$(hui Sb_FeedsAbsent)
    elif ! incomplete=$(source_check_git_feeds "$config_file"); then
        refresh_reason=$incomplete
    elif [[ ! -f "$state_file" ]]; then
        refresh_reason=$(hui Sb_FeedsNoState)
    else
        IFS=' ' read -r last_version last_fingerprint last_update < "$state_file" || true
        if [[ "$last_version" != v2 || "$last_fingerprint" != "$fingerprint" ]]; then
            refresh_reason=$(hui Sb_FeedsChanged)
        elif [[ ! "$last_update" =~ ^[0-9]{1,12}$ ]]; then
            refresh_reason=$(hui Sb_FeedsBadStamp)
        else
            age_seconds=$((now - 10#$last_update))
            if (( age_seconds < 0 || age_seconds >= max_age_hours * 3600 )); then
                refresh_reason=$(hui Sb_FeedsExpired)
            fi
        fi
    fi

    if [[ -n "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" ]]; then
        refresh_reason=$(hui Sb_FeedsImmutable)
    elif [[ -z "$refresh_reason" ]]; then
        echo "[FEEDS] $(hui Sb_CachedFeeds "${max_age_hours}")"
        return 0
    fi
    echo "[FEEDS] $(hui Sb_RefreshFeeds "$refresh_reason")"
    # Invalidate before running: failed install must not leave a 'valid' cache marker.
    rm -f -- "$state_file" || return 1
    ./scripts/feeds update -a || return 1
    if [[ -n "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" ]]; then
        python3 -B - "$ROUTERFW_ACCEPTANCE_FEEDS_LOCK" \
            "$(hui Sb_FeedLockSet)"  "$(hui Sb_FeedLockOrigin)"  "$(hui Sb_FeedLockCommit)" <<'PY_ROUTERFW_FEEDS_PIN' || return 1
import json, re, subprocess, sys
from pathlib import Path
lock = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
expected = {item["name"]: item for item in lock["feeds"]}
entries = {path.name for path in Path("feeds").iterdir() if path.is_dir() and not path.is_symlink()}
metadata = {name + ".tmp" for name in expected}
configured = entries & set(expected)
unexpected = entries - set(expected) - metadata
if configured != set(expected) or unexpected:
    raise SystemExit(re.sub(r"@([1-3])@", lambda m: str(sorted((configured, unexpected, expected)[int(m[1]) - 1])), sys.argv[2]))
def git(feed, *args):
    return subprocess.run(["git", "-C", str(Path("feeds") / feed), *args],
                          check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True).stdout.strip()
def without_git_suffix(url):
    return url[:-4] if url.endswith(".git") else url
for name, item in sorted(expected.items()):
    if without_git_suffix(git(name, "remote", "get-url", "origin")) != without_git_suffix(item["url"]):
        raise SystemExit(sys.argv[3].replace("@1@", name))
    subprocess.run(["git", "-C", str(Path("feeds") / name), "fetch", "origin", item["commit"]], check=True)
    subprocess.run(["git", "-C", str(Path("feeds") / name), "checkout", "--detach", item["commit"]], check=True)
    actual = git(name, "rev-parse", "HEAD")
    if actual != item["commit"]:
        raise SystemExit(re.sub(r"@([1-3])@", lambda m: (name, item["commit"], actual)[int(m[1]) - 1], sys.argv[4]))
    print(f"[FEEDS LOCK] {name} {actual}")
PY_ROUTERFW_FEEDS_PIN
        # Первый update построил индексы до checkout нужных SHA. -i не скачивает HEAD.
        ./scripts/feeds update -i -a || return 1
    fi
    ./scripts/feeds install -a || return 1
    if ! incomplete=$(source_check_git_feeds "$config_file"); then
        echo "[FEEDS ERROR] $incomplete" >&2
        return 1
    fi
    stamp_file=$(mktemp -- "$state_dir/.routerfw-feeds.XXXXXXXXXX") || return 1
    if ! printf 'v2 %s %s\n' "$fingerprint" "$now" > "$stamp_file" || ! mv -f -- "$stamp_file" "$state_file"; then
        rm -f -- "$stamp_file"
        echo "[FEEDS ERROR] $(hui Sb_FeedsSaveFailed)" >&2
        return 1
    fi
    echo "[FEEDS] $(hui Sb_FeedsUpdated)"
}
# END SOURCE GIT AND FEEDS HELPERS

# BEGIN SOURCE OVERLAY LIFECYCLE HELPERS (tests extract this block)
# Manifests contain NUL-separated (SHA256, relative path) pairs for routerFW-owned
# untracked files only. Never prune unknown files or user changes.
LIFECYCLE_PATCH_STATE='.routerfw_patch_owned_v1'
LIFECYCLE_FILES_STATE='.routerfw_files_owned_v1'
LIFECYCLE_FILES_DIRS_STATE='.routerfw_files_dirs_owned_v1'
declare -A lifecycle_dirs_before=()
declare -A lifecycle_files_before=()
declare -A lifecycle_files_adopted=()

lifecycle_error() { printf '[LIFECYCLE SAFETY] %s\n' "$*" >&2; return 1; }

lifecycle_safe_path() {
    local rel="$1" component
    local -a components
    [[ -n "$rel" && "$rel" != /* && "$rel" != */ && "$rel" != *//* && "$rel" != *$'\n'* && "$rel" != *$'\r'* ]] || return 1
    IFS='/' read -r -a components <<< "$rel"
    for component in "${components[@]}"; do
        [[ -n "$component" && "$component" != '.' && "$component" != '..' ]] || return 1
    done
    case "$rel" in
        .git|.git/*|dl|dl/*|.routerfw_*|files/hooks.sh) return 1 ;;
    esac
}

lifecycle_validate_dest() {
    local rel="$1" allow_leaf_link="${2:-no}" current='' component index
    local -a components
    lifecycle_safe_path "$rel" || { lifecycle_error "$(hui SbLifeUnsafe "$rel")"; return 1; }
    IFS='/' read -r -a components <<< "$rel"
    for (( index=0; index<${#components[@]}; index++ )); do
        component="${components[index]}"
        current="${current:+$current/}$component"
        if [[ -L "$current" ]] && ! { [[ "$allow_leaf_link" == yes ]] && (( index == ${#components[@]} - 1 )); }; then
            lifecycle_error "$(hui SbLifeSymlink "$current")"; return 1
        fi
        if (( index < ${#components[@]}-1 )) && [[ -e "$current" && ! -d "$current" ]]; then
            lifecycle_error "$(hui SbLifeParent "$current")"; return 1
        fi
    done
    if [[ -e "$current" && ! -f "$current" ]] && ! { [[ "$allow_leaf_link" == yes ]] && [[ -L "$current" ]]; }; then
        lifecycle_error "$(hui SbLifeDest "$current")"; return 1
    fi
}

# Directories have a separate NUL-terminated ownership state. Only paths below
# files/ may be owned, and the files/ root itself is never removed.
lifecycle_validate_owned_dir() {
    local rel="$1" current='' component
    local -a components
    [[ "$rel" == files/* ]] || { lifecycle_error "$(hui SbLifeOutside "$rel")"; return 1; }
    lifecycle_safe_path "$rel" || { lifecycle_error "$(hui SbLifeOwnedUnsafe "$rel")"; return 1; }
    IFS='/' read -r -a components <<< "$rel"
    for component in "${components[@]}"; do
        current="${current:+$current/}$component"
        if [[ -L "$current" ]]; then
            lifecycle_error "$(hui SbLifeOwnedLink "$current")"; return 1
        fi
        if [[ -e "$current" && ! -d "$current" ]]; then
            lifecycle_error "$(hui SbLifeOwnedParent "$current")"; return 1
        fi
    done
}

# Validate the COMPLETE directory manifest before touching any owned files.
# A broken, replaced, or symlinked manifest fails closed.
lifecycle_validate_dirs_state() {
    local state="$1" rel
    if [[ -L "$state" || ( -e "$state" && ! -f "$state" ) ]]; then
        lifecycle_error "$(hui SbLifeDirState "$state")"; return 1
    fi
    [[ -f "$state" ]] || return 0
    exec 4< "$state" || return 1
    while :; do
        rel=''
        if ! IFS= read -r -d '' rel <&4; then
            if [[ -n "$rel" ]]; then
                exec 4<&-
                lifecycle_error "$(hui SbLifeDirTrunc "$state")"; return 1
            fi
            break
        fi
        lifecycle_validate_owned_dir "$rel" || { exec 4<&-; return 1; }
    done
    exec 4<&-
}

# Remove ONLY previously owned directories, deepest first and only if empty.
# A foreign file in an owned directory is never touched (rmdir is nonrecursive).
lifecycle_clean_owned_dirs() {
    local state="$1" rel
    local -a dirs=()
    lifecycle_validate_dirs_state "$state" || return 1
    [[ -f "$state" ]] || return 0
    while IFS= read -r -d '' rel; do dirs+=("$rel"); done < "$state"
    (( ${#dirs[@]} )) || return 0
    while IFS= read -r -d '' rel; do
        lifecycle_validate_owned_dir "$rel" || return 1
        if [[ -d "$rel" ]] && [[ -z "$(find "$rel" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
            rmdir -- "$rel" || { lifecycle_error "$(hui SbLifeRmdir "$rel")"; return 1; }
        fi
    done < <(printf '%s\0' "${dirs[@]}" | LC_ALL=C sort -zr)
}

# Stage only directories that are needed to carry actual files. In particular,
# an empty directory left in custom_files after deleting its last file is NOT
# re-created in the firmware on the next build.
lifecycle_prune_empty_stage_dirs() {
    local stage="$1"
    find "$stage" -mindepth 1 -depth -type d -empty -delete
}

# Crash recovery: claim missing target directories BEFORE rsync creates them.
# Pre-existing directories are never claimed, even when currently empty.
lifecycle_plan_files_dirs() {
    local stage="$1" dir rel dest next
    next=$(mktemp -- '.routerfw-dirs-plan.XXXXXXXXXX') || return 1
    while IFS= read -r -d '' dir; do
        rel="${dir#"$stage"/}"
        dest="files/$rel"
        lifecycle_validate_owned_dir "$dest" || { rm -f -- "$next"; return 1; }
        if [[ -z "${lifecycle_dirs_before[$dest]-}" ]]; then
            printf '%s\0' "$dest" >> "$next" || { rm -f -- "$next"; return 1; }
        fi
    done < <(find "$stage" -mindepth 1 -type d -print0)
    mv -f -- "$next" "$LIFECYCLE_FILES_DIRS_STATE"
}

# After hooks, also remember any NEW directories created by hook-generated files.
lifecycle_record_files_dirs() {
    local dir rel next
    next=$(mktemp -- '.routerfw-dirs-state.XXXXXXXXXX') || return 1
    while IFS= read -r -d '' dir; do
        rel="${dir#./}"
        lifecycle_validate_owned_dir "$rel" || { rm -f -- "$next"; return 1; }
        if [[ -z "${lifecycle_dirs_before[$rel]-}" ]]; then
            printf '%s\0' "$rel" >> "$next" || { rm -f -- "$next"; return 1; }
        fi
    done < <(find files -mindepth 1 -type d -print0)
    mv -f -- "$next" "$LIFECYCLE_FILES_DIRS_STATE"
}

lifecycle_sha() {
    local result target
    if [[ -L "$1" ]]; then
        target=$(readlink -n -- "$1") || return 1
        result=$(printf 'LINK\0%s' "$target" | sha256sum) || return 1
    else
        result=$(sha256sum < "$1") || return 1
    fi
    printf '%s' "${result%% *}"
}

lifecycle_tracked() { git ls-files --error-unmatch -- "$1" >/dev/null 2>&1; }

lifecycle_clean_owned() {
    local state="$1" digest rel actual pass
    if [[ -L "$state" ]]; then
        lifecycle_error "$(hui SbLifeStateLink "$state")"; return 1
    fi
    [[ -f "$state" ]] || return 0
    # Two-pass validation: never delete one file and only then discover a conflict.
    for pass in check remove; do
        exec 3< "$state"
        while :; do
            digest=''
            if ! IFS= read -r -d '' digest <&3; then
                if [[ -n "$digest" ]]; then
                    exec 3<&-
                    lifecycle_error "$(hui SbLifeTrunc "$state")"; return 1
                fi
                break
            fi
            if ! IFS= read -r -d '' rel <&3; then
                exec 3<&-
                lifecycle_error "$(hui SbLifeTrunc "$state")"; return 1
            fi
            [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || {
                exec 3<&-; lifecycle_error "$(hui SbLifeHash "$state")"; return 1;
            }
            lifecycle_validate_dest "$rel" yes || { exec 3<&-; return 1; }
            # A file previously untracked might now be part of upstream Git.
            lifecycle_tracked "$rel" && continue
            [[ -f "$rel" || -L "$rel" ]] || continue
            actual=$(lifecycle_sha "$rel") || { exec 3<&-; return 1; }
            if [[ "$digest" != "$actual" ]]; then
                exec 3<&-
                lifecycle_error "$(hui SbLifeChanged "$rel")"
                return 1
            fi
            if [[ "$pass" == remove ]]; then
                rm -- "$rel" || { exec 3<&-; return 1; }
            fi
        done
        exec 3<&-
    done
}

lifecycle_validate_source() {
    local root="$1" rel file
    [[ -d "$root" ]] || return 0
    while IFS= read -r -d '' file; do
        rel="${file#"$root"/}"
        lifecycle_safe_path "$rel" || { lifecycle_error "$(hui SbLifeSource "$rel")"; return 1; }
        if [[ -L "$file" ]]; then
            lifecycle_error "$(hui SbLifeSourceLink "$file")"; return 1
        fi
    done < <(find "$root" -mindepth 1 -print0)
}

lifecycle_scan_stage() {
    local stage="$1" prefix="$2" state="$3" rel src dest
    while IFS= read -r -d '' src; do
        rel="${src#"$stage"/}"
        dest="${prefix}${rel}"
        lifecycle_validate_dest "$dest" || return 1
        if [[ -e "$dest" ]] && ! lifecycle_tracked "$dest"; then
            if [[ ! -e "$state" ]] && cmp -s -- "$src" "$dest"; then
                printf '[LIFECYCLE MIGRATION] %s\n' "$(hui SbLifeAdopt "$dest")" >&2
                if [[ "$prefix" == 'files/' ]]; then lifecycle_files_adopted["$dest"]=1; fi
            else
                lifecycle_error "$(hui SbLifeCollision "$dest")"
                return 1
            fi
        fi
    done < <(find "$stage" -type f -print0)
    return 0
}

lifecycle_write_state_from_stage() {
    local state="$1" stage="$2" prefix="$3" next src rel dest digest
    next=$(mktemp -- ".routerfw-state.XXXXXXXXXX") || return 1
    while IFS= read -r -d '' src; do
        rel="${src#"$stage"/}"
        dest="${prefix}${rel}"
        if ! lifecycle_tracked "$dest"; then
            digest=$(lifecycle_sha "$src") || { rm -f -- "$next"; return 1; }
            printf '%s\0%s\0' "$digest" "$dest" >> "$next" || { rm -f -- "$next"; return 1; }
        fi
    done < <(find "$stage" -type f -print0)
    mv -f -- "$next" "$state"
}

lifecycle_stage() {
    local input="$1" stage="$2" exclude_hook="${3:-no}" file
    if [[ -d "$input" ]]; then
        lifecycle_validate_source "$input" || return 1
        if [[ "$exclude_hook" == yes ]]; then
            rsync -a --exclude='/hooks.sh' "$input/" "$stage/" || return 1
            lifecycle_prune_empty_stage_dirs "$stage" || return 1
        else
            rsync -a "$input/" "$stage/" || return 1
            # Consistent with the existing patch overlay format; text-only patches are expected.
            while IFS= read -r -d '' file; do dos2unix -q -- "$file" || return 1; done \
                < <(find "$stage" -type f -print0)
        fi
    fi
}

source_apply_patches() {
    local stage input="${ROUTERFW_PATCH_SOURCE:-/patches}"
    stage=$(mktemp -d -- /tmp/routerfw-patches.XXXXXXXX) || return 1
    if ! lifecycle_stage "$input" "$stage"; then rm -rf -- "$stage"; return 1; fi
    # Windows bind mount может пометить .mk исполняемым. Для этой накладки
    # восстанавливаем подтверждённый режим 100644 из текущего Git checkout.
    local kernel_mode
    if [[ -f "$stage/$KERNEL_MK" && ! -L "$stage/$KERNEL_MK" ]]; then
        kernel_mode=$(git ls-tree HEAD -- "$KERNEL_MK") || { rm -rf -- "$stage"; return 1; }
        if [[ "$kernel_mode" == '100644 blob '* ]]; then
            chmod 0644 -- "$stage/$KERNEL_MK" || { rm -rf -- "$stage"; return 1; }
        fi
    fi
    lifecycle_clean_owned "$LIFECYCLE_PATCH_STATE" || { rm -rf -- "$stage"; return 1; }
    lifecycle_scan_stage "$stage" '' "$LIFECYCLE_PATCH_STATE" || { rm -rf -- "$stage"; return 1; }
    # Crash recovery: record planned writes before rsync. Missing entries are safe on retry.
    lifecycle_write_state_from_stage "$LIFECYCLE_PATCH_STATE" "$stage" '' || { rm -rf -- "$stage"; return 1; }
    # Сохраняем хеш из staging, до копирования в рабочее дерево.
    KERNEL_PATCH_SHA=''
    if [[ -f "$stage/$KERNEL_MK" ]]; then
        KERNEL_PATCH_SHA=$(lifecycle_sha "$stage/$KERNEL_MK") || { rm -rf -- "$stage"; return 1; }
    fi
    if ! rsync -a "$stage/" ./; then rm -rf -- "$stage"; return 1; fi
    rm -rf -- "$stage"
    echo "[PATCH] $(hui Sb_ManagedPatches)"
}

source_prepare_files() {
    local stage file rel input="${ROUTERFW_FILES_SOURCE:-/overlay_files}"
    stage=$(mktemp -d -- /tmp/routerfw-files.XXXXXXXX) || return 1
    if ! lifecycle_stage "$input" "$stage" yes; then rm -rf -- "$stage"; return 1; fi
    if ! routerfw_normalize_overlay_permissions "$stage"; then rm -rf -- "$stage"; return 1; fi
    lifecycle_validate_dirs_state "$LIFECYCLE_FILES_DIRS_STATE" || { rm -rf -- "$stage"; return 1; }
    lifecycle_clean_owned "$LIFECYCLE_FILES_STATE" || { rm -rf -- "$stage"; return 1; }
    lifecycle_clean_owned_dirs "$LIFECYCLE_FILES_DIRS_STATE" || { rm -rf -- "$stage"; return 1; }
    lifecycle_files_adopted=()
    lifecycle_scan_stage "$stage" 'files/' "$LIFECYCLE_FILES_STATE" || { rm -rf -- "$stage"; return 1; }
    mkdir -p files || { rm -rf -- "$stage"; return 1; }
    lifecycle_dirs_before=()
    while IFS= read -r -d '' file; do
        rel="${file#./}"
        lifecycle_dirs_before["$rel"]=1
    done < <(find files -type d -print0)
    lifecycle_files_before=()
    while IFS= read -r -d '' file; do
        rel="${file#./}"
        lifecycle_files_before["$rel"]=$(lifecycle_sha "$file") || { rm -rf -- "$stage"; return 1; }
    done < <(find files \( -type f -o -type l \) -print0)
    # If interrupted, the planned overlay files can still be cleaned on next start.
    lifecycle_write_state_from_stage "$LIFECYCLE_FILES_STATE" "$stage" 'files/' || { rm -rf -- "$stage"; return 1; }
    lifecycle_plan_files_dirs "$stage" || { rm -rf -- "$stage"; return 1; }
    if ! rsync -a "$stage/" files/; then rm -rf -- "$stage"; return 1; fi
    rm -rf -- "$stage"
    echo "[SYNC] $(hui Sb_OverlayBeforeHooks)"
}

source_record_files() {
    local file rel digest next before
    next=$(mktemp -- '.routerfw-files-state.XXXXXXXXXX') || return 1
    # Track routerFW-generated files only: new untracked files created by overlay or hooks.
    while IFS= read -r -d '' file; do
        rel="${file#./}"
        lifecycle_validate_dest "$rel" yes || { rm -f -- "$next"; return 1; }
        lifecycle_tracked "$rel" && continue
        digest=$(lifecycle_sha "$file") || { rm -f -- "$next"; return 1; }
        before="${lifecycle_files_before[$rel]-}"
        if [[ -z "$before" || -n "${lifecycle_files_adopted[$rel]-}" ]]; then
            printf '%s\0%s\0' "$digest" "$rel" >> "$next" || { rm -f -- "$next"; return 1; }
        elif [[ "$before" != "$digest" ]]; then
            printf '[LIFECYCLE WARN] %s\n' "$(hui SbLifeUnmanaged "$rel")" >&2
        fi
    done < <(find files \( -type f -o -type l \) -print0)
    mv -f -- "$next" "$LIFECYCLE_FILES_STATE" || return 1
    lifecycle_record_files_dirs || return 1
    echo "[SYNC] $(hui Sb_OverlayOwnership)"
}

# Доверяем только Git и нормализованной копии явно поданного затрагивающего файла.
KERNEL_MK=include/kernel-defaults.mk
KERNEL_BACKUP=include/kernel-defaults.mk.bak
KERNEL_MARKER=.last_vermagic
KERNEL_STATE=.routerfw_kernel_input_v1
KERNEL_PENDING=.routerfw_kernel_pending_v1
KERNEL_PATCH_SHA=''

source_kernel_error() {
    lifecycle_error "$1. $(hui Sb_OriginHint)"
}

source_kernel_regular() {
    lifecycle_validate_dest "$1" || return 1
    [[ ! -e "$1" || -f "$1" ]] || return 1
}

source_kernel_read_hash() {
    local value
    value=$(cat -- "$1") || return 1
    [[ "$value" =~ ^[0-9a-f]{64}$ || ( "$2" == yes && "$value" == absent ) ]] || return 1
    cmp -s -- "$1" <(printf '%s\n' "$value") || return 1
    printf '%s\n' "$value"
}

# Сохраняем доказательство старого состояния ДО checkout. Иначе на
# повторе после ошибки checkout уже вернул исходник, а ядро ещё старое.
source_kernel_pending() {
    local staged
    KERNEL_BEFORE_CHECKOUT=''
    if [[ -L "$KERNEL_PENDING" || ( -e "$KERNEL_PENDING" && ! -f "$KERNEL_PENDING" ) ]] ||
       lifecycle_tracked "$KERNEL_PENDING"; then
        source_kernel_error "$KERNEL_PENDING"; return 1
    fi
    if [[ -f "$KERNEL_PENDING" ]]; then
        KERNEL_BEFORE_CHECKOUT=$(source_kernel_read_hash "$KERNEL_PENDING" no) ||
            { source_kernel_error "$KERNEL_PENDING"; return 1; }
    elif [[ ! -e "$KERNEL_STATE" && ! -L "$KERNEL_STATE" && ! -L include &&
            -f "$KERNEL_MK" && ! -L "$KERNEL_MK" ]]; then
        KERNEL_BEFORE_CHECKOUT=$(lifecycle_sha "$KERNEL_MK") || return 1
        staged=$(mktemp -- ".routerfw-kernel.XXXXXXXX") || return 1
        if ! printf '%s\n' "$KERNEL_BEFORE_CHECKOUT" > "$staged" ||
           ! mv -fT -- "$staged" "$KERNEL_PENDING"; then
            rm -f -- "$staged"
            return 1
        fi
    fi
}

source_kernel_prepare() {
    local hooks=$1 file mode git_hash
    KERNEL_LEGACY=0
    for file in "$KERNEL_MK" "$KERNEL_BACKUP" "$KERNEL_MARKER"; do
        source_kernel_regular "$file" || return 1
    done
    # Не принимаем путь из Git или пользовательского overlay за служебный файл.
    for file in "$KERNEL_BACKUP" "$KERNEL_MARKER" "$KERNEL_STATE"; do
        if lifecycle_tracked "$file" || [[ -L "$file" || ( -e "$file" && ! -f "$file" ) ]]; then
            source_kernel_error "$file"; return 1
        fi
    done
    if [[ -f "$KERNEL_STATE" ]] && ! source_kernel_read_hash "$KERNEL_STATE" yes >/dev/null; then
        source_kernel_error "$KERNEL_STATE"; return 1
    fi
    if [[ -f "$KERNEL_MARKER" ]]; then
        if ! LC_ALL=C grep -Exq '[0-9a-f]{32}' "$KERNEL_MARKER" ||
           [[ "$(wc -l < "$KERNEL_MARKER")" -gt 1 || "$(wc -c < "$KERNEL_MARKER")" -gt 33 ]]; then
            source_kernel_error "$KERNEL_MARKER"; return 1
        fi
        KERNEL_LEGACY=1
    fi

    KERNEL_BASELINE=absent
    # Проверяем тип записи в HEAD, а не только рабочий файл после checkout.
    mode=$(git ls-tree HEAD -- "$KERNEL_MK") || return 1
    if [[ -n "$mode" ]]; then
        [[ "$mode" == '100644 blob '* || "$mode" == '100755 blob '* ]] ||
            { source_kernel_error "$KERNEL_MK"; return 1; }
        git_hash=$(set -o pipefail; git cat-file blob "HEAD:$KERNEL_MK" | sha256sum) || return 1
        KERNEL_BASELINE=${git_hash%% *}
    fi
    KERNEL_EXPECTED=${KERNEL_PATCH_SHA:-$KERNEL_BASELINE}
    local actual=absent
    if [[ -f "$KERNEL_MK" ]]; then actual=$(lifecycle_sha "$KERNEL_MK") || return 1; fi
    if [[ "$actual" != "$KERNEL_EXPECTED" ]] ||
       [[ "$actual" == absent && ( -f "$KERNEL_BACKUP" || "$KERNEL_LEGACY" == 1 ) ]]; then
        source_kernel_error "$KERNEL_MK"; return 1
    fi

    if [[ -f "$KERNEL_BACKUP" ]] && ! cmp -s -- "$KERNEL_MK" "$KERNEL_BACKUP"; then
        if (( ! KERNEL_LEGACY )); then source_kernel_error "$KERNEL_BACKUP"; return 1; fi
        if [[ "$hooks" == 1 ]]; then
            # Старые hooks копируют .bak поверх Makefile. Сохраняем старую копию,
            # но даём им только подтверждённый файл текущей сборки.
            local archive stage
            archive=$(mktemp -d -- ".routerfw-vermagic.XXXXXXXX") || return 1
            cp -p -- "$KERNEL_BACKUP" "$archive/kernel-defaults.mk.bak" || return 1
            stage=$(mktemp -- "include/.routerfw-kernel.XXXXXXXX") || return 1
            if ! cp -p -- "$KERNEL_MK" "$stage" || ! mv -fT -- "$stage" "$KERNEL_BACKUP"; then
                rm -f -- "$stage"
                return 1
            fi
        fi
    fi
}

source_kernel_reconcile() {
    local hooks=$1 actual=absent previous='' next='' clean=0 archive
    source_kernel_regular "$KERNEL_MK" || return 1
    if [[ -L "$KERNEL_STATE" || ( -e "$KERNEL_STATE" && ! -f "$KERNEL_STATE" ) ]] ||
       lifecycle_tracked "$KERNEL_STATE"; then
        source_kernel_error "$KERNEL_STATE"; return 1
    fi
    if [[ -f "$KERNEL_MK" ]]; then actual=$(lifecycle_sha "$KERNEL_MK") || return 1; fi
    # Штамп не источник истины о файле: он только показывает, какие артефакты
    # уже были очищены. Публикуем его после успешного make clean.
    if [[ -f "$KERNEL_STATE" ]]; then
        previous=$(source_kernel_read_hash "$KERNEL_STATE" yes) ||
            { source_kernel_error "$KERNEL_STATE"; return 1; }
        [[ "$previous" == "$actual" ]] || clean=1
    elif [[ "$actual" != "$KERNEL_BASELINE" ||
            ( -n "${KERNEL_BEFORE_CHECKOUT:-}" && "$actual" != "$KERNEL_BEFORE_CHECKOUT" ) ]]; then
        clean=1
    fi
    if [[ "$hooks" == 0 && "$KERNEL_LEGACY" == 1 ]]; then clean=1; fi
    # При полной замене рабочего дерева старых объектов ядра уже нет.
    # Не запускаем make clean на чистой декларативной сборке: сторонний
    # драйвер сборки может материализовать build_dir до проверки prebuilt.
    if [[ "$hooks" == 0 && "$KERNEL_LEGACY" == 0 &&
          ( "${SOURCE_INPUT_ACTION:-}" == refresh || "${SOURCE_INPUT_ACTION:-}" == fresh ) &&
          ! -e build_dir && ! -L build_dir && ! -e bin && ! -L bin &&
          ! -L staging_dir ]]; then
        local target_stage
        target_stage=$(find staging_dir -mindepth 1 -maxdepth 1 -name 'target-*' -print -quit 2>/dev/null) || {
            [[ ! -e staging_dir && ! -L staging_dir ]] || return 1
        }
        [[ -n "$target_stage" ]] || clean=0
    fi
    if (( clean )); then
        printf '[VERMAGIC] %s\n' "$(hui Sb_KernelRebuild)"
        storage_check 'before kernel cleanup' || return 1
        make target/linux/clean || return 1
        # Известный штамп установки kernel-пакета, а не весь staging_dir.
        local stamp
        for stamp in staging_dir/target-*/pkginfo/kernel.default.install; do
            [[ -e "$stamp" || -L "$stamp" ]] || continue
            lifecycle_validate_dest "$stamp" || return 1
            rm -f -- "$stamp" || return 1
        done
    fi
    if [[ "$hooks" == 0 && ( -f "$KERNEL_BACKUP" || -f "$KERNEL_MARKER" ) ]]; then
        archive=$(mktemp -d -- ".routerfw-vermagic.XXXXXXXX") || return 1
        # Сначала архивируем backup; маркер остаётся напоминанием о
        # незавершённом переходе, пока все предыдущие операции не удались.
        if [[ -f "$KERNEL_BACKUP" ]]; then mv -T -- "$KERNEL_BACKUP" "$archive/kernel-defaults.mk.bak" || return 1; fi
        if [[ -f "$KERNEL_MARKER" ]]; then mv -T -- "$KERNEL_MARKER" "$archive/.last_vermagic" || return 1; fi
        printf '[VERMAGIC] %s\n' "$(hui Sb_KernelArchived "$archive")"
    fi
    if [[ "$actual" != "$previous" ]]; then
        next=$(mktemp -- ".routerfw-kernel.XXXXXXXX") || return 1
        if ! printf '%s\n' "$actual" > "$next" || ! mv -fT -- "$next" "$KERNEL_STATE"; then
            rm -f -- "$next"
            return 1
        fi
    fi
    if [[ -e "$KERNEL_PENDING" || -L "$KERNEL_PENDING" ]]; then
        if [[ -L "$KERNEL_PENDING" || ! -f "$KERNEL_PENDING" ]] ||
           lifecycle_tracked "$KERNEL_PENDING" ||
           [[ "$(source_kernel_read_hash "$KERNEL_PENDING" no)" != "${KERNEL_BEFORE_CHECKOUT:-}" ||
              -z "${KERNEL_BEFORE_CHECKOUT:-}" ]]; then
            source_kernel_error "$KERNEL_PENDING"; return 1
        fi
        rm -- "$KERNEL_PENDING" || return 1
    fi
}


# END SOURCE OVERLAY LIFECYCLE HELPERS

source_measure 'git fetch and checkout' source_sync_git || exit 1
if [[ "$PREBUILT_MODE" != off && -z "${SOURCE_INPUT_ACTION:-}" ]]; then
    python3 -B /src_workdir.py source-inputs-init -- /overlay_files/hooks.sh \
        "${ROUTERFW_PATCH_SOURCE:-/patches}" "${PREBUILT_IDENTITY[@]}" >/dev/null || exit 1
    SOURCE_INPUT_ACTION=fresh
fi
source_witness_verify || exit 1
python3 -B /src_workdir.py record "$SRC_REPO" "$SRC_BRANCH" || exit 1
python3 -B /src_workdir.py sync /input_packages || exit 1

# Only the default feed configuration is mirrored; preserve a user-defined feeds.conf.
if [[ -f feeds.conf.default ]] && ! grep -q 'immortalwrt' feeds.conf.default; then
    sed -i 's|https://git.openwrt.org/feed/|https://github.com/openwrt/|g' feeds.conf.default
    sed -i 's|https://git.openwrt.org/project/|https://github.com/openwrt/|g' feeds.conf.default
fi

source_measure 'feeds refresh/check' source_sync_feeds || exit 1
SOURCE_PREP_START_MS=$(source_now_ms) || exit 1

source_inputs_verify() {
    [[ "$PREBUILT_MODE" == off ]] ||
        python3 -B /src_workdir.py source-inputs-verify -- \
            "${1:-/overlay_files/hooks.sh}" "${ROUTERFW_PATCH_SOURCE:-/patches}"
}
source_inputs_verify || exit 1

# Synchronize source patches and firmware overlay before running custom hooks.
source_apply_patches || exit 1
source_prepare_files || exit 1

# Источник истины после checkout и патчей: Git или подтверждённый staging,
# но не .bak из предыдущей сборки.
HOOKS_EXECUTED=0
HOOKS_REQUESTED=0
if [ -f "/overlay_files/hooks.sh" ]; then HOOKS_REQUESTED=1; fi
source_kernel_prepare "$HOOKS_REQUESTED" || exit 1
if (( HOOKS_REQUESTED )); then
    echo "[HOOKS] $(hui Sb_RunHooks)"
    HOOK_INPUT=$(mktemp -- /tmp/routerfw-hook-input.XXXXXXXX) || exit 1
    if ! cp -- /overlay_files/hooks.sh "$HOOK_INPUT" ||
       ! source_inputs_verify "$HOOK_INPUT" ||
       ! tr -d '\r' < "$HOOK_INPUT" > /tmp/hooks.sh; then
        rm -f -- "$HOOK_INPUT"
        exit 1
    fi
    rm -f -- "$HOOK_INPUT" || exit 1
    chmod +x /tmp/hooks.sh
    if ! ROUTERFW_KERNEL_LIFECYCLE=1 /bin/bash /tmp/hooks.sh; then
        source_record_files || true  # Preserve ownership for cleanup after a failed hook.
        exit 1
    fi
    HOOKS_EXECUTED=1
else
    echo -e "${CYAN}[HOOKS] $(hui Sb_HooksMissing)${NC}"
fi

source_record_files || exit 1

# 3. КОНФИГУРАЦИЯ (.config)
rm -f .config
if [ -f "/output/manual_config" ]; then
    echo "[CONFIG] $(hui Sb_ManualConfig)"
    cp "/output/manual_config" .config
else
    echo "CONFIG_TARGET_${SRC_TARGET}=y" >> .config
    echo "CONFIG_TARGET_${SRC_TARGET}_${SRC_SUBTARGET}=y" >> .config
    
    # FIX: Priority to SRC_EXTRA_CONFIG for Device Selection
    if printf '%b\n' "$SRC_EXTRA_CONFIG" | tr -d '\r' | grep -Eq '^CONFIG_TARGET_[^=[:space:]]+_DEVICE_[^=[:space:]]+=y$'; then
        echo "[CONFIG] $(hui Sb_ExtraConfig)"
    else
        # Fallback: use TARGET_PROFILE as-is (OpenWrt Kconfig device IDs use hyphens, e.g. tplink_tl-wr1043nd-v2)
        echo "CONFIG_TARGET_${SRC_TARGET}_${SRC_SUBTARGET}_DEVICE_${TARGET_PROFILE}=y" >> .config
    fi
    for pkg in $SRC_PACKAGES; do
        [[ "$pkg" == -* ]] && echo "# CONFIG_PACKAGE_${pkg#-} is not set" >> .config || echo "CONFIG_PACKAGE_$pkg=y" >> .config
    done
    [ -n "$ROOTFS_SIZE" ] && echo "CONFIG_TARGET_ROOTFS_PARTSIZE=$ROOTFS_SIZE" >> .config
    [ -n "$KERNEL_SIZE" ] && echo "CONFIG_TARGET_KERNEL_PARTSIZE=$KERNEL_SIZE" >> .config
    # Исправление: выводим блок целиком, сохраняя пробелы внутри строк
    if [ -n "$SRC_EXTRA_CONFIG" ]; then
        printf "%b\n" "$SRC_EXTRA_CONFIG" | tr -d '\r' | while IFS= read -r line; do
            if [ -n "$line" ]; then printf '%s\n' "$line" >> .config; fi
        done
    fi
fi

# Persistent compiler cache is a Source Builder policy, irrespective of manual/profile Kconfig.
# CCACHE is hidden behind the upstream DEVEL menu; setting CCACHE alone is not sufficient.
# Kconfig otherwise falls back to TOPDIR/.ccache, bypassing our Compose volume /ccache.
sed -i -e '/^CONFIG_DEVEL=/d' -e '/^# CONFIG_DEVEL is not set$/d' -e '/^CONFIG_CCACHE=/d' -e '/^# CONFIG_CCACHE is not set$/d' -e '/^CONFIG_CCACHE_DIR=/d' -e '/^# CONFIG_CCACHE_DIR is not set$/d' .config
SOURCE_CCACHE_LEGACY=0
printf '%s\n' 'CONFIG_DEVEL=y' 'CONFIG_CCACHE=y' >> .config
if source_ccache_legacy_supported; then
    SOURCE_CCACHE_LEGACY=1
else
    printf '%s\n' 'CONFIG_CCACHE_DIR="/ccache"' >> .config
fi
source_repro_kernel_host || exit 1
make defconfig
if (( SOURCE_REPRO_KERNEL_DEFAULT )); then
    if ! grep -Fxq 'CONFIG_KERNEL_BUILD_DOMAIN="routerfw"' .config; then
        printf '%s\n' '[ROUTERFW_SB_REPRO] kernel_host=config_rejected' >&2
        exit 1
    fi
    printf '%s\n' '[ROUTERFW_SB_REPRO] kernel_host=routerfw'
fi
if ! grep -qx 'CONFIG_DEVEL=y' .config || ! grep -qx 'CONFIG_CCACHE=y' .config ||
   { (( ! SOURCE_CCACHE_LEGACY )) && ! grep -qx 'CONFIG_CCACHE_DIR="/ccache"' .config; }; then
    printf '[CONFIG ERROR] %s\n' "$(hui Sb_CcacheRejected)" >&2
    exit 1
fi

source_record_phase "$(($(source_now_ms) - SOURCE_PREP_START_MS))" 'overlay/hooks/config'

# 5. СБОРКА
# BEGIN SOURCE STORAGE HEALTH HELPERS (used by tests/test_src_builder_storage.sh)
# Проверяем фактическую запись в тома, а не делаем вывод об их состоянии по "Error 1" от make.
# В успешном случае пробный файл обязательно удаляется; кеши и пользовательские файлы не чистим.
storage_error_code=''
storage_error_path=''
storage_error_detail=''

storage_classify_error() {
    local message="$1"
    case "$message" in
        *'Read-only file system'*) printf '%s' 'STORAGE_READONLY' ;;
        *'No space left on device'*|*'Disk quota exceeded'*) printf '%s' 'STORAGE_NO_SPACE' ;;
        *'Input/output error'*) printf '%s' 'STORAGE_IO_ERROR' ;;
        *'Permission denied'*|*'Operation not permitted'*) printf '%s' 'PERMISSION_ERROR' ;;
        *'No such file or directory'*) printf '%s' 'STORAGE_PATH_MISSING' ;;
        *) printf '%s' 'STORAGE_WRITE_ERROR' ;;
    esac
}

storage_fail() {
    local phase="$1" path="$2" code="$3" detail="$4"
    storage_error_code="$code"
    storage_error_path="$path"
    storage_error_detail="$detail"
    printf '\n[BUILD INFRA] %s\n' "$(hui Sb_StorageDuring "$code" "$phase")" >&2
    printf '[BUILD INFRA] %s\n' "$(hui Sb_StoragePath "$path")" >&2
    printf '[BUILD INFRA] %s\n' "$(hui Sb_StorageEvidence "$detail")" >&2
    printf '[BUILD INFRA] %s\n' "$(hui Sb_StorageDisk)" >&2
    LC_ALL=C df -hT -- "$path" >&2 || true
    printf '[BUILD INFRA] %s\n' "$(hui Sb_StorageInodes)" >&2
    LC_ALL=C df -Pi -- "$path" >&2 || true
    printf '[BUILD INFRA] %s\n' "$(hui Sb_StorageStop)" >&2
    return 1
}

storage_check() {
    local phase="$1" path temp err blocks inodes output
    shift
    local -a paths=("$@")
    if (( ${#paths[@]} == 0 )); then
        # /home/build/openwrt/dl — отдельный volume, /output — bind mount на хост.
        paths=("$PWD" "$PWD/dl" /ccache /tmp /output)
    fi
    storage_error_code=''
    storage_error_path=''
    storage_error_detail=''
    for path in "${paths[@]}"; do
        if [[ ! -d "$path" ]]; then
            storage_fail "$phase" "$path" STORAGE_PATH_MISSING "$(hui Sb_StorageMissing)" || return 1
        fi
        if temp=$(LC_ALL=C mktemp -- "$path/.routerfw-health.XXXXXXXXXX" 2>&1); then
            if ! err=$(LC_ALL=C rm -- "$temp" 2>&1); then
                storage_fail "$phase" "$path" "$(storage_classify_error "$err")" "$(hui Sb_StorageCleanup "$err")" || return 1
            fi
        else
            storage_fail "$phase" "$path" "$(storage_classify_error "$temp")" "$temp" || return 1
        fi

        # Диагноз по df ставим только при явном нуле доступных блоков/inode.
        # При неизвестных значениях (например, файловая система без inode) не делаем ложный вывод.
        if output=$(LC_ALL=C df -Pk -- "$path" 2>&1); then
            blocks=$(printf '%s\n' "$output" | awk 'END {print $4}')
            if [[ "$blocks" == 0 ]]; then
                storage_fail "$phase" "$path" STORAGE_NO_SPACE "$(hui Sb_StorageNoBlocks)" || return 1
            fi
        else
            case "$(storage_classify_error "$output")" in
                STORAGE_READONLY|STORAGE_NO_SPACE|STORAGE_IO_ERROR)
                    storage_fail "$phase" "$path" "$(storage_classify_error "$output")" "$(hui Sb_StorageDf "df -Pk" "$output")" || return 1 ;;
                *) printf '[BUILD INFRA] WARN: df -Pk %s: %s\n' "$path" "$output" >&2 ;;
            esac
        fi
        if output=$(LC_ALL=C df -Pi -- "$path" 2>&1); then
            inodes=$(printf '%s\n' "$output" | awk 'END {print $4}')
            if [[ "$inodes" == 0 ]]; then
                storage_fail "$phase" "$path" STORAGE_NO_SPACE "$(hui Sb_StorageNoInodes)" || return 1
            fi
        else
            case "$(storage_classify_error "$output")" in
                STORAGE_READONLY|STORAGE_NO_SPACE|STORAGE_IO_ERROR)
                    storage_fail "$phase" "$path" "$(storage_classify_error "$output")" "$(hui Sb_StorageDf "df -Pi" "$output")" || return 1 ;;
                *) printf '[BUILD INFRA] WARN: df -Pi %s: %s\n' "$path" "$output" >&2 ;;
            esac
        fi
    done
    printf '[STORAGE] %s\n' "$(hui Sb_StorageOK "$phase" "${#paths[@]}")"
    return 0
}

# OpenWrt download.pl can abort on a bad cached archive BEFORE its unlink,
# leaving a permanently poisoned dl/ cache. Capture only checksum diagnostics
# (not the potentially enormous make log), and preserve make's exit status.
# END output remains streamed to the caller without buffering until completion.
source_make_capture_hash_errors() {
    local bad_log="$1" target_log='' phase_profile=0
    local -a make_args=()
    shift
    : > "$bad_log" || return 1
    if [[ "${ROUTERFW_SRC_PROFILE:-0}" == 1 ]]; then
        phase_profile=1
        target_log=$(mktemp "${TMPDIR:-/tmp}/routerfw-make-phases.XXXXXXXX") || return 1
        make_args+=(--debug=b)
    fi
    make "${make_args[@]}" "$@" 2>&1 | LC_ALL=C awk -v report="$bad_log" -v timings="$target_log" -v profile="$phase_profile" '
        function now_ns(command, value) {
            command = "date +%s%N"
            command | getline value
            close(command)
            return value + 0
        }
        function phase_name(target) {
            if (target == "target/linux/compile") return "target/linux compile"
            if (target == "target/linux/install") return "target/linux install"
            if (target == "target/imagebuilder/install") return "target/imagebuilder install"
            return ""
        }
        {
            if (profile) {
                line = $0
                kind = ""
                if (index(line, "Must remake target '\''")) {
                    sub(/^.*Must remake target '\''/, "", line); sub(/'\''.*$/, "", line); kind = "start"
                } else if (index(line, "Successfully remade target file '\''")) {
                    sub(/^.*Successfully remade target file '\''/, "", line); sub(/'\''.*$/, "", line); kind = "end"
                } else if (index(line, "No need to remake target '\''")) {
                    sub(/^.*No need to remake target '\''/, "", line); sub(/'\''.*$/, "", line); kind = "current"
                }
                if (kind != "") {
                    phase = phase_name(line)
                    if (phase != "") {
                        if (kind == "start") started[phase] = now_ns()
                        else if (kind == "current") { print phase "\t0" >> timings; close(timings) }
                        else if (phase in started) {
                            elapsed = int((now_ns() - started[phase]) / 1000000)
                            print phase "\t" elapsed >> timings
                            close(timings)
                        }
                        next
                    }
                }
            }
            print
            fflush()
            if (index($0, "Hash of the local file ") ||
                index($0, "Hash of the downloaded file does not match")) {
                print >> report
                fflush(report)
            }
        }
    '
    local -a statuses=("${PIPESTATUS[@]}")
    if (( statuses[1] != 0 )); then
        [[ -z "$target_log" ]] || rm -f -- "$target_log"
        printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairCapture)" >&2
        return 1
    fi
    if [[ -n "$target_log" ]]; then
        while IFS=$'\t' read -r phase elapsed; do source_record_phase "$elapsed" "$phase"; done < "$target_log"
        rm -f -- "$target_log"
    fi
    return "${statuses[0]}"
}

# Only remove a specific, verifiably invalid regular file inside the mounted
# dl/ cache. Never delete a directory, follow symlinks, or touch other caches.
source_purge_bad_local_archives() {
    local report="$1" line rest name expected path actual hash_tool
    local recognized=0
    while IFS= read -r line || [[ -n "$line" ]]; do
        if [[ "$line" == *'Hash of the downloaded file does not match'* ]]; then
            # Upstream download.pl already removes its invalid *.dl temporary file.
            recognized=$((recognized + 1))
            continue
        fi
        [[ "$line" == *'Hash of the local file '*' does not match '* ]] || {
            printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairUnknown)" >&2
            return 1
        }
        rest="${line#*Hash of the local file }"
        name="${rest%% does not match *}"
        expected="${line##*requested: }"
        expected="${expected%%)*}"
        # OpenWrt commonly uses SHA256; older feeds can still specify MD5.
        if [[ ! "$name" =~ ^[[:alnum:]_][[:alnum:]_.+%@~-]*$ ||
              ( ! "$expected" =~ ^[[:xdigit:]]{64}$ && ! "$expected" =~ ^[[:xdigit:]]{32}$ ) ]]; then
            printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairUnsafe "$name")" >&2
            return 1
        fi
        path="$PWD/dl/$name"
        if [[ -L "$path" || ( -e "$path" && ! -f "$path" ) ]]; then
            printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairSpecial "$path")" >&2
            return 1
        fi
        if [[ -f "$path" ]]; then
            if (( ${#expected} == 64 )); then hash_tool=sha256sum; else hash_tool=md5sum; fi
            actual=$($hash_tool -- "$path") || return 1
            actual="${actual%% *}"
            if [[ "${actual,,}" != "${expected,,}" ]]; then
                rm -- "$path" || {
                    printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairRemove "$path")" >&2
                    return 1
                }
                printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairRemoved "$name")"
            else
                printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairValid "$name")"
            fi
        else
            printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairAbsent "$name")"
        fi
        recognized=$((recognized + 1))
    done < "$report"
    (( recognized > 0 )) || return 1
    return 0
}

# Retry a checksum mismatch at most three times, using OpenWrt's own mirror
# selection and hash verification. This is also needed during make world:
# "make download" may report success despite a package/download error.
source_make_checked() {
    local phase="$1" report status repair_attempt=0 max_repairs=3
    shift
    SOURCE_HASH_REPAIR_EXHAUSTED=0
    report=$(mktemp "${TMPDIR:-/tmp}/routerfw-sha.XXXXXXXX") || return 1
    while :; do
        if source_make_capture_hash_errors "$report" "$@"; then
            status=0
        else
            status=$?
        fi
        if [[ ! -s "$report" ]]; then
            rm -f -- "$report"
            return "$status"
        fi
        if (( repair_attempt >= max_repairs )); then
            printf '[DOWNLOAD REPAIR FAILED] %s\n' "$(hui Sb_RepairExhausted "$max_repairs" "$phase")" >&2
            SOURCE_HASH_REPAIR_EXHAUSTED=1
            rm -f -- "$report"
            return 1
        fi
        if ! source_purge_bad_local_archives "$report"; then
            SOURCE_HASH_REPAIR_EXHAUSTED=1
            rm -f -- "$report"
            return 1
        fi
        if ! storage_check "after SHA mismatch ($phase)" "$PWD/dl"; then
            SOURCE_HASH_REPAIR_EXHAUSTED=1
            rm -f -- "$report"
            return 1
        fi
        repair_attempt=$((repair_attempt + 1))
        printf '[DOWNLOAD REPAIR] %s\n' "$(hui Sb_RepairRetry "$repair_attempt" "$max_repairs" "$phase")"
        if [[ "$phase" == compile ]]; then
            # Reacquire using the upstream download graph, not a hardcoded URL.
            if ! run_source_download; then
                SOURCE_HASH_REPAIR_EXHAUSTED=1
                rm -f -- "$report"
                return 1
            fi
        fi
    done
}

run_source_download() {
    printf '[DOWNLOAD] %s\n' "$(hui Sb_DownloadStart)"
    if source_make_checked download download; then
        return 0
    fi
    [[ "${SOURCE_HASH_REPAIR_EXHAUSTED:-0}" != 1 ]] || return 1
    storage_check 'after make download failure' || return 1
    printf '[DOWNLOAD] %s\n' "$(hui Sb_DownloadRetry)"
    if source_make_checked download download V=s; then
        return 0
    fi
    [[ "${SOURCE_HASH_REPAIR_EXHAUSTED:-0}" != 1 ]] || return 1
    storage_check 'after verbose make download failure' || return 1
    printf '[DOWNLOAD FAILED] %s\n' "$(hui Sb_DownloadFailed)" >&2
    return 1
}

run_source_compile() {
    local -a args=("$@")
    printf '[BUILD] %s\n' "$(hui Sb_BuildArgs "${args[*]}")"
    if source_make_checked compile "${args[@]}"; then
        return 0
    fi
    [[ "${SOURCE_HASH_REPAIR_EXHAUSTED:-0}" != 1 ]] || return 1
    storage_check 'after initial make failure' || return 1
    if [[ "${SRC_CORES:-}" == debug ]]; then
        echo -e "\n${RED}[BUILD FAILED] $(hui Sb_BuildInitialDebugFailed)${NC}\n" >&2
        return 1
    fi
    echo -e "\n${RED}[BUILD ERROR] $(hui Sb_BuildParallelFailed)${NC}\n"
    if source_make_checked compile -j1 V=s; then
        return 0
    fi
    [[ "${SOURCE_HASH_REPAIR_EXHAUSTED:-0}" != 1 ]] || return 1
    storage_check 'after debug make failure' || return 1
    echo -e "\n${RED}[BUILD FAILED] $(hui Sb_BuildDebugFailed)${NC}\n" >&2
    return 1
}
# END SOURCE STORAGE HEALTH HELPERS

source_kernel_reconcile "$HOOKS_EXECUTED" || exit 1
storage_check 'before make download' || exit 1
if [[ "$PREBUILT_MODE" != off ]]; then
    # shellcheck source=system/src_prebuilt.sh
    source /src_prebuilt.sh
    # Do not let cached downloads change isolated acceptance runs.
    unset ROUTERFW_SB_PREBUILT_CACHE_ROOT
    if [[ -z "${ROUTERFW_BUILD_RUN_ID:-}" && -z "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" &&
          -d /sb-download-cache && ! -L /sb-download-cache &&
          -w /sb-download-cache/prebuilt-v1 && ! -L /sb-download-cache/prebuilt-v1 &&
          -r /sb_download_cache.py ]]; then
        ROUTERFW_SB_PREBUILT_CACHE_ROOT=/sb-download-cache/prebuilt-v1
    fi
    if (( PREBUILT_RESUME )); then
        if ! python3 -B /src_workdir.py prebuilt-resume -- "${PREBUILT_IDENTITY[@]}" ||
           ! source_measure 'prebuilt reuse' source_prebuilt_resume; then
            printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Prior)" >&2
            exit 1
        fi
        PREBUILT_RESULT=prepared
    elif source_measure 'prebuilt preparation' source_prebuilt_select_and_prepare; then
        PREBUILT_RESULT=prepared
    else
        prebuilt_status=$?
        if [[ "$prebuilt_status" == 2 || "$PREBUILT_MODE" == required || -e .routerfw-prebuilt-build || -L .routerfw-prebuilt-build ]]; then
            printf '[PREBUILT ERROR] %s\n' "$(hui Pb_Failed)" >&2
            exit 1
        fi
        PREBUILT_RESULT=fallback
        printf '[PREBUILT] %s\n' "$(hui Pb_Fallback)"
    fi
fi
# The prebuilt resolver checks the original tracked files before any local compatibility edits.
if (( ${SOURCE_CCACHE_LEGACY:-0} )); then
    source_ccache_legacy_patch || exit 1
fi
echo "[CACHE] $(hui Sb_CcacheEnabled)"
source_repro_ca_prepare || exit 1
source_download_cache_enable
CACHE_BEFORE_DOWNLOAD=$(source_cache_snapshot || true)
source_measure 'make download' run_source_download || exit 1
CACHE_AFTER_DOWNLOAD=$(source_cache_snapshot || true)
if [[ -n "$CACHE_BEFORE_DOWNLOAD" && -n "$CACHE_AFTER_DOWNLOAD" ]]; then
    source_cache_report_delta "$CACHE_BEFORE_DOWNLOAD" "$CACHE_AFTER_DOWNLOAD" 'make download'
else
    printf '[CACHE DELTA INFO] %s\n' "$(hui Sb_CacheDownload)"
fi

SYS_CORES=$(nproc)
BUILD_JOBS=$SYS_CORES
MAKE_ARGS=("-j$BUILD_JOBS")

if [[ "$SRC_CORES" == "debug" ]]; then
    MAKE_ARGS=(-j1 V=s)
    printf '[BUILD] %s\n' "$(hui Sb_BuildDebug "${MAKE_ARGS[*]}")"
elif [[ "$SRC_CORES" == "safe" ]]; then
    BUILD_JOBS=$((SYS_CORES > 1 ? SYS_CORES - 1 : 1))
    MAKE_ARGS=("-j$BUILD_JOBS")
elif [[ "$SRC_CORES" =~ ^[0-9]+$ ]]; then
    MAKE_ARGS=("-j$SRC_CORES")
fi

storage_check 'before compile' || exit 1
CACHE_BEFORE_COMPILE="$CACHE_AFTER_DOWNLOAD"
if [[ "$PREBUILT_RESULT" == prepared ]]; then
    if [[ -n "${SRC_PREBUILT_HOST_IMAGE:-}" ]]; then
        source_measure 'prebuilt tools install' source_make_checked compile tools/install "${MAKE_ARGS[@]}" || exit 1
    fi
    if [[ -n "${SRC_PREBUILT_TOOLCHAIN_FILE:-}" ]]; then
        source_measure 'external toolchain install' source_make_checked compile toolchain/install "${MAKE_ARGS[@]}" || exit 1
    fi
fi
if source_measure 'make world compile' run_source_compile "${MAKE_ARGS[@]}"; then
    COMPILE_STATUS=0
else
    COMPILE_STATUS=$?
fi
CACHE_AFTER_COMPILE=$(source_cache_snapshot || true)
source_cache_report_delta "$CACHE_BEFORE_COMPILE" "$CACHE_AFTER_COMPILE" 'make world compile'
if [[ -n "$CACHE_BEFORE_DOWNLOAD" ]]; then
    source_cache_report_delta "$CACHE_BEFORE_DOWNLOAD" "$CACHE_AFTER_COMPILE" 'download + compile total'
else
    printf '[CACHE DELTA INFO] %s\n' "$(hui Sb_CacheTotal)"
fi
# Show measurements from the same environment as compiler invocations; running
# `ccache -s` in a separate container shell without CCACHE_DIR/CCACHE_MAXSIZE
# otherwise reports unrelated defaults (notably the default 5 GiB limit).
echo "[CACHE] $(hui Sb_CcacheStatistics)"
if ! ccache -s; then
    echo "[CACHE WARN] $(hui Sb_CcacheUnreadable)" >&2
fi
(( COMPILE_STATUS == 0 )) || exit "$COMPILE_STATUS"
if [[ "$PREBUILT_RESULT" == prepared ]]; then
    source_prebuilt_config_check .routerfw-prebuilt-build/config .config || exit 1
    if [[ -n "${SRC_PREBUILT_TOOLCHAIN_FILE:-}" ]]; then
        grep -Fxq CONFIG_EXTERNAL_TOOLCHAIN=y .config || exit 1
    fi
    if [[ -n "${SRC_PREBUILT_LLVM_FILE:-}" ]]; then
        grep -Fxq CONFIG_USE_LLVM_PREBUILT=y .config || exit 1
    fi
fi

# 6. СОХРАНЕНИЕ
# BEGIN SOURCE ARTIFACT EXPORT HELPERS (offline regression tests extract this block)
# Снимок и свидетельства prebuilt должны попасть в staging до проверки сумм
# и публикации. Итоговый sha256sums принадлежит экспортёру, не upstream.
source_finalize_stage() {
    local output=$1
    snapshot_runtime finalize "$BUILD_CAPTURE" "$output" sourcebuilder \
        "$output/config.buildinfo" files /overlay_files/hooks.sh "$HOOKS_EXECUTED" \
        "$SOURCE_COMMIT" "${ROUTERFW_ACCEPTANCE_FEEDS_LOCK:-}" "$PREBUILT_MODE" "$PREBUILT_RESULT"
}

# Export the selected OpenWrt BIN_DIR firmware tree, without its top-level
# packages/ feed (APK/IPK packages are build inputs, not firmware deliverables).
# Keep every other nested path and extension, without touching build caches.
# All I/O is checked before the timestamp directory is published.
#
# Note: this is a lossless snapshot of files PRESENT after `make`, not proof that
# upstream generated every expected device artifact.
source_export_artifacts() (
    set -euo pipefail
    local source_dir="${1%/}" output_root="${2%/}" stamp="$3"
    local stage='' target='' source_list='' checksum_list='' finalizer="${4:-}"
    local src rel dst link_src link_dst resolved src_root stage_root out_root
    local entries=0 payload=0 staged_entries=0 file_count=0

    [[ -d "$source_dir" && ! -L "$source_dir" && -f .config && ! -L .config ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportMissing "$source_dir")" >&2
        return 1
    }
    # Stamp is a single component, never a path supplied by a profile.
    [[ "$stamp" =~ ^[[:alnum:]_.-]+$ && "$stamp" != '.' && "$stamp" != '..' ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportTimestamp)" >&2
        return 1
    }
    [[ -d "$output_root" && ! -L "$output_root" ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportOutput "$output_root")" >&2
        return 1
    }
    target="$output_root/$stamp"
    [[ ! -e "$target" && ! -L "$target" ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportExists "$target")" >&2
        return 1
    }
    src_root=$(realpath -e -- "$source_dir") || return 1
    out_root=$(realpath -e -- "$output_root") || return 1
    [[ "$out_root" != "$src_root" && "$out_root" != "$src_root"/* ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportNested)" >&2
        return 1
    }
    stage=$(mktemp -d "$output_root/.routerfw-export.${stamp}.XXXXXXXX") || return 1
    trap 'rm -rf -- "$stage"; rm -f -- "$source_list" "$checksum_list"' EXIT
    source_list=$(mktemp "$output_root/.routerfw-source-list.XXXXXXXX") || return 1
    checksum_list=$(mktemp "$output_root/.routerfw-checksum-list.XXXXXXXX") || return 1
    stage_root=$(realpath -e -- "$stage") || return 1

    # Store find exit status explicitly. `while ... < <(find ...)` would hide it.
    # Exclude ONLY the top-level packages/ entry. Keep nested directories with
    # other names, regardless of their content or file extensions.
    if ! find "$source_dir" -mindepth 1 \
        -path "$source_dir/packages" -prune -o -print0 | LC_ALL=C sort -z > "$source_list"; then
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportScan)" >&2
        return 1
    fi
    # Root names are reserved for routerFW metadata, but never silently replace
    # an upstream artifact. Preserve the upstream checksum under a unique name.
    if [[ -e "$source_dir/build.config" || -L "$source_dir/build.config" ||
          -e "$source_dir/routerfw-build-snapshot.json" || -L "$source_dir/routerfw-build-snapshot.json" ||
          -e "$source_dir/routerfw-prebuilt-release" || -L "$source_dir/routerfw-prebuilt-release" ||
          -e "$source_dir/.routerfw-upstream.sha256sums" || -L "$source_dir/.routerfw-upstream.sha256sums" ]]; then
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportReserved)" >&2
        return 1
    fi
    # Check types and portable symlinks BEFORE copying to output. Never follow
    # symlinks out of the source tree; otherwise the snapshot could be unsafe or
    # silently become broken when moved to the host.
    while IFS= read -r -d '' src; do
        rel=${src#"$source_dir"/}
        entries=$((entries + 1))
        if [[ -L "$src" ]]; then
            link_src=$(readlink -- "$src") || return 1
            [[ "$link_src" != /* ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportAbsolute "$rel")" >&2; return 1; }
            resolved=$(realpath -e -- "$src") || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportDangling "$rel")" >&2; return 1; }
            [[ "$resolved" == "$src_root"/* ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportEscape "$rel")" >&2; return 1; }
            # Upstream sha256sums is preserved under another name; symlinks
            # pointing to its former path would silently change their meaning.
            [[ "$resolved" != "$src_root/sha256sums" ]] || {
                printf '[EXPORT ERROR] %s\n' "$(hui SbExportChecksumLink "$rel")" >&2
                return 1
            }
        elif [[ -f "$src" ]]; then
            file_count=$((file_count + 1))
            # We cannot infer firmware formats, but metadata-only and package-only
            # trees are not successful firmware exports.
            case "${rel##*/}" in
                md5sums|sha1sums|sha256sums|sha512sums|*.json|*.buildinfo|*.manifest|*.md5|*.sha1|*.sha256|*.sha512|*.sig|*.asc|*.ipk|*.apk|*.adb) ;;
                *) if [[ -s "$src" ]]; then payload=$((payload + 1)); fi ;;
            esac
        elif [[ -d "$src" ]]; then
            :
        else
            printf '[EXPORT ERROR] %s\n' "$(hui SbExportEntry "$rel")" >&2
            return 1
        fi
    done < "$source_list"
    (( entries > 0 && file_count > 0 && payload > 0 )) || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportNoFirmware)" >&2
        return 1
    }

    # rsync copies all selected paths without ever reading/copying packages/.
    # Exclude only the root-level name; nested firmware directories are retained.
    if ! rsync -a --exclude='/packages' -- "$source_dir/" "$stage/"; then
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportCopy)" >&2
        return 1
    fi
    # The source BIN_DIR may be read-only; leave it untouched, but make the
    # staging root writable for routerFW's output-only metadata.
    chmod u+rwx -- "$stage" || return 1
    # Verify actual bytes, directory existence, symlink target, and tree count.
    # This detects truncated copies even when cp reports success.
    while IFS= read -r -d '' src; do
        rel=${src#"$source_dir"/}
        dst="$stage/$rel"
        if [[ -L "$src" ]]; then
            [[ -L "$dst" ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportLinkMissing "$rel")" >&2; return 1; }
            link_src=$(readlink -- "$src") || return 1
            link_dst=$(readlink -- "$dst") || return 1
            [[ "$link_src" == "$link_dst" ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportLinkDiff "$rel")" >&2; return 1; }
            resolved=$(realpath -e -- "$dst") || return 1
            [[ "$resolved" == "$stage_root"/* ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportStageLink "$rel")" >&2; return 1; }
        elif [[ -f "$src" ]]; then
            [[ -f "$dst" && ! -L "$dst" ]] && cmp -s -- "$src" "$dst" || {
                printf '[EXPORT ERROR] %s\n' "$(hui SbExportFileDiff "$rel")" >&2
                return 1
            }
        else
            [[ -d "$dst" && ! -L "$dst" ]] || { printf '[EXPORT ERROR] %s\n' "$(hui SbExportDirMissing "$rel")" >&2; return 1; }
        fi
    done < "$source_list"
    # Count output entries before adding our own metadata; no silent extras.
    staged_entries=$(find "$stage" -mindepth 1 -printf '.' | wc -c) || return 1
    (( staged_entries == entries )) || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportCount "$entries" "$staged_entries")" >&2
        return 1
    }

    if [[ -e "$stage/sha256sums" || -L "$stage/sha256sums" ]]; then
        [[ -f "$stage/sha256sums" && ! -L "$stage/sha256sums" ]] || {
            printf '[EXPORT ERROR] %s\n' "$(hui SbExportShaType)" >&2; return 1
        }
        mv -- "$stage/sha256sums" "$stage/.routerfw-upstream.sha256sums" || return 1
    fi
    cp -- .config "$stage/build.config" || return 1
    if [[ -n "$finalizer" ]]; then
        "$finalizer" "$stage" || return 1
    fi
    # Хешируем прошивки и метаданные, включая build.config, снимок сборки
    # и исходный sha256sums, если он был в каталоге OpenWrt.
    # Учитываем и проверенные выше внутренние ссылки на обычные файлы:
    # валидатор требует, чтобы в манифесте было каждое такое имя.
    if ! (cd "$stage" && find . -xtype f -print0 | LC_ALL=C sort -z) > "$checksum_list"; then
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportFiles)" >&2
        return 1
    fi
    (
        cd "$stage" || exit 1
        : > sha256sums || exit 1
        while IFS= read -r -d '' rel; do
            [[ "$rel" == ./sha256sums ]] && continue
            sha256sum -b -- "${rel#./}" >> sha256sums || exit 1
        done < "$checksum_list"
        sha256sum --check --status sha256sums || exit 1
    ) || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportVerify)" >&2
        return 1
    }
    [[ ! -e "$target" && ! -L "$target" ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportAppeared "$target")" >&2
        return 1
    }
    mv -- "$stage" "$target" || return 1
    stage=''
    printf '[EXPORT] %s\n' "$(hui SbExportPublished "$file_count")"
)
# END SOURCE ARTIFACT EXPORT HELPERS

source_download_cache_restore || exit 1
source_repro_ca_restore || exit 1
source_ccache_legacy_restore || exit 1
TARGET_DIR="/output/$TIMESTAMP"
# The target and subtarget are single path components, never arbitrary paths.
for component in "$SRC_TARGET" "$SRC_SUBTARGET"; do
    [[ "$component" =~ ^[[:alnum:]_.-]+$ && "$component" != '.' && "$component" != '..' ]] || {
        printf '[EXPORT ERROR] %s\n' "$(hui SbExportBadComponent "$component")" >&2
        exit 1
    }
done
# Export selected subtarget firmware artifacts, excluding only top-level packages/.
source_witness_verify || exit 1
source_inputs_verify || exit 1
source_measure 'artifact export and snapshot' source_export_artifacts "bin/targets/$SRC_TARGET/$SRC_SUBTARGET" /output "$TIMESTAMP" source_finalize_stage || exit 1

# Состоянию можно доверять только после успешной публикации прошивки.
if [[ "$PREBUILT_RESULT" == prepared ]]; then
    python3 -B /src_workdir.py prebuilt-publish -- "${PREBUILT_IDENTITY[@]}" || exit 1
fi

if [[ "$PREBUILT_MODE" != off ]]; then
    python3 -B /src_workdir.py source-inputs-seal || exit 1
fi

# Метаданные ядра из profiles.json (версия и vermagic)
META_FILE="$TARGET_DIR/profiles.json"
if [ -f "$META_FILE" ]; then
    meta_line=$(tr -d '\n' < "$META_FILE")
    kernel_ver=$(echo "$meta_line" | sed -n 's/.*"linux_kernel":[^}]*"version":"\([^"]*\)".*/\1/p')
    kernel_vm=$(echo "$meta_line" | sed -n 's/.*"linux_kernel":[^}]*"vermagic":"\([^"]*\)".*/\1/p')
    if [ -n "$kernel_ver" ] || [ -n "$kernel_vm" ]; then
        echo ""
        printf '%b %s %s  vermagic %s\n' "${CYAN}[LINUX KERNEL]${NC}" "$(hui Ib_KernelName)" "${kernel_ver:-?}" "${kernel_vm:-?}"
    fi
fi

# Список: папка (метка времени подсвечена) + имена файлов с размерами в МБ
echo ""
base_win="sourcebuilder\\${PROFILE_ID}"
printf '%b  firmware_output\\%s\\%b\\\n' "${CYAN}[$(hui Ib_FolderName)]${NC}" "${base_win}" "${CYAN}${TIMESTAMP}${NC}"
printf '%b\n' "${CYAN}[$(hui Ib_FilesName)]${NC}"
for f in "$TARGET_DIR"/*; do
    [ -e "$f" ] || continue
    name=$(basename "$f")
    if [ -d "$f" ]; then
        printf '%s/  %b\n' "$name" "${CYAN}[$(hui SbExportDirKept)]${NC}"
        continue
    fi
    bytes=$(stat -c%s "$f" 2>/dev/null); bytes=${bytes:-0}
    mb=$(awk "BEGIN {printf \"%.1f\", $bytes/1048576}")
    if [ "$bytes" -ge 31457280 ]; then col="$RED"      # >= 30 MB
    elif [ "$bytes" -ge 10485760 ]; then col="$YELLOW" # >= 10 MB
    else col="$GREEN"; fi
    printf '%s  %b\n' "$name" "${col}[${mb} MB]${NC}"
done

BUILD_END_MS=$(source_now_ms)
ELAPSED_MS=$((BUILD_END_MS - BUILD_START_MS))
ELAPSED=$(printf '%d.%03d' "$((ELAPSED_MS / 1000))" "$((ELAPSED_MS % 1000))")
printf '[TIME] %s ms | SB build total\n' "$ELAPSED_MS"
source_print_slowest_phases
SOURCE_PROFILE_SUMMARY_DONE=1
echo -e "\n=== $(hui Sb_Completed "$PROFILE_NAME" "${ELAPSED}") ===\n"
EOF
# checksum:MD5=ac9cdae1c5b8a7bda73c9888527c96a7