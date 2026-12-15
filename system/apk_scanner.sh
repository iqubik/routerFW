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

if [[ -z "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
    hui_ui_frame "$T_SCAN_TITLE v$SCRIPT_VERSION" "$scan_lang"
    arch_tone=92; arch_display="$TARGET_ARCH"
    if [[ -z "$TARGET_ARCH" ]]; then arch_tone=93; arch_display=$(hui Scan_Undefined); fi
    hui_ui_field "$(hui Scan_Profile)" "${PROFILE_ID:-$(hui Helper_Global)}"
    hui_ui_field "$(hui Scan_Architecture)" "$arch_display" "$arch_tone"
    hui_ui_field "$(hui Scan_Source)" "$APK_DIR"
    hui_ui_rule
fi

# --- ПРОВЕРКА ---
FOUND=0
SCANNED=0
RENAMED=0
WARNINGS=0
APK_FILES=()
scan_pending_reason=
finish_scan() {
    local file
    if [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
        for file in "${APK_FILES[@]:SCANNED}"; do
            hui_package_result Result_Pending "${file##*/}" "${scan_pending_reason:-$(hui Result_Interrupted)}"
        done
    fi
    hui_package_stats "$FOUND" "$SCANNED" 0 "$WARNINGS" || :
}
trap finish_scan EXIT
if [ ! -d "$APK_DIR" ]; then
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || echo -e "${C_YEL}[!] $(hui Scan_MissingPath "$APK_DIR")${C_RST}"
    exit 0
fi

shopt -s nullglob
APK_FILES=("$APK_DIR"/*.apk)
shopt -u nullglob
FOUND=${#APK_FILES[@]}

if [ "$FOUND" -eq 0 ]; then
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || echo -e "${C_GRN}[+] $T_NO_FILES${C_RST}"
    exit 0
fi

if [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
    printf '\n'
    hui_ui_field "$(hui Scan_Profile)" "$PROFILE_ID"
fi

CONTAINER_RUNTIME_BIN="$(resolve_container_runtime)" || {
    scan_pending_reason=$(hui Scan_Runtime)
    echo "[ERR] $scan_pending_reason"
    exit 1
}
CONTAINER_RUNTIME_NAME="$(basename "$CONTAINER_RUNTIME_BIN")"

echo -e "${C_CYAN}[*] $T_SCANNING $APK_DIR ($(hui Scan_Files "${#APK_FILES[@]}"))${C_RST}"
echo ""

for APK_PATH in "${APK_FILES[@]}"; do
    APK_NAME=${APK_PATH##*/}
    scan_reason=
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
    else
        # Только локальное чтение. stdin оставляем диалогу, stderr доступен
        # для диагностики, а при ненулевом коде не доверяем частичному выводу.
        ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm --network none -v "$MOUNT_ARG" alpine:latest apk adbdump "/data/$APK_FILE" </dev/null) || dump_rc=$?
    fi

    if [ -z "$ADBDUMP_OUT" ] || (( dump_rc != 0 )); then
        log_error "$T_PARSE_FAIL: $APK_NAME"
        if ((dump_rc != 0)); then
            hui_package_result Result_Error "$APK_NAME" "$T_PARSE_FAIL (exit $dump_rc)"
        else
            hui_package_result Result_Error "$APK_NAME" "$T_PARSE_FAIL"
        fi
        ((WARNINGS++))
        echo ""
        ((SCANNED++))
        continue
    fi

    PKG_NAME=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  name:" | sed -E 's/^  name:[[:space:]]*//; s/[[:space:]]+$//')
    PKG_VERSION=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  version:" | sed -E 's/^  version:[[:space:]]*//; s/[[:space:]]+$//')
    PKG_ARCH=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  arch:" | sed -E 's/^  arch:[[:space:]]*//; s/[[:space:]]+$//')

    if [ -z "$PKG_NAME" ] || [ -z "$PKG_VERSION" ]; then
        log_error "$T_PARSE_FAIL: $APK_NAME ($(hui Scan_Empty))"
        hui_package_result Result_Error "$APK_NAME" "$(hui Scan_Empty)"
        ((WARNINGS++))
        echo ""
        ((SCANNED++))
        continue
    fi

    if (( CHECK_ONLY )) && [ -z "$PKG_ARCH" ]; then
        log_error "$T_PARSE_FAIL: $APK_NAME ($(hui Scan_Architecture) $(hui Scan_Undefined))"
        hui_package_result Result_Error "$APK_NAME" "$(hui Scan_IncompleteMetadata)"
        ((WARNINGS++))
        ((SCANNED++))
        echo ""
        continue
    fi

    # --- 2. Проверка имени файла ---
    # Имя и версия могут содержать дефисы. Составляем имя из метаданных,
    # не угадывая границу между ними ни в меню, ни в пакетной проверке.
    CORRECT_NAME="${PKG_NAME}-${PKG_VERSION}.apk"
    if [[ "$APK_NAME" != "$CORRECT_NAME" ]]; then
        echo -e "    ${C_YEL}--- $T_NAME_WARN ---${C_RST}"
        echo -e "${T_NAME_FILE} $APK_NAME"
        echo -e "${T_NAME_INTERNAL} ${PKG_NAME}-${PKG_VERSION}"

        CORRECT_PATH="$APK_DIR/$CORRECT_NAME"

        if (( CHECK_ONLY )); then
            scan_reason="$T_NAME_WARN: $CORRECT_NAME"
            ((WARNINGS++))
        else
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
            scan_reason="${scan_reason:+$scan_reason; }$T_ARCH_WARN ($PKG_ARCH → $TARGET_ARCH)"
            ((WARNINGS++))
        fi
    elif (( CHECK_ONLY )); then
        log_warn "$(hui Scan_ArchComparison "$(hui Scan_Unchecked)" "$PKG_ARCH" "$(hui Scan_Undefined)")"
        scan_reason="${scan_reason:+$scan_reason; }$(hui Scan_MissingTargetArch)"
        ((WARNINGS++))
    else
        log_info "$PKG_ARCH ($(hui Scan_Unchecked))"
    fi

    if [[ -n "$scan_reason" ]]; then
        hui_package_result Result_Warning "$APK_NAME" "$scan_reason"
    else
        hui_package_result Result_Checked "$APK_NAME"
    fi
    echo ""
    ((SCANNED++))
done

hui_ui_rule
printf "${T_DONE}\n" "$SCANNED" "$RENAMED" "$WARNINGS"
hui_ui_rule

# В пункте S пауза единая в меню, в том числе при отсутствии APK или ошибке запуска.
if (( ! CHECK_ONLY )) && [ -t 0 ] && [ "${ROUTERFW_APK_MENU_WAITS:-}" != 1 ]; then
    printf '\n %s ' "$(hui Scan_Enter)"
    read -r
fi

if [ "$WARNINGS" -gt 0 ]; then
    exit 1
fi
exit 0
# checksum:MD5=822e53af629e1d1c829f43595b2e9fef