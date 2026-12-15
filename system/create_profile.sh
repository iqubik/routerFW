#!/bin/bash

# file: system/create_profile.sh
# =========================================================
#  OpenWrt/ImmortalWrt Universal Profile Creator
#  Bash Version 2.71 (0 to exit)
# =========================================================

# --- ЦВЕТА ---
C_CYAN='\033[0;36m'
C_YEL='\033[1;33m'
C_RED='\033[0;31m'
C_GRN='\033[92m'
C_KEY='\033[93m'
C_STRIPE='\033[48;5;235m'
C_FG_RESET='\033[39m'
C_GRY='\033[90m'
C_RST='\033[0m'

# --- ЛОКАЛИЗАЦИЯ ---
FORCE_LANG="AUTO"
# Простая проверка локали в Linux
DetectedLang="EN"
[[ "$LANG" == *"ru"* ]] && DetectedLang="RU"

if [ "$FORCE_LANG" != "AUTO" ]; then Lang="$FORCE_LANG"
elif [ -n "$SYS_LANG" ]; then Lang="$SYS_LANG"
else Lang="$DetectedLang"; fi

# shellcheck source=system/lang/helper.sh
source "${BASH_SOURCE[0]%/*}/lang/helper.sh"
hui_init "$Lang" || exit 1

# --- ПРОВЕРКА ЗАВИСИМОСТЕЙ ---
if [ "${1:-}" != --contract-test ]; then
for cmd in curl jq; do
    if ! command -v $cmd &> /dev/null; then
        echo -e "${C_RED}$(hui Wizard_Dependency "$cmd")${C_RST}"
        exit 1
    fi
done
fi

# --- СЛОВАРЬ ---
declare -A L
for key in HeaderTitle StructureLabel PathLabel PromptSelect PromptBack PromptExit ErrInput Step1_Title Step1_OW Step1_IW Step2_Title Step2_Fetch Step3_Title Step4_Title Step5_Title Step5_Err Step6_Title Step6_ErrIB Step6_Mirror Step6_DefPkgs Step6_AddPkgs Step6_FileName Step6_Exists Step6_Overwrite Step6_Saved FinalAction; do
    L[$key]=$(hui "Wizard_$key")
done
[[ "${L[PathLabel]}" == *" " ]] || L[PathLabel]+=" "

# Та же версия, что у главного лаунчера, читается без исполнения файла.
WIZARD_VERSION=
if [[ -f "${BASH_SOURCE[0]%/*}/version.env" ]]; then
    WIZARD_VERSION=$(sed -n 's/^ROUTERFW_VERSION=//p' "${BASH_SOURCE[0]%/*}/version.env" | head -n 1)
    WIZARD_VERSION="${WIZARD_VERSION%$'\r'}"
fi

# В LC_ALL=C Bash режет UTF-8 по байтам. Меняем локаль только для
# отрисовки, не затрагивая сортировку устройств и обработку данных.
WIZARD_UI_LOCALE="${LC_ALL:-${LC_CTYPE:-${LANG:-C}}}"
if [[ "$WIZARD_UI_LOCALE" != *[Uu][Tt][Ff]* ]] &&
    (LC_ALL=C.UTF-8; ch=я; [[ ${#ch} -eq 1 ]]) 2>/dev/null; then
    WIZARD_UI_LOCALE=C.UTF-8
fi

# --- ИНИЦИАЛИЗАЦИЯ ---
PROFILES_DIR="./profiles"
if [ "${1:-}" != --contract-test ]; then mkdir -p "$PROFILES_DIR"; fi

# Состояние
SOURCE=""
BASE_URL=""
REPO_URL=""
RELEASE=""
TARGET=""
SUBTARGET=""
MODEL_ID=""
MODEL_NAME=""
DEF_PKGS=""
IB_URL=""
LAST_STEP=1
STEP=1
# wizard_ask записывает ответ через read по имени переменной.
input_name=''
ovr=''
final_act=''

# --- ФУНКЦИИ ---

# Служебные строки и подсказки занимают резерв. Не пишем в последний столбец:
# часть терминалов переносит курсор при записи в правый край.
wizard_viewport() {
    local h w dimensions
    WIZARD_WIDTH=79 WIZARD_HEIGHT=24
    if [[ -t 1 ]] && dimensions=$(stty size 2>/dev/null <&3) &&
        [[ "$dimensions" =~ ^([1-9][0-9]{0,4})[[:blank:]]+([1-9][0-9]{0,4})$ ]]; then
        h=${BASH_REMATCH[1]} w=${BASH_REMATCH[2]}
        WIZARD_WIDTH=$(( w > 1 ? w - 1 : 1 ))
        WIZARD_HEIGHT=$h
    fi
} 3>&1

wizard_cell() {
    local LC_ALL="$WIZARD_UI_LOCALE" value="$1" width="$2" pad="$3" ch used=0 size i suffix=
    value="${value//[[:cntrl:]]/ }"
    WIZARD_CELL=
    for ((i=0; i<${#value}; i++)); do
        ch="${value:i:1}"; size=1
        wizard_text_width "$ch"; size=$WIZARD_TEXT_WIDTH
        if ((used + size > width)); then
            if ((width >= 4)) && [[ "${4:-}" != exact ]]; then
                suffix=...
                while ((used > width - 3)); do
                    ch="${WIZARD_CELL: -1}"; WIZARD_CELL="${WIZARD_CELL:0:${#WIZARD_CELL}-1}"
                    wizard_text_width "$ch"; ((used-=WIZARD_TEXT_WIDTH))
                done
            fi
            break
        fi
        WIZARD_CELL+="$ch"; ((used+=size))
    done
    WIZARD_CELL_CHARS=${#WIZARD_CELL}
    WIZARD_CELL+="$suffix"; ((used+=${#suffix}))
    if [[ "$pad" == true ]]; then
        printf -v ch '%*s' "$((width-used))" ''
        WIZARD_CELL+="$ch"
    fi
}

wizard_colors() {
    [[ -t 1 && -n "$TERM" && "$TERM" != dumb && -z "${NO_COLOR+x}" ]]
}

wizard_write() {
    if wizard_colors && [[ -n "${2:-}" ]]; then
        printf '%b%s%b' "$2" "$1" "$C_RST"
    else
        printf '%s' "$1"
    fi
}

wizard_line() {
    wizard_cell "$1" "$WIZARD_WIDTH" false
    wizard_write "$WIZARD_CELL" "${2:-}"
    printf '\n'
}


wizard_text_width() {
    # Учитываем широкие символы консервативно; одноколоночные кириллицу и арабский не удваиваем.
    local units="$1"
    if [[ "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" == *[Uu][Tt][Ff]* ]]; then
        units="${units//[!\ -~Ѐ-ԯ؀-ۿ]/xx}"
    else
        units="${units//[!\ -~]/xx}"
    fi
    WIZARD_TEXT_WIDTH=${#units}
}

wizard_wrap() {
    local LC_ALL="$WIZARD_UI_LOCALE" text="$1" line='' word candidate
    local -a words
    WIZARD_WRAP=()
    read -ra words <<< "$text"
    for word in "${words[@]}"; do
        candidate="${line:+$line }$word"
        wizard_text_width "$candidate"
        if ((WIZARD_TEXT_WIDTH <= WIZARD_WIDTH)); then line="$candidate"; continue; fi
        [[ -z "$line" ]] || WIZARD_WRAP+=("$line")
        # ID, имя файла при подтверждении и строки без пробелов переносим целиком.
        line="$word"
        while true; do
            wizard_text_width "$line"
            ((WIZARD_TEXT_WIDTH > WIZARD_WIDTH)) || break
            wizard_cell "$line" "$WIZARD_WIDTH" false exact
            ((WIZARD_CELL_CHARS)) || break # Окно уже одного широкого символа.
            WIZARD_WRAP+=("$WIZARD_CELL")
            line="${line:WIZARD_CELL_CHARS}"
        done
    done
    [[ -z "$line" ]] || WIZARD_WRAP+=("$line")
}

wizard_frame() {
    local title="$1" first="$2" path='' part rail='' boxed=no
    local brand="  OpenWrt FW Linux Builder${WIZARD_VERSION:+ $WIZARD_VERSION} [$Lang]"
    local link='https://github.com/iqubik/routerFW'
    if [[ -z "${ROUTERFW_NO_CLS:-}" && -t 0 && -t 1 && ${TERM:-dumb} != dumb ]]; then
        printf '\033[H\033[2J'
    fi
    if ((WIZARD_HEIGHT>=16 && WIZARD_WIDTH>=38)); then
        boxed=yes
        printf -v rail '%*s' "$((WIZARD_WIDTH < 118 ? WIZARD_WIDTH-2 : 116))" ''
        rail="${rail// /─}"
        wizard_write "┌$rail┐" "$C_GRY"; printf '\n'
    fi
    if ((WIZARD_HEIGHT>=10)); then
        if ((${#brand}+${#link}+4<=WIZARD_WIDTH)); then
            wizard_write "$brand    " "$C_GRN"
            wizard_write "$link" "$C_CYAN"; printf '\n'
        else wizard_line "$brand" "$C_GRN"; fi
    fi
    if [[ "$boxed" == yes ]]; then wizard_write "└$rail┘" "$C_GRY"; printf '\n'; fi
    wizard_line "   ${L[HeaderTitle]} / $title" "$C_CYAN"
    if [[ "$first" != true ]] && ((WIZARD_HEIGHT >= 16)); then
        for part in "$SOURCE" "$RELEASE" "$TARGET" "$SUBTARGET" "$MODEL_NAME"; do
            [[ -z "$part" ]] || path+="${path:+ > }$part"
        done
        [[ -z "$path" ]] || wizard_line "   $path" "$C_GRY"
    fi
}

wizard_rule() {
    local rule
    printf -v rule '%*s' "$((WIZARD_WIDTH < 118 ? WIZARD_WIDTH : 118))" ''
    wizard_write "${rule// /─}" "$C_GRY"; printf '\n'
}

wizard_actions() {
    local rest tag pre
    wizard_cell "$1" "$WIZARD_WIDTH" false
    rest="$WIZARD_CELL"
    while [[ "$rest" =~ (\[[a-zA-Z0-9/]+\]) ]]; do
        tag="${BASH_REMATCH[1]}"; pre="${rest%%"$tag"*}"
        wizard_write "${pre}[" "$C_CYAN"
        wizard_write "${tag:1:${#tag}-2}" "$C_KEY"
        wizard_write ']' "$C_CYAN"
        rest="${rest#*"$tag"}"
    done
    wizard_write "$rest" "$C_CYAN"; printf '\n'
}

# Номера сквозные: листание и изменение ширины не меняют соответствие номер → профиль.
read_wizard_page() {
    local title="$1" hint="$2" view_only="${3:-false}" first="${4:-false}"
    local value columns cell rows size total page stop longest=0 minimum natural limit fixed
    local LC_ALL="$WIZARD_UI_LOCALE" longest_detail detail_rows detail_width frame_height status keys
    local offset=0 count="${#wizard_items[@]}" error_line='' detail='' i c line number tag label grid indent cap stripe tail number_width id id_pad
    WIZARD_SELECTION=
    for label in "${wizard_items[@]}"; do
        wizard_text_width "$label"
        if ((WIZARD_TEXT_WIDTH > longest)); then longest=$WIZARD_TEXT_WIDTH; fi
    done
    longest_detail=$longest
    for label in "${wizard_details[@]}"; do
        wizard_text_width "$label"
        if ((WIZARD_TEXT_WIDTH > longest_detail)); then longest_detail=$WIZARD_TEXT_WIDTH; fi
    done
    number_width=$((${#count}>2 ? ${#count} : 2))
    natural=$((longest+number_width+3))
    minimum=14 limit=4
    if ((${#wizard_details[@]})); then minimum=29 limit=3; fi
    while true; do
        wizard_viewport
        cap=40
        if [[ "$first" == true ]]; then cap=$WIZARD_WIDTH; fi
        cell=$((natural < cap ? natural : cap))
        ((cell >= minimum)) || cell=$minimum
        ((cell <= WIZARD_WIDTH)) || cell=$WIZARD_WIDTH
        columns=$(((WIZARD_WIDTH+3)/(cell+3)))
        ((columns <= limit)) || columns=$limit
        if ((columns == 1)); then cell=$WIZARD_WIDTH; fi
        wizard_wrap "$hint"
        # Резервируем место под самый длинный ID до выбора ?номер.
        # Узкое окно: сначала убираем декор, затем необязательную подсказку.
        detail_width=$((WIZARD_WIDTH>1 ? WIZARD_WIDTH-1 : 1))
        detail_rows=$(((longest_detail+detail_width-1)/detail_width))
        ((detail_rows >= 2)) || detail_rows=2
        fixed=$((5+detail_rows+(WIZARD_HEIGHT>=10)+(WIZARD_HEIGHT>=14)))
        frame_height=$WIZARD_HEIGHT
        if ((WIZARD_HEIGHT>=16)); then
            if ((WIZARD_HEIGHT-fixed-5-${#WIZARD_WRAP[@]}>=3)); then ((fixed+=5))
            else frame_height=15; fi
        fi
        if ((WIZARD_HEIGHT < 13 || WIZARD_HEIGHT-fixed-${#WIZARD_WRAP[@]}<3)); then WIZARD_WRAP=(); fi
        ((fixed+=${#WIZARD_WRAP[@]}))
        rows=$((WIZARD_HEIGHT > fixed ? WIZARD_HEIGHT - fixed : 1))
        size=$((rows * columns))
        total=$(((count + size - 1) / size)); ((total)) || total=1
        page=$((offset / size)); ((page < total)) || page=$((total - 1))
        offset=$((page * size))
        stop=$((offset + size < count ? offset + size : count))
        WIZARD_HEIGHT=$frame_height wizard_frame "$title" "$first"
        for line in "${WIZARD_WRAP[@]}"; do wizard_line "$line" "$C_GRY"; done
        if ((frame_height>=16)); then wizard_rule; fi
        grid=$((columns*cell+3*(columns-1))); indent=
        if ((WIZARD_WIDTH-grid>=3)); then indent='   '; fi
        for ((i=offset; i<stop; i+=columns)); do
            stripe=no
            if (((i-offset)/columns%2)) && wizard_colors; then
                stripe=yes; printf '%b' "$C_STRIPE"
            fi
            printf '%s' "$indent"
            for ((c=0; c<columns && i+c<stop; c++)); do
                id=$((i+c+1))
                printf -v id_pad '%*s' "$((number_width + 1 - ${#id}))" ''
                tag="[$id]$id_pad"
                if ((c)); then printf '   '; fi
                if ((cell <= ${#tag})); then
                    wizard_cell "$tag" "$cell" false
                    if [[ "$stripe" == yes ]]; then printf '%b%s%b' "$C_KEY" "$WIZARD_CELL" "$C_FG_RESET"
                    else wizard_write "$WIZARD_CELL" "$C_KEY"; fi
                else
                    wizard_cell "${wizard_items[i+c]}" "$((cell-${#tag}))" true
                    if [[ "$stripe" == yes ]]; then
                        printf '%b[%b%s%b]%s%b%s' "$C_GRY" "$C_KEY" "$id" "$C_GRY" "$id_pad" "$C_FG_RESET" "$WIZARD_CELL"
                    else
                        wizard_write '[' "$C_GRY"
                        wizard_write "$id" "$C_KEY"
                        wizard_write "]$id_pad" "$C_GRY"
                        printf '%s' "$WIZARD_CELL"
                    fi
                fi
            done
            if [[ "$stripe" == yes ]]; then
                printf -v tail '%*s' "$(((columns-c)*(cell+3)))" ''
                printf '%s%b' "$tail" "$C_RST"
            fi
            printf '\n'
        done
        if [[ -n "$detail" ]]; then
            wizard_hint "$detail" "$C_CYAN"
        fi
        [[ -z "$error_line" ]] || wizard_line "$error_line" "$C_RED"
        ((count)) || wizard_line "$(hui Wizard_PageEmpty)" "$C_YEL"
        if ((frame_height>=16)); then wizard_rule; fi
        if ((total>1)); then
            status=$(hui Wizard_PageStatus "$((page+1))" "$total" "$((total-page-1))")
            wizard_text_width "$status"
            if ((WIZARD_TEXT_WIDTH > WIZARD_WIDTH)); then status="$((page+1))/$total (+$((total-page-1)))"; fi
            wizard_line "$status" "$C_CYAN"
            keys=$(hui Wizard_PageKeys)
            wizard_text_width "$keys"
            if ((WIZARD_TEXT_WIDTH > WIZARD_WIDTH)); then keys='[P] <  [N] >'; fi
            wizard_actions "$keys"
        fi
        if [[ "$view_only" == true ]]; then wizard_actions "[Z/0] ${L[PromptBack]}"
        elif [[ "$first" == true ]]; then wizard_actions "[0] ${L[PromptExit]}"
        else wizard_actions "[Z] ${L[PromptBack]}  [0] ${L[PromptExit]}"; fi
        if ((count && WIZARD_HEIGHT >= 14)) && [[ "$first" != true ]]; then wizard_line "$(hui Wizard_PageDetails)" "$C_GRY"; fi
        wizard_cell "${L[PromptSelect]}" "$((WIZARD_WIDTH > 2 ? WIZARD_WIDTH - 2 : 1))" false
        wizard_write "$WIZARD_CELL: " "$C_CYAN"
        read -r value || exit 1
        if [[ ! -t 0 ]]; then printf '\n'; fi
        value="${value#"${value%%[![:space:]]*}"}"; value="${value%"${value##*[![:space:]]}"}"
        detail='' error_line=''
        case "${value,,}" in
            0) if [[ "$view_only" == true ]]; then return 255; fi; exit 0 ;;
            z) if [[ "$first" != true ]]; then return 255; fi ;;
            p) if ((page>0)); then offset=$((offset-size)); fi; continue ;;
            n) if ((page+1<total)); then offset=$((offset+size)); fi; continue ;;
        esac
        if [[ "$value" =~ ^(\??)([0-9]{1,9})$ ]]; then
            number=$((10#${BASH_REMATCH[2]}))
            if ((number >= 1 && number <= count)); then
                if [[ -z "${BASH_REMATCH[1]}" && "$view_only" != true ]]; then WIZARD_SELECTION=$number; return 0; fi
                offset=$((number-1)); detail="${wizard_items[number-1]}"
                if [[ -n "${wizard_details[number-1]:-}" ]]; then detail="${wizard_details[number-1]}"; fi
                continue
            fi
        fi
        [[ -z "$value" ]] || error_line="${L[ErrInput]}"
    done
}

show_wizard_final_screen() {
    wizard_viewport
    wizard_frame "${1:-${L[Step6_Title]}}" false
}

wizard_hint() {
    local line
    wizard_wrap "$1"
    for line in "${WIZARD_WRAP[@]}"; do wizard_line "$line" "${2:-$C_GRY}"; done
}

wizard_ask() {
    wizard_hint "$1"
    wizard_write '> ' "$C_YEL"
    read -r "$2" || return 1
    if [[ ! -t 0 ]]; then printf '\n'; fi
}

source_details() {
    case "$1" in
        OpenWrt) printf '%s\n' 'https://downloads.openwrt.org' 'https://github.com/openwrt/openwrt.git' ;;
        ImmortalWrt) printf '%s\n' 'https://downloads.immortalwrt.org' 'https://github.com/immortalwrt/immortalwrt.git' ;;
        *) printf '%s\n' "$(hui Wizard_SourceUnsupported "$1")" >&2; return 2 ;;
    esac
}

target_arch() {
    case "$1" in
        ramips) echo mipsel_24kc ;;
        ath79|ar71xx|lantiq|realtek) echo mips_24kc ;;
        x86) [ "$2" = 64 ] && echo x86_64 || echo i386_pentium4 ;;
        mediatek) [[ "$2" =~ mt798|mt7622|filogic ]] && echo aarch64_cortex-a53 || { [ "$2" = mt7623 ] && echo arm_cortex-a7_neon-vfpv4 || { printf '%s\n' "$(hui Wizard_TargetUnsupported "$1" "$2")" >&2; return 2; }; } ;;
        mvebu) [ "$2" = cortexa72 ] && echo aarch64_cortex-a72 || echo arm_cortex-a9_vfpv3-d16 ;;
        ipq40xx) echo arm_cortex-a7_neon-vfpv4 ;;
        ipq806x) echo arm_cortex-a15_neon-vfpv4 ;;
        rockchip) echo aarch64_generic ;;
        bcm27xx) [ "$2" = bcm2711 ] && echo aarch64_cortex-a72 || { [ "$2" = bcm2710 ] && echo aarch64_cortex-a53 || echo arm_arm1176jzf-s_vfp; } ;;
        sunxi) echo arm_cortex-a7_neon-vfpv4 ;;
        layerscape) [ "$2" = 64b ] && echo aarch64_generic || echo arm_cortex-a7_neon-vfpv4 ;;
        *64*) echo aarch64_generic ;;
        *) printf '%s\n' "$(hui Wizard_TargetUnsupported "$1" "$2")" >&2; return 2 ;;
    esac
}

profile_packages() {
    local profile_json="$1" model_id="$2"
    jq -er --arg id "$model_id" 'if (.default_packages | type) != "array" or (.profiles | type) != "object" or .profiles[$id] == null then error("invalid profiles.json or missing profile") else ((.default_packages - [.profiles[$id].device_packages[]? | select(startswith("-")) | ltrimstr("-")]) + [.profiles[$id].device_packages[]? | select(startswith("-") | not)] | unique | join(" ")) end' "$profile_json"
}

# Как в PowerShell: Enter выбирает предложенное имя, но не результат
# фильтрации некорректного ввода. В частности, файл profiles/.conf недопустим.
normalize_profile_name() {
    local value="$1" fallback="$2" name
    if [[ "$value" =~ ^[[:space:]]*$ ]]; then
        name="$fallback"
    else
        name=$(printf '%s\n' "$value" | LC_ALL=C tr '[:upper:]' '[:lower:]' |
            LC_ALL=C sed -E 's/^[[:space:]]+//;s/[[:space:]]+$//;s/[[:space:].-]+/_/g;s/[^a-z0-9_]//g') || return 2
    fi
    if [ -z "$name" ] || [ "$name" = . ] || [ "$name" = .. ]; then
        printf '%s\n' "$(hui Wizard_BadName)" >&2
        return 2
    fi
    printf '%s\n' "$name"
}

render_profile() {
    local profile_name="$1" model_id="$2" source="$3" release="$4" packages="$5" ib_url="$6"
    local repo_url="$7" branch="$8" target="$9" subtarget="${10}" arch="${11}"
    cat <<EOF
# === Profile for $model_id ($source $release) ===

PROFILE_NAME="$profile_name"
TARGET_PROFILE="$model_id"

COMMON_LIST="$packages"

# === IMAGE BUILDER CONFIG
IMAGEBUILDER_URL="$ib_url"
#CUSTOM_KEYS="https://fantastic-packages.github.io/packages/releases/24.10/53ff2b6672243d28.pub"
#CUSTOM_REPOS="src/gz fantastic_luci https://fantastic-packages.github.io/packages/releases/24.10/packages/$arch/luci
#src/gz fantastic_packages https://fantastic-packages.github.io/packages/releases/24.10/packages/$arch/packages
#src/gz fantastic_special https://fantastic-packages.github.io/packages/releases/24.10/packages/$arch/special"
#DISABLED_SERVICES="transmission-daemon minidlna"
IMAGE_PKGS="\$COMMON_LIST"
#IMAGE_EXTRA_NAME="custom"

# === Extra config options
#ROOTFS_SIZE="512"
#KERNEL_SIZE="64"

# === SOURCE BUILDER CONFIG
SRC_REPO="$repo_url"
SRC_BRANCH="$branch"
SRC_TARGET="$target"
SRC_SUBTARGET="$subtarget"
SRC_ARCH="$arch"
SRC_PACKAGES="\$IMAGE_PKGS"
# Number of cores, "safe" (all-1), or "debug" for single-core verbose build
SRC_CORES="safe"

# Master switch: SRC_PREBUILT=off | auto | required.
# off disables prebuilt components; auto tries selected compatible components and falls back to in-tree tools on a fresh workdir; required fails if selected components cannot be verified/prepared.
SRC_PREBUILT="off"
# These component selectors are subordinate to SRC_PREBUILT and have no effect when it is off.
# Per component: auto = include when compatible; off = exclude.
# Components: HOST_TOOLS, TOOLCHAIN, LLVM.
SRC_PREBUILT_HOST_TOOLS="auto"
SRC_PREBUILT_TOOLCHAIN="auto"
SRC_PREBUILT_LLVM="auto"

## SPACE SAVING (For 4MB / 8MB flash devices)
#    - CONFIG_LUCI_SRCDIET=y      -> Compresses Lua/JS in LuCI (saves ~100-200KB)
#    - CONFIG_IPV6=n              -> Completely removes IPv6 support (saves ~300KB)
#    - CONFIG_KERNEL_DEBUG_INFO=n -> Removes debugging information from the kernel
#    - CONFIG_STRIP_KERNEL_EXPORTS=y -> Strips kernel export symbols (if no external kmods needed)
## FILE SYSTEMS (For SD cards / x86 / NanoPi)
#    By default, SquashFS (Read-Only) is created. EXT4 is recommended for SBCs.
#    - CONFIG_TARGET_ROOTFS_SQUASHFS=n -> Disable SquashFS
#    - CONFIG_TARGET_ROOTFS_EXT4FS=y   -> Enable EXT4 (Read/Write partition)
#    - CONFIG_TARGET_ROOTFS_TARGZ=y    -> Create an archive (for containers/backups)
## DEBUGGING AND LOGS
#    - CONFIG_KERNEL_PRINTK=n     -> Disables boot log output to console (quiet boot)
#    - CONFIG_BUILD_LOG=y         -> Saves build logs for each package (to debug build errors)
## FORCED MODULE INCLUSION
#    If a package fails to install via SRC_PACKAGES, you can force-enable it here.
# CONFIG_PACKAGE_kmod-usb-net-rndis=y

SRC_EXTRA_CONFIG='CONFIG_TARGET_$target=y
CONFIG_TARGET_${target}_${subtarget}=y
CONFIG_TARGET_${target}_${subtarget}_DEVICE_${model_id}=y
CONFIG_DEVEL=y
CONFIG_CCACHE=y
CONFIG_CCACHE_DIR="/ccache"'
EOF
}

write_profile_safely() {
    local path="$1" content="$2" allow_overwrite="${3:-no}" tmp_file
    [ -d "$(dirname "$path")" ] || { printf '%s\n' "$(hui Wizard_NoOutputDirectory)" >&2; return 2; }
    [ ! -e "$path" ] || [ "$allow_overwrite" = yes ] || { printf '%s\n' "$(hui Wizard_OverwriteUnauthorized)" >&2; return 2; }
    tmp_file=$(mktemp "${path}.tmp.XXXXXX") || return 2
    if ! printf '%s\n' "$content" >"$tmp_file"; then rm -f -- "$tmp_file"; return 2; fi
    if [ "$allow_overwrite" = yes ]; then
        mv -f -- "$tmp_file" "$path"
    else
        if ! ln -- "$tmp_file" "$path"; then rm -f -- "$tmp_file"; printf '%s\n' "$(hui Wizard_OverwriteUnauthorized)" >&2; return 2; fi
        rm -f -- "$tmp_file"
    fi
}

wizard_contract_test() {
    local fixture_root="$1" case_id="$2" out_dir="$3" overwrite="${4:-no}"
    local repo_root source release target subtarget model profile mirror listing base repo release_path final_url ib_file ib_url branch arch packages extra
    repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
    [ "$(realpath "$fixture_root")" = "$(realpath "$repo_root/tests/wizard/fixtures")" ] || { echo "Fixture root is not checked-in fixture directory" >&2; return 2; }
    case "$(realpath -m "$out_dir")" in "$(realpath -m "$repo_root/tmp")"/*) ;; *) echo "Contract output must stay under repository tmp" >&2; return 2;; esac
    local python="${ROUTERFW_CONTRACT_PYTHON:-python3}"
    mapfile -t fixture_data < <("$python" -B "$repo_root/tests/wizard/fixture_data.py" "$fixture_root" "$case_id") || return 2
    [ "${#fixture_data[@]}" -eq 10 ] || { echo 'Invalid wizard fixture data' >&2; return 2; }
    local i; for i in "${!fixture_data[@]}"; do fixture_data[$i]="${fixture_data[$i]%$'\r'}"; done
    source="${fixture_data[0]}"; release="${fixture_data[1]}"; target="${fixture_data[2]}"; subtarget="${fixture_data[3]}"
    model="${fixture_data[4]}"; profile="${fixture_data[5]}"; mirror="${fixture_data[6]}"; extra="${fixture_data[7]}"
    source_data=($(source_details "$source")) || return 2
    base="${source_data[0]}"; repo="${source_data[1]}"; listing="$fixture_root/${fixture_data[8]}"; packages_file="$fixture_root/${fixture_data[9]}"
    release_path=$([ "$release" = snapshots ] && echo snapshots || echo "releases/$release")
    final_url="$base/$release_path/targets/$target/$subtarget/"
    packages=$(profile_packages "$packages_file" "$model") || { echo 'Invalid profiles.json or missing profile packages' >&2; return 2; }
    packages=$(printf '%s %s\n' "$packages" "$extra" | xargs -n1 | sort -u | xargs)
    ib_file=$(grep -oE '(openwrt|immortalwrt)-imagebuilder-[^" ]+\.tar\.(xz|zst)' "$listing" | head -n1)
    [ -n "$ib_file" ] || { echo 'ImageBuilder archive is missing' >&2; return 2; }
    ib_url="${final_url}${ib_file}"
    if [ "$source" = ImmortalWrt ]; then
        case "$mirror" in sjtu) ib_url="${ib_url/downloads.immortalwrt.org/mirrors.sjtug.sjtu.edu.cn/immortalwrt}";; pku) ib_url="${ib_url/downloads.immortalwrt.org/mirrors.pku.edu.cn/immortalwrt}";; kyaru) ib_url="${ib_url/downloads.immortalwrt.org/immortalwrt.kyarucloud.moe}";; esac
    fi
    arch=$(target_arch "$target" "$subtarget") || return 2
    branch=$([ "$release" = snapshots ] && echo master || echo "v$release")
    mkdir -p "$out_dir" || return 2
    profile=$(normalize_profile_name "$profile" "$profile") || return 2
    local out="$out_dir/$profile.conf"
    local content
    content=$(render_profile "$profile" "$model" "$source" "$release" "$packages" "$ib_url" "$repo" "$branch" "$target" "$subtarget" "$arch") || return 2
    write_profile_safely "$out" "$content" "$overwrite" || return 2
    echo "[OK] $case_id $arch"
}

if [ "${1:-}" = --contract-test ]; then
    wizard_contract_test "${2:-}" "${3:-}" "${4:-}" "${5:-no}" || { echo '[WIZARD CONTRACT ERROR]' >&2; exit 2; }
    exit 0
fi

# --- ОСНОВНОЙ ЦИКЛ ---
while true; do
    case $STEP in
        1) # Выбор источника
            SOURCE=""
            wizard_items=("${L[Step1_OW]}" "${L[Step1_IW]}"); wizard_details=()
            read_wizard_page "${L[Step1_Title]}" "$(hui Wizard_ExplainSource)" false true
            sel=$WIZARD_SELECTION
            [ $sel -eq 1 ] && SOURCE="OpenWrt" || SOURCE="ImmortalWrt"
            mapfile -t source_data < <(source_details "$SOURCE") || exit 2
            BASE_URL="${source_data[0]}"; REPO_URL="${source_data[1]}"
            LAST_STEP=1; ((STEP++))
            ;;
        2) # Выбор релиза
            RELEASE="" TARGET="" SUBTARGET="" MODEL_NAME=""
            html=$(curl -s "$BASE_URL/releases/")
            # Парсинг ссылок вида "23.05.0/" или "snapshots/"
            releases=($(echo "$html" | grep -oE 'href="([0-9]{2}\.[0-9]{2}\.[^"/]+/|snapshots/)"' | sed -E 's/href="([^"/]+)\/?"/\1/' | sort -rV | uniq))
            wizard_items=("${releases[@]}"); wizard_details=()
            if ! read_wizard_page "${L[Step2_Title]}" "$(hui Wizard_ExplainRelease)"; then ((STEP--)); continue; fi
            idx=$WIZARD_SELECTION
            RELEASE="${releases[$((idx-1))]}"; LAST_STEP=2; ((STEP++))
            ;;
        3) # Выбор Target
            TARGET="" SUBTARGET="" MODEL_NAME=""
            [ "$RELEASE" == "snapshots" ] && t_url="$BASE_URL/snapshots/targets/" || t_url="$BASE_URL/releases/$RELEASE/targets/"
            html=$(curl -s "$t_url")
            targets=($(echo "$html" | grep -oE 'href="([^"\./ ]+/)"' | sed 's/href="//;s/\/"//' | grep -vE 'backups|kmodindex|parent'))
            wizard_items=("${targets[@]}"); wizard_details=()
            if ! read_wizard_page "${L[Step3_Title]}" "$(hui Wizard_ExplainTarget)"; then ((STEP--)); continue; fi
            idx=$WIZARD_SELECTION
            TARGET="${targets[$((idx-1))]}"; LAST_STEP=3; ((STEP++))
            ;;
        4) # Выбор Subtarget
            SUBTARGET="" MODEL_NAME=""
            [ "$RELEASE" == "snapshots" ] && st_url="$BASE_URL/snapshots/targets/$TARGET/" || st_url="$BASE_URL/releases/$RELEASE/targets/$TARGET/"
            FINAL_BASE_URL="$st_url"
            html=$(curl -s "$st_url")
            subtargets=($(echo "$html" | grep -oE 'href="([^"\./ ]+/)"' | sed 's/href="//;s/\/"//' | grep -vE 'backups|kmodindex|packages|parent'))
            if [ "${#subtargets[@]}" -le 1 ]; then
                [ "$LAST_STEP" -eq 5 ] && { ((STEP--)); continue; }
                SUBTARGET="${subtargets[0]:-generic}"; LAST_STEP=4; ((STEP++)); continue
            else
                wizard_items=("${subtargets[@]}"); wizard_details=()
                if ! read_wizard_page "${L[Step4_Title]}" "$(hui Wizard_ExplainSubtarget)"; then ((STEP--)); continue; fi
                idx=$WIZARD_SELECTION
                SUBTARGET="${subtargets[$((idx-1))]}"; LAST_STEP=4; ((STEP++))
            fi
            ;;
        5) # Модель и Пакеты
            MODEL_ID=""; MODEL_NAME=""
            FINAL_URL="${FINAL_BASE_URL}${SUBTARGET}/"
            p_json=$(curl -s "${FINAL_URL}profiles.json") || p_json=
            # Ключи profiles — идентификаторы устройств. Пустой каталог
            # обрабатываем как ошибку загрузки, а не как меню «1–0».
            profile_ids=(); wizard_items=(); wizard_details=()
            if [ -n "$p_json" ] && [ "$p_json" != "null" ]; then
                # Один раз извлекаем весь каталог, а не запускаем jq для каждого роутера.
                while IFS=$'\t' read -r id title; do
                    [[ -n "$id" ]] || continue
                    profile_ids+=("$id"); wizard_details+=("$id"); wizard_items+=("${title:-$id}")
                done < <(printf '%s' "$p_json" | jq -r '
                    .profiles // {} | to_entries[] |
                    [.key, (.value.titles[0].title // .value.title // .key)] | @tsv' | sort -t $'\t' -k1,1)
            fi
            if (( ${#profile_ids[@]} == 0 )); then
                # При единственном subtarget возвращаемся к выбору семейства.
                LAST_STEP=5
                echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; sleep 2; ((STEP--)); continue
            fi
            if ! read_wizard_page "${L[Step5_Title]}" "$(hui Wizard_ExplainModel)"; then
                LAST_STEP=5; ((STEP--)); continue
            fi
            idx=$WIZARD_SELECTION
            MODEL_ID="${profile_ids[idx-1]}"
            MODEL_NAME="${wizard_items[idx-1]}"

            # Пакеты (без изменений)
            DEF_PKGS=$(echo "$p_json" | jq -r '.default_packages | join(" ")')
            device_pkgs=$(printf '%s' "$p_json" | jq -r --arg id "$MODEL_ID" '(.profiles[$id].device_packages // []) | join(" ")')
            pkgs_to_add=""; pkgs_to_remove=""
            for p in $device_pkgs; do if [[ $p == -* ]]; then pkgs_to_remove+=" ${p:1}"; else pkgs_to_add+=" $p"; fi; done
            final_list=""
            for p in $DEF_PKGS; do [[ " $pkgs_to_remove " == *" $p "* ]] || final_list+=" $p"; done
            DEF_PKGS=$(profile_packages <(printf '%s\n' "$p_json") "$MODEL_ID") || { LAST_STEP=5; echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; ((STEP--)); continue; }
            LAST_STEP=5; ((STEP++))
            ;;
        6) # Финализация
            show_wizard_final_screen
            folder_html=$(curl -s "$FINAL_URL")
            ib_file=$(echo "$folder_html" | grep -oE '(openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst)' | head -n 1)
            if [ -n "$ib_file" ]; then
                IB_URL="${FINAL_URL}${ib_file}"
                if [ "$SOURCE" == "ImmortalWrt" ]; then
                    show_wizard_final_screen "$(hui Wizard_FinishMirror)"
                    wizard_hint "${L[Step6_Mirror]}"
                    wizard_hint "[1] PKU (mirrors.pku.edu.cn)" "$C_CYAN"
                    wizard_hint "[2] SJTU (mirrors.sjtug.sjtu.edu.cn)" "$C_CYAN"
                    wizard_hint "[3] $(hui Wizard_Official)" "$C_CYAN"
                    wizard_hint "[4] KyaruCloud (CDN)" "$C_CYAN"
                    while true; do
                        wizard_ask "$(hui Wizard_MirrorChoice)" m_sel || exit 1
                        [[ "${m_sel:-1}" =~ ^[1-4]$ ]] && break
                        printf '%s\n' "${L[ErrInput]}"
                    done
                    case "${m_sel:-1}" in
                        2) IB_URL="${IB_URL/downloads.immortalwrt.org/mirrors.sjtug.sjtu.edu.cn/immortalwrt}" ;;
                        3) ;; # Official — не меняем
                        4) IB_URL="${IB_URL/downloads.immortalwrt.org/immortalwrt.kyarucloud.moe}" ;;
                        *) IB_URL="${IB_URL/downloads.immortalwrt.org/mirrors.pku.edu.cn/immortalwrt}" ;;
                    esac
                fi
            else
                echo -e "${C_RED}${L[Step6_ErrIB]}${C_RST}"
                read -r -p "$(hui Wizard_ReturnDevice) " _ || exit 1
                ((STEP--)); continue
            fi

            read -ra default_packages <<< "$DEF_PKGS"
            while true; do
                show_wizard_final_screen "${L[Step6_DefPkgs]}"
                wizard_hint "$(hui Wizard_FinishPackageCount "${#default_packages[@]}")"
                wizard_line "$(hui Wizard_PagePackages)" "$C_GRY"
                wizard_hint "$(hui Wizard_ExplainPackages)"
                wizard_ask "${L[Step6_AddPkgs]}" input_pkgs || exit 1
                [[ "$input_pkgs" == "?" ]] || break
                wizard_items=("${default_packages[@]}"); wizard_details=()
                read_wizard_page "${L[Step6_DefPkgs]}" "$(hui Wizard_PagePackages)" true || :
            done
            [ "$(echo "$input_pkgs" | tr '[:upper:]' '[:lower:]')" == "z" ] && { STEP=6; ((STEP--)); continue; }
            
            # Объединяем всё в одну строку COMMON_LIST (как в образце)
            [ -z "$input_pkgs" ] && extra="luci" || extra="$input_pkgs"
            FINAL_COMMON_LIST=$(echo "$DEF_PKGS $extra" | xargs -n1 | sort -u | xargs)

            # Полный Маппинг архитектуры (Mirror PS1)
            ARCH=$(target_arch "$TARGET" "$SUBTARGET") || { echo -e "${C_RED}$(hui Wizard_UnsupportedArch)${C_RST}"; ((STEP--)); continue; }

            # Имя файла (Полное)
            ver_clean=$(echo "$RELEASE" | sed 's/\.//g;s/snapshots/snap/')
            src_short=$([ "$SOURCE" == "ImmortalWrt" ] && echo "iw" || echo "ow")
            mod_clean=$(echo "$MODEL_ID" | tr '-' '_')
            def_name="${mod_clean}_${ver_clean}_${src_short}_full"
            allow_overwrite=no

            name_error=
            while true; do
                show_wizard_final_screen "$(hui Wizard_FinishName)"
                wizard_hint "$(hui Wizard_ExplainFilename)"
                wizard_hint "[$def_name]" "$C_CYAN"
                [[ -z "$name_error" ]] || wizard_hint "$name_error" "$C_RED"
                wizard_ask "${L[Step6_FileName]}" input_name || exit 1
                [[ "${input_name,,}" != z ]] || { STEP=6; ((STEP--)); continue 2; }
                name_error=
                if ! profile_name=$(normalize_profile_name "$input_name" "$def_name" 2>&1); then
                    name_error="$profile_name"; continue
                fi
                conf_path="$PROFILES_DIR/$profile_name.conf"
                if [ -f "$conf_path" ]; then
                    show_wizard_final_screen "$(hui Wizard_FinishName)"
                    wizard_hint "${L[Step6_Exists]} profiles/$profile_name.conf" "$C_YEL"
                    wizard_hint "$(hui Wizard_OverwriteNote)"
                    wizard_ask "${L[Step6_Overwrite]}" ovr || exit 1
                    [[ "${ovr,,}" == "y" ]] || continue
                    allow_overwrite=yes
                fi
                break
            done

            branch=$([ "$RELEASE" == "snapshots" ] && echo "master" || echo "v$RELEASE")

            content=$(render_profile "$profile_name" "$MODEL_ID" "$SOURCE" "$RELEASE" "$FINAL_COMMON_LIST" "$IB_URL" "$REPO_URL" "$branch" "$TARGET" "$SUBTARGET" "$ARCH") || { echo "${C_RED}$(hui Wizard_RenderFailed)${C_RST}"; ((STEP--)); continue; }
            write_profile_safely "$conf_path" "$content" "$allow_overwrite" || { echo "${C_RED}$(hui Wizard_SaveFailed)${C_RST}"; continue; }
            show_wizard_final_screen "$(hui Wizard_FinishSaved)"
            wizard_hint "[OK] ${L[Step6_Saved]} profiles/$profile_name.conf" "$C_GRN"
            wizard_ask "${L[FinalAction]}" final_act || exit 0
            [[ "$(echo "$final_act" | xargs)" == "0" ]] && exit 0
            STEP=1
            ;;
    esac
done
# checksum:MD5=2f621342ac08b3f6821c586b784de8b4