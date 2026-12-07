#!/bin/sh
# file: scripts/upgrade.sh
# Скрипт для обновления всех пакетов OpenWrt
# Говорят так делать не очень хорошо, но для домашнего роутера с ограниченным числом пакетов - сойдет.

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
        en:ToolUpgrade_notice) routerfw_tool_value='This updates all OPKG packages with available upgrades. It is not a firmware upgrade; package changes can disrupt a running router.' ;;
        en:ToolUpgrade_fetch) routerfw_tool_value='Step 1: Refreshing package lists…' ;;
        en:ToolUpgrade_apply) routerfw_tool_value='Step 2: Finding and upgrading installed packages…' ;;
        en:ToolUpgrade_done) routerfw_tool_value='Package upgrades complete.' ;;
        en:ToolUpgrade_failed) routerfw_tool_value='Package manager reported an error; see its output above.' ;;
        ru:ToolUpgrade_notice) routerfw_tool_value='Скрипт обновляет все пакеты OPKG, для которых есть новые версии. Это не обновление прошивки; смена пакетов может нарушить работу роутера.' ;;
        ru:ToolUpgrade_fetch) routerfw_tool_value='Шаг 1: Обновляю список пакетов…' ;;
        ru:ToolUpgrade_apply) routerfw_tool_value='Шаг 2: Ищу и обновляю установленные пакеты…' ;;
        ru:ToolUpgrade_done) routerfw_tool_value='Обновление пакетов завершено.' ;;
        ru:ToolUpgrade_failed) routerfw_tool_value='Менеджер пакетов сообщил об ошибке. Подробности выше.' ;;
        fa:ToolUpgrade_notice) routerfw_tool_value='این فرمان همهٔ بسته‌های OPKG دارای نسخهٔ جدید را به‌روزرسانی می‌کند. این ارتقای میان‌افزار نیست و تغییر بسته‌ها ممکن است کار روتر را مختل کند.' ;;
        fa:ToolUpgrade_fetch) routerfw_tool_value='گام ۱: تازه‌سازی فهرست بسته‌ها…' ;;
        fa:ToolUpgrade_apply) routerfw_tool_value='گام ۲: یافتن و به‌روزرسانی بسته‌های نصب‌شده…' ;;
        fa:ToolUpgrade_done) routerfw_tool_value='به‌روزرسانی بسته‌ها تمام شد.' ;;
        fa:ToolUpgrade_failed) routerfw_tool_value='مدیر بسته خطا گزارش کرد؛ خروجی بالا را ببینید.' ;;
        zh:ToolUpgrade_notice) routerfw_tool_value='此操作会升级所有可更新的 OPKG 软件包，并非升级固件。软件包更改可能影响运行中的路由器。' ;;
        zh:ToolUpgrade_fetch) routerfw_tool_value='第 1 步：正在刷新软件包列表……' ;;
        zh:ToolUpgrade_apply) routerfw_tool_value='第 2 步：正在查找并升级已安装的软件包……' ;;
        zh:ToolUpgrade_done) routerfw_tool_value='软件包升级完成。' ;;
        zh:ToolUpgrade_failed) routerfw_tool_value='软件包管理器报告了错误，请查看上方输出。' ;;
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

routerfw_tool_text ToolUpgrade_notice
routerfw_tool_text ToolUpgrade_fetch
opkg update || { routerfw_tool_text ToolUpgrade_failed >&2; exit 1; }

echo ""
routerfw_tool_text ToolUpgrade_apply
UPGRADABLE=$(opkg list-upgradable) || { routerfw_tool_text ToolUpgrade_failed >&2; exit 1; }
printf '%s\n' "$UPGRADABLE" | cut -f 1 -d ' ' | xargs -r opkg upgrade || { routerfw_tool_text ToolUpgrade_failed >&2; exit 1; }

echo ""
routerfw_tool_text ToolUpgrade_done
# checksum:MD5=a411f65200ca8cb9c266f4c70c8ca1d0