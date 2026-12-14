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
C_GRN='\033[0;32m'
C_GRY='\033[0;90m'
C_MAG='\033[0;35m'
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

# --- ФУНКЦИИ ---

out_part() {
    local val="$1"; local def="$2"; local part_step="$3"
    local display="${val:-$def}"
    display=$(echo "$display" | tr '[:upper:]' '[:lower:]')
    if [ "$STEP" -eq "$part_step" ]; then echo -ne "${C_MAG}[$display]${C_RST}"
    elif [ -n "$val" ]; then echo -ne "${C_GRN}$display${C_RST}"
    else echo -ne "${C_GRY}$display${C_RST}"; fi
}

show_header() {
    clear
    echo -e "${C_CYAN}==========================================================================${C_RST}"
    echo -e "  ${L[HeaderTitle]} [$Lang]"
    echo -e "  $1"
    echo -e "${C_CYAN}==========================================================================${C_RST}"
    # Визуализация структуры имени
    echo -e "  ${C_GRY}${L[StructureLabel]}${C_RST}"
    echo -ne "  "
    out_part "$SOURCE" "source" 1; echo -ne "${C_GRY}-${C_RST}"
    out_part "$TARGET" "target" 3; echo -ne "${C_GRY}-${C_RST}"
    out_part "$SUBTARGET" "subtarget" 4; echo -ne "${C_GRY}-${C_RST}"
    out_part "$MODEL_ID" "model" 5; echo -e "${C_GRY}-squashfs-sysupgrade.bin${C_RST}"

    # Хлебные крошки
    if [ -n "$SOURCE" ]; then
        echo -ne "  ${C_GRY}${L[PathLabel]}${C_RST}"
        local crumbs=("$SOURCE" "$RELEASE" "$TARGET" "$SUBTARGET" "$MODEL_NAME")
        local first=1
        for c in "${crumbs[@]}"; do
            [ -z "$c" ] && continue
            [ $first -eq 0 ] && echo -ne "${C_GRY} > ${C_RST}"
            echo -ne "${C_GRN}$c${C_RST}"
            first=0
        done
        echo ""
    fi
    echo -e "${C_GRY}--------------------------------------------------------------------------${C_RST}"
}

# Use an output variable for a device index. Bash status codes wrap above 255.
read_selection() {
    local max=$1
    local allow_back=${2:-true}
    local input_val
    WIZARD_SELECTION=
    while true; do
        echo -ne "\n${C_YEL}${L[PromptSelect]} (1-$max)"
        [ "$allow_back" == "true" ] && echo -ne ", [Z] ${L[PromptBack]}"
        echo -ne ", [0] ${L[PromptExit]}: ${C_RST}"
        read -r input_val || exit 1
        input_val="${input_val#"${input_val%%[![:space:]]*}"}"
        input_val="${input_val%"${input_val##*[![:space:]]}"}"
        [ "$input_val" == "0" ] && exit 0
        [ "$allow_back" == "true" ] && [[ "${input_val,,}" == z ]] && return 255
        if [[ "$input_val" =~ ^[0-9]{1,9}$ ]]; then
            local index_value=$((10#$input_val))
            if (( index_value >= 1 && index_value <= max )); then
                WIZARD_SELECTION="$index_value"
                return 0
            fi
        fi
        echo -e "${C_RED}${L[ErrInput]}${C_RST}"
    done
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
            SOURCE=""; show_header "${L[Step1_Title]}" 1
            printf '%s\n' "$(hui Wizard_ExplainSource)"
            echo " 1. ${L[Step1_OW]}"; echo " 2. ${L[Step1_IW]}"
            read_selection 2 false
            sel=$WIZARD_SELECTION
            [ $sel -eq 1 ] && SOURCE="OpenWrt" || SOURCE="ImmortalWrt"
            mapfile -t source_data < <(source_details "$SOURCE") || exit 2
            BASE_URL="${source_data[0]}"; REPO_URL="${source_data[1]}"
            LAST_STEP=1; ((STEP++))
            ;;
        2) # Выбор релиза
            RELEASE=""; show_header "${L[Step2_Title]} ($SOURCE)" 2
            printf '%s\n' "$(hui Wizard_ExplainRelease)"
            echo -e "${L[Step2_Fetch]}"
            html=$(curl -s "$BASE_URL/releases/")
            # Парсинг ссылок вида "23.05.0/" или "snapshots/"
            releases=($(echo "$html" | grep -oE 'href="([0-9]{2}\.[0-9]{2}\.[^"/]+/|snapshots/)"' | sed -E 's/href="([^"/]+)\/?"/\1/' | sort -rV | uniq))
            for i in "${!releases[@]}"; do printf " %2d. %s\n" "$((i+1))" "${releases[$i]}"; done
            if ! read_selection "${#releases[@]}"; then ((STEP--)); continue; fi
            idx=$WIZARD_SELECTION
            RELEASE="${releases[$((idx-1))]}"; LAST_STEP=2; ((STEP++))
            ;;
        3) # Выбор Target
            TARGET=""; show_header "${L[Step3_Title]}" 3
            printf '%s\n' "$(hui Wizard_ExplainTarget)"
            [ "$RELEASE" == "snapshots" ] && t_url="$BASE_URL/snapshots/targets/" || t_url="$BASE_URL/releases/$RELEASE/targets/"
            html=$(curl -s "$t_url")
            targets=($(echo "$html" | grep -oE 'href="([^"\./ ]+/)"' | sed 's/href="//;s/\/"//' | grep -vE 'backups|kmodindex|parent'))
            for i in "${!targets[@]}"; do printf " %2d. %s\n" "$((i+1))" "${targets[$i]}"; done
            if ! read_selection "${#targets[@]}"; then ((STEP--)); continue; fi
            idx=$WIZARD_SELECTION
            TARGET="${targets[$((idx-1))]}"; LAST_STEP=3; ((STEP++))
            ;;
        4) # Выбор Subtarget
            SUBTARGET=""
            [ "$RELEASE" == "snapshots" ] && st_url="$BASE_URL/snapshots/targets/$TARGET/" || st_url="$BASE_URL/releases/$RELEASE/targets/$TARGET/"
            FINAL_BASE_URL="$st_url"
            html=$(curl -s "$st_url")
            subtargets=($(echo "$html" | grep -oE 'href="([^"\./ ]+/)"' | sed 's/href="//;s/\/"//' | grep -vE 'backups|kmodindex|packages|parent'))
            if [ "${#subtargets[@]}" -le 1 ]; then
                [ "$LAST_STEP" -eq 5 ] && { ((STEP--)); continue; }
                SUBTARGET="${subtargets[0]:-generic}"; LAST_STEP=4; ((STEP++)); continue
            else
                show_header "${L[Step4_Title]}" 4
                printf '%s\n' "$(hui Wizard_ExplainSubtarget)"
                for i in "${!subtargets[@]}"; do printf " %2d. %s\n" "$((i+1))" "${subtargets[$i]}"; done
                if ! read_selection "${#subtargets[@]}"; then ((STEP--)); continue; fi
                idx=$WIZARD_SELECTION
                SUBTARGET="${subtargets[$((idx-1))]}"; LAST_STEP=4; ((STEP++))
            fi
            ;;
        5) # Модель и Пакеты
            MODEL_ID=""; MODEL_NAME=""; show_header "${L[Step5_Title]}" 5
            printf '%s\n' "$(hui Wizard_ExplainModel)"
            FINAL_URL="${FINAL_BASE_URL}${SUBTARGET}/"
            p_json=$(curl -s "${FINAL_URL}profiles.json") || p_json=
            # Ключи profiles — идентификаторы устройств. Пустой каталог
            # обрабатываем как ошибку загрузки, а не как меню «1–0».
            profile_ids=()
            if [ -n "$p_json" ] && [ "$p_json" != "null" ]; then
                profile_ids=($(echo "$p_json" | jq -r '.profiles | keys[]' | sort))
            fi
            if (( ${#profile_ids[@]} == 0 )); then
                # Иначе единственный subtarget автоматически вернёт нас к тому же сбою.
                LAST_STEP=5
                echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; sleep 2; ((STEP--)); continue
            fi
            for i in "${!profile_ids[@]}"; do
                id="${profile_ids[$i]}"
                # Handle old 'title' vs new 'titles' array
                title=$(echo "$p_json" | jq -r ".profiles[\"$id\"] | if .titles then .titles[0].title else .title end")
                # Если всё еще null (бывает в битых JSON) - пишем ID
                [ "$title" == "null" ] || [ -z "$title" ] && title="$id"
                printf " %3d. %s (%s)\n" "$((i+1))" "$title" "$id"
            done
            
            if ! read_selection "${#profile_ids[@]}"; then LAST_STEP=5; ((STEP--)); continue; fi
            idx=$WIZARD_SELECTION
            
            MODEL_ID="${profile_ids[$((idx-1))]}"
            # Повторяем логику для сохранения имени модели
            MODEL_NAME=$(echo "$p_json" | jq -r ".profiles[\"$MODEL_ID\"] | if .titles then .titles[0].title else .title end")
            [ "$MODEL_NAME" == "null" ] && MODEL_NAME="$MODEL_ID"

            # Пакеты (без изменений)
            DEF_PKGS=$(echo "$p_json" | jq -r '.default_packages | join(" ")')
            device_pkgs=$(echo "$p_json" | jq -r ".profiles[\"$MODEL_ID\"].device_packages | join(\" \")")
            pkgs_to_add=""; pkgs_to_remove=""
            for p in $device_pkgs; do if [[ $p == -* ]]; then pkgs_to_remove+=" ${p:1}"; else pkgs_to_add+=" $p"; fi; done
            final_list=""
            for p in $DEF_PKGS; do [[ " $pkgs_to_remove " == *" $p "* ]] || final_list+=" $p"; done
            DEF_PKGS=$(profile_packages <(printf '%s\n' "$p_json") "$MODEL_ID") || { LAST_STEP=5; echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; ((STEP--)); continue; }
            LAST_STEP=5; ((STEP++))
            ;;
        6) # Финализация
            show_header "${L[Step6_Title]}" 6
            folder_html=$(curl -s "$FINAL_URL")
            ib_file=$(echo "$folder_html" | grep -oE '(openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst)' | head -n 1)
            if [ -n "$ib_file" ]; then
                IB_URL="${FINAL_URL}${ib_file}"
                if [ "$SOURCE" == "ImmortalWrt" ]; then
                    echo -e "${C_YEL}${L[Step6_Mirror]}${C_RST}\n 1. PKU (mirrors.pku.edu.cn)\n 2. SJTU (mirrors.sjtug.sjtu.edu.cn)\n 3. $(hui Wizard_Official)\n 4. KyaruCloud (CDN)"
                    while true; do
                        read -r -p "$(hui Wizard_MirrorChoice): " m_sel || exit 1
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

            echo -e "${C_GRY}${L[Step6_DefPkgs]}\n$DEF_PKGS\n${C_RST}"
            printf '%s\n' "$(hui Wizard_ExplainPackages)"
            echo -ne "${C_YEL}${L[Step6_AddPkgs]}: ${C_RST}"
            read -r input_pkgs || exit 1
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

            while true; do
                printf '\n%s\n' "$(hui Wizard_ExplainFilename)"
                echo -ne "${C_GRY}${L[Step6_FileName]} [$def_name]: ${C_RST}"
                read -r input_name || exit 1
                [ "$(echo "$input_name" | tr '[:upper:]' '[:lower:]')" == "z" ] && { STEP=6; ((STEP--)); continue 2; }
                profile_name=$(normalize_profile_name "$input_name" "$def_name") || continue
                conf_path="$PROFILES_DIR/$profile_name.conf"
                if [ -f "$conf_path" ]; then
                    echo -e " ${C_YEL}${L[Step6_Exists]} $conf_path${C_RST}"
                    printf '%s\n' "$(hui Wizard_OverwriteNote)"
                    read -r -p " ${L[Step6_Overwrite]}: " ovr || exit 1
                    [[ "${ovr,,}" == "y" ]] || continue
                    allow_overwrite=yes
                fi
                break
            done

            branch=$([ "$RELEASE" == "snapshots" ] && echo "master" || echo "v$RELEASE")

            content=$(render_profile "$profile_name" "$MODEL_ID" "$SOURCE" "$RELEASE" "$FINAL_COMMON_LIST" "$IB_URL" "$REPO_URL" "$branch" "$TARGET" "$SUBTARGET" "$ARCH") || { echo "${C_RED}$(hui Wizard_RenderFailed)${C_RST}"; ((STEP--)); continue; }
            write_profile_safely "$conf_path" "$content" "$allow_overwrite" || { echo "${C_RED}$(hui Wizard_SaveFailed)${C_RST}"; continue; }
            echo -e "\n${C_GRN}[OK] ${L[Step6_Saved]} $conf_path${C_RST}"
            echo -e "\n${L[FinalAction]}"
            read -r final_act || exit 0
            [[ "$(echo "$final_act" | xargs)" == "0" ]] && exit 0
            STEP=1
            ;;
    esac
done
# checksum:MD5=4dc7ac55fa20fb844292b3ddf0a9570a