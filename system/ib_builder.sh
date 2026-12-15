#!/bin/bash
# file: system/ib_builder.sh v2.0
set -e

i18n_base="${BASH_SOURCE[0]%/*}/lang"
[ ! -r /routerfw-lang/helper.sh ] || i18n_base=/routerfw-lang
# shellcheck source=system/lang/helper.sh
source "$i18n_base/helper.sh"
hui_init "${SYS_LANG:-EN}" build || exit 1

# Цвета для логов
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
NC='\033[0m'

log() { echo -e "${GREEN}[INFO] $1${NC}"; }
warn() { echo -e "${YELLOW}[WARN] $1${NC}"; }
error() { echo -e "${RED}[FATAL] $1${NC}"; exit 1; }

snapshot_runtime() {
python3 -B - "$@" <<'PY_ROUTERFW_SNAPSHOT'
import hashlib, json, os, re, sys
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
    if mode == "imagebuilder":
        archive, configured_url = (provenance + [None, None])[:2]
        snapshot["imagebuilder"] = {
            "url": configured_url,
            "archive_sha256": sha256(archive) if archive and Path(archive).is_file() else None,
        }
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

# BEGIN IB ARTIFACT EXPORT
ib_export_artifacts() (
    local source_dir=$1 target=$2 capture=$3 overlay=$4 hook=$5 cache=$6 url=$7
    local stage='' list='' source name key payload=0
    local -A seen=()

    [[ ! -e "$target" && ! -L "$target" ]] || error "$(hui Ib_Collection)"
    stage=$(mktemp -d -- "${target%/*}/.routerfw-staging.XXXXXXXX") || error "$(hui Ib_Collection)"
    trap '[[ ! -d "$stage" ]] || rm -rf -- "$stage"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    list="$stage/.routerfw-artifacts.list"
    # Check find itself; errors from an individual cp in find -exec were lost.
    find "$source_dir" -type d -name packages -prune -o -type f -print0 > "$list" ||
        error "$(hui SbExportScan)"
    while IFS= read -r -d '' source; do
        name=${source##*/}
        # Коллекция переносится на NTFS: имена, отличающиеся регистром,
        # нельзя тихо склеивать даже когда текущий том их различает.
        key=${name,,}
        [[ ! ${seen[$key]+x} && ! -e "$stage/$name" && ! -L "$stage/$name" ]] ||
            error "$(hui SbExportReserved): $name"
        seen[$key]=1
        if [[ "$key" == config.buildinfo && "$name" != config.buildinfo ]]; then
            error "$(hui SbExportReserved): $name"
        fi
        case "$key" in
            .routerfw-artifacts.list|.routerfw-upstream.sha256sums|routerfw-build-snapshot.json)
                error "$(hui SbExportReserved): $name" ;;
            md5sums|sha1sums|sha256sums|sha512sums|*.json|*.buildinfo|*.manifest|*.md5|*.sha1|*.sha256|*.sha512|*.sig|*.asc|*.ipk|*.apk|*.adb) ;;
            *) if [[ -s "$source" ]]; then payload=1; fi ;;
        esac
        # The public IB collection is flat. Never silently overwrite artifacts
        # of the same name; its config.buildinfo remains the effective .config.
        [[ $name == config.buildinfo ]] && continue
        cp -- "$source" "$stage/$name" || error "$(hui SbExportCopy): $name"
    done < "$list"
    (( payload )) || error "$(hui SbExportNoFirmware)"
    rm -- "$list" || return 1
    cp -- .config "$stage/config.buildinfo" || error "$(hui Ib_SaveConfig)"
    snapshot_runtime finalize "$capture" "$stage" imagebuilder "$stage/config.buildinfo" \
        "$overlay" "$hook" 0 "$cache" "$url" || return 1
    chmod 0755 -- "$stage" || return 1
    # GNU mv -n can report zero when it skipped an existing target.
    mv -nT -- "$stage" "$target" && [[ ! -d "$stage" ]] ||
        error "$(hui Ib_Collection)"
)
# END IB ARTIFACT EXPORT

# Shared policy: never inherit permission bits from Windows/NTFS into rootfs.
[ -f /overlay_permissions.sh ] || error "$(hui Ib_Permissions)"
# shellcheck source=system/overlay_permissions.sh
source /overlay_permissions.sh

# 1. Проверка профиля
[ -f "/profiles/$CONF_FILE" ] || error "$(hui Ib_ProfileMissing "$CONF_FILE")"

# === 0. ПОВЫШЕНИЕ СТАБИЛЬНОСТИ СЕТИ ===
echo -e "tries = 5\ntimeout = 20\nretry_connrefused = on\nwaitretry = 2" > ~/.wgetrc

# === 1. ПОДГОТОВКА КОНФИГУРАЦИИ ===
log "$(hui Ib_Normalize)"
cat "/profiles/$CONF_FILE" | sed '1s/^\xEF\xBB\xBF//' | tr -d '\r' > /tmp/clean_config.env
unset PKGS IMAGE_PKGS EXTRA_IMAGE_NAME IMAGE_EXTRA_NAME CUSTOM_KEYS CUSTOM_KEY_SHA256 CUSTOM_REPOS DISABLED_SERVICES ROOTFS_SIZE KERNEL_SIZE SRC_PACKAGES VERIFY_APK_SIGNATURES
source /tmp/clean_config.env

# Обратная совместимость: поддержка старых имён переменных в профилях
PKGS="${IMAGE_PKGS:-${PKGS:-}}"
EXTRA_IMAGE_NAME="${IMAGE_EXTRA_NAME:-$EXTRA_IMAGE_NAME}"

[ -z "$IMAGEBUILDER_URL" ] && error "$(hui Ib_UrlMissing)"

# /output теперь монтирует весь firmware_output; путь записи — imagebuilder/$p_id
REL_PATH="${HOST_OUTPUT_DIR#*firmware_output/}"
OUTPUT_BASE="/output/$REL_PATH"

START_TIME=$(date +%s)
BUILD_START_MS=$(($(date +%s%N) / 1000000))
IB_PHASE_ROWS=()
IB_ACTIVE_PHASE=''
IB_PHASE_START_MS=''
TIMESTAMP=$(TZ='UTC-3' date +%d%m%y-%H%M%S)
if [ -n "${ROUTERFW_BUILD_RUN_ID:-}" ]; then
    if [[ ! "$ROUTERFW_BUILD_RUN_ID" =~ ^[0-9a-f]{32}$ ]]; then
        printf '[ERROR] %s\n' "$(hui Ib_BuildRunId)" >&2
        exit 1
    fi
    TIMESTAMP="run-$ROUTERFW_BUILD_RUN_ID"
fi
BUILD_CAPTURE="/tmp/routerfw-build-${CONF_FILE%.conf}-$$.json"

# BEGIN IB BUILD PROFILE HELPERS
ib_now_ms() { printf '%s' "$(( $(date +%s%N) / 1000000 ))"; }
ib_phase_start() { IB_ACTIVE_PHASE="$1"; IB_PHASE_START_MS=$(ib_now_ms); }
ib_phase_finish() {
    local end_ms elapsed_ms
    end_ms=$(ib_now_ms)
    elapsed_ms=$((end_ms - IB_PHASE_START_MS))
    IB_PHASE_ROWS+=("$elapsed_ms"$'\t'"$IB_ACTIVE_PHASE")
    printf '[TIME] %s ms | %s\n' "$elapsed_ms" "$IB_ACTIVE_PHASE"
    IB_ACTIVE_PHASE=''
    IB_PHASE_START_MS=''
}
ib_print_slowest_phases() {
    (( ${#IB_PHASE_ROWS[@]} > 0 )) || return 0
    printf '\n[PROFILE] %s\n' "$(hui Ib_Slowest)"
    printf '%s\n' "${IB_PHASE_ROWS[@]}" | LC_ALL=C sort -t $'\t' -k1,1nr | head -n 5 |
        while IFS=$'\t' read -r elapsed name; do printf '[TOP] %s ms | %s\n' "$elapsed" "$name"; done
}
ib_profile_exit() {
    local status=$? end_ms elapsed_ms
    rm -f -- "$BUILD_CAPTURE"
    if (( status != 0 && ${IB_PROFILE_SUMMARY_DONE:-0} != 1 )); then
        end_ms=$(ib_now_ms 2>/dev/null || true)
        if [[ "$end_ms" =~ ^[0-9]+$ ]]; then
            if [[ -n "$IB_ACTIVE_PHASE" && "$IB_PHASE_START_MS" =~ ^[0-9]+$ ]]; then
                elapsed_ms=$((end_ms - IB_PHASE_START_MS))
                IB_PHASE_ROWS+=("$elapsed_ms"$'\t'"$IB_ACTIVE_PHASE (failed)")
                printf '[TIME] %s ms | %s (failed)\n' "$elapsed_ms" "$IB_ACTIVE_PHASE"
            fi
            printf '[TIME] %s ms | IB build total (failed)\n' "$((end_ms - BUILD_START_MS))"
        fi
        ib_print_slowest_phases
    fi
}
# END IB BUILD PROFILE HELPERS
trap ib_profile_exit EXIT
ROUTERFW_CAPTURE_TARGET_PROFILE="${TARGET_PROFILE:-}" snapshot_runtime capture "/profiles/$CONF_FILE" "${CONF_FILE%.conf}" "$BUILD_CAPTURE" \
    "custom_files=/overlay_files" "custom_packages=/input_packages"

# BEGIN IB LOCAL CACHE HELPERS
ib_local_archive_sha256() {
    local digest
    digest=$(sha256sum < "$1") || return 1
    digest=${digest%% *}
    [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || return 1
    printf '%s\n' "$digest"
}

ib_local_cache_verify() {
    local cached="$1" expected="$2" actual
    [[ -f "$cached" && ! -L "$cached" ]] || return 1
    actual=$(ib_local_archive_sha256 "$cached") || return 1
    [[ "$actual" == "$expected" ]]
}

ib_local_cache_fill() (
    local source="$1" dest="$2" expected="$3" staged
    staged=$(mktemp "${dest%/*}/.routerfw-local.XXXXXXXX") || return 1
    trap 'rm -f -- "$staged"' EXIT
    trap 'exit 1' INT TERM
    cp -- "$source" "$staged" || return 1
    ib_local_cache_verify "$staged" "$expected" || return 1
    # Publish only verified bytes, and never write through an old cache link.
    mv -fT -- "$staged" "$dest"
)
# END IB LOCAL CACHE HELPERS

# BEGIN IB EXTRACT RECOVERY HELPERS
ib_reset_workspace() {
    find . -mindepth 1 -maxdepth 1 ! -name 'dl' -exec rm -rf {} +
}

ib_unpack_archive() {
    if [[ "$ARCHIVE_NAME" == *.zst ]]; then
        LC_ALL=C tar -I zstd -xf "$CACHE_FILE" --strip-components=1
    else
        LC_ALL=C tar -xJf "$CACHE_FILE" --strip-components=1
    fi
}

ib_restore_profile_archive() {
    if [[ -n "$LOCAL_PATH" ]]; then
        ib_local_cache_fill "$LOCAL_PATH" "$CACHE_FILE" "$LOCAL_SHA256"
    elif [[ -n "${IB_SHARED_CACHE:-}" ]]; then
        python3 -B "$1" --restore-project-archive \
            "$IMAGEBUILDER_URL" "${CACHE_FILE%/*}" "$IB_SHARED_CACHE" "$CACHE_FILE" "${IMAGEBUILDER_SHA256:-}"
    else
        return 1
    fi
}

ib_unpack_with_recovery() (
    local diagnostic
    diagnostic=$(mktemp) || exit 1
    trap 'rm -f -- "$diagnostic"' EXIT
    trap 'exit 1' INT TERM
    if ib_unpack_archive 2>"$diagnostic"; then
        cat -- "$diagnostic" >&2
        return 0
    fi
    cat -- "$diagnostic" >&2
    # ENOSPC и ошибки записи не лечатся заменой архива. Повторяем только
    # ошибки формата/чтения архива, включая сбой checksum, который может не повториться.
    if ! LC_ALL=C grep -Eiq \
        'Decoding error|Data is corrupt|Unexpected end of input|Unexpected EOF in archive|This does not look like a tar archive|File format not recognized|unsupported format' "$diagnostic"; then
        return 1
    fi
    [[ -n "$LOCAL_PATH" || -n "${IB_SHARED_CACHE:-}" ]] || return 1
    warn "$(hui Ib_ArchiveRecovery)"
    ib_restore_profile_archive "$1" || return 1
    # Частичная распаковка не должна попасть во второй запуск; dl — отдельный кэш.
    ib_reset_workspace || return 1
    ib_unpack_archive
)
# END IB EXTRACT RECOVERY HELPERS

# --- 2. СКАЧИВАНИЕ SDK (БЕЗ ОЖИДАНИЯ, С ПЕРЕЗАПУСКОМ) ---
ib_phase_start 'SDK acquisition and verification'
LOCAL_PATH=''
if [[ "$IMAGEBUILDER_URL" =~ ^https?:// ]]; then
    CLEAN_URL="${IMAGEBUILDER_URL%%[?#]*}"
    ARCHIVE_NAME="${CLEAN_URL##*/}"
    IB_SHARED_CACHE="/output/.ib-archive-cache/v1"
    # Explicit build-run evidence is isolated from other profiles' warm caches.
    [[ -z "${ROUTERFW_BUILD_RUN_ID:-}" ]] || IB_SHARED_CACHE=''
    if ! CACHE_FILE=$(
        RF_IB_DL_FALLBACK="$(hui Ib_DlFallback)" \
        RF_IB_DL_SLOW="$(hui Ib_DlSlow)" \
        RF_IB_DL_TIMEOUT="$(hui Ib_DlTimeout)" \
        RF_IB_DL_MANIFEST="$(hui Ib_DlManifest)" \
        RF_IB_DL_SETTINGS="$(hui Ib_DlSettings)" \
        python3 -B /ib_download.py "$IMAGEBUILDER_URL" /cache "$IB_SHARED_CACHE" \
            "${IMAGEBUILDER_SHA256:-}" "${IMAGEBUILDER_MIRROR_URL:-}" \
            "${IMAGEBUILDER_DOWNLOAD_MAX_SECONDS:-}" "${IMAGEBUILDER_MIN_KIB_S:-}"
    ); then
        error "$(hui Ib_DownloadFailed)"
    fi
else
    # Локальный путь: firmware_output/... в контейнере = /output/...
    LOCAL_PATH_NORM=$(echo "$IMAGEBUILDER_URL" | tr '\\' '/')
    LOCAL_PATH="/output/${LOCAL_PATH_NORM#firmware_output/}"
    ARCHIVE_NAME=$(basename "$LOCAL_PATH")
    [ -f "$LOCAL_PATH" ] || error "$(hui Ib_LocalMissing "$LOCAL_PATH")"
    LOCAL_SHA256=$(ib_local_archive_sha256 "$LOCAL_PATH") || error "$(hui Ib_LocalHashFailed "$LOCAL_PATH")"
    CACHE_FILE="/cache/local-${LOCAL_SHA256}-${ARCHIVE_NAME}"
    if ib_local_cache_verify "$CACHE_FILE" "$LOCAL_SHA256"; then
        log "$(hui Ib_CachedLocal "$ARCHIVE_NAME" "$LOCAL_SHA256")"
    else
        if [[ -e "$CACHE_FILE" || -L "$CACHE_FILE" ]]; then
            log "$(hui Ib_LocalCacheCorrupt "$CACHE_FILE")"
        fi
        log "$(hui Ib_SaveLocal "$LOCAL_PATH" "$LOCAL_SHA256")"
        ib_local_cache_fill "$LOCAL_PATH" "$CACHE_FILE" "$LOCAL_SHA256" ||
            error "$(hui Ib_LocalCacheWriteFailed "$LOCAL_PATH")"
    fi
fi

if [ -n "${IMAGEBUILDER_SHA256:-}" ]; then
    [[ "$IMAGEBUILDER_SHA256" =~ ^[0-9a-fA-F]{64}$ ]] || error "$(hui Ib_ConfigHash)"
    ACTUAL_IMAGEBUILDER_SHA256=$(sha256sum "$CACHE_FILE" | awk '{print $1}')
    [ "${ACTUAL_IMAGEBUILDER_SHA256,,}" = "${IMAGEBUILDER_SHA256,,}" ] || error "$(hui Ib_BadHash)"
    log "$(hui Ib_HashOk)"
    printf '%s\n' '[ROUTERFW_EVIDENCE] IMAGEBUILDER_SHA256_VERIFIED'
fi
ib_phase_finish

# Compose recreates containers, but failed/interrupted local runs can still leave
# mutated ImageBuilder state. Always unpack into a clean workspace.
ib_phase_start 'workspace reset, SDK extraction and compatibility'
ib_reset_workspace

log "$(hui Ib_Extract)"
if ! ib_unpack_with_recovery /ib_download.py; then
    [ -z "$LOCAL_PATH" ] || error "$(hui Ib_LocalArchiveInvalid "$LOCAL_PATH")"
    if [[ "$ARCHIVE_NAME" == *.zst ]]; then error "$(hui Ib_Zst)"; fi
    error "$(hui Ib_Xz)"
fi

# Проверка, что распаковка прошла успешно (поддержка opkg и apk)
[ -f "repositories.conf" ] || [ -f "repositories" ] || [ -f "Makefile" ] || error "$(hui Ib_NoBuildRoot)"

# Local ImageBuilder archives carry x86-64 host tools from the environment that
# created them. Fail early if this container cannot provide the required glibc.
CURRENT_GLIBC=$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}' || true)
REQUIRED_GLIBC=$(
    find staging_dir/host/bin staging_dir/host/lib staging_dir/host/libexec \
        -type f -print0 2>/dev/null |
    xargs -0 -r grep -aohE 'GLIBC_[0-9]+(\.[0-9]+)+' 2>/dev/null |
    sed 's/^GLIBC_//' |
    sort -V |
    tail -1
)
if [ -n "$CURRENT_GLIBC" ] && [ -n "$REQUIRED_GLIBC" ]; then
    HIGHEST_GLIBC=$(printf '%s\n%s\n' "$CURRENT_GLIBC" "$REQUIRED_GLIBC" | sort -V | tail -1)
    if [ "$HIGHEST_GLIBC" != "$CURRENT_GLIBC" ]; then
        error "$(hui Ib_GlibcMismatch "$REQUIRED_GLIBC" "$CURRENT_GLIBC")"
    fi
    log "$(hui Ib_GlibcOk "$CURRENT_GLIBC" "$REQUIRED_GLIBC")"
fi
ib_phase_finish

config_value() {
    local key="$1"
    sed -n "s/^${key}=\"\\(.*\\)\"/\\1/p" .config 2>/dev/null | tail -1
}

version_repo_default() {
    sed -n 's/^VERSION_REPO:=.*,\(https\?:\/\/[^)]*\)).*/\1/p' include/version.mk 2>/dev/null | tail -1
}

ib_phase_start 'package and repository preparation'
# Some locally generated OpenWrt 25.x ImageBuilder archives contain APK
# packages and Makefile support, but omit the repositories file expected by
# apk. Recreate the standard release repository list from embedded metadata.
if [ ! -f "repositories" ] && [ -x "staging_dir/host/bin/apk" ] && ls packages/*.apk 1>/dev/null 2>&1; then
    REPO_BASE="$(config_value CONFIG_VERSION_REPO)"
    [ -n "$REPO_BASE" ] || REPO_BASE="$(version_repo_default)"
    REPO_BOARD="$(config_value CONFIG_TARGET_BOARD)"
    REPO_SUBTARGET="$(config_value CONFIG_TARGET_SUBTARGET)"
    REPO_ARCH="$(config_value CONFIG_TARGET_ARCH_PACKAGES)"

    if [ -n "$REPO_BASE" ] && [ -n "$REPO_BOARD" ] && [ -n "$REPO_SUBTARGET" ] && [ -n "$REPO_ARCH" ]; then
        log "$(hui Ib_GenerateRepos)"
        {
            echo "${REPO_BASE%/}/targets/$REPO_BOARD/$REPO_SUBTARGET/packages/packages.adb"
            echo "${REPO_BASE%/}/packages/$REPO_ARCH/base/packages.adb"
            sed -n 's/^CONFIG_FEED_\([^=]*\)=y$/\1/p; s/^CONFIG_FEED_\([^=]*\)=m$/# \1/p' .config |
            while IFS= read -r feed; do
                case "$feed" in
                    \#\ *) echo "# ${REPO_BASE%/}/packages/$REPO_ARCH/${feed#\# }/packages.adb" ;;
                    *) echo "${REPO_BASE%/}/packages/$REPO_ARCH/$feed/packages.adb" ;;
                esac
            done
        } > repositories
    else
        warn "$(hui Ib_NoRepos)"
    fi
fi

# Some custom ImageBuilder archives omit opkg arch declarations, which makes
# bundled target packages (even libc) look incompatible.
if [ -f "repositories.conf" ] && ! grep -q '^arch[[:space:]]' repositories.conf; then
    IB_ARCH="${SRC_ARCH:-}"
    if [ -z "$IB_ARCH" ] && [ -f "packages/Packages" ]; then
        IB_ARCH=$(awk '/^Architecture: / && $2 != "all" { print $2; exit }' packages/Packages)
    fi
    if [ -n "$IB_ARCH" ]; then
        tmp_repos=$(mktemp)
        {
            echo "arch all 1"
            echo "arch noarch 1"
            echo "arch $IB_ARCH 10"
            cat repositories.conf
        } > "$tmp_repos"
        mv "$tmp_repos" repositories.conf
    fi
fi
if [ -f "repositories.conf" ] && grep -q '^src[[:space:]]\+imagebuilder[[:space:]]\+file:packages' repositories.conf && [ ! -f "packages/Packages.sig" ]; then
    sed -i '/^option[[:space:]]\+check_signature/d' repositories.conf
fi

# Some custom 24.10 ImageBuilder archives ship libgcc1 as the provider for the
# virtual libgcc dependency, but their Makefile installs libc before libgcc1.
if [ -f "Makefile" ] && ls packages/libgcc1_*.ipk 1>/dev/null 2>&1 && ! grep -q 'libgcc1_\\*.ipk' Makefile; then
    awk '
        /libc_[*][.]ipk/ && !done {
            print "\t$(OPKG) install $(firstword $(wildcard $(LINUX_DIR)/libgcc1_*.ipk $(PACKAGE_DIR)/libgcc1_*.ipk))";
            done=1
        }
        { print }
    ' Makefile > Makefile.routerfw && mv Makefile.routerfw Makefile
fi

# BEGIN IB APK MAKEFILE COMPAT
ib_fix_apk_makefile() {
    # Старые ImageBuilder читают весь хвост строки после первого "=".
    # Когда apk печатает теги в одну строку, соседний тег становится пакетом.
    # Версия тоже должна вычисляться заново: незакреплённый пакет сбрасывает pkg_ver.
    # Меняем только известные блоки в распакованном SDK, не сам архив.
    [ -x staging_dir/host/bin/apk ] && [ -f Makefile ] || return 0
    python3 -B - <<'PY_ROUTERFW_APK_MAKEFILE'
import os
import re
import tempfile
from pathlib import Path

path = Path("Makefile")
source = path.read_bytes()
old = b"""$(shell $(APK) query --fields tags --match provides $(1) | grep openwrt:abiversion | awk -F= '{print $$2; exit}')"""
new = b"""$(shell $(APK) query --fields tags --match provides $(1) | awk '{for (i=1; i<=NF; i++) if ($$i ~ /^openwrt:abiversion=[A-Za-z0-9._+~-]+$$/) {sub(/^openwrt:abiversion=/, "", $$i); print $$i; exit}}')"""
block = rb"(?m)^(define GetABISuffix\r?\n)" + re.escape(old) + rb"(\r?\nendef)(?=\r?$)"
updated, abi_count = re.subn(block, lambda m: m[1] + new + m[2], source)

# $(eval) оставляет pkg_ver между итерациями foreach и вызовами функции.
# Исправляем только точный старый FormatPackages; новые и чужие варианты не трогаем.
old_pin = b"  $(if $(findstring =,$(pkg)),$(eval pkg_ver:==$(lastword $(subst =, ,$(pkg)))))"
new_pin = b"  $(eval pkg_ver:=$(if $(findstring =,$(pkg)),=$(lastword $(subst =, ,$(pkg)))))"
format_lines = (
    b"define FormatPackages",
    b'$(strip $(foreach pkg,$(strip $(subst ",,$(1))),',
    b"  $(eval pkg_name:=$(firstword $(subst =, ,$(pkg))))",
    old_pin,
    b"  $(pkg_name)$(call GetABISuffix,$(pkg_name))$(pkg_ver)",
    b"))",
    b"endef",
)
format_block = rb"(?m)^" + rb"\r?\n".join(map(re.escape, format_lines)) + rb"(?=\r?$)"
updated, pin_count = re.subn(format_block, lambda m: m[0].replace(old_pin, new_pin, 1), updated)
if abi_count > 1 or pin_count > 1:
    raise SystemExit("Ambiguous ImageBuilder APK Makefile definitions")
if updated != source:
    # Не оставляем наполовину изменённый Makefile при сбое записи.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".routerfw-apk-abi.", delete=False) as stage:
        temp = Path(stage.name)
        try:
            stage.write(updated)
            stage.close()
            temp.chmod(path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()
PY_ROUTERFW_APK_MAKEFILE
}
ib_fix_apk_makefile || error "$(hui Ib_ApkMakefileCompat)"
# END IB APK MAKEFILE COMPAT

# --- 3. ПОДГОТОВКА ОКРУЖЕНИЯ ---
if [ -f /openssl.cnf ]; then
    log "$(hui Ib_OpenSSL)"
    mkdir -p /builder/shared-workdir/build/staging_dir/host/etc/ssl
    cp /openssl.cnf /builder/shared-workdir/build/staging_dir/host/etc/ssl/openssl.cnf 2>/dev/null || true
fi

# BEGIN IB PACKAGE STAGING
ib_stage_input_packages() (
    local input_dir="$1" input
    # Перечисляем один раз. Пустая папка допустима, пустой заявленный пакет нет.
    # nullglob ограничен подпроцессом и не влияет на последующие шаблоны SDK.
    shopt -s nullglob
    local -a ipks=("$input_dir"/*.ipk) apks=("$input_dir"/*.apk)
    log "$(hui Ib_Packages)"
    # КРИТИЧНО: Гарантируем наличие папки перед копированием
    mkdir -p packages/
    for input in "${ipks[@]}" "${apks[@]}"; do
        [[ -f "$input" && -s "$input" ]] || error "$(hui Ib_PackageInvalid "${input##*/}")"
    done

    # Копируем IPK (старый формат)
    if (( ${#ipks[@]} )); then
        cp -- "${ipks[@]}" packages/ || error "$(hui Ib_PackageCopy)"
        rm -f -- packages/Packages packages/Packages.gz packages/Packages.manifest packages/Packages.sig ||
            error "$(hui Ib_PackageIndex)"
        # Без локальных IPK не меняем проверку подписей. Для неподписанных IPK
        # отключаем её во всём repositories.conf текущей сборки, не в одном источнике.
        if [ -f "repositories.conf" ]; then
            sed -i '/^option[[:space:]]\+check_signature/d' repositories.conf
        fi
    fi

    # Обработка APK (новый формат)
    if (( ${#apks[@]} )); then
        log "$(hui Ib_FoundApks "${#apks[@]}")"
        # Пакеты из SDK не должны маскировать ошибку копирования локальных.
        cp -- "${apks[@]}" packages/ || error "$(hui Ib_PackageCopy)"
        # Удаляем старый индекс, чтобы исключить stale-состояние
        rm -f -- packages/packages.adb || error "$(hui Ib_PackageIndex)"

        # Валидация APK (проверяем уже скопированные файлы)
        valid_apk=0
        for apk_file in packages/*.apk; do
            [ -e "$apk_file" ] || continue
            apk_name=$(basename "$apk_file")

            if [ ! -s "$apk_file" ]; then
                warn "$(hui Ib_EmptyApk "$apk_name")"
                rm -f "$apk_file"
            else
                log "  + $apk_name ($(du -h "$apk_file" | cut -f1))"
                valid_apk=$((valid_apk + 1))
            fi
        done

        # Проверяем, что APK читаются host-apk (быстрая диагностика "битого"/несовместимого файла)
        if [ "$valid_apk" -gt 0 ]; then
            APK_BIN=""
            [ -x "./staging_dir/host/bin/apk" ] && APK_BIN="./staging_dir/host/bin/apk"
            if [ -z "$APK_BIN" ] && command -v apk >/dev/null 2>&1; then
                APK_BIN="$(command -v apk)"
            fi

            if [ -n "$APK_BIN" ]; then
                APK_BIN="$(realpath "$APK_BIN" 2>/dev/null || echo "$APK_BIN")"
                log "$(hui Ib_ValidateApk "$APK_BIN")"
                for apk_file in packages/*.apk; do
                    [ -e "$apk_file" ] || continue
                    if ! "$APK_BIN" adbdump "$apk_file" >/dev/null 2>&1; then
                        error "$(hui Ib_IncompatibleApk "$(basename "$apk_file")")"
                    fi
                done
            else
                warn "$(hui Ib_NoApkExec)"
            fi
        else
            error "$(hui Ib_NoValidApks)"
        fi
    fi
)
if [ -d /input_packages ]; then
    ib_stage_input_packages /input_packages
fi
# END IB PACKAGE STAGING
export SOURCE_DATE_EPOCH=$(date +%s)

# === ИЗМЕНЕНИЕ РАЗМЕРА РАЗДЕЛОВ ===
if [ -n "$ROOTFS_SIZE" ]; then
    log "$(hui Ib_Rootfs "$ROOTFS_SIZE")"
    touch .config
    sed -i '/CONFIG_TARGET_ROOTFS_PARTSIZE/d' .config
    echo "CONFIG_TARGET_ROOTFS_PARTSIZE=$ROOTFS_SIZE" >> .config
fi

if [ -n "$KERNEL_SIZE" ]; then
    log "$(hui Ib_Kernel "$KERNEL_SIZE")"
    touch .config
    sed -i '/CONFIG_TARGET_KERNEL_PARTSIZE/d' .config
    echo "CONFIG_TARGET_KERNEL_PARTSIZE=$KERNEL_SIZE" >> .config
fi

# --- 4. ЗАГРУЗКА КЛЮЧЕЙ И РЕПОЗИТОРИЕВ ---
if [ -n "$CUSTOM_KEYS" ]; then
    log "$(hui Ib_Keys)"
    for key_url in $CUSTOM_KEYS; do
        if ! wget -q --tries=5 --timeout=15 --retry-connrefused "$key_url" -P keys/; then
            [ "$VERIFY_APK_SIGNATURES" = "1" ] && error "$(hui Ib_KeyRequired "$key_url")"
            warn "$(hui Ib_KeyFailed "$key_url")"
            continue
        fi
        key_filename=$(basename "$key_url")
        key_id=${key_filename%.*}
        if [ -f "keys/$key_filename" ] && [ "$key_filename" != "$key_id" ]; then cp "keys/$key_filename" "keys/$key_id"; fi
        if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
            # shortcut: signed acceptance profiles pin one key; use URL-to-digest mapping for key rotation.
            [[ "$CUSTOM_KEY_SHA256" =~ ^[0-9a-fA-F]{64}$ ]] || error "$(hui Ib_NeedsCustomKey)"
            actual_key_sha256=$(sha256sum "keys/$key_filename" | awk '{print $1}')
            [ "${actual_key_sha256,,}" = "${CUSTOM_KEY_SHA256,,}" ] || error "$(hui Ib_BadKey)"
        fi
    done
fi

LOCKED_APK_ROOT=/routerfw-locked-apk-feed
LOCKED_APK_EVIDENCE=()
LOCKED_APK_SPECS=()
LOCKED_APK_INDEXES=()
if [ -d "$LOCKED_APK_ROOT" ]; then
    if [ "$VERIFY_APK_SIGNATURES" != "1" ] || [ ! -f repositories ] || [ ! -x staging_dir/host/bin/apk ]; then
        error "$(hui Ib_LockedNeedsSigned)"
    fi
    while IFS= read -r entry; do
        if [[ ! "$entry" =~ ^([0-9a-f]{64})[[:space:]][[:space:]](repo-[0-9]+/(packages\.adb|[A-Za-z0-9][A-Za-z0-9._+-]*\.apk))$ ]]; then
            error "$(hui Ib_InvalidLockedManifest)"
        fi
        digest="${BASH_REMATCH[1]}"
        relative_input="${BASH_REMATCH[2]}"
        input="$LOCKED_APK_ROOT/$relative_input"
        actual=$(sha256sum -- "$input") || error "$(hui Ib_MissingLocked "$relative_input")"
        [ "${actual%% *}" = "$digest" ] || error "$(hui Ib_BadLockedHash "$relative_input")"
        LOCKED_APK_EVIDENCE+=("$entry")
        if [[ "$input" == */packages.adb ]]; then
            staging_dir/host/bin/apk --keys-dir "$(realpath keys)" verify "$input" ||
                error "$(hui Ib_IndexSignature)"
            printf '%s\n' "$input" >> repositories
            LOCKED_APK_INDEXES+=("$input")
        fi
    done < "$LOCKED_APK_ROOT/SHA256SUMS"
    mapfile -t LOCKED_APK_SPECS < "$LOCKED_APK_ROOT/PACKAGES"
    if [ "${#LOCKED_APK_SPECS[@]}" -eq 0 ] || [ "${#LOCKED_APK_INDEXES[@]}" -eq 0 ]; then
        error "$(hui Ib_NoLocked)"
    fi
    for spec in "${LOCKED_APK_SPECS[@]}"; do
        [[ "$spec" =~ ^[A-Za-z0-9][A-Za-z0-9+_.-]*=[A-Za-z0-9][A-Za-z0-9+_.~:-]*$ ]] ||
            error "$(hui Ib_InvalidLockedName)"
    done
    # The signed index above is the only external feed in this build.
    CUSTOM_REPOS=
fi

if [ -n "$CUSTOM_REPOS" ]; then
    log "$(hui Ib_AddRepos)"
    if [ -f "repositories.conf" ]; then
        # Legacy OPKG (OpenWrt 24.x и старее)
        sed -i '/fantastic_/d' repositories.conf 2>/dev/null || true
        echo "$CUSTOM_REPOS" | sed 's# src/gz#\nsrc/gz#g' | while read -r line; do
            [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
            echo "${line%/}" >> repositories.conf
        done
    elif [ -f "repositories" ]; then
        # New APK (OpenWrt 25.x и новее)
        echo "$CUSTOM_REPOS" | sed 's# src/gz#\nsrc/gz#g' | while read -r line; do
            [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
            # Оптимизация: чистый Bash вместо grep/awk
            if [[ "$line" == src/* ]]; then
                read -r _ _ url _ <<< "$line"
                if [ -n "$url" ]; then
                    url="${url%/}"
                    [[ "$url" == */packages.adb ]] || url="$url/packages.adb"
                    echo "$url" >> repositories
                fi
            else
                url="${line%/}"
                [[ "$url" == */packages.adb ]] || url="$url/packages.adb"
                echo "$url" >> repositories
            fi
        done
    fi
fi

if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
    mkdir -p keys
    (umask 077; openssl ecparam -name prime256v1 -genkey -noout -out keys/local-private-key.pem) || error "$(hui Ib_TempKey)"
    openssl ec -in keys/local-private-key.pem -pubout -out keys/local-public-key.pem || error "$(hui Ib_DeriveKey)"
    chmod 600 keys/local-private-key.pem
    chmod 644 keys/local-public-key.pem
fi

if [ -f "repositories" ] && [ -x "staging_dir/host/bin/apk" ]; then
    APK_ARCH="${REPO_ARCH:-$(config_value CONFIG_TARGET_ARCH_PACKAGES)}"
    if [ -n "$APK_ARCH" ]; then
        log "$(hui Ib_CheckAvailable)"
        if [ -d "packages" ] && ls packages/*.apk 1>/dev/null 2>&1; then
            if [ ! -f "packages/packages.adb" ] || [ -n "$(find packages -maxdepth 1 -name '*.apk' -newer packages/packages.adb -print -quit 2>/dev/null)" ]; then
                if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
                    (cd packages && ../staging_dir/host/bin/apk mkndx --keys-dir ../keys --sign ../keys/local-private-key.pem --allow-untrusted --output packages.adb *.apk) >/dev/null 2>&1 || error "$(hui Ib_SignIndex)"
                else
                    (cd packages && ../staging_dir/host/bin/apk mkndx --allow-untrusted --output packages.adb *.apk) >/dev/null 2>&1 || true
                fi
            fi
        fi

        APK_CHECK_ROOT="/tmp/routerfw-apk-check"
        APK_CHECK_CACHE="/tmp/routerfw-apk-cache"
        rm -rf "$APK_CHECK_ROOT" "$APK_CHECK_CACHE"
        mkdir -p "$APK_CHECK_ROOT/tmp" "$APK_CHECK_CACHE"
        APK_CHECK_BIN="$(realpath staging_dir/host/bin/apk)"
        APK_REPOSITORIES="$(realpath repositories)"
        APK_LOCAL_REPO="$(realpath packages/packages.adb 2>/dev/null || true)"
        APK_CHECK_ARGS=(--root "$APK_CHECK_ROOT" --repositories-file "$APK_REPOSITORIES" --allow-untrusted --cache-dir "$APK_CHECK_CACHE")
        [ "$VERIFY_APK_SIGNATURES" = "1" ] && APK_CHECK_ARGS+=(--keys-dir "$(realpath keys)")
        [ -n "$APK_LOCAL_REPO" ] && APK_CHECK_ARGS+=(--repository "$APK_LOCAL_REPO")

        if "$APK_CHECK_BIN" "${APK_CHECK_ARGS[@]}" add --arch "$APK_ARCH" --initdb >/dev/null 2>&1; then
            APK_SIM_PKGS=()
            for pkg in $PKGS; do
                case "$pkg" in
                    ""|-*) continue ;;
                esac
                pkg_name="${pkg%%[<>=~]*}"
                [ -n "$pkg_name" ] || continue
                APK_SIM_PKGS+=("$pkg")
            done
            if [ "${#APK_SIM_PKGS[@]}" -gt 0 ] && ! APK_SIM_OUTPUT=$("$APK_CHECK_BIN" "${APK_CHECK_ARGS[@]}" add --arch "$APK_ARCH" --simulate --no-scripts "${APK_SIM_PKGS[@]}" 2>&1); then
                MISSING_PKGS=$(printf '%s\n' "$APK_SIM_OUTPUT" | sed -n 's/^[[:space:]]*\([^[:space:]]\+\) (no such package):.*/\1/p' | xargs)
                [ -n "$MISSING_PKGS" ] || MISSING_PKGS="$APK_SIM_OUTPUT"
                error "$(hui Ib_NotAvailable "$APK_ARCH" "$MISSING_PKGS")"
            fi
        else
            warn "$(hui Ib_AvailPreflight)"
        fi
    fi
fi

# === ПОДГОТОВКА OVERLAY ===
ib_phase_finish
ib_phase_start 'custom overlay preparation'
log "$(hui Ib_CustomFiles)"
mkdir -p /tmp/clean_overlay || error "$(hui Ib_OverlayStageDir)"
if [ -d /overlay_files ]; then
    cp -R -- /overlay_files/. /tmp/clean_overlay/ || error "$(hui Ib_OverlayStage)"
fi
rm -f -- /tmp/clean_overlay/hooks.sh /tmp/clean_overlay/README.md
routerfw_normalize_overlay_permissions /tmp/clean_overlay || error "$(hui Ib_OverlayPerms)"
ib_phase_finish

# --- 6. ЗАПУСК СБОРКИ (С ПОВТОРОМ) ---
ib_phase_start 'make image'
log "$(hui Ib_StartMake "$TARGET_PROFILE")"
touch .config
sed -i '/^CONFIG_SIGNATURE_CHECK=/d;/^# CONFIG_SIGNATURE_CHECK is not set/d' .config
if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
    echo 'CONFIG_SIGNATURE_CHECK=y' >> .config
else
    # Preserve legacy support for local unsigned APKs unless a profile opts into verification.
    echo '# CONFIG_SIGNATURE_CHECK is not set' >> .config
fi

# Используем очищенный overlay (/tmp/clean_overlay), а не исходный
MAKE_ARGS=(
    "PROFILE=$TARGET_PROFILE"
    "FILES=/tmp/clean_overlay"
    "PACKAGES=$PKGS"
)
[ "$VERIFY_APK_SIGNATURES" = "1" ] && MAKE_ARGS+=("CONFIG_SIGNATURE_CHECK=y") || MAKE_ARGS+=("CONFIG_SIGNATURE_CHECK=")
[ -n "$EXTRA_IMAGE_NAME" ] && MAKE_ARGS+=("EXTRA_IMAGE_NAME=$EXTRA_IMAGE_NAME")
[ -n "$DISABLED_SERVICES" ] && MAKE_ARGS+=("DISABLED_SERVICES=$DISABLED_SERVICES")

SUCCESS=0
MAKE_LOG=$(mktemp /tmp/routerfw-make-image.XXXXXX) || error "$(hui Ib_TempLog)"
set -o pipefail # Keep make's status while tee preserves live output and the failure log.
for i in {1..2}; do
    log "$(hui Ib_Attempt "$i")"
    : > "$MAKE_LOG"
    set +e
    make image "${MAKE_ARGS[@]}" 2>&1 | tee "$MAKE_LOG" | sed -u "s|WARNING: opening .*/packages\.adb: No such file or directory|$(printf '%b' "$GREEN")[INFO]$(printf '%b' "$NC") $(hui Ib_LocalIndex)|"
    MAKE_STATUS=${PIPESTATUS[0]}
    set -e
    if [ "$MAKE_STATUS" -eq 0 ]; then
        SUCCESS=1
        break
    else 
        warn "$(hui Ib_MakeExit "$MAKE_STATUS")"
        # После последней попытки не обещаем ещё одну и не задерживаем отказ.
        [ "$i" -eq 1 ] || break
        warn "$(hui Ib_MakeRetry)"
        # Some official release package indexes remain available on the
        # OpenWrt archive when downloads.openwrt.org is temporarily unhealthy.
        # Retry only this known package-index transport failure, and only for
        # official OpenWrt repositories; custom repositories stay untouched.
        if [ -f repositories.conf ] \
            && grep -Eq '(Failed to download the package list from |opkg_download: Failed to download )https?://downloads\.openwrt\.org/' "$MAKE_LOG" \
            && grep -Eq '^[[:space:]]*src/gz[[:space:]]+[^[:space:]]+[[:space:]]+https?://downloads\.openwrt\.org/' repositories.conf; then
            awk '
                FNR == NR {
                    # Строки Downloading об успешных индексах не являются ошибками.
                    if (!sub(/^.*(Failed to download the package list from |opkg_download: Failed to download )/, "")) next
                    if (match($0, /^https?:\/\/downloads\.openwrt\.org\/[^[:space:],]+/)) {
                        url = substr($0, RSTART, RLENGTH)
                        sub(/[.,;]+$/, "", url)
                        failed[url] = 1
                    }
                    next
                }
                $1 == "src/gz" &&
                $3 ~ /^https?:\/\/downloads\.openwrt\.org\/releases\/[0-9]+\.[0-9]+\.[0-9]+\/(targets|packages)\// {
                    url = $3
                    sub(/\/$/, "", url)
                    if (failed[url "/Packages.gz"] || failed[url "/Packages"]) {
                        match($0, /^[[:space:]]*src\/gz[[:space:]]+[^[:space:]]+[[:space:]]+/)
                        prefix = substr($0, 1, RLENGTH)
                        rest = substr($0, RLENGTH + 1)
                        sub(/^https?:\/\/downloads\.openwrt\.org\//, "https://archive.openwrt.org/", rest)
                        $0 = prefix rest
                    }
                }
                { print }
            ' "$MAKE_LOG" repositories.conf > repositories.conf.routerfw-retry
            if ! cmp -s repositories.conf repositories.conf.routerfw-retry; then
                mv -- repositories.conf.routerfw-retry repositories.conf
                log "$(hui Ib_FeedsRetry)"
            else
                rm -f -- repositories.conf.routerfw-retry
            fi
        fi
        sleep 5
    fi
done
set +o pipefail
rm -f -- "$MAKE_LOG"

if [ "$SUCCESS" -eq 0 ]; then
    printf '%b[FATAL] %s%b\n' "$RED" "$(hui Ib_Failed)" "$NC" >&2
    exit 1
fi
if [ "${#LOCKED_APK_EVIDENCE[@]}" -gt 0 ]; then
    mapfile -t locked_databases < <(find build_dir -type f -path '*/lib/apk/db/installed' ! -path '*/root.orig-*/*')
    [ "${#locked_databases[@]}" -eq 1 ] || error "$(hui Ib_ApkDb)"
    python3 -c '
import base64, re, subprocess, sys
from pathlib import Path

duplicate_index, duplicate_installed, mismatch, root, database, *indexes = sys.argv[1:]
specs = set((Path(root) / "PACKAGES").read_text(encoding="ascii").splitlines())
expected = {}
for index in indexes:
    listing = subprocess.check_output(["staging_dir/host/bin/apk", "adbdump", index], text=True)
    for name, version, digest in re.findall(
            r"(?m)^  - name: (\S+)\n    version: (\S+)\n    hashes: ([0-9a-f]{64})$", listing):
        spec = f"{name}={version}"
        if spec in specs:
            if spec in expected:
                sys.exit(duplicate_index.replace("@1@", spec))
            # APK stores the first 20 digest bytes in its text installed database.
            expected[spec] = "Q1" + base64.b64encode(bytes.fromhex(digest)[:20]).decode("ascii")
installed = {}
for record in Path(database).read_text(encoding="utf-8").split("\n\n"):
    fields = dict(line.split(":", 1) for line in record.splitlines() if len(line) > 2 and line[1] == ":")
    spec = "{}={}".format(fields.get("P"), fields.get("V"))
    if spec in specs:
        if spec in installed:
            sys.exit(duplicate_installed.replace("@1@", spec))
        installed[spec] = fields.get("C")
if set(expected) != specs or installed != expected:
    sys.exit(mismatch)
' "$(hui Ib_DuplicateIndex)" "$(hui Ib_DuplicateInstalled)" "$(hui Ib_IdentityMismatch)" \
      "$LOCKED_APK_ROOT" "${locked_databases[0]}" "${LOCKED_APK_INDEXES[@]}" ||
        error "$(hui Ib_LockedIdentity)"
    printf '[LOCKED APK INPUT] %s\n' "${LOCKED_APK_EVIDENCE[@]}"
fi
ib_phase_finish

# --- 7. СОХРАНЕНИЕ РЕЗУЛЬТАТОВ ---
ib_phase_start 'artifact export and snapshot'
log "$(hui Ib_SaveArtifacts)"
TARGET_DIR="$OUTPUT_BASE/$TIMESTAMP"
mkdir -p "$OUTPUT_BASE"
ib_export_artifacts bin/targets "$TARGET_DIR" "$BUILD_CAPTURE" \
    /tmp/clean_overlay /overlay_files/hooks.sh "$CACHE_FILE" "$IMAGEBUILDER_URL"
ib_phase_finish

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

# Список: папка (метка времени подсвечена) + имена файлов с размерами
base_win="${REL_PATH//\//\\}"
echo ""
printf '%b  firmware_output\\%s\\%b\\\n' "${CYAN}[$(hui Ib_FolderName)]${NC}" "${base_win}" "${CYAN}${TIMESTAMP}${NC}"
printf '%b\n' "${CYAN}[$(hui Ib_FilesName)]${NC}"
for f in "$TARGET_DIR"/*; do
    [ -e "$f" ] || continue
    name=$(basename "$f")
    bytes=$(stat -c%s "$f" 2>/dev/null); bytes=${bytes:-0}
    mb=$(awk "BEGIN {printf \"%.1f\", $bytes/1048576}")
    if [ "$bytes" -ge 31457280 ]; then col="$RED"      # >= 30 MB
    elif [ "$bytes" -ge 10485760 ]; then col="$YELLOW" # >= 10 MB
    else col="$GREEN"; fi
    printf '%s  %b\n' "$name" "${col}[${mb} MB]${NC}"
done

ELAPSED=$(($(date +%s) - START_TIME))
END_TIME_MS=$(ib_now_ms)
printf '[TIME] %s ms | IB build total\n' "$((END_TIME_MS - BUILD_START_MS))"
ib_print_slowest_phases
IB_PROFILE_SUMMARY_DONE=1
echo -e "\n============================================================"
printf '=== %s\n' "$(hui Ib_Completed "$ELAPSED")"
printf '=== %s\n' "$(hui Ib_Artifacts "firmware_output/$REL_PATH/$TIMESTAMP")"
echo -e "============================================================\n"
# checksum:MD5=88012962138368c576a6d3c815d99fcc