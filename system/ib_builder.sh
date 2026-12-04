#!/bin/bash
# file: system/ib_builder.sh v2.0
set -e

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
    for line in Path(profile).read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r'^\s*(?:export\s+)?TARGET_PROFILE\s*=\s*["\']?([A-Za-z0-9._-]+)["\']?\s*(?:#.*)?$', line)
        if match:
            snapshot["target_profile"] = match.group(1)
            break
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

# Shared policy: never inherit permission bits from Windows/NTFS into rootfs.
[ -f /overlay_permissions.sh ] || error "Shared overlay permissions module not mounted."
# shellcheck source=system/overlay_permissions.sh
source /overlay_permissions.sh

# 1. Проверка профиля
[ -f "/profiles/$CONF_FILE" ] || error "Profile /profiles/$CONF_FILE not found!"

# === 0. ПОВЫШЕНИЕ СТАБИЛЬНОСТИ СЕТИ ===
echo -e "tries = 5\ntimeout = 20\nretry_connrefused = on\nwaitretry = 2" > ~/.wgetrc

# === 1. ПОДГОТОВКА КОНФИГУРАЦИИ ===
log "Normalizing config..."
cat "/profiles/$CONF_FILE" | sed '1s/^\xEF\xBB\xBF//' | tr -d '\r' > /tmp/clean_config.env
unset PKGS IMAGE_PKGS EXTRA_IMAGE_NAME IMAGE_EXTRA_NAME CUSTOM_KEYS CUSTOM_KEY_SHA256 CUSTOM_REPOS DISABLED_SERVICES ROOTFS_SIZE KERNEL_SIZE SRC_PACKAGES VERIFY_APK_SIGNATURES
source /tmp/clean_config.env

# Обратная совместимость: поддержка старых имён переменных в профилях
PKGS="${IMAGE_PKGS:-${PKGS:-}}"
EXTRA_IMAGE_NAME="${IMAGE_EXTRA_NAME:-$EXTRA_IMAGE_NAME}"

[ -z "$IMAGEBUILDER_URL" ] && error "IMAGEBUILDER_URL is empty! Config parse failed."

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
        echo "[ERROR] Invalid ROUTERFW_BUILD_RUN_ID" >&2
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
    printf '\n[PROFILE] Slowest IB phases:\n'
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
snapshot_runtime capture "/profiles/$CONF_FILE" "${CONF_FILE%.conf}" "$BUILD_CAPTURE" \
    "custom_files=/overlay_files" "custom_packages=/input_packages"

# --- 2. СКАЧИВАНИЕ SDK (БЕЗ ОЖИДАНИЯ, С ПЕРЕЗАПУСКОМ) ---
ib_phase_start 'SDK acquisition and verification'
if [[ "$IMAGEBUILDER_URL" =~ ^https?:// ]]; then
    # Сетевой URL: очищаем от ? (например ?download=), качаем в кэш
    CLEAN_URL=$(echo "$IMAGEBUILDER_URL" | sed 's/[?&].*//')
    ARCHIVE_NAME=$(basename "$CLEAN_URL")
    CACHE_FILE="/cache/$ARCHIVE_NAME"
    TEMP_CACHE_FILE="/cache/$ARCHIVE_NAME.tmp"
    if [ ! -f "$CACHE_FILE" ]; then
        log "SDK not found. Preparing fresh download..."
        [ -f "$TEMP_CACHE_FILE" ] && { log "Removing stale .tmp file..."; rm -f "$TEMP_CACHE_FILE"; }
        log "Downloading $ARCHIVE_NAME..."
        if ! wget --progress=dot:giga --tries=5 --timeout=20 --retry-connrefused \
            -O "$TEMP_CACHE_FILE" "$IMAGEBUILDER_URL"; then
            rm -f -- "$TEMP_CACHE_FILE"
            case "$CLEAN_URL" in
                https://downloads.openwrt.org/releases/*|http://downloads.openwrt.org/releases/*)
                    ARCHIVE_URL="${CLEAN_URL#http://downloads.openwrt.org}"
                    ARCHIVE_URL="${ARCHIVE_URL#https://downloads.openwrt.org}"
                    ARCHIVE_URL="https://archive.openwrt.org${ARCHIVE_URL}"
                    log "Official SDK endpoint failed; retrying the same release path on archive.openwrt.org."
                    wget --progress=dot:giga --tries=3 --timeout=30 --retry-connrefused \
                        -O "$TEMP_CACHE_FILE" "$ARCHIVE_URL" || error "SDK download failed from primary and official archive sources."
                    ;;
                *)
                    error "SDK download failed from the configured source."
                    ;;
            esac
        fi
        mv "$TEMP_CACHE_FILE" "$CACHE_FILE"
    else
        log "Using cached $ARCHIVE_NAME"
    fi
else
    # Локальный путь: firmware_output/... в контейнере = /output/...
    LOCAL_PATH_NORM=$(echo "$IMAGEBUILDER_URL" | tr '\\' '/')
    LOCAL_PATH="/output/${LOCAL_PATH_NORM#firmware_output/}"
    ARCHIVE_NAME=$(basename "$LOCAL_PATH")
    [ -f "$LOCAL_PATH" ] || error "Local imagebuilder file not found: $LOCAL_PATH"
    LOCAL_SHA256=$(sha256sum "$LOCAL_PATH" | awk '{print $1}')
    [ -n "$LOCAL_SHA256" ] || error "Failed to calculate SHA-256 for local imagebuilder: $LOCAL_PATH"
    CACHE_FILE="/cache/local-${LOCAL_SHA256}-${ARCHIVE_NAME}"
    if [ -f "$CACHE_FILE" ]; then
        log "Using cached local imagebuilder: $ARCHIVE_NAME [$LOCAL_SHA256]"
    else
        log "Caching local imagebuilder: $LOCAL_PATH [$LOCAL_SHA256]"
        cp "$LOCAL_PATH" "$CACHE_FILE"
    fi
fi

if [ -n "${IMAGEBUILDER_SHA256:-}" ]; then
    [[ "$IMAGEBUILDER_SHA256" =~ ^[0-9a-fA-F]{64}$ ]] || error "IMAGEBUILDER_SHA256 must be a 64-character SHA256."
    ACTUAL_IMAGEBUILDER_SHA256=$(sha256sum "$CACHE_FILE" | awk '{print $1}')
    [ "${ACTUAL_IMAGEBUILDER_SHA256,,}" = "${IMAGEBUILDER_SHA256,,}" ] || error "Image Builder SHA256 does not match the pinned profile value."
    log "Image Builder archive SHA256 matches the pinned value."
fi
ib_phase_finish

# Compose recreates containers, but failed/interrupted local runs can still leave
# mutated ImageBuilder state. Always unpack into a clean workspace.
ib_phase_start 'workspace reset, SDK extraction and compatibility'
find . -mindepth 1 -maxdepth 1 ! -name 'dl' -exec rm -rf {} +

# Распаковка
log "Extracting SDK..."
# Проверяем расширение по имени файла, а не по ссылке
if [[ "$ARCHIVE_NAME" == *".zst" ]]; then
    # Убираем подавление ошибок! Если архив битый - надо падать.
    tar -I zstd -xf "$CACHE_FILE" --strip-components=1 || error "Failed to extract ZST archive"
else
    tar -xJf "$CACHE_FILE" --strip-components=1 || error "Failed to extract XZ archive"
fi

# Проверка, что распаковка прошла успешно (поддержка opkg и apk)
[ -f "repositories.conf" ] || [ -f "repositories" ] || [ -f "Makefile" ] || error "Extraction failed: Build root not found!"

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
        error "ImageBuilder host tools require GLIBC_$REQUIRED_GLIBC, but this container provides GLIBC_$CURRENT_GLIBC. Rebuild/update the modern Image Builder container on Ubuntu 24.04 or newer."
    fi
    log "GLIBC compatibility check passed: container=$CURRENT_GLIBC, required=$REQUIRED_GLIBC"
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
        log "Generating missing APK repositories file from ImageBuilder metadata..."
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
        warn "APK repositories file is missing and metadata is incomplete; package resolution may fail."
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

# --- 3. ПОДГОТОВКА ОКРУЖЕНИЯ ---
if [ -f /openssl.cnf ]; then
    log "Applying OpenSSL Fix..."
    mkdir -p /builder/shared-workdir/build/staging_dir/host/etc/ssl
    cp /openssl.cnf /builder/shared-workdir/build/staging_dir/host/etc/ssl/openssl.cnf 2>/dev/null || true
fi

if [ -d /input_packages ]; then
    log "Processing input packages..."
    # КРИТИЧНО: Гарантируем наличие папки перед копированием
    mkdir -p packages/
    HAS_CUSTOM_IPK=0

    # Копируем IPK (старый формат)
    if ls /input_packages/*.ipk 1>/dev/null 2>&1; then
        cp /input_packages/*.ipk packages/
        HAS_CUSTOM_IPK=1
        rm -f packages/Packages packages/Packages.gz packages/Packages.manifest packages/Packages.sig 2>/dev/null || true
    fi

    # Local IPK feeds are unsigned. Keep signature checks for normal builds,
    # but allow explicitly supplied local packages to be indexed and installed.
    if [ "$HAS_CUSTOM_IPK" -eq 1 ] && [ -f "repositories.conf" ]; then
        sed -i '/^option[[:space:]]\+check_signature/d' repositories.conf
    fi

    # Обработка APK (новый формат)
    if ls /input_packages/*.apk 1>/dev/null 2>&1; then
        apk_count=$(ls /input_packages/*.apk 2>/dev/null | wc -l)
        log "Found $apk_count APK file(s). Copying to packages/..."
        cp /input_packages/*.apk packages/ 2>/dev/null || true

        # Удаляем старый индекс, чтобы исключить stale-состояние
        rm -f packages/packages.adb

        # Валидация APK (проверяем уже скопированные файлы)
        valid_apk=0
        for apk_file in packages/*.apk; do
            [ -e "$apk_file" ] || continue
            apk_name=$(basename "$apk_file")

            if [ ! -s "$apk_file" ]; then
                warn "Empty APK file: $apk_name (removed from build)"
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
                log "Validating APK metadata via $APK_BIN..."
                for apk_file in packages/*.apk; do
                    [ -e "$apk_file" ] || continue
                    if ! "$APK_BIN" adbdump "$apk_file" >/dev/null 2>&1; then
                        error "APK metadata parse failed: $(basename "$apk_file"). Incompatible/corrupted APK."
                    fi
                done
            else
                warn "apk binary not found before make image; metadata validation skipped."
            fi
        else
            warn "No valid APK files left after validation."
        fi
    fi
fi
export SOURCE_DATE_EPOCH=$(date +%s)

# === ИЗМЕНЕНИЕ РАЗМЕРА РАЗДЕЛОВ ===
if [ -n "$ROOTFS_SIZE" ]; then
    log "Setting RootFS size to $ROOTFS_SIZE MB..."
    touch .config
    sed -i '/CONFIG_TARGET_ROOTFS_PARTSIZE/d' .config
    echo "CONFIG_TARGET_ROOTFS_PARTSIZE=$ROOTFS_SIZE" >> .config
fi

if [ -n "$KERNEL_SIZE" ]; then
    log "Setting Kernel size to $KERNEL_SIZE MB..."
    touch .config
    sed -i '/CONFIG_TARGET_KERNEL_PARTSIZE/d' .config
    echo "CONFIG_TARGET_KERNEL_PARTSIZE=$KERNEL_SIZE" >> .config
fi

# --- 4. ЗАГРУЗКА КЛЮЧЕЙ И РЕПОЗИТОРИЕВ ---
if [ -n "$CUSTOM_KEYS" ]; then
    log "Downloading custom keys..."
    for key_url in $CUSTOM_KEYS; do
        if ! wget -q --tries=5 --timeout=15 --retry-connrefused "$key_url" -P keys/; then
            [ "$VERIFY_APK_SIGNATURES" = "1" ] && error "Cannot download required APK signing key: $key_url"
            warn "Failed to download key: $key_url"
            continue
        fi
        key_filename=$(basename "$key_url")
        key_id=${key_filename%.*}
        if [ -f "keys/$key_filename" ] && [ "$key_filename" != "$key_id" ]; then cp "keys/$key_filename" "keys/$key_id"; fi
        if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
            # shortcut: signed acceptance profiles pin one key; use URL-to-digest mapping for key rotation.
            [[ "$CUSTOM_KEY_SHA256" =~ ^[0-9a-fA-F]{64}$ ]] || error "Signed APK mode requires one pinned CUSTOM_KEY_SHA256."
            actual_key_sha256=$(sha256sum "keys/$key_filename" | awk '{print $1}')
            [ "${actual_key_sha256,,}" = "${CUSTOM_KEY_SHA256,,}" ] || error "APK signing key SHA256 does not match its profile pin."
        fi
    done
fi

LOCKED_APK_ROOT=/routerfw-locked-apk-feed
LOCKED_APK_EVIDENCE=()
LOCKED_APK_SPECS=()
LOCKED_APK_INDEXES=()
if [ -d "$LOCKED_APK_ROOT" ]; then
    if [ "$VERIFY_APK_SIGNATURES" != "1" ] || [ ! -f repositories ] || [ ! -x staging_dir/host/bin/apk ]; then
        error "Locked external inputs require signed APK Image Builder."
    fi
    while IFS= read -r entry; do
        if [[ ! "$entry" =~ ^([0-9a-f]{64})[[:space:]][[:space:]](repo-[0-9]+/(packages\.adb|[A-Za-z0-9][A-Za-z0-9._+-]*\.apk))$ ]]; then
            error "Invalid locked APK input manifest."
        fi
        digest="${BASH_REMATCH[1]}"
        relative_input="${BASH_REMATCH[2]}"
        input="$LOCKED_APK_ROOT/$relative_input"
        actual=$(sha256sum -- "$input") || error "Missing locked APK input: $relative_input"
        [ "${actual%% *}" = "$digest" ] || error "Locked APK input SHA256 mismatch: $relative_input"
        LOCKED_APK_EVIDENCE+=("$entry")
        if [[ "$input" == */packages.adb ]]; then
            staging_dir/host/bin/apk --keys-dir "$(realpath keys)" verify "$input" ||
                error "Locked external APK index failed signature verification."
            printf '%s\n' "$input" >> repositories
            LOCKED_APK_INDEXES+=("$input")
        fi
    done < "$LOCKED_APK_ROOT/SHA256SUMS"
    mapfile -t LOCKED_APK_SPECS < "$LOCKED_APK_ROOT/PACKAGES"
    if [ "${#LOCKED_APK_SPECS[@]}" -eq 0 ] || [ "${#LOCKED_APK_INDEXES[@]}" -eq 0 ]; then
        error "No locked external APKs or indexes were supplied."
    fi
    for spec in "${LOCKED_APK_SPECS[@]}"; do
        [[ "$spec" =~ ^[A-Za-z0-9][A-Za-z0-9+_.-]*=[A-Za-z0-9][A-Za-z0-9+_.~:-]*$ ]] ||
            error "Invalid locked APK name/version."
    done
    # The signed index above is the only external feed in this build.
    CUSTOM_REPOS=
fi

if [ -n "$CUSTOM_REPOS" ]; then
    log "Adding custom repositories..."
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
    (umask 077; openssl ecparam -name prime256v1 -genkey -noout -out keys/local-private-key.pem) || error "Cannot create temporary local APK signing key."
    openssl ec -in keys/local-private-key.pem -pubout -out keys/local-public-key.pem || error "Cannot derive temporary local APK signing key."
    chmod 600 keys/local-private-key.pem
    chmod 644 keys/local-public-key.pem
fi

if [ -f "repositories" ] && [ -x "staging_dir/host/bin/apk" ]; then
    APK_ARCH="${REPO_ARCH:-$(config_value CONFIG_TARGET_ARCH_PACKAGES)}"
    if [ -n "$APK_ARCH" ]; then
        log "Checking APK package availability..."
        if [ -d "packages" ] && ls packages/*.apk 1>/dev/null 2>&1; then
            if [ ! -f "packages/packages.adb" ] || [ -n "$(find packages -maxdepth 1 -name '*.apk' -newer packages/packages.adb -print -quit 2>/dev/null)" ]; then
                if [ "$VERIFY_APK_SIGNATURES" = "1" ]; then
                    (cd packages && ../staging_dir/host/bin/apk mkndx --keys-dir ../keys --sign ../keys/local-private-key.pem --allow-untrusted --output packages.adb *.apk) >/dev/null 2>&1 || error "Cannot sign local APK package index."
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
                error "Requested APK packages are not available for $APK_ARCH: $MISSING_PKGS. Add compatible CUSTOM_REPOS/CUSTOM_KEYS or remove these packages from IMAGE_PKGS."
            fi
        else
            warn "APK availability preflight failed to initialize; continuing with make image."
        fi
    fi
fi

# === ПОДГОТОВКА OVERLAY ===
ib_phase_finish
ib_phase_start 'custom overlay preparation'
log "Preparing custom files..."
mkdir -p /tmp/clean_overlay || error "Cannot create overlay staging directory."
if [ -d /overlay_files ]; then
    cp -R -- /overlay_files/. /tmp/clean_overlay/ || error "Cannot stage custom overlay."
fi
rm -f -- /tmp/clean_overlay/hooks.sh /tmp/clean_overlay/README.md
routerfw_normalize_overlay_permissions /tmp/clean_overlay || error "Invalid custom overlay permissions."
ib_phase_finish

# --- 6. ЗАПУСК СБОРКИ (С ПОВТОРОМ) ---
ib_phase_start 'make image'
log "Starting make image for $TARGET_PROFILE..."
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
MAKE_LOG=$(mktemp /tmp/routerfw-make-image.XXXXXX) || error "Cannot create temporary make log."
set -o pipefail # Keep make's status while tee preserves live output and the failure log.
for i in {1..2}; do
    log "Attempt $i of 2..."
    : > "$MAKE_LOG"
    set +e
    make image "${MAKE_ARGS[@]}" 2>&1 | tee "$MAKE_LOG" | sed -u "s|WARNING: opening .*/packages\.adb: No such file or directory|$(printf '%b' "$GREEN")[INFO]$(printf '%b' "$NC") Generating local packages.adb index...|"
    MAKE_STATUS=${PIPESTATUS[0]}
    set -e
    if [ "$MAKE_STATUS" -eq 0 ]; then
        SUCCESS=1
        break
    else 
        warn "make image exited with status $MAKE_STATUS."
        warn "Build failed! Retrying in 5s..."
        # Some official release package indexes remain available on the
        # OpenWrt archive when downloads.openwrt.org is temporarily unhealthy.
        # Retry only this known package-index transport failure, and only for
        # official OpenWrt repositories; custom repositories stay untouched.
        if [ "$i" -eq 1 ] && [ -f repositories.conf ] \
            && grep -Eq '(Failed to download the package list from |opkg_download: Failed to download )https?://downloads\.openwrt\.org/' "$MAKE_LOG" \
            && grep -Eq '^[[:space:]]*src/gz[[:space:]]+[^[:space:]]+[[:space:]]+https?://downloads\.openwrt\.org/' repositories.conf; then
            awk '
                FNR == NR {
                    if (match($0, /https?:\/\/downloads\.openwrt\.org\/[^[:space:],]+/)) {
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
                log "Retrying failed official OpenWrt package feeds through archive.openwrt.org."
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
    printf '%b[FATAL] Build failed after 2 attempts.%b\n' "$RED" "$NC" >&2
    exit 1
fi
if [ "${#LOCKED_APK_EVIDENCE[@]}" -gt 0 ]; then
    mapfile -t locked_databases < <(find build_dir -type f -path '*/lib/apk/db/installed' ! -path '*/root.orig-*/*')
    [ "${#locked_databases[@]}" -eq 1 ] || error "Expected one Image Builder APK rootfs database."
    python3 -c '
import base64, re, subprocess, sys
from pathlib import Path

root, database, *indexes = sys.argv[1:]
specs = set((Path(root) / "PACKAGES").read_text(encoding="ascii").splitlines())
expected = {}
for index in indexes:
    listing = subprocess.check_output(["staging_dir/host/bin/apk", "adbdump", index], text=True)
    for name, version, digest in re.findall(
            r"(?m)^  - name: (\S+)\n    version: (\S+)\n    hashes: ([0-9a-f]{64})$", listing):
        spec = f"{name}={version}"
        if spec in specs:
            if spec in expected:
                sys.exit(f"Ambiguous package in signed indexes: {spec}")
            # APK stores the first 20 digest bytes in its text installed database.
            expected[spec] = "Q1" + base64.b64encode(bytes.fromhex(digest)[:20]).decode("ascii")
installed = {}
for record in Path(database).read_text(encoding="utf-8").split("\n\n"):
    fields = dict(line.split(":", 1) for line in record.splitlines() if len(line) > 2 and line[1] == ":")
    spec = "{}={}".format(fields.get("P"), fields.get("V"))
    if spec in specs:
        if spec in installed:
            sys.exit(f"Ambiguous package in installed database: {spec}")
        installed[spec] = fields.get("C")
if set(expected) != specs or installed != expected:
    sys.exit("Installed APK identities differ from the signed locked index.")
' "$LOCKED_APK_ROOT" "${locked_databases[0]}" "${LOCKED_APK_INDEXES[@]}" ||
        error "Locked APK installation identity does not match."
    printf '[LOCKED APK INPUT] %s\n' "${LOCKED_APK_EVIDENCE[@]}"
fi
ib_phase_finish

# --- 7. СОХРАНЕНИЕ РЕЗУЛЬТАТОВ ---
ib_phase_start 'artifact export and snapshot'
log "Saving artifacts..."
TARGET_DIR="$OUTPUT_BASE/$TIMESTAMP"
mkdir -p "$OUTPUT_BASE"
mkdir "$TARGET_DIR" || error "Artifact collection already exists or could not be created."
find bin/targets -type f -not -path "*/packages/*" -exec cp {} "$TARGET_DIR/" \;
cp -- .config "$TARGET_DIR/config.buildinfo" || error "Could not save effective Image Builder configuration."
snapshot_runtime finalize "$BUILD_CAPTURE" "$TARGET_DIR" imagebuilder "$TARGET_DIR/config.buildinfo" \
    /tmp/clean_overlay /overlay_files/hooks.sh 0 "$CACHE_FILE" "$IMAGEBUILDER_URL"
ib_phase_finish

# Метаданные ядра из profiles.json (версия и vermagic)
META_FILE="$TARGET_DIR/profiles.json"
if [ -f "$META_FILE" ]; then
    meta_line=$(tr -d '\n' < "$META_FILE")
    kernel_ver=$(echo "$meta_line" | sed -n 's/.*"linux_kernel":[^}]*"version":"\([^"]*\)".*/\1/p')
    kernel_vm=$(echo "$meta_line" | sed -n 's/.*"linux_kernel":[^}]*"vermagic":"\([^"]*\)".*/\1/p')
    if [ -n "$kernel_ver" ] || [ -n "$kernel_vm" ]; then
        echo ""
        printf '%b kernel %s  vermagic %s\n' "${CYAN}[LINUX KERNEL]${NC}" "${kernel_ver:-?}" "${kernel_vm:-?}"
    fi
fi

# Список: папка (метка времени подсвечена) + имена файлов с размерами
base_win="${REL_PATH//\//\\}"
echo ""
printf '%b  firmware_output\\%s\\%b\\\n' "${CYAN}[FIRMWARE FOLDER]${NC}" "${base_win}" "${CYAN}${TIMESTAMP}${NC}"
printf '%b\n' "${CYAN}[FILES]${NC}"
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
echo -e "=== Build completed in ${ELAPSED}s."
echo -e "=== Artifacts: firmware_output/$REL_PATH/$TIMESTAMP"
echo -e "============================================================\n"
# checksum:MD5=39f7970f33dd563059e5501ed5df43e3