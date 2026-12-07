#!/bin/bash
# file : system/apk_scanner.sh
# Скрипт сканирования и валидации APK-пакетов в custom_packages

SCRIPT_VERSION="1.0"

# --- ПАРАМЕТРЫ ---
PROFILE_ID="${1:-}"
TARGET_ARCH="${2:-}"
CHECK_ONLY=0
[[ "${3:-}" == --check-only ]] && CHECK_ONLY=1

resolve_container_runtime() {
    local requested="${ROUTERFW_CONTAINER_RUNTIME:-auto}"
    local candidates=()

    if (( CHECK_ONLY )) && [[ -n "$requested" && "$requested" != auto ]]; then
        # The launcher has already selected a client/endpoint. Do not silently
        # fall back to another engine if that exact client is unavailable.
        command -v "$requested" >/dev/null 2>&1 || return 1
        "$requested" info </dev/null >/dev/null || return 1
        printf '%s\n' "$requested"
        return 0
    fi

    case "$requested" in
        ""|auto)
            candidates=(docker podman docker.exe podman.exe)
            ;;
        podman)
            candidates=(podman podman.exe)
            ;;
        docker)
            candidates=(docker docker.exe)
            ;;
        *)
            candidates=("$requested")
            ;;
    esac

    local candidate
    for candidate in "${candidates[@]}"; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" info >/dev/null 2>&1; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done

    return 1
}

CONTAINER_RUNTIME_BIN=""
CONTAINER_RUNTIME_NAME=""

# --- ЦВЕТА ---
C_CYAN='\033[0;36m'
C_YEL='\033[1;33m'
C_RED='\033[0;31m'
C_GRN='\033[0;32m'
C_GRY='\033[0;90m'
C_WHT='\033[1;37m'
C_RST='\033[0m'

# --- ЯЗЫК (автоопределение) ---
# shellcheck source=system/lang/helper.sh
source "${BASH_SOURCE[0]%/*}/lang/helper.sh"
scan_lang="${APK_SCANNER_LANG:-${SYS_LANG:-EN}}"
hui_init "$scan_lang" || exit 1
T_SCAN_TITLE=$(hui Scan_Title)
T_SCANNING=$(hui Scan_Scanning)
T_NO_FILES=$(hui Scan_NoFiles)
T_HEADER=$(hui Scan_Header)
T_PARSE_FAIL=$(hui Scan_ParseFail)
T_ARCH_UNIV=$(hui Scan_Universal)
T_ARCH_MATCH=$(hui Scan_Match)
T_ARCH_WARN=$(hui Scan_ArchWarn)
T_ARCH_WARN_DETAIL=$(hui Scan_ArchDetail)
T_NAME_OK=$(hui Scan_NameOk)
T_NAME_WARN=$(hui Scan_NameWarn)
T_NAME_FILE=$(hui Scan_NameFile)
T_NAME_INTERNAL=$(hui Scan_NameInternal)
T_RENAMED=$(hui Scan_Renamed)
T_SKIPPED=$(hui Scan_Skipped)
T_DONE=$(hui Scan_DoneSh)

# --- ФУНКЦИИ ---
log_header() {
    echo -e "${C_CYAN}==========================================================${C_RST}"
    echo -e "  $T_SCAN_TITLE v$SCRIPT_VERSION"
    echo -e "${C_CYAN}==========================================================${C_RST}"
}

log_info() {
    echo -e "    ${C_GRY}[INFO]${C_RST} $1"
}

log_ok() {
    echo -e "    ${C_GRN}[OK]${C_RST} $1"
}

log_warn() {
    echo -e "    ${C_YEL}[WARN]${C_RST} $1"
}

log_error() {
    echo -e "    ${C_RED}[ERR]${C_RST} $1"
}

# --- ПУТИ ---
if [ -n "$PROFILE_ID" ]; then
    APK_DIR="custom_packages/$PROFILE_ID"
else
    APK_DIR="custom_packages"
fi

log_header
echo -e " [$(hui Helper_Target)]  ${C_GRY}$(hui Scan_Profile) ${C_WHT}${PROFILE_ID:-$(hui Helper_Global)}${C_RST}"
echo -e "           ${C_GRY}$(hui Scan_Architecture) ${C_WHT}${TARGET_ARCH:-$(hui Scan_Undefined)}${C_RST}"
echo -e " [$(hui Helper_Paths)]   ${C_GRY}$(hui Scan_Source) ${C_WHT}$APK_DIR${C_RST}"
echo -e "${C_CYAN}==========================================================${C_RST}"

# --- ПРОВЕРКА ---
if [ ! -d "$APK_DIR" ]; then
    echo -e "${C_YEL}[!] $(hui Scan_MissingPath "$APK_DIR")${C_RST}"
    exit 0
fi

shopt -s nullglob
APK_FILES=("$APK_DIR"/*.apk)
shopt -u nullglob

if [ ${#APK_FILES[@]} -eq 0 ]; then
    echo -e "${C_GRN}[+] $T_NO_FILES${C_RST}"
    exit 0
fi

CONTAINER_RUNTIME_BIN="$(resolve_container_runtime)" || {
    echo "[ERR] $(hui Scan_Runtime)"
    exit 1
}
CONTAINER_RUNTIME_NAME="$(basename "$CONTAINER_RUNTIME_BIN")"

echo -e "${C_CYAN}[*] $T_SCANNING $APK_DIR ($(hui Scan_Files "${#APK_FILES[@]}"))${C_RST}"
echo ""

SCANNED=0
RENAMED=0
WARNINGS=0

for APK_PATH in "${APK_FILES[@]}"; do
    APK_NAME=$(basename "$APK_PATH")
    echo -e "${C_CYAN}[${SCANNED}] ${APK_NAME}${C_RST}"

    # --- 1. Runtime adbdump ---
    APK_ABS_DIR=$(cd "$(dirname "$APK_PATH")" && pwd)
    APK_FILE=$(basename "$APK_PATH")

    MOUNT_ARG="$APK_ABS_DIR:/data:ro"
    if [[ "$CONTAINER_RUNTIME_NAME" == podman* ]]; then
        MOUNT_ARG="$APK_ABS_DIR:/data:ro,z"
    fi
    dump_rc=0
    if [[ "$CONTAINER_RUNTIME_NAME" == *.exe ]]; then
        # A Windows client does not resolve a WSL path like a Linux client.
        # Stream the actual archive; only the disposable container writes a copy.
        ADBDUMP_OUT=""
        if [[ -f "$APK_PATH" ]]; then
            ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm -i --network none alpine:latest \
                sh -c 'cat > /tmp/routerfw-scan.apk && exec apk adbdump /tmp/routerfw-scan.apk' < "$APK_PATH") || dump_rc=$?
        fi
    elif (( CHECK_ONLY )); then
        # adbdump reads only the mounted APK; do not allocate another network.
        # Keep runtime stderr visible, so engine failures are diagnosable.
        ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm --network none -v "$MOUNT_ARG" alpine:latest apk adbdump "/data/$APK_FILE" </dev/null) || dump_rc=$?
    else
        ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm -v "$MOUNT_ARG" alpine:latest apk adbdump "/data/$APK_FILE" 2>/dev/null)
    fi

    if [ -z "$ADBDUMP_OUT" ] || (( dump_rc != 0 )); then
        log_error "$T_PARSE_FAIL: $APK_NAME"
        ((WARNINGS++))
        echo ""
        ((SCANNED++))
        continue
    fi

    PKG_NAME=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  name: " | sed 's/.*name: //' | tr -d '\r')
    PKG_VERSION=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  version: " | sed 's/.*version: //' | tr -d '\r')
    PKG_ARCH=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  arch: " | sed 's/.*arch: //' | tr -d '\r')

    if [ -z "$PKG_NAME" ] || [ -z "$PKG_VERSION" ]; then
        log_error "$T_PARSE_FAIL: $APK_NAME ($(hui Scan_Empty))"
        ((WARNINGS++))
        echo ""
        ((SCANNED++))
        continue
    fi

    if (( CHECK_ONLY )) && [ -z "$PKG_ARCH" ]; then
        log_error "$T_PARSE_FAIL: $APK_NAME ($(hui Scan_Architecture) $(hui Scan_Undefined))"
        ((WARNINGS++))
        ((SCANNED++))
        echo ""
        continue
    fi

    # --- 2. Проверка имени файла ---
    # Ожидаемый формат: {name}-{version}.apk
    # Извлекаем версию из имени файла (всё после последнего '-')
    FILE_BASE="${APK_NAME%.apk}"

    # Пытаемся найти версию в имени файла
    EXPECTED_NAME=""
    EXPECTED_VER=""
    if [[ "$FILE_BASE" =~ ^(.*)-([0-9].*)$ ]]; then
        EXPECTED_NAME="${BASH_REMATCH[1]}"
        EXPECTED_VER="${BASH_REMATCH[2]}"
    else
        EXPECTED_NAME="$FILE_BASE"
        EXPECTED_VER=""
    fi

    # Сравниваем с метаданными
    NAME_MISMATCH=false
    if [ "$EXPECTED_NAME" != "$PKG_NAME" ]; then
        NAME_MISMATCH=true
    fi
    # Для версии сравниваем только если она есть в имени файла
    if [ -n "$EXPECTED_VER" ] && [ "$EXPECTED_VER" != "$PKG_VERSION" ]; then
        NAME_MISMATCH=true
    fi

    if (( CHECK_ONLY )); then
        # Check the literal canonical name. Parsing the suffix can misidentify
        # a hyphen in a package's version as part of the package name.
        if [[ "$APK_NAME" == "${PKG_NAME}-${PKG_VERSION}.apk" ]]; then
            NAME_MISMATCH=false
        else
            NAME_MISMATCH=true
        fi
    fi

    if [ "$NAME_MISMATCH" = true ]; then
        echo -e "    ${C_YEL}--- $T_NAME_WARN ---${C_RST}"
        echo -e "${T_NAME_FILE} $APK_NAME"
        echo -e "${T_NAME_INTERNAL} ${PKG_NAME}-${PKG_VERSION}"

        # Формируем корректное имя
        CORRECT_NAME="${PKG_NAME}-${PKG_VERSION}.apk"
        CORRECT_PATH="$APK_DIR/$CORRECT_NAME"

        if (( CHECK_ONLY )); then
            ((WARNINGS++))
        elif [ "$CORRECT_NAME" != "$APK_NAME" ]; then
            printf '%s: ' "$(hui Scan_RenamePrompt "$APK_NAME" "$CORRECT_NAME")"
            if ! read -r choice || [[ -n "$choice" && "${choice,,}" != y ]]; then
                echo -e "    ${C_GRY}  $T_SKIPPED${C_RST}"
                ((WARNINGS++))
            else
                if [[ -e "$CORRECT_PATH" || -L "$CORRECT_PATH" ]]; then
                    log_error "$(hui Scan_RenameOccupied "$CORRECT_NAME")"
                    ((WARNINGS++))
                elif mv -nT -- "$APK_PATH" "$CORRECT_PATH" && [ ! -e "$APK_PATH" ]; then
                    echo -e "    ${C_GRN}${T_RENAMED} $CORRECT_NAME${C_RST}"
                    ((RENAMED++))
                else
                    log_error "$(hui Scan_RenameFail) $APK_NAME"
                    ((WARNINGS++))
                fi
            fi
        fi
    else
        log_ok "$T_NAME_OK"
    fi

    # --- 3. Проверка архитектуры ---
    if [ "$PKG_ARCH" == "all" ] || [ "$PKG_ARCH" == "noarch" ]; then
        log_ok "$T_ARCH_UNIV ($PKG_ARCH)"
    elif [ -n "$TARGET_ARCH" ]; then
        if [ "$PKG_ARCH" == "$TARGET_ARCH" ]; then
            log_ok "$T_ARCH_MATCH ($PKG_ARCH)"
        else
            log_warn "$T_ARCH_WARN"
            log_warn "$(hui Scan_ArchComparison "$T_ARCH_WARN_DETAIL" "$PKG_ARCH" "$TARGET_ARCH")"
            ((WARNINGS++))
        fi
    elif (( CHECK_ONLY )); then
        log_warn "$(hui Scan_ArchComparison "$(hui Scan_Unchecked)" "$PKG_ARCH" "$(hui Scan_Undefined)")"
        ((WARNINGS++))
    else
        log_info "$PKG_ARCH ($(hui Scan_Unchecked))"
    fi

    echo ""
    ((SCANNED++))
done

echo -e "${C_CYAN}==========================================================${C_RST}"
printf "${T_DONE}\n" "$SCANNED" "$RENAMED" "$WARNINGS"
echo -e "${C_CYAN}==========================================================${C_RST}"

# Язык для паузы (передаётся от билдера)
if (( ! CHECK_ONLY )) && [ -t 0 ]; then
    printf '\n %s ' "$(hui Scan_Enter)"
    read -r
fi

if [ "$WARNINGS" -gt 0 ]; then
    exit 1
fi
exit 0
# checksum:MD5=6bd039f33ff306c527338ce436787e8a