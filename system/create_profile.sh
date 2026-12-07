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
hui_init "$Lang"

# --- ПРОВЕРКА ЗАВИСИМОСТЕЙ ---
if [ "${1:-}" != --contract-test ]; then
for cmd in curl jq; do
    if ! command -v $cmd &> /dev/null; then
        echo -e "${C_RED}$(hui Wizard_Dependency "Error: '$cmd' not found. Install it (sudo apt install $cmd)" "$cmd")${C_RST}"
        exit 1
    fi
done
fi

# --- СЛОВАРЬ ---
declare -A L
if [ "$Lang" == "RU" ]; then
    L[HeaderTitle]="UNIVERSAL Profile Creator (v2.30 UX++)"
    L[StructureLabel]="СТРУКТУРА ТИПОВОГО ИМЕНИ ПРОШИВКИ:"
    L[PathLabel]="ПУТЬ: "
    L[PromptSelect]="Выберите номер"
    L[PromptBack]="Назад"
    L[PromptExit]="Выход"
    L[ErrInput]="Ошибка: Некорректный ввод."
    L[Step1_Title]="Шаг 1: Выбор источника прошивки"
    L[Step1_OW]="OpenWrt (Официальная, стабильная)"
    L[Step1_IW]="ImmortalWrt (Больше пакетов, оптимизации)"
    L[Step2_Title]="Шаг 2: Выбор релиза"
    L[Step2_Fetch]="Получение списка..."
    L[Step3_Title]="Шаг 3: Выбор Target"
    L[Step4_Title]="Шаг 4: Выбор Subtarget"
    L[Step5_Title]="Шаг 5: Выбор модели устройства"
    L[Step5_Err]="Ошибка загрузки profiles.json."
    L[Step6_Title]="Шаг 6: Финализация"
    L[Step6_ErrIB]="ОШИБКА: ImageBuilder не найден!"
    L[Step6_Mirror]="Откуда скачать ImageBuilder? Меняется только сервер загрузки, не версия и не устройство:"
    L[Step6_DefPkgs]="Пакеты по умолчанию:"
    L[Step6_AddPkgs]="Дополнительные пакеты через пробел (Enter: добавить luci, Z: назад)"
    L[Step6_FileName]="Имя файла без .conf (Enter: имя в скобках, Z: назад)"
    L[Step6_Exists]="[!] Профиль уже существует:"
    L[Step6_Overwrite]="Заменить существующий профиль? y: заменить; Enter: сохранить старый и выбрать другое имя"
    L[Step6_Saved]="Конфиг успешно сохранен:"
    L[FinalAction]="Enter: создать ещё один профиль; 0: выйти"
else
    L[HeaderTitle]="UNIVERSAL Profile Creator (v2.30 UX+)"
    L[StructureLabel]="TYPICAL FIRMWARE FILENAME STRUCTURE:"
    L[PathLabel]="PATH: "
    L[PromptSelect]="Select number"
    L[PromptBack]="Back"
    L[PromptExit]="Exit"
    L[ErrInput]="Error: Invalid input."
    L[Step1_Title]="Step 1: Firmware Source Selection"
    L[Step1_OW]="OpenWrt (Official, stable)"
    L[Step1_IW]="ImmortalWrt (More packages, optimized)"
    L[Step2_Title]="Step 2: Release Selection"
    L[Step2_Fetch]="Fetching list..."
    L[Step3_Title]="Step 3: Target Selection"
    L[Step4_Title]="Step 4: Subtarget Selection"
    L[Step5_Title]="Step 5: Device Model Selection"
    L[Step5_Err]="Error loading profiles.json."
    L[Step6_Title]="Step 6: Finalization"
    L[Step6_ErrIB]="ERROR: ImageBuilder not found!"
    L[Step6_Mirror]="Where should ImageBuilder be downloaded from? Only the download server changes, not the release or device:"
    L[Step6_DefPkgs]="Default packages:"
    L[Step6_AddPkgs]="Additional package names separated by spaces (Enter: add luci; Z: go back)"
    L[Step6_FileName]="Profile filename without .conf (Enter: use the name in brackets; Z: go back)"
    L[Step6_Exists]="[!] Profile already exists:"
    L[Step6_Overwrite]="Replace the existing profile? y: replace; Enter: keep it and choose a different name"
    L[Step6_Saved]="Config successfully saved:"
    L[FinalAction]="Enter: create another profile; 0: exit"
fi
for key in "${!L[@]}"; do
    L[$key]=$(hui "Wizard_$key" "${L[$key]}")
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

read_selection() {
    local max=$1
    local allow_back=${2:-true}
    while true; do
        echo -ne "\n${C_YEL}${L[PromptSelect]} (1-$max)"
        [ "$allow_back" == "true" ] && echo -ne ", [Z] ${L[PromptBack]}"
        echo -ne ", [0] ${L[PromptExit]}: ${C_RST}"
        read -r input_val
        input_val=$(echo "$input_val" | xargs)
        [ "$input_val" == "0" ] && exit 0
        input_val_lower=$(echo "$input_val" | tr '[:upper:]' '[:lower:]')
        [ "$allow_back" == "true" ] && [ "$input_val_lower" == "z" ] && return 255
        if [[ "$input_val" =~ ^[0-9]+$ ]] && [ "$input_val" -ge 1 ] && [ "$input_val" -le "$max" ]; then
            return "$input_val"
        fi
        echo -e "${C_RED}${L[ErrInput]}${C_RST}"
    done
}

source_details() {
    case "$1" in
        OpenWrt) printf '%s\n' 'https://downloads.openwrt.org' 'https://github.com/openwrt/openwrt.git' ;;
        ImmortalWrt) printf '%s\n' 'https://downloads.immortalwrt.org' 'https://github.com/immortalwrt/immortalwrt.git' ;;
        *) printf '%s\n' "$(hui Wizard_SourceUnsupported "Unsupported firmware source: $1" "$1")" >&2; return 2 ;;
    esac
}

target_arch() {
    case "$1" in
        ramips) echo mipsel_24kc ;;
        ath79|ar71xx|lantiq|realtek) echo mips_24kc ;;
        x86) [ "$2" = 64 ] && echo x86_64 || echo i386_pentium4 ;;
        mediatek) [[ "$2" =~ mt798|mt7622|filogic ]] && echo aarch64_cortex-a53 || { [ "$2" = mt7623 ] && echo arm_cortex-a7_neon-vfpv4 || { printf '%s\n' "$(hui Wizard_TargetUnsupported "Unsupported target architecture: $1/$2" "$1" "$2")" >&2; return 2; }; } ;;
        mvebu) [ "$2" = cortexa72 ] && echo aarch64_cortex-a72 || echo arm_cortex-a9_vfpv3-d16 ;;
        ipq40xx) echo arm_cortex-a7_neon-vfpv4 ;;
        ipq806x) echo arm_cortex-a15_neon-vfpv4 ;;
        rockchip) echo aarch64_generic ;;
        bcm27xx) [ "$2" = bcm2711 ] && echo aarch64_cortex-a72 || { [ "$2" = bcm2710 ] && echo aarch64_cortex-a53 || echo arm_arm1176jzf-s_vfp; } ;;
        sunxi) echo arm_cortex-a7_neon-vfpv4 ;;
        layerscape) [ "$2" = 64b ] && echo aarch64_generic || echo arm_cortex-a7_neon-vfpv4 ;;
        *64*) echo aarch64_generic ;;
        *) printf '%s\n' "$(hui Wizard_TargetUnsupported "Unsupported target architecture: $1/$2" "$1" "$2")" >&2; return 2 ;;
    esac
}

profile_packages() {
    local profile_json="$1" model_id="$2"
    jq -er --arg id "$model_id" 'if (.default_packages | type) != "array" or (.profiles | type) != "object" or .profiles[$id] == null then error("invalid profiles.json or missing profile") else ((.default_packages - [.profiles[$id].device_packages[]? | select(startswith("-")) | ltrimstr("-")]) + [.profiles[$id].device_packages[]? | select(startswith("-") | not)] | unique | join(" ")) end' "$profile_json"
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
    [ -d "$(dirname "$path")" ] || { printf '%s\n' "$(hui Wizard_NoOutputDirectory "Profile output directory is missing")" >&2; return 2; }
    [ ! -e "$path" ] || [ "$allow_overwrite" = yes ] || { printf '%s\n' "$(hui Wizard_OverwriteUnauthorized "Profile already exists; overwrite was not authorized")" >&2; return 2; }
    tmp_file=$(mktemp "${path}.tmp.XXXXXX") || return 2
    if ! printf '%s\n' "$content" >"$tmp_file"; then rm -f -- "$tmp_file"; return 2; fi
    if [ "$allow_overwrite" = yes ]; then
        mv -f -- "$tmp_file" "$path"
    else
        if ! ln -- "$tmp_file" "$path"; then rm -f -- "$tmp_file"; printf '%s\n' "$(hui Wizard_OverwriteUnauthorized "Profile already exists; overwrite was not authorized")" >&2; return 2; fi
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
            echo " 1. ${L[Step1_OW]}"; echo " 2. ${L[Step1_IW]}"
            read_selection 2 false; sel=$?
            [ $sel -eq 1 ] && SOURCE="OpenWrt" || SOURCE="ImmortalWrt"
            mapfile -t source_data < <(source_details "$SOURCE") || exit 2
            BASE_URL="${source_data[0]}"; REPO_URL="${source_data[1]}"
            LAST_STEP=1; ((STEP++))
            ;;
        2) # Выбор релиза
            RELEASE=""; show_header "${L[Step2_Title]} ($SOURCE)" 2
            echo -e "${L[Step2_Fetch]}"
            html=$(curl -s "$BASE_URL/releases/")
            # Парсинг ссылок вида "23.05.0/" или "snapshots/"
            releases=($(echo "$html" | grep -oE 'href="([0-9]{2}\.[0-9]{2}\.[^"/]+/|snapshots/)"' | sed -E 's/href="([^"/]+)\/?"/\1/' | sort -rV | uniq))
            for i in "${!releases[@]}"; do printf " %2d. %s\n" "$((i+1))" "${releases[$i]}"; done
            read_selection "${#releases[@]}"; idx=$?
            if [ $idx -eq 255 ]; then ((STEP--)); continue; fi
            RELEASE="${releases[$((idx-1))]}"; LAST_STEP=2; ((STEP++))
            ;;
        3) # Выбор Target
            TARGET=""; show_header "${L[Step3_Title]}" 3
            [ "$RELEASE" == "snapshots" ] && t_url="$BASE_URL/snapshots/targets/" || t_url="$BASE_URL/releases/$RELEASE/targets/"
            html=$(curl -s "$t_url")
            targets=($(echo "$html" | grep -oE 'href="([^"\./ ]+/)"' | sed 's/href="//;s/\/"//' | grep -vE 'backups|kmodindex|parent'))
            for i in "${!targets[@]}"; do printf " %2d. %s\n" "$((i+1))" "${targets[$i]}"; done
            read_selection "${#targets[@]}"; idx=$?
            if [ $idx -eq 255 ]; then ((STEP--)); continue; fi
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
                for i in "${!subtargets[@]}"; do printf " %2d. %s\n" "$((i+1))" "${subtargets[$i]}"; done
                read_selection "${#subtargets[@]}"; idx=$?
                if [ $idx -eq 255 ]; then ((STEP--)); continue; fi
                SUBTARGET="${subtargets[$((idx-1))]}"; LAST_STEP=4; ((STEP++))
            fi
            ;;
        5) # Модель и Пакеты
            MODEL_ID=""; MODEL_NAME=""; show_header "${L[Step5_Title]}" 5
            FINAL_URL="${FINAL_BASE_URL}${SUBTARGET}/"
            p_json=$(curl -s "${FINAL_URL}profiles.json")
            if [ -z "$p_json" ] || [ "$p_json" == "null" ]; then 
                echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; sleep 2; ((STEP--)); continue; 
            fi
            
            # Получаем ID профилей
            profile_ids=($(echo "$p_json" | jq -r '.profiles | keys[]' | sort))
            for i in "${!profile_ids[@]}"; do
                id="${profile_ids[$i]}"
                # Handle old 'title' vs new 'titles' array
                title=$(echo "$p_json" | jq -r ".profiles[\"$id\"] | if .titles then .titles[0].title else .title end")
                # Если всё еще null (бывает в битых JSON) - пишем ID
                [ "$title" == "null" ] || [ -z "$title" ] && title="$id"
                printf " %3d. %s (%s)\n" "$((i+1))" "$title" "$id"
            done
            
            read_selection "${#profile_ids[@]}"; idx=$?
            if [ $idx -eq 255 ]; then LAST_STEP=5; ((STEP--)); continue; fi
            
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
            DEF_PKGS=$(profile_packages <(printf '%s\n' "$p_json") "$MODEL_ID") || { echo -e "${C_RED}${L[Step5_Err]}${C_RST}"; ((STEP--)); continue; }
            LAST_STEP=5; ((STEP++))
            ;;
        6) # Финализация
            show_header "${L[Step6_Title]}" 6
            folder_html=$(curl -s "$FINAL_URL")
            ib_file=$(echo "$folder_html" | grep -oE '(openwrt|immortalwrt)-imagebuilder-[^"]+\.tar\.(xz|zst)' | head -n 1)
            if [ -n "$ib_file" ]; then
                IB_URL="${FINAL_URL}${ib_file}"
                if [ "$SOURCE" == "ImmortalWrt" ]; then
                    echo -e "${C_YEL}${L[Step6_Mirror]}${C_RST}\n 1. PKU (mirrors.pku.edu.cn)\n 2. SJTU (mirrors.sjtug.sjtu.edu.cn)\n 3. $(hui Wizard_Official Official)\n 4. KyaruCloud (CDN)"
                    mirror_prompt="Choose 1–4 (Enter: 1, PKU)"
                    if [ "$Lang" = RU ]; then mirror_prompt="Выберите 1–4 (Enter: 1, PKU)"; fi
                    read -r -p "$(hui Wizard_MirrorChoice "$mirror_prompt"): " m_sel
                    case "${m_sel:-1}" in
                        2) IB_URL="${IB_URL/downloads.immortalwrt.org/mirrors.sjtug.sjtu.edu.cn/immortalwrt}" ;;
                        3) ;; # Official — не меняем
                        4) IB_URL="${IB_URL/downloads.immortalwrt.org/immortalwrt.kyarucloud.moe}" ;;
                        *) IB_URL="${IB_URL/downloads.immortalwrt.org/mirrors.pku.edu.cn/immortalwrt}" ;;
                    esac
                fi
            else
                echo -e "${C_RED}${L[Step6_ErrIB]}${C_RST}"
                ib_continue="Press Enter to return to device selection"
                if [ "$Lang" = RU ]; then ib_continue="Нажмите Enter, чтобы вернуться к выбору устройства"; fi
                read -r -p "$(hui Wizard_ReturnDevice "$ib_continue") " _
                ((STEP--)); continue
            fi

            echo -e "${C_GRY}${L[Step6_DefPkgs]}\n$DEF_PKGS\n${C_RST}"
            echo -ne "${C_YEL}${L[Step6_AddPkgs]}: ${C_RST}"
            read -r input_pkgs
            [ "$(echo "$input_pkgs" | tr '[:upper:]' '[:lower:]')" == "z" ] && { STEP=6; ((STEP--)); continue; }
            
            # Объединяем всё в одну строку COMMON_LIST (как в образце)
            [ -z "$input_pkgs" ] && extra="luci" || extra="$input_pkgs"
            FINAL_COMMON_LIST=$(echo "$DEF_PKGS $extra" | xargs -n1 | sort -u | xargs)

            # Полный Маппинг архитектуры (Mirror PS1)
            ARCH=$(target_arch "$TARGET" "$SUBTARGET") || { echo -e "${C_RED}$(hui Wizard_UnsupportedArch "Unsupported architecture; profile not written.")${C_RST}"; ((STEP--)); continue; }

            # Имя файла (Полное)
            ver_clean=$(echo "$RELEASE" | sed 's/\.//g;s/snapshots/snap/')
            src_short=$([ "$SOURCE" == "ImmortalWrt" ] && echo "iw" || echo "ow")
            mod_clean=$(echo "$MODEL_ID" | tr '-' '_')
            def_name="${mod_clean}_${ver_clean}_${src_short}_full"
            allow_overwrite=no

            while true; do
                echo -ne "\n${C_GRY}${L[Step6_FileName]} [$def_name]: ${C_RST}"
                read -r input_name
                [ "$(echo "$input_name" | tr '[:upper:]' '[:lower:]')" == "z" ] && { STEP=6; ((STEP--)); continue 2; }
                [ -z "$input_name" ] && profile_name="$def_name" || profile_name=$(echo "$input_name" | tr '[:upper:]' '[:lower:]' | sed -E 's/[[:space:]\-\.]+/_/g;s/[^a-z0-9_]//g')
                conf_path="$PROFILES_DIR/$profile_name.conf"
                if [ -f "$conf_path" ]; then
                    echo -e " ${C_YEL}${L[Step6_Exists]} $conf_path${C_RST}"
                    read -r -p " ${L[Step6_Overwrite]}: " ovr
                    [[ "$ovr" == "y" ]] || continue
                    allow_overwrite=yes
                fi
                break
            done

            branch=$([ "$RELEASE" == "snapshots" ] && echo "master" || echo "v$RELEASE")

            content=$(render_profile "$profile_name" "$MODEL_ID" "$SOURCE" "$RELEASE" "$FINAL_COMMON_LIST" "$IB_URL" "$REPO_URL" "$branch" "$TARGET" "$SUBTARGET" "$ARCH") || { echo "${C_RED}$(hui Wizard_RenderFailed "Profile render failed")${C_RST}"; ((STEP--)); continue; }
            write_profile_safely "$conf_path" "$content" "$allow_overwrite" || { echo "${C_RED}$(hui Wizard_SaveFailed "Profile save failed")${C_RST}"; continue; }
            echo -e "\n${C_GRN}[OK] ${L[Step6_Saved]} $conf_path${C_RST}"
            echo -e "\n${L[FinalAction]}"
            read -r final_act
            [[ "$(echo "$final_act" | xargs)" == "0" ]] && exit 0
            STEP=1
            ;;
    esac
done
# checksum:MD5=436c3119381255399249e19474938495