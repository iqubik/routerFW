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
        en:ToolPkgs_end) routerfw_tool_value=End ;;
        ru:ToolPkgs_fixed) routerfw_tool_value='v0.1 (фиксированный фильтр)' ;;
        ru:ToolPkgs_rom) routerfw_tool_value='v0.2 (сравнение с прошивкой)' ;;
        ru:ToolPkgs_empty) routerfw_tool_value='Список v0.2 пуст: дополнительных пакетов, установленных вручную, не найдено.' ;;
        ru:ToolPkgs_end) routerfw_tool_value='Конец' ;;
        fa:ToolPkgs_fixed) routerfw_tool_value='v0.1 (پالایش ثابت)' ;;
        fa:ToolPkgs_rom) routerfw_tool_value='v0.2 (مقایسه با میان‌افزار)' ;;
        fa:ToolPkgs_empty) routerfw_tool_value='فهرست v0.2 خالی است: بستهٔ اضافیِ نصب‌شده به‌صورت دستی پیدا نشد.' ;;
        fa:ToolPkgs_end) routerfw_tool_value='پایان' ;;
        zh:ToolPkgs_fixed) routerfw_tool_value='v0.1（固定筛选规则）' ;;
        zh:ToolPkgs_rom) routerfw_tool_value='v0.2（与固件内置列表比较）' ;;
        zh:ToolPkgs_empty) routerfw_tool_value='v0.2 列表为空：未找到额外手动安装的软件包。' ;;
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

# 1. Поиск путей (на разных прошивках они могут быть /usr/lib/opkg или /lib/opkg)
[ -f /usr/lib/opkg/status ] && STATUS="/usr/lib/opkg/status" || STATUS="/lib/opkg/status"
[ -f /rom$STATUS ] && ROM_STATUS="/rom$STATUS" || ROM_STATUS=""

# Временные файлы
TMP_MANUAL="/tmp/pkgs_manual.txt"
TMP_ROM="/tmp/pkgs_rom.txt"

# Собираем пакеты, которые НЕ помечены как Auto-Installed
awk -v RS="" '!/Auto-Installed: yes/ {print $2}' "$STATUS" | sort -u > "$TMP_MANUAL"

printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_fixed)" '-----------------------'
# Ваш проверенный фильтр
cat "$TMP_MANUAL" | grep -vE "^(base-files|busybox|ca-bundle|cgi-common|dropbear|firewall4|fstools|fwtool|getrandom|iwinfo|jshn|jsonfilter|kernel|kmod-.*|libc|libgcc|libiwinfo-lua|libjson-c|libjson-script|liblua|liblucihttp|liblucihttp-lua|libubox|libubus|libubus-lua|libuci-lua|logd|lua|luci|luci-app-firewall|luci-base|luci-lib-base|luci-lib-ip|luci-lib-jsonc|luci-lib-nixio|luci-mod-admin-full|luci-proto-ipv6|luci-proto-ppp|luci-theme-bootstrap|mtd|netifd|odhcp6c|odhcpd-ipv6only|openwrt-keyring|ppp|procd|rpcd|rpcd-mod-file|rpcd-mod-iwinfo|rpcd-mod-luci|rpcd-mod-rrdns|uboot-envtools|ubus|ubusd|uci|uclient-fetch|uhttpd|uhttpd-mod-ubus|usign|wget-ssl|wpad-basic-wolfssl)$" | sort | xargs
echo "-----------------------------------------------------------------"

echo ""

printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_rom)" '-----------------------'
if [ -n "$ROM_STATUS" ]; then
    # Получаем список пакетов из заводской прошивки
    awk '/^Package: / {print $2}' "$ROM_STATUS" | sort -u > "$TMP_ROM"
    
    # Сравниваем через awk (выводим только те, что есть в MANUAL, но нет в ROM)
    awk 'NR==FNR {rom[$1]; next} !($1 in rom)' "$TMP_ROM" "$TMP_MANUAL" > /tmp/pkgs_diff.txt
else
    # Если ROM не найден, берем всё из manual
    cp "$TMP_MANUAL" /tmp/pkgs_diff.txt
fi

# Финальная очистка (удаляем библиотеки с датами, kmod-ы и системные либы)
cat /tmp/pkgs_diff.txt | \
    grep -vE "^kmod-.*" | \
    grep -vE ".*[0-9]{8}.*" | \
    grep -vE "^lib(stdcpp|gcc|atomic|ext2fs|fdisk|blkid|uuid|smartcols|mount|comerr|ss|uuid|json-c|pcre2|pcap|curl|uv|wolfssl|openssl|mbedtls|nl-tiny|blobmsg-json|ubox|ubus|uci|uclient|ucode|udebug|unbound|ustream-openssl|websockets)[0-9]*$" | \
    sort -u | xargs

# Проверка на пустоту
if [ ! -s /tmp/pkgs_diff.txt ]; then
    routerfw_tool_text ToolPkgs_empty
fi

printf '%s %s %s\n' '-----------------------' "$(routerfw_tool_text ToolPkgs_end)" '-----------------------'

# Очистка
rm "$TMP_MANUAL" "$TMP_ROM" /tmp/pkgs_diff.txt 2>/dev/null
# checksum:MD5=2e96c5620a14fab9283e233ffe27a082