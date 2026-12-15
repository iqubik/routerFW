#!/bin/bash
# file : system/import_ipk.sh
SCRIPT_VERSION="3.0"
# Скрипт импорта IPK/APK (Синхронизирован с PS1 v3.0)

# --- ПАРАМЕТРЫ ---
PROFILE_ID=$1
TARGET_ARCH=$2

# --- ЦВЕТА ---
C_CYAN='\033[0;36m'
C_YEL='\033[1;33m'
C_RED='\033[0;31m'
C_GRN='\033[0;32m'
C_GRY='\033[0;90m'
C_WHT='\033[1;37m'
C_RST='\033[0m'

# shellcheck source=system/lang/helper.sh
source "${BASH_SOURCE[0]%/*}/lang/helper.sh"
imp_lang="${SYS_LANG:-}"
if [ -z "$imp_lang" ]; then
    case "${LANG:-}" in ru*) imp_lang=RU ;; *) imp_lang=EN ;; esac
fi
hui_init "$imp_lang" || exit 1

# --- ПРОВЕРКА ЗАВИСИМОСТЕЙ ---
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

for cmd in tar date mktemp mkdir cp mv stat cmp; do
    if ! command -v "$cmd" &> /dev/null; then
        echo -e "${C_RED}$(hui Imp_Dependency "$cmd")${C_RST}"
        exit 1
    fi
done

# --- ИНИЦИАЛИЗАЦИЯ ПУТЕЙ ---
if [ -n "$PROFILE_ID" ]; then
    IPK_DIR="custom_packages/$PROFILE_ID"
    OUT_DIR="src_packages/$PROFILE_ID"
else
    IPK_DIR="custom_packages"
    OUT_DIR="src_packages"
fi

TEMP_DIR=""
PUBLISHED=false

# Временная папка принадлежит только одному пакету этого запуска. До полной
# подготовки нового каталога пользовательский пакет остаётся на месте.
cleanup_import() {
    [ -n "$TEMP_DIR" ] || return 0
    if [ "$PUBLISHED" != true ] && [ -d "$TEMP_DIR/previous" ]; then
        # Не заменяем чужой каталог, появившийся во время публикации.
        if ! mv -nT -- "$TEMP_DIR/previous" "$TARGET_PKG_DIR" || [ -e "$TEMP_DIR/previous" ]; then
            printf '[ERR] %s\n' "$(hui Imp_Recovery "$TEMP_DIR/previous")" >&2
            TEMP_DIR=""
            return 1
        fi
    fi
    rm -rf -- "$TEMP_DIR" || return 1
    TEMP_DIR=""
}

import_error() {
    import_pending_reason=$(hui Imp_WriteFailed "$1")
    printf '[ERR] %s\n' "$import_pending_reason" >&2
    exit 1
}

finish_import() {
    local rc=$1
    cleanup_import || rc=1
    if [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
        local file reason="${import_pending_reason:-$(hui Result_Interrupted)}"
        for file in "${IPK_FILES[@]:IMPORTED_COUNT+SKIPPED_COUNT+INPUT_ERRORS}"; do
            hui_package_result Result_Pending "${file##*/}" "$reason"
            reason=$(hui Result_Interrupted)
        done
    fi
    hui_package_stats "$FOUND" "$IMPORTED_COUNT" "$SKIPPED_COUNT" "$INPUT_ERRORS" || :
    (( rc == $1 )) || exit "$rc"
}

trap 'finish_import "$?"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
OVERWRITE_ALL=false
IMPORTED_COUNT=0
FOUND=0
IPK_FILES=()
import_pending_reason=
SKIPPED_COUNT=0
# Ошибка входного IPK не мешает разобрать следующие архивы, но весь импорт
# обязан завершиться с ошибкой. Сбой публикации останавливает цикл сразу.
INPUT_ERRORS=0

if [[ -z "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
    hui_ui_frame "$(hui Imp_Title "$SCRIPT_VERSION" "$TARGET_ARCH")" "$imp_lang"
    PROFILE_DISP="${PROFILE_ID:-$(hui Helper_Global)}"
    arch_tone=92; arch_label="$TARGET_ARCH"
    if [[ -z "$TARGET_ARCH" ]]; then arch_tone=91; arch_label=$(hui Imp_Undefined); fi
    hui_ui_field "$(hui Imp_Profile)" "$PROFILE_DISP"
    hui_ui_field "$(hui Imp_Architecture)" "$arch_label" "$arch_tone"
    hui_ui_field "$(hui Imp_Source)" "$IPK_DIR"
    hui_ui_field "$(hui Imp_Output)" "$OUT_DIR"
    hui_ui_rule
fi

# --- ПРОВЕРКИ ОКРУЖЕНИЯ ---
if [ ! -d "$IPK_DIR" ]; then
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || echo -e "${C_YEL}[!] $(hui Imp_NoFolder "$IPK_DIR")${C_RST}"
    exit 0
fi

# Собираем список IPK и APK
shopt -s nullglob
IPK_FILES=("$IPK_DIR"/*.ipk "$IPK_DIR"/*.apk)
shopt -u nullglob
FOUND=${#IPK_FILES[@]}

if [ "$FOUND" -eq 0 ]; then
    [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]] || echo -e "${C_YEL}[!] $(hui Imp_NoFiles "$IPK_DIR")${C_RST}"
    exit 0
fi

if [[ -n "${ROUTERFW_PACKAGE_STATS:-}" ]]; then
    printf '\n'
    hui_ui_field "$(hui Imp_Profile)" "$PROFILE_ID"
fi

mkdir -p -- "$OUT_DIR" tmp || import_error "$OUT_DIR"
# mv между файловыми системами копирует файлы вместо переименования.
out_dev=$(stat -c %d -- "$OUT_DIR") || import_error "$OUT_DIR"
tmp_dev=$(stat -c %d -- tmp) || import_error tmp
[ "$out_dev" = "$tmp_dev" ] || import_error "$OUT_DIR"

for IPK_PATH in "${IPK_FILES[@]}"; do
    IPK_NAME=${IPK_PATH##*/}
    echo -e "${C_CYAN}[+] $(hui Imp_Processing "$IPK_NAME")${C_RST}"
    
    IS_APK=false
    [[ "$IPK_NAME" == *.apk ]] && IS_APK=true

    # 1. Подготовка темпа
    cleanup_import || exit 1
    PUBLISHED=false
    TEMP_DIR=$(mktemp -d 'tmp/routerfw-import.XXXXXXXX') || import_error tmp
    mkdir -- "$TEMP_DIR/unpack" "$TEMP_DIR/control_data" "$TEMP_DIR/ready" || import_error "$TEMP_DIR"

    PKG_NAME=""
    PKG_VERSION=""
    PKG_ARCH=""
    PKG_DEPS=""
    POSTINST_CONTENT=""
    PRERM_CONTENT=""

    if [ "$IS_APK" = true ]; then
        # 2a. Распаковка APK v3 через выбранный контейнерный runtime.
        if [ -z "$CONTAINER_RUNTIME_BIN" ]; then
            CONTAINER_RUNTIME_BIN="$(resolve_container_runtime)" || {
                import_pending_reason=$(hui Imp_Runtime)
                echo -e "${C_RED}$import_pending_reason${C_RST}"
                exit 1
            }
            CONTAINER_RUNTIME_NAME="$(basename "$CONTAINER_RUNTIME_BIN")"
        fi
        echo -e "    ${C_CYAN}[*] $(hui Imp_AdbDump "$CONTAINER_RUNTIME_BIN")${C_RST}"
        
        dump_rc=0
        if [[ "$CONTAINER_RUNTIME_NAME" == *.exe ]]; then
            # Docker/Podman из Windows не обязаны понимать WSL-путь /mnt/c.
            # Как в APK-сканере: передаём байты архива, а не каталог хоста.
            ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm -i --network none alpine:latest \
                sh -c 'cat > /tmp/routerfw-import.apk && exec apk adbdump /tmp/routerfw-import.apk' \
                < "$IPK_PATH" 2>"$TEMP_DIR/adbdump.err") || dump_rc=$?
        else
            APK_ABS_DIR=$(cd "$(dirname "$IPK_PATH")" && pwd) || import_error "$IPK_PATH"
            MOUNT_ARG="$APK_ABS_DIR:/data:ro"
            if [[ "$CONTAINER_RUNTIME_NAME" == podman* ]]; then
                MOUNT_ARG="$APK_ABS_DIR:/data:ro,z"
            fi
            ADBDUMP_OUT=$("$CONTAINER_RUNTIME_BIN" run --rm --network none -v "$MOUNT_ARG" \
                alpine:latest apk adbdump "/data/$IPK_NAME" </dev/null 2>"$TEMP_DIR/adbdump.err") || dump_rc=$?
        fi
        # Частичный вывод при ненулевом коде не является метаданными. Ошибка
        # одного APK не блокирует другие пакеты и не превращается в «нет подтверждения».
        if ((dump_rc != 0)) || [[ -z "$ADBDUMP_OUT" ]]; then
            reason=$(hui Scan_NoMetadataOutput)
            if ((dump_rc != 0)); then
                local_exit="exit=$dump_rc"
                reason=$(hui Imp_DockerError "$local_exit")
            fi
            printf '[ERR] %s: %s\n' "$IPK_NAME" "$reason" >&2
            if [[ -s "$TEMP_DIR/adbdump.err" ]]; then cat -- "$TEMP_DIR/adbdump.err" >&2; fi
            hui_package_result Result_Error "$IPK_NAME" "$reason"
            ((++INPUT_ERRORS))
            continue
        fi

        ADBDUMP_OUT=${ADBDUMP_OUT//$'\r\n'/$'\n'}
        ADBDUMP_OUT=${ADBDUMP_OUT%$'\r'}
        PKG_NAME=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  name:" | sed -E 's/^  name:[[:space:]]*//; s/[[:space:]]+$//')
        PKG_VERSION=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  version:" | sed -E 's/^  version:[[:space:]]*//; s/[[:space:]]+$//')
        PKG_ARCH=$(echo "$ADBDUMP_OUT" | grep -m 1 "^  arch:" | sed -E 's/^  arch:[[:space:]]*//; s/[[:space:]]+$//')
        if [[ -z "$PKG_NAME" || -z "$PKG_VERSION" ]]; then
            reason=$(hui Scan_IncompleteMetadata)
            printf '[ERR] %s: %s\n' "$IPK_NAME" "$reason" >&2
            hui_package_result Result_Error "$IPK_NAME" "$reason"
            ((++INPUT_ERRORS))
            continue
        fi

        # Парсинг зависимостей
        RAW_DEPS=$(echo "$ADBDUMP_OUT" | awk '
          /^  depends:/ {in_deps=1; next}
          in_deps {
            if (match($0, /^    - /)) { sub(/^    - /, ""); print }
            else if (match($0, /^  [a-z]/) || match($0, /^#/)) { in_deps=0 }
          }
        ')
        for dep in $RAW_DEPS; do
            if [[ "$dep" =~ ^(so|cmd|pc): ]]; then continue; fi
            [ -z "$dep" ] && continue
            [ -z "$PKG_DEPS" ] && PKG_DEPS="+$dep" || PKG_DEPS="$PKG_DEPS +$dep"
        done

        # Извлечение скриптов
        POSTINST_CONTENT=$(echo "$ADBDUMP_OUT" | awk '/^  post-install: \|/ {in_s=1; next} in_s {if (match($0, /^    /)) {sub(/^    /, ""); print} else if ($0 ~ /^[ \t]*$/) {print ""} else if (match($0, /^  [a-z]/)) {in_s=0}}')
        PRERM_CONTENT=$(echo "$ADBDUMP_OUT" | awk '/^  pre-deinstall: \|/ {in_s=1; next} in_s {if (match($0, /^    /)) {sub(/^    /, ""); print} else if ($0 ~ /^[ \t]*$/) {print ""} else if (match($0, /^  [a-z]/)) {in_s=0}}')

        echo -e "    ${C_GRN}[+] $(hui Imp_Metadata)${C_RST}"
    else
        # 2b. Распаковка IPK
        if ! tar -xf "$IPK_PATH" -C "$TEMP_DIR/unpack" 2>/dev/null; then
            printf '[ERR] %s\n' "$(hui Imp_BadData "$IPK_NAME")" >&2
            hui_package_result Result_Error "$IPK_NAME" "$(hui Imp_BadData "$IPK_NAME")"
            ((++INPUT_ERRORS))
            continue
        fi
        if [ ! -f "$TEMP_DIR/unpack/data.tar.gz" ]; then
            printf '[ERR] %s: %s\n' "$IPK_NAME" "$(hui Imp_NoData)" >&2
            hui_package_result Result_Error "$IPK_NAME" "$(hui Imp_NoData)"
            ((++INPUT_ERRORS))
            continue
        fi
        # Наличие data.tar.gz ещё не означает, что Makefile сможет его распаковать.
        if ! tar -tzf "$TEMP_DIR/unpack/data.tar.gz" >/dev/null 2>&1; then
            printf '[ERR] %s: %s\n' "$IPK_NAME" "$(hui Imp_BadData "$IPK_NAME")" >&2
            hui_package_result Result_Error "$IPK_NAME" "$(hui Imp_BadData "$IPK_NAME")"
            ((++INPUT_ERRORS))
            continue
        fi
        if [ -f "$TEMP_DIR/unpack/control.tar.gz" ]; then
            if ! tar -xf "$TEMP_DIR/unpack/control.tar.gz" -C "$TEMP_DIR/control_data"; then
                printf '[ERR] %s\n' "$(hui Imp_NoControl "$IPK_NAME")" >&2
                hui_package_result Result_Error "$IPK_NAME" "$(hui Imp_NoControl "$IPK_NAME")"
                ((++INPUT_ERRORS))
                continue
            fi
            CONTROL_FILE="$TEMP_DIR/control_data/control"
            if [ -f "$CONTROL_FILE" ]; then
                PKG_NAME=$(grep "^Package: " "$CONTROL_FILE" | sed 's/^Package: //' | tr -d '\r ')
                PKG_VERSION=$(grep "^Version: " "$CONTROL_FILE" | sed 's/^Version: //' | tr -d '\r ')
                PKG_ARCH=$(grep "^Architecture: " "$CONTROL_FILE" | sed 's/^Architecture: //' | tr -d '\r ')
                
                CLEAN_DEPS=$(grep "^Depends: " "$CONTROL_FILE" | sed 's/^Depends: //' | tr -d '\r' | sed 's/,/ /g' \
                    | sed 's/libnetfilter-queue1/libnetfilter-queue/g' \
                    | sed 's/libnfnetlink0/libnfnetlink/g' \
                    | sed 's/libopenssl1.1/libopenssl/g')
                
                for dep in $CLEAN_DEPS; do
                    [ -z "$dep" ] && continue
                    [ -z "$PKG_DEPS" ] && PKG_DEPS="+$dep" || PKG_DEPS="$PKG_DEPS +$dep"
                done
            fi
            [ -f "$TEMP_DIR/control_data/postinst" ] && POSTINST_CONTENT=$(cat "$TEMP_DIR/control_data/postinst")
            [ -f "$TEMP_DIR/control_data/postinst-pkg" ] && POSTINST_CONTENT="$POSTINST_CONTENT"$'\n'"$(cat "$TEMP_DIR/control_data/postinst-pkg")"
            [ -f "$TEMP_DIR/control_data/prerm" ] && PRERM_CONTENT=$(cat "$TEMP_DIR/control_data/prerm")
        fi
    fi

    # --- 4.5 СМАРТ-ФОЛЛБЕК ---
    if [ -z "$PKG_NAME" ]; then
        echo -e "    ${C_YEL}[!] $(hui Imp_Fallback)${C_RST}"
        if [[ "$IPK_NAME" =~ ^(.*)-v?([0-9].*)\.(apk|ipk)$ ]]; then
            PKG_NAME="${BASH_REMATCH[1]}"
            PKG_VERSION="${BASH_REMATCH[2]}"
        else
            PKG_NAME="${IPK_NAME%.*}"
            PKG_VERSION="binary"
        fi
        echo -e "    ${C_GRN}[+] $(hui Imp_Guessed "$PKG_NAME" "$PKG_VERSION")${C_RST}"
    fi
    [ -z "$PKG_VERSION" ] && PKG_VERSION="binary"

    # --- 4.7 НОРМАЛИЗАЦИЯ ВЕРСИИ И РЕЛИЗА ---
    # Отделяем только числовую ревизию в конце: 1.0-beta2-r3 даёт версию 1.0-beta2 и релиз 3.
    PKG_RELEASE="1"
    if [[ "$PKG_VERSION" =~ ^(.+)-r?([0-9]+)$ ]]; then
        PKG_VERSION="${BASH_REMATCH[1]}"
        PKG_RELEASE="${BASH_REMATCH[2]}"
    fi

    # --- 5. ВАЛИДАЦИЯ АРХИТЕКТУРЫ ---
    if [ -z "$PKG_ARCH" ]; then
        printf '    %s: ' "$(hui Imp_UnknownArchitecture)"
        if ! read -r confirm || [[ ! "$confirm" =~ ^[Yy]$ ]]; then
            hui_package_result Result_Skipped "$IPK_NAME" "$(hui Result_Declined)"
            ((++SKIPPED_COUNT))
            continue
        fi
    elif [ "$PKG_ARCH" == "all" ] || [ "$PKG_ARCH" == "noarch" ]; then
        echo -e "    $(hui Imp_Universal "$PKG_ARCH") - ${C_GRN}OK${C_RST}"
    elif [ -n "$TARGET_ARCH" ]; then
        if [ "$PKG_ARCH" == "$TARGET_ARCH" ]; then
            echo -e "    $(hui Imp_Match "$PKG_ARCH") - ${C_GRN}OK${C_RST}"
        else
            echo -e "    ${C_RED}----------------------------------------------------------"
            echo -e "    $(hui Imp_Mismatch)"
            echo -e "    $(hui Imp_Package "$PKG_ARCH")"
            echo -e "    $(hui Imp_ProfileArch "$TARGET_ARCH")"
            echo -e "    ----------------------------------------------------------${C_RST}"
            echo -e "    ${C_GRY}[SKIP] $(hui Imp_Brick "$PKG_NAME")${C_RST}"
            hui_package_result Result_Skipped "$IPK_NAME" "$(hui Imp_Mismatch) ($PKG_ARCH → $TARGET_ARCH)"
            ((++SKIPPED_COUNT))
            continue
        fi
    else
        echo -e "    $(hui Imp_Unchecked "$PKG_ARCH")${C_RST}"
        printf '    %s: ' "$(hui Imp_Continue)"
        if ! read -r confirm || [[ ! "$confirm" =~ ^[Yy]$ ]]; then
            hui_package_result Result_Skipped "$IPK_NAME" "$(hui Result_Declined)"
            ((++SKIPPED_COUNT))
            continue
        fi
    fi

    # --- 6. ОБРАБОТКА СКРИПТОВ ---
    POSTINST_BLOCK=""
    if [ "$IS_APK" = false ] && [ -n "$(echo "$POSTINST_CONTENT" | tr -d '[:space:]')" ]; then        
        CLEAN_POST=$(echo "$POSTINST_CONTENT" | sed '/^#!/d' | sed 's/\$/$$/g' | sed 's/default_postinst \$\$0 \$\$@/&\n\n/')
        read -r -d '' POSTINST_BLOCK << EOP
define Package/\$(PKG_NAME)/postinst
#!/bin/sh
$CLEAN_POST
endef
EOP
    elif [ "$IS_APK" = false ]; then
        read -r -d '' POSTINST_BLOCK << EOP
define Package/\$(PKG_NAME)/postinst
#!/bin/sh
:
endef
EOP
    fi

    PRERM_BLOCK=""
    if [ "$IS_APK" = false ] && [ -n "$(echo "$PRERM_CONTENT" | tr -d '[:space:]')" ]; then
        CLEAN_PRE=$(echo "$PRERM_CONTENT" | sed '/^#!/d' | sed 's/\$/$$/g')
        read -r -d '' PRERM_BLOCK << EOP
define Package/\$(PKG_NAME)/prerm
#!/bin/sh
$CLEAN_PRE
exit 0
endef
EOP
    fi

    # --- 7. ЛОГИКА ПЕРЕЗАПИСИ ---
    TARGET_PKG_DIR="$OUT_DIR/$PKG_NAME"
    [[ "$PKG_NAME" =~ ^[a-zA-Z0-9_+][a-zA-Z0-9._+-]*$ ]] || import_error "$PKG_NAME"
    replace_existing=false
    if [ -L "$TARGET_PKG_DIR" ]; then
        import_error "$TARGET_PKG_DIR"
    elif [ -d "$TARGET_PKG_DIR" ]; then
        if [ "$OVERWRITE_ALL" = false ]; then
            printf '    %s %s\n' "$(hui Imp_Exists "$PKG_NAME")" "$(hui Imp_ExplainOverwrite)"
            printf '    %b%s:%b ' "$C_CYAN" "$(hui Imp_OverwritePrompt)" "$C_RST"
            read -r choice
            case "$choice" in
                [Aa]) OVERWRITE_ALL=true ;;
                [Yy]) ;;
                *) echo "    $(hui Imp_Skipping)"
                   hui_package_result Result_Skipped "$IPK_NAME" "$(hui Result_Declined)"
                   ((++SKIPPED_COUNT))
                   continue ;;
            esac
        fi
        replace_existing=true
    fi

    # --- 8. ФИНАЛИЗАЦИЯ И УСТАНОВКА ---
    STAGE="$TEMP_DIR/ready"
    INSTALL_BLOCK=""
    if [ "$IS_APK" = true ]; then
        DATA_FILE=data.apk
        DATA_SOURCE="$IPK_PATH"
        read -r -d '' INSTALL_BLOCK << EOP
define Package/\$(PKG_NAME)/install
	\$(INSTALL_DIR) \$(1)/usr/lib/apk
	\$(INSTALL_BIN) \$(PKG_BUILD_DIR)/data.apk \$(1)/usr/lib/apk/\$(PKG_NAME).apk
endef
EOP
    else
        DATA_FILE=data.tar.gz
        DATA_SOURCE="$TEMP_DIR/unpack/data.tar.gz"
        read -r -d '' INSTALL_BLOCK << EOP
define Package/\$(PKG_NAME)/install
	mkdir -p \$(1)
	tar -xf \$(PKG_BUILD_DIR)/data.tar.gz -C \$(1)
	# Принудительная правка прав
	[ -d \$(1)/etc/init.d ] && chmod +x \$(1)/etc/init.d/* || true
	[ -d \$(1)/usr/bin ] && chmod +x \$(1)/usr/bin/* || true
	[ -d \$(1)/usr/sbin ] && chmod +x \$(1)/usr/sbin/* || true
	[ -d \$(1)/lib/upgrade/keep.d ] && chmod 644 \$(1)/lib/upgrade/keep.d/* || true
endef
EOP
    fi

    # --- 9. ГЕНЕРАЦИЯ MAKEFILE ---
    TIMESTAMP=$(date "+%Y-%m-%d %H:%M:%S")
    cp -- "$DATA_SOURCE" "$STAGE/$DATA_FILE" || import_error "$PKG_NAME"
    [ -s "$STAGE/$DATA_FILE" ] && cmp -s -- "$DATA_SOURCE" "$STAGE/$DATA_FILE" || import_error "$PKG_NAME"
    # Не добавляем в Makefile пустое присваивание DEPENDS для пакета без зависимостей.
    DEPENDS_LINE=""
    [ -n "$PKG_DEPS" ] && DEPENDS_LINE="  DEPENDS:=$PKG_DEPS"
    cat > "$STAGE/Makefile" <<EOF || import_error "$PKG_NAME"
# Generated by import_ipk.sh  v$SCRIPT_VERSION on $TIMESTAMP

include \$(TOPDIR)/rules.mk

PKG_NAME:=$PKG_NAME
PKG_VERSION:=$PKG_VERSION
PKG_RELEASE:=$PKG_RELEASE

include \$(INCLUDE_DIR)/package.mk

STRIP:=:
PATCHELF:=:

define Package/\$(PKG_NAME)
  SECTION:=utils
  CATEGORY:=Custom-Packages
  TITLE:=Binary wrapper for $PKG_NAME
$DEPENDS_LINE
endef

define Build/Prepare
	mkdir -p \$(PKG_BUILD_DIR)
	cp ./$DATA_FILE \$(PKG_BUILD_DIR)/
endef

define Build/Compile
	# Nothing to compile
endef

$INSTALL_BLOCK

$POSTINST_BLOCK

$PRERM_BLOCK

\$(eval \$(call BuildPackage,\$(PKG_NAME)))
EOF
    [ -s "$STAGE/Makefile" ] || import_error "$PKG_NAME"

    if [ "$replace_existing" = true ]; then
        mv -T -- "$TARGET_PKG_DIR" "$TEMP_DIR/previous" || import_error "$PKG_NAME"
    fi
    # GNU mv -n может вернуть 0, даже если отказался переместить каталог.
    mv -nT -- "$STAGE" "$TARGET_PKG_DIR" || import_error "$PKG_NAME"
    [ ! -e "$STAGE" ] || import_error "$PKG_NAME"
    PUBLISHED=true
    # Ошибка очистки не отменяет состоявшуюся публикацию пакета.
    ((++IMPORTED_COUNT))
    hui_package_result Result_Imported "$IPK_NAME"
    cleanup_import || exit 1
    echo -e "    ${C_GRN}[OK] $(hui Imp_Success)${C_RST}\n"
done

cleanup_import || exit 1
hui_ui_rule
echo -e "  $(hui Imp_Done "$IMPORTED_COUNT")"
[ -n "$PROFILE_ID" ] && echo -e "  $(hui Imp_Location "$OUT_DIR")"
hui_ui_rule

# Лаунчер сам держит итоговый экран; отдельный запуск ждёт Enter как раньше.
if [[ -t 0 && ${ROUTERFW_IMPORT_MENU_WAITS:-0} != 1 ]]; then
    printf '\n %s ' "$(hui Imp_Enter)"
    read -r || :
fi
(( INPUT_ERRORS == 0 )) || exit 1
exit 0
# checksum:MD5=5148b5fd23e3dd021b22976683f47dbd