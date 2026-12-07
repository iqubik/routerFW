#!/bin/bash
# file : system/apk_scanner.sh
# Скрипт сканирования и валидации APK-пакетов в custom_packages

SCRIPT_VERSION="1.0"

# --- ПАРАМЕТРЫ ---
PROFILE_ID="${1:-}"
TARGET_ARCH="${2:-}"

resolve_container_runtime() {
    local requested="${ROUTERFW_CONTAINER_RUNTIME:-auto}"
    local candidates=()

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
hui_init "$scan_lang"
IS_RU=false
[ "${scan_lang^^}" == "RU" ] && IS_RU=true

# Словарь
if [ "$IS_RU" = true ]; then
    T_SCAN_TITLE="APK СКАНЕР"
    T_SCANNING="Сканирую APK в..."
    T_NO_FILES="APK-файлы не найдены."
    T_HEADER="ПАКЕТ"
    T_PARSE_FAIL="Ошибка чтения метаданных"
    T_ARCH_UNIV="Универсальная"
    T_ARCH_MATCH="Совпадение"
    T_ARCH_WARN="⚠ НЕСОВПАДЕНИЕ АРХИТЕКТУРЫ"
    T_ARCH_WARN_DETAIL="Пакет имеет архитектуру, отличную от профиля"
    T_NAME_OK="Имя соответствует"
    T_NAME_WARN="⚠ НЕСООТВЕТСТВИЕ ИМЕНИ"
    T_NAME_FILE="  Имя файла   :"
    T_NAME_INTERNAL="  Внутреннее  :"
    T_RENAME_PROMPT="  Переименовать @1@ в @2@? Изменится только имя файла, содержимое и архитектура не изменятся. Enter: переименовать; N: пропустить"
    T_RENAMED="  ✓ Переименован в"
    T_SKIPPED="  Пропущено"
    T_DONE="ГОТОВО: проверено %d, переименовано %d, предупреждений %d"
else
    T_SCAN_TITLE="APK SCANNER"
    T_SCANNING="Scanning APKs in..."
    T_NO_FILES="No APK files found."
    T_HEADER="PACKAGE"
    T_PARSE_FAIL="Metadata parse failed"
    T_ARCH_UNIV="Universal"
    T_ARCH_MATCH="Match"
    T_ARCH_WARN="⚠ ARCHITECTURE MISMATCH"
    T_ARCH_WARN_DETAIL="Package architecture differs from profile target"
    T_NAME_OK="Name matches"
    T_NAME_WARN="⚠ NAME MISMATCH"
    T_NAME_FILE="  Filename   :"
    T_NAME_INTERNAL="  Internal   :"
    T_RENAME_PROMPT="  Rename @1@ to @2@? Only the filename changes; package bytes and architecture stay the same. Enter: rename; N: skip"
    T_RENAMED="  ✓ Renamed to"
    T_SKIPPED="  Skipped"
    T_DONE="DONE: %d scanned, %d renamed, %d warnings"
fi

T_SCAN_TITLE=$(hui Scan_Title "$T_SCAN_TITLE")
T_SCANNING=$(hui Scan_Scanning "$T_SCANNING")
T_NO_FILES=$(hui Scan_NoFiles "$T_NO_FILES")
T_HEADER=$(hui Scan_Header "$T_HEADER")
T_PARSE_FAIL=$(hui Scan_ParseFail "$T_PARSE_FAIL")
T_ARCH_UNIV=$(hui Scan_Universal "$T_ARCH_UNIV")
T_ARCH_MATCH=$(hui Scan_Match "$T_ARCH_MATCH")
T_ARCH_WARN=$(hui Scan_ArchWarn "$T_ARCH_WARN")
T_ARCH_WARN_DETAIL=$(hui Scan_ArchDetail "$T_ARCH_WARN_DETAIL")
T_NAME_OK=$(hui Scan_NameOk "$T_NAME_OK")
T_NAME_WARN=$(hui Scan_NameWarn "$T_NAME_WARN")
T_NAME_FILE=$(hui Scan_NameFile "$T_NAME_FILE")
T_NAME_INTERNAL=$(hui Scan_NameInternal "$T_NAME_INTERNAL")
T_RENAMED=$(hui Scan_Renamed "$T_RENAMED")
T_SKIPPED=$(hui Scan_Skipped "$T_SKIPPED")
T_DONE=$(hui Scan_DoneSh "$T_DONE")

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
echo -e " [$(hui Helper_Target TARGET)]  ${C_GRY}$(hui Scan_Profile "Profile:") ${C_WHT}${PROFILE_ID:-GLOBAL}${C_RST}"
echo -e "           ${C_GRY}$(hui Scan_Architecture "Arch   :") ${C_WHT}${TARGET_ARCH:-$(hui Scan_Undefined "NOT DEFINED")}${C_RST}"
echo -e " [$(hui Helper_Paths PATHS)]   ${C_GRY}$(hui Scan_Source "Source :") ${C_WHT}$APK_DIR${C_RST}"
echo -e "${C_CYAN}==========================================================${C_RST}"

# --- ПРОВЕРКА ---
if [ ! -d "$APK_DIR" ]; then
    echo -e "${C_YEL}[!] $(hui Scan_MissingPath "$APK_DIR not found." "$APK_DIR")${C_RST}"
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
    echo "[ERR] $(hui Scan_Runtime "Docker/Podman runtime is not available.")"
    exit 1
}
CONTAINER_RUNTIME_NAME="$(basename "$CONTAINER_RUNTIME_BIN")"

echo -e "${C_CYAN}[*] $T_SCANNING $APK_DIR ($(hui Scan_Files "${#APK_FILES[@]} files" "${#APK_FILES[@]}"))${C_RST}"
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
    ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm -v "$MOUNT_ARG" alpine:latest apk adbdump "/data/$APK_FILE" 2>/dev/null)

    if [ -z "$ADBDUMP_OUT" ]; then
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
        log_error "$T_PARSE_FAIL: $APK_NAME ($(hui Scan_Empty "empty name/version"))"
        ((WARNINGS++))
        echo ""
        ((SCANNED++))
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

    if [ "$NAME_MISMATCH" = true ]; then
        echo -e "    ${C_YEL}--- $T_NAME_WARN ---${C_RST}"
        echo -e "${T_NAME_FILE} $APK_NAME"
        echo -e "${T_NAME_INTERNAL} ${PKG_NAME}-${PKG_VERSION}"

        # Формируем корректное имя
        CORRECT_NAME="${PKG_NAME}-${PKG_VERSION}.apk"
        CORRECT_PATH="$APK_DIR/$CORRECT_NAME"

        if [ "$CORRECT_NAME" != "$APK_NAME" ]; then
            printf '%s: ' "$(hui_template Scan_RenamePrompt "$T_RENAME_PROMPT" "$APK_NAME" "$CORRECT_NAME")"
            read -r choice
            if [[ "$choice" =~ ^[Nn]$ ]]; then
                echo -e "    ${C_GRY}  $T_SKIPPED${C_RST}"
                ((WARNINGS++))
            else
                if mv "$APK_PATH" "$CORRECT_PATH"; then
                    echo -e "    ${C_GRN}${T_RENAMED} $CORRECT_NAME${C_RST}"
                    ((RENAMED++))
                else
                    log_error "$(hui Scan_RenameFail "Failed to rename") $APK_NAME"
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
            log_warn "$T_ARCH_WARN_DETAIL: $PKG_ARCH vs $TARGET_ARCH"
            ((WARNINGS++))
        fi
    else
        log_info "$PKG_ARCH ($(hui Scan_Unchecked "unchecked"))"
    fi

    echo ""
    ((SCANNED++))
done

echo -e "${C_CYAN}==========================================================${C_RST}"
printf "${T_DONE}\n" "$SCANNED" "$RENAMED" "$WARNINGS"
echo -e "${C_CYAN}==========================================================${C_RST}"

# Язык для паузы (передаётся от билдера)
if [ -t 0 ]; then
    close_prompt="Press Enter to close the scanner."
    if [ "$IS_RU" = true ]; then close_prompt="Нажмите Enter, чтобы закрыть сканер."; fi
    printf '\n %s ' "$(hui Scan_Enter "$close_prompt")"
    read -r
fi

if [ "$WARNINGS" -gt 0 ]; then
    exit 1
fi
exit 0
# checksum:MD5=6620271269c27b2e99acf1aee20d36f8