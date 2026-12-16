#!/bin/bash
# file: _packer.sh
set -o pipefail

PACKER_VER="2.7MT"
# Multi-threaded Base64 Resource Storage (checksum). Версия: PACKER_VER
cd "$(dirname "$0")" || exit 1
# shellcheck source=system/lang/helper.sh
source system/lang/helper.sh || exit 1
release_lang="${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}"
release_lang="${release_lang%%[-_.@]*}"
case "${release_lang,,}" in en|ru|fa|zh) ;; *) release_lang=en ;; esac
hui_init "$release_lang" release || exit 1
hui_ui_frame "$(hui Packer_Title) (v$PACKER_VER Linux)" "$release_lang"
# Воркеры обновляют checksum на временных копиях, не изменяя исходники.
if [ -z "${ROUTERFW_TEST_MODE:-}" ]; then
    pack_reply=
    if ! read -r -p "$(hui Packer_Start) " pack_reply || [[ -n "$pack_reply" && "${pack_reply^^}" != Y ]]; then
        printf '%s\n' "$(hui Packer_Cancelled)"
        exit 0
    fi
fi

# Настройка цветов
C_LBL='\033[36m'
C_OK='\033[92m'
C_ERR='\033[91m'
C_RST='\033[0m'

# --- 1. Список файлов для упаковки ---
FILES=(
# --- Основные файлы ---
    ".dockerignore"
    "system/openssl.cnf"
    "system/docker-compose.yaml"
    "system/docker-compose-src.yaml"
    "system/podman-compose.yaml"
    "system/podman-compose-src.yaml"
    "system/ib_builder.sh"
    "system/ib_download.py"
    "system/src_builder.sh"
    "system/sb_download_cache.py"
    "system/src_workdir.py"
    "system/src_prebuilt.sh"
    "system/overlay_permissions.sh"
    "system/dockerfile"
    "system/dockerfile.legacy"
    "system/src.dockerfile"
    "system/src.dockerfile.legacy"
    "system/create_profile.sh"
    "system/import_ipk.sh"
    "system/apk_scanner.sh"
    "system/version.env"
    "system/update_install.sh"
    "system/update_managed.sh.txt"
    "system/update_baseline.sh.tsv"
    "system/check_update.sh"
    "system/lang/ru.env"
    "system/lang/en.env"
    "system/lang/fa.env"
    "system/lang/zh.env"
    "system/lang/helper.en.env"
    "system/lang/helper.ru.env"
    "system/lang/helper.fa.env"
    "system/lang/helper.zh.env"
    "system/lang/build.en.env"
    "system/lang/build.ru.env"
    "system/lang/build.fa.env"
    "system/lang/build.zh.env"
    "system/lang/release.en.env"
    "system/lang/release.ru.env"
    "system/lang/release.fa.env"
    "system/lang/release.zh.env"
    "system/lang/helper.sh"
    "scripts/show_pkgs.sh"
    "_Builder.sh"
# --- Документация ---
    "LICENSE"
    "LICENSE.en"
    "README.md"
    "README.en.md"
    "docs/01-introduction.md"
    "docs/01-introduction.en.md"
    "docs/02-digital-twin.md"
    "docs/02-digital-twin.en.md"
    "docs/03-source-build.md"
    "docs/03-source-build.en.md"
    "docs/04-adv-source-build.md"
    "docs/04-adv-source-build.en.md"
    "docs/05-patch-sys.md"
    "docs/05-patch-sys.en.md"
    "docs/06-rax3000m-emmc-flash.md"
    "docs/06-rax3000m-emmc-flash.en.md"
    "docs/07-troubleshooting-faq.md"
    "docs/07-troubleshooting-faq.en.md"
    "docs/08-ib-apk-import-embed.md"
    "docs/08-ib-apk-import-embed.en.md"
    "docs/09-file-permissions.md"
    "docs/09-file-permissions.en.md"
    "docs/ARCHITECTURE_ru.md"
    "docs/ARCHITECTURE_en.md"
    "docs/ARCHITECTURE_diagram_ru.md"
    "docs/ARCHITECTURE_diagram_en.md"
    "docs/map.md"
    "docs/map.en.md"
    "docs/audit.md"
    "docs/index.md"
    "docs/index.en.md"
    "README.fa.md"
    "README.zh.md"
    "docs/01-introduction.fa.md"
    "docs/01-introduction.zh.md"
    "docs/02-digital-twin.fa.md"
    "docs/02-digital-twin.zh.md"
    "docs/03-source-build.fa.md"
    "docs/03-source-build.zh.md"
    "docs/04-adv-source-build.fa.md"
    "docs/04-adv-source-build.zh.md"
    "docs/05-patch-sys.fa.md"
    "docs/05-patch-sys.zh.md"
    "docs/06-rax3000m-emmc-flash.fa.md"
    "docs/06-rax3000m-emmc-flash.zh.md"
    "docs/07-troubleshooting-faq.fa.md"
    "docs/07-troubleshooting-faq.zh.md"
    "docs/08-ib-apk-import-embed.fa.md"
    "docs/08-ib-apk-import-embed.zh.md"
    "docs/09-file-permissions.fa.md"
    "docs/09-file-permissions.zh.md"
    "docs/index.fa.md"
    "docs/index.zh.md"
    "docs/map.fa.md"
    "docs/map.zh.md"
    "docs/ARCHITECTURE_fa.md"
    "docs/ARCHITECTURE_zh.md"
    "docs/ARCHITECTURE_diagram_fa.md"
    "docs/ARCHITECTURE_diagram_zh.md"
    "docs/audit.fa.md"
    "docs/audit.zh.md"
# --- ЗАЩИЩЕННЫЕ ОБЪЕКТЫ ---
    "scripts/etc/uci-defaults/99-permissions.sh"
    "scripts/diag.sh"
    "scripts/hooks.sh"
    "scripts/upgrade.sh"
    "scripts/packager.sh"
    "profiles/giga_24104_immortal_full.conf"
    "profiles/netcore_n60_pro_25120_ow_full.conf"
    "profiles/tplink_841n_v9_190710_full.conf"
    "profiles/friendlyarm_nanopi_r3s_24105_ow_full.conf"
)

# Не трогаем опубликованные файлы до успешной сборки и архивации.
# Остановка при ошибке обязательна и для отдельных операций записи (cat, chmod).
set -e
if ! mkdir -p tmp || ! TEMP_DIR=$(mktemp -d ./tmp/routerfw-packer.XXXXXXXX); then
    echo -e "${C_ERR}[ERROR] $(hui Packer_TempFailed) tmp${C_RST}" >&2
    exit 1
fi
NEW_UNPACKER="$TEMP_DIR/_unpacker.sh"
cleanup() {
    [[ "${PACK_KEEP_STAGE:-0}" == 0 ]] || return 0
    rm -rf -- "$TEMP_DIR"
}
trap cleanup EXIT

# --- 2. Генерация шапки распаковщика ---
unpack_version=$(sed -n 's/^ROUTERFW_VERSION=//p' system/version.env | tr -d '\r')
[[ "$unpack_version" =~ ^[A-Za-z0-9._-]+$ ]] || exit 1
echo -e "[PACKER] $(hui Packer_Structure)"

{
    echo "#!/bin/bash"
    echo "# =========================================================
#  Unpacker (Smart Edition v${PACKER_VER} SH)
# ========================================================="
    echo ""
    printf 'unpack_version=%q\n' "$unpack_version"
    cat << 'EOF'
release_lang="${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}"
release_lang="${release_lang%%[-_.@]*}"
declare -A RF_RELEASE
case "${release_lang,,}" in
EOF
    for _lang in ru fa zh en; do
        if [ "$_lang" = en ]; then printf '* )\n'; else printf '%s )\n' "$_lang"; fi
        while IFS='=' read -r _key _value; do
            [[ "$_key" == Unpack_* ]] || continue
            printf 'RF_RELEASE[%s]=%q\n' "$_key" "$_value"
        done < "system/lang/release.$_lang.env"
        printf ';;\n'
    done
    cat << 'EOF'
esac
release_text() {
    local key="$1"
    shift
    printf '%s' "${RF_RELEASE[$key]}"
    if (( $# )); then printf ' %s' "$@"; fi
    printf '\n'
}
EOF
} > "$NEW_UNPACKER"
cat << 'EOF' >> "$NEW_UNPACKER"
set -e

unpack_self="$(cd -P -- "$(dirname -- "$0")" && pwd)/$(basename -- "$0")"
cd -P -- "$(dirname -- "$unpack_self")"

# При незавершённой транзакции сначала возвращаем согласованное состояние.
installed_version_file=system/version.env
update_mode=
repair_current=0
if [[ "${ROUTERFW_UPDATE_STAGE:-0}" == 1 ]]; then
    if [[ -e .routerfw-update/pending.json || -L .routerfw-update/pending.json ||
          -e "$installed_version_file" || -L "$installed_version_file" ||
          -e profiles/personal.flag || -L profiles/personal.flag || -e _Builder.sh || -L _Builder.sh ]]; then
        release_text Unpack_CleanFolder >&2
        exit 1
    fi
else
    if [[ -e .routerfw-update/pending.json || -L .routerfw-update/pending.json ]]; then
        update_mode=recover
    elif [[ ( -e _Builder.bat || -L _Builder.bat ) &&
            ! ( -f _Builder.sh && -f _packer.sh && -f _packer.bat ) ]]; then
        release_text Unpack_WrongPlatform >&2
        exit 1
    elif [[ -e "$installed_version_file" || -L "$installed_version_file" ]]; then
        if [[ -L "$installed_version_file" || ! -f "$installed_version_file" ]] ||
           ! installed_version=$(sed -n 's/^ROUTERFW_VERSION=//p' "$installed_version_file" | tr -d '\r') ||
           [[ ! "$installed_version" =~ ^[A-Za-z0-9._-]+$ ]]; then
            release_text Unpack_CleanFolder >&2
            exit 1
        fi
        [[ "$installed_version" == "$unpack_version" ]] || update_mode=apply
    elif [[ -e profiles/personal.flag || -L profiles/personal.flag || -e _Builder.sh || -L _Builder.sh ]]; then
        update_mode=apply
    fi
fi
if [[ -n "$update_mode" ]]; then
    # Сначала восстанавливаем проверенный payload в пустой временной папке.
    # До выбора обновлятора архив не пишет в существующую установку.
    tmp_root=$(cd -P -- "${TMPDIR:-/tmp}" && pwd)
    if [[ "$tmp_root/" == "$PWD/"* ]]; then release_text Unpack_CleanFolder >&2; exit 1; fi
    stage=$(mktemp -d -- "$tmp_root/routerfw-update.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    cp -- "$unpack_self" "$stage/_unpacker.sh"
    ROUTERFW_UPDATE_STAGE=1 ROUTERFW_REPAIR=0 bash "$stage/_unpacker.sh" >/dev/null
    if [[ ! -f "$stage/system/update_install.sh" ]]; then release_text Unpack_CleanFolder >&2; exit 1; fi
    update_status=0
    bash "$stage/system/update_install.sh" "$update_mode" "$PWD" || update_status=$?
    [[ "$update_mode" == apply && "$update_status" == 11 ]] || exit "$update_status"
    if [[ -e .routerfw-update/pending.json || -L .routerfw-update/pending.json ||
          -e "$installed_version_file" || -L "$installed_version_file" ]]; then
        release_text Unpack_CleanFolder >&2
        exit 1
    fi
    repair_current=1
fi

# До извлечения каталогов распаковщик не зависит от файлов проекта.
if [[ -t 1 && "${TERM:-dumb}" != dumb && -z "${NO_COLOR+x}" ]]; then
    printf '\033[90m┌──────────────────────────────────────────────────────────┐\033[0m\n'
    unpack_brand="${RF_RELEASE[Unpack_Brand]}"
    printf '\033[92m  %s\033[0m\n' "$unpack_brand"
    printf '\033[90m└──────────────────────────────────────────────────────────┘\033[0m\n   \033[36m'
    release_text Unpack_Check
    printf '\033[0m'
else
    release_text Unpack_Check
fi

SKIP_DEFAULTS=0
if [[ "${ROUTERFW_UPDATE_STAGE:-0}" == 1 || "$repair_current" == 1 ]]; then
    SKIP_DEFAULTS=1
elif [ -f "profiles/personal.flag" ]; then
    release_text Unpack_Personal
    SKIP_DEFAULTS=1
fi

decode_file() {
    local target="$1"
    local hash="$2"
    local actual_hash
    local tmp

    if [ -f "$target" ]; then
        if [ -n "$hash" ] && [ "$hash" != "unknown" ]; then
            actual_hash=$(md5sum "$target" | cut -d' ' -f1)
            actual_hash="${actual_hash,,}"
            if [ "$actual_hash" = "$hash" ]; then
                # Repair возвращает право запуска даже при совпадающем содержимом.
                if [[ ${ROUTERFW_REPAIR:-0} == 1 && "$target" == *.sh && ! -x "$target" ]]; then
                    chmod u+x -- "$target" || return 1
                fi
                return 0
            fi
            if [ "${ROUTERFW_REPAIR:-0}" != "1" ]; then
                release_text Unpack_Preserved "$target"
                return 0
            fi
            release_text Unpack_Repair "$target"
            cp -p -- "$target" "${target}.routerfw.bak" 2>/dev/null ||
                cp -- "$target" "${target}.routerfw.bak" || return 1
        else
            return 0
        fi
    fi

    release_text Unpack_Recover "$target - md5( $hash )"

    # Создаём временный файл рядом с целью: rename будет в пределах одной ФС.
    mkdir -p -- "$(dirname -- "$target")" || return 1
    tmp=$(mktemp -- "${target}.routerfw.XXXXXXXX") || return 1

    # Извлекаем Base64 блок между маркерами во временный файл.
    # FIX: Используем строгое равенство (==) вместо match (~), 
    # чтобы избежать совпадения имен файлов (например, dockerfile и dockerfile.legacy)
    if ! awk -v t="$target" '$0 == "# BEGIN_B64_ " t, $0 == "# END_B64_ " t' "$unpack_self" | \
        grep -v "BEGIN_B64_" | grep -v "END_B64_" | base64 -d > "$tmp"; then
        rm -f "$tmp"
        release_text Unpack_DecodeFailed "$target" >&2
        return 1
    fi

    if [ -n "$hash" ] && [ "$hash" != "unknown" ]; then
        actual_hash=$(md5sum "$tmp" | cut -d' ' -f1)
        actual_hash="${actual_hash,,}"
        if [ "$actual_hash" != "$hash" ]; then
            rm -f "$tmp"
            release_text Unpack_ChecksumMismatch "$target" >&2
            release_text Unpack_Expected "$hash" >&2
            release_text Unpack_Actual "$actual_hash" >&2
            return 1
        fi
    fi

    # mktemp создаёт файл 0600. Задаём права поставки до атомарной замены.
    local mode=644
    [[ "$target" != *.sh ]] || mode=755
    if ! chmod "$mode" "$tmp" || ! mv -fT -- "$tmp" "$target"; then
        rm -f -- "$tmp"
        return 1
    fi

}

EOF

# --- 3. Многопоточное кодирование ---
echo -e "[PACKER] $(hui Packer_Workers) ${#FILES[@]}"

# Возвращает префикс комментария для строки checksum
checksum_comment_prefix() {
    local path="$1"
    local ext="${path##*.}"
    [[ "$ext" == "bat" || "$ext" == "cmd" ]] && echo "::" || echo "#"
}

# Функция воркера
process_file() {
    local file="$1"
    local id="$2"
    local temp_dir="$3"
    local out="$temp_dir/$id.chunk"
    local staged="$temp_dir/$id.staged"
    local hash_out="$temp_dir/$id.md5"

    if [ ! -f "$file" ]; then
        echo -e "${C_ERR}   [ERROR] $(hui Packer_MissingInput) $file${C_RST}" >&2
        return 1
    fi

    if [[ "$file" == LICENSE || "$file" == LICENSE.en ]]; then
        # Текст лицензии сохраняем побайтно. Хеш payload всё равно проверяется.
        cp -- "$file" "$staged" || return 1
    else
    # Готовим отдельную копию для архива: сохраняем LF/CRLF исходника, но заменяем старый MD5-футер.
    # Старые версии mawk не поддерживают интервалы {32}; проверяем длину вместе со знаком =.
    if ! awk '
        BEGIN { has_cr = 0 }
        {
            if (NR == 1 && /\r$/) has_cr = 1;
            sub(/\r$/, "");
            lines[NR] = $0;
        }
        END {
            last = NR;
            while (last > 0) {
                if (lines[last] ~ /^[ \t]*$/) {
                    last--;
                } else if (lines[last] ~ /^[ \t]*(::|#)?[ \t]*checksum:MD5=[0-9a-fA-F]+[ \t]*$/ &&
                           match(lines[last], /=[0-9a-fA-F]+/) && RLENGTH == 33) {
                    last--;
                } else {
                    break;
                }
            }
            eol = has_cr ? "\r\n" : "\n";
            for (i = 1; i <= last; i++) {
                printf "%s%s", lines[i], eol;
            }
        }' "$file" > "$staged"; then
        rm -f "$staged"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_StageFailed) $file${C_RST}" >&2
        return 1
    fi

    # Считаем хеш (для staged версии без checksum строки)
    local hash
    if ! hash=$(md5sum < "$staged" | cut -d' ' -f1) || [[ ! "$hash" =~ ^[0-9a-fA-F]{32}$ ]]; then
        rm -f "$staged"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_HashFailed) $file${C_RST}" >&2
        return 1
    fi
    hash="${hash,,}"

    local prefix
    prefix=$(checksum_comment_prefix "$file")

    # Дописываем новую checksum строку
    if ! printf '%s checksum:MD5=%s' "$prefix" "$hash" >> "$staged"; then
        rm -f "$staged"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_HashAppendFailed) $file${C_RST}" >&2
        return 1
    fi

    fi

    # Распаковщик проверяет целостность фактически встроенного payload.
    local payload_hash
    if ! payload_hash=$(md5sum < "$staged" | cut -d' ' -f1); then
        rm -f "$staged"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_PayloadHashFailed) $file${C_RST}" >&2
        return 1
    fi
    payload_hash="${payload_hash,,}"
    if ! echo "$payload_hash" > "$hash_out"; then
        rm -f "$staged"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_PayloadHashWriteFailed) $file${C_RST}" >&2
        return 1
    fi

    # Последнее echo не должно скрывать ошибку кодировщика.
    local rc=0
    {
        echo "" &&
        echo "# BEGIN_B64_ $file" &&
        base64 "$staged" &&
        echo "# END_B64_ $file"
    } > "$out" || rc=$?
    rm -f "$staged"
    if [ "$rc" -ne 0 ]; then
        rm -f "$out"
        echo -e "${C_ERR}   [ERROR] $(hui Packer_EncodeFailed) $file${C_RST}" >&2
        return 1
    fi

}

# Ждём реальные PID: сбой записи маркера не должен навсегда остановить упаковку.
pids=()
for i in "${!FILES[@]}"; do
    process_file "${FILES[$i]}" "$i" "$TEMP_DIR" &
    pids+=("$!")
done

TOTAL=${#FILES[@]}
DONE=0
worker_failed=0
for pid in "${pids[@]}"; do
    wait "$pid" || worker_failed=1
    ((++DONE))
    echo -ne "\r[PACKER] $(hui Packer_Progress) $DONE / $TOTAL   "
done
echo ""

if [ "$worker_failed" -ne 0 ]; then
    echo -e "${C_ERR}[ERROR] $(hui Packer_WorkerFailed)${C_RST}" >&2
    exit 1
fi

echo -e "[PACKER] $(hui Packer_WorkersDone)"

# --- 4. Финализация распаковщика ---

# 4.1 Генерация вызовов функций
for i in "${!FILES[@]}"; do
    FILE="${FILES[$i]}"
    HASH_FILE="$TEMP_DIR/$i.md5"

    if [ ! -f "$HASH_FILE" ] || ! F_HASH=$(cat "$HASH_FILE") ||
       [[ ! "$F_HASH" =~ ^[0-9a-f]{32}$ ]]; then
        echo -e "${C_ERR}[ERROR] $(hui Packer_MissingHash) $HASH_FILE${C_RST}" >&2
        exit 1
    fi

    IS_PROTECTED=0
    [[ "$FILE" == profiles/* ]] && IS_PROTECTED=1
    [[ "$FILE" == firmware_output/* ]] && IS_PROTECTED=1
    [[ "$FILE" == custom_files/* ]] && IS_PROTECTED=1
    [[ "$FILE" == scripts/* ]] && IS_PROTECTED=1

    if [ $IS_PROTECTED -eq 1 ]; then
        echo "if [ \$SKIP_DEFAULTS -eq 0 ]; then decode_file \"$FILE\" \"$F_HASH\" || exit 1; fi" >> "$NEW_UNPACKER"
    else
        echo "decode_file \"$FILE\" \"$F_HASH\" || exit 1" >> "$NEW_UNPACKER"
    fi
done

# 4.2 Завершение скрипта
cat << 'EOF' >> "$NEW_UNPACKER"

[[ "${ROUTERFW_UPDATE_STAGE:-0}" != 1 ]] || exit 0
mkdir -p profiles
if [ ! -f "profiles/personal.flag" ]; then
    echo "Initial setup done" > "profiles/personal.flag"
    release_text Unpack_Flag profiles/personal.flag
fi

release_text Unpack_Done
echo "==================================="
release_text Unpack_Run ./_Builder.sh
echo "==================================="
exit 0

# =========================================================
# BASE64 DATA
# =========================================================
EOF

# 4.3 Прикрепление данных
for i in "${!FILES[@]}"; do
    if [ -s "$TEMP_DIR/$i.chunk" ]; then
        cat "$TEMP_DIR/$i.chunk" >> "$NEW_UNPACKER"
    else
        echo -e "${C_ERR}[ERROR] $(hui Packer_MissingChunk) $TEMP_DIR/$i.chunk${C_RST}" >&2
        exit 1
    fi
done

# Делаем распаковщик исполняемым
chmod +x "$NEW_UNPACKER"

# --- 5. Создание архива ---
ZIP_DATE=$(date +"%d.%m.%Y_%H-%M")
ARCHIVE_NAME="routerFW_LinuxDockerBuilder_v$ZIP_DATE.tar.gz"

echo -e "[PACKER] $(hui Packer_Archive) $ARCHIVE_NAME"
if ! tar -czf "$TEMP_DIR/$ARCHIVE_NAME" -C "$TEMP_DIR" -- _unpacker.sh; then
    echo -e "${C_ERR}[ERROR] $(hui Packer_ArchiveFailed) $ARCHIVE_NAME${C_RST}" >&2
    exit 1
fi

# Архив и распаковщик составляют пару. При отказе второй публикации
# возвращаем старый архив, а если старого не было — убираем только новый.
archive_backup="$TEMP_DIR/previous-archive"
if [[ -d _unpacker.sh || -d "$ARCHIVE_NAME" || -L _unpacker.sh || -L "$ARCHIVE_NAME" ]] ||
   { [[ -e "$ARCHIVE_NAME" ]] && ! cp -p -- "$ARCHIVE_NAME" "$archive_backup"; }; then
    echo -e "${C_ERR}[ERROR] $(hui Packer_ReplaceFailed)${C_RST}" >&2
    exit 1
fi
if ! mv -fT -- "$TEMP_DIR/$ARCHIVE_NAME" "$ARCHIVE_NAME"; then
    echo -e "${C_ERR}[ERROR] $(hui Packer_ReplaceFailed)${C_RST}" >&2
    exit 1
fi
if ! mv -fT -- "$NEW_UNPACKER" _unpacker.sh; then
    if [[ -f "$archive_backup" ]]; then
        mv -fT -- "$archive_backup" "$ARCHIVE_NAME" || PACK_KEEP_STAGE=1
    else
        rm -f -- "$ARCHIVE_NAME" || PACK_KEEP_STAGE=1
    fi
    echo -e "${C_ERR}[ERROR] $(hui Packer_ReplaceFailed)${C_RST}" >&2
    if [[ "${PACK_KEEP_STAGE:-0}" == 1 ]]; then printf '%s\n' "$TEMP_DIR" >&2; fi
    exit 1
fi

hui_ui_rule
echo -e "  $(hui Packer_Updated) _unpacker.sh"
echo -e "  $(hui Packer_Archived)  $ARCHIVE_NAME"
echo -e "  $(hui Packer_Done) (v${PACKER_VER} SH)"
hui_ui_rule
# checksum:MD5=2c62d373700f15616bbc74950464ba89