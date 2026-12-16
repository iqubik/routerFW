#!/bin/sh
# file: scripts/show_pkgs.sh

# BEGIN GENERATED POSIX TOOL I18N
# Generated from system/lang/tools.*.env.
routerfw_tool_language=${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}
case "$routerfw_tool_language" in
    RU|ru|ru[_-]*|RU[_-]*) routerfw_tool_language=ru ;;
    FA|fa|fa[_-]*|FA[_-]*) routerfw_tool_language=fa ;;
    ZH|zh|zh[_-]*|ZH[_-]*) routerfw_tool_language=zh ;;
    *) routerfw_tool_language=en ;;
esac
routerfw_tool_text() {
    case "$routerfw_tool_language:$1" in
        en:ToolPkgs_fixed) routerfw_tool_value='v0.1 (fixed filter)' ;;
        en:ToolPkgs_rom) routerfw_tool_value='v0.2 (comparison with the firmware)' ;;
        en:ToolPkgs_empty) routerfw_tool_value='The v0.2 list is empty: no additional manually installed packages were found.' ;;
        en:ToolPkgs_read_error) routerfw_tool_value='opkg package database is unavailable: @1@' ;;
        en:ToolPkgs_end) routerfw_tool_value=End ;;
        ru:ToolPkgs_fixed) routerfw_tool_value='v0.1 (фиксированный фильтр)' ;;
        ru:ToolPkgs_rom) routerfw_tool_value='v0.2 (сравнение с прошивкой)' ;;
        ru:ToolPkgs_empty) routerfw_tool_value='Список v0.2 пуст: дополнительных пакетов, установленных вручную, не найдено.' ;;
        ru:ToolPkgs_read_error) routerfw_tool_value='Не удалось прочитать список пакетов opkg: @1@' ;;
        ru:ToolPkgs_end) routerfw_tool_value='Конец' ;;
        fa:ToolPkgs_fixed) routerfw_tool_value='v0.1 (پالایش ثابت)' ;;
        fa:ToolPkgs_rom) routerfw_tool_value='v0.2 (مقایسه با میان‌افزار)' ;;
        fa:ToolPkgs_empty) routerfw_tool_value='فهرست v0.2 خالی است: بستهٔ اضافیِ نصب‌شده به‌صورت دستی پیدا نشد.' ;;
        fa:ToolPkgs_read_error) routerfw_tool_value='خواندن فهرست بسته‌های opkg ممکن نبود: @1@' ;;
        fa:ToolPkgs_end) routerfw_tool_value='پایان' ;;
        zh:ToolPkgs_fixed) routerfw_tool_value='v0.1（固定筛选规则）' ;;
        zh:ToolPkgs_rom) routerfw_tool_value='v0.2（与固件内置列表比较）' ;;
        zh:ToolPkgs_empty) routerfw_tool_value='v0.2 列表为空：未找到额外手动安装的软件包。' ;;
        zh:ToolPkgs_read_error) routerfw_tool_value='无法读取 opkg 软件包列表：@1@' ;;
        zh:ToolPkgs_end) routerfw_tool_value='结束' ;;
        *) printf '[i18n:%s]\n' "$1" >&2; return 1 ;;
    esac
    shift
    # Substitute values literally. A value may itself contain @1@ or backslashes.
    while :; do
        case "$routerfw_tool_value" in
            *@[123]@*)
                routerfw_tool_prefix=${routerfw_tool_value%%@[123]@*}
                printf '%s' "$routerfw_tool_prefix"
                case "${routerfw_tool_value#"$routerfw_tool_prefix"}" in
                    @1@*) printf '%s' "${1-}" ;;
                    @2@*) printf '%s' "${2-}" ;;
                    @3@*) printf '%s' "${3-}" ;;
                esac
                routerfw_tool_value=${routerfw_tool_value#*@[123]@}
                ;;
            *) printf '%s\n' "$routerfw_tool_value"; return 0 ;;
        esac
    done
}
# END GENERATED POSIX TOOL I18N

# База opkg есть не на каждом устройстве (например, на прошивках с APK).
# Отсутствие или ошибка чтения базы не означают «нет установленных пакетов».
for STATUS in /usr/lib/opkg/status /lib/opkg/status; do
    [ -f "$STATUS" ] && [ -r "$STATUS" ] && break
done
if [ ! -f "$STATUS" ] || [ ! -r "$STATUS" ]; then
    routerfw_tool_text ToolPkgs_read_error "$STATUS" >&2
    exit 1
fi

work=$(mktemp -d "${TMPDIR:-/tmp}/routerfw-pkgs.XXXXXXXX") || exit 1
trap 'rm -f -- "$work/manual" "$work/rom" "$work/diff" "$work/visible"; rmdir -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
TMP_MANUAL="$work/manual"
TMP_ROM="$work/rom"
TMP_DIFF="$work/diff"
TMP_VISIBLE="$work/visible"

# Удалённый пакет может остаться в базе с config-files или not-installed.
# У старых записей без Status сохраняем прежнее поведение.
read_packages() {
    awk -v RS='' -F '\n' -v manual="$2" '{
    pkg = ""; auto = 0; installed = 1
    for (i = 1; i <= NF; i++) {
        if ($i ~ /^Package:[[:space:]]+/) {
            pkg = $i; sub(/^Package:[[:space:]]+/, "", pkg)
        }
        if ($i ~ /^Status:/) installed = ($i ~ /[[:space:]]installed[[:space:]]*$/)
        if ($i ~ /^Auto-Installed:[[:space:]]+yes[[:space:]]*$/) auto = 1
    }
    if (installed && (!manual || !auto) && pkg != "") print pkg
    }' "$1"
}

if ! read_packages "$STATUS" 1 > "$TMP_MANUAL"; then
    routerfw_tool_text ToolPkgs_read_error "$STATUS" >&2
    exit 1
fi

printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_fixed)" '-----------------------'
grep -vE "^(base-files|busybox|ca-bundle|cgi-common|dropbear|firewall4|fstools|fwtool|getrandom|iwinfo|jshn|jsonfilter|kernel|kmod-.*|libc|libgcc|libiwinfo-lua|libjson-c|libjson-script|liblua|liblucihttp|liblucihttp-lua|libubox|libubus|libubus-lua|libuci-lua|logd|lua|luci|luci-app-firewall|luci-base|luci-lib-base|luci-lib-ip|luci-lib-jsonc|luci-lib-nixio|luci-mod-admin-full|luci-proto-ipv6|luci-proto-ppp|luci-theme-bootstrap|mtd|netifd|odhcp6c|odhcpd-ipv6only|openwrt-keyring|ppp|procd|rpcd|rpcd-mod-file|rpcd-mod-iwinfo|rpcd-mod-luci|rpcd-mod-rrdns|uboot-envtools|ubus|ubusd|uci|uclient-fetch|uhttpd|uhttpd-mod-ubus|usign|wget-ssl|wpad-basic-wolfssl)$" "$TMP_MANUAL" | LC_ALL=C sort -u | xargs
echo "-----------------------------------------------------------------"
echo ""

printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_rom)" '-----------------------'
ROM_STATUS="/rom$STATUS"
if [ -e "$ROM_STATUS" ]; then
    if ! read_packages "$ROM_STATUS" 0 > "$TMP_ROM"; then
        routerfw_tool_text ToolPkgs_read_error "$ROM_STATUS" >&2
        exit 1
    fi
    # FILENAME работает и для пустой ROM-базы: NR==FNR принимает второй файл за первый.
    awk 'FILENAME == ARGV[1] {rom[$1]; next} !($1 in rom)' "$TMP_ROM" "$TMP_MANUAL" > "$TMP_DIFF" || exit 1
else
    cp "$TMP_MANUAL" "$TMP_DIFF" || exit 1
fi
# Проверяем уже отфильтрованный список, а не промежуточный diff.
cat "$TMP_DIFF" | \
    grep -vE "^kmod-.*" | \
    grep -vE ".*[0-9]{8}.*" | \
    grep -vE "^lib(stdcpp|gcc|atomic|ext2fs|fdisk|blkid|uuid|smartcols|mount|comerr|ss|uuid|json-c|pcre2|pcap|curl|uv|wolfssl|openssl|mbedtls|nl-tiny|blobmsg-json|ubox|ubus|uci|uclient|ucode|udebug|unbound|ustream-openssl|websockets)[0-9]*$" | \
    LC_ALL=C sort -u > "$TMP_VISIBLE"
if [ -s "$TMP_VISIBLE" ]; then
    xargs < "$TMP_VISIBLE"
else
    routerfw_tool_text ToolPkgs_empty
fi
printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_end)" '-----------------------'
# checksum:MD5=81d569a404dcf4579f84d5fc61dd5f9c