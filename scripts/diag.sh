#!/bin/sh
# file: scripts/diag.sh
# прямое выполнение на роутере: wget -qO- https://raw.githubusercontent.com/iqubik/routerFW/main/scripts/diag.sh | sh
# ==============================================================================
#  OpenWrt Universal Diagnostic Tool
#  Version: v1.7 (Audited Edition)
#  Description: Generates a comprehensive system health report in Markdown.
#               Designed for debugging network, wireless, and routing issues.
#               Automatically sanitizes passwords, keys, and sensitive data.
# ==============================================================================
#
#  TABLE OF CONTENTS:
#  1. SYSTEM & HARDWARE ....... Board info, Uptime, Load averages, RAM, Storage
#  2. INTERFACES (L1/L2) ...... Link speed/duplex, DSA/VLAN config, Port errors
#  3. ROUTING & CONNECTIVITY .. Routing table, ARP, Ping/DNS/HTTP checks, VPN rules
#  4. FIREWALL & TRAFFIC ...... Flow Offloading (HW/SW), Conntrack, NFT counters
#  5. PROCESSES & PACKAGES .... Installed packages, Service status, Top CPU consumers
#  6. WIRELESS HEALTH ......... Signal stats, Channel utilization (Survey), Mesh info
#  7. CONFIGURATION ........... Sanitized UCI exports (network, wireless, firewall, etc.)
#  8. LOGS .................... Critical Kernel errors (dmesg) and System logs
#
# ==============================================================================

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
        en:ToolDiag_title) routerfw_tool_value='Diagnostic report: @1@ (v7)' ;;
        en:ToolDiag_date) routerfw_tool_value='Date: @1@' ;;
        en:ToolDiag_resources) routerfw_tool_value='System resources' ;;
        en:ToolDiag_memory) routerfw_tool_value='Memory details:' ;;
        en:ToolDiag_storage) routerfw_tool_value=Storage: ;;
        en:ToolDiag_physical) routerfw_tool_value='Physical interfaces and switch' ;;
        en:ToolDiag_link) routerfw_tool_value='Physical link status (sysfs):' ;;
        en:ToolDiag_link_up) routerfw_tool_value='@1@: UP | Speed: @2@ Mbps | Duplex: @3@' ;;
        en:ToolDiag_bridge) routerfw_tool_value='Bridge VLANs (DSA configuration):' ;;
        en:ToolDiag_interface_errors) routerfw_tool_value='Interface errors:' ;;
        en:ToolDiag_routing) routerfw_tool_value='Routing and connectivity' ;;
        en:ToolDiag_policy) routerfw_tool_value='Policy routing (Zapret/VPN):' ;;
        en:ToolDiag_neighbors) routerfw_tool_value='Neighbors (ARP):' ;;
        en:ToolDiag_connectivity) routerfw_tool_value='Connectivity checks:' ;;
        en:ToolDiag_ping) routerfw_tool_value='IP ping (1.1.1.1): @1@' ;;
        en:ToolDiag_dns) routerfw_tool_value='DNS check (google.com)' ;;
        en:ToolDiag_dns_result) routerfw_tool_value='DNS resolution: @1@' ;;
        en:ToolDiag_http) routerfw_tool_value='HTTP check' ;;
        en:ToolDiag_http_ok) routerfw_tool_value='HTTP connection: OK (code: @1@)' ;;
        en:ToolDiag_http_fail) routerfw_tool_value='HTTP connection: failed (result: @1@)' ;;
        en:ToolDiag_http_retry) routerfw_tool_value='Checking google.com again with verbose diagnostics…' ;;
        en:ToolDiag_http_skip) routerfw_tool_value='curl is unavailable; HTTP check skipped.' ;;
        en:ToolDiag_firewall) routerfw_tool_value='Firewall and traffic' ;;
        en:ToolDiag_flow) routerfw_tool_value='Flow offloading configuration: @1@' ;;
        en:ToolDiag_disabled) routerfw_tool_value='Disabled or unknown' ;;
        en:ToolDiag_flow_probe) routerfw_tool_value='Actual offloading status:' ;;
        en:ToolDiag_sw_loaded) routerfw_tool_value='Software offload module (xt_flowoffload): loaded (references: @1@)' ;;
        en:ToolDiag_sw_not_loaded) routerfw_tool_value='Software offload module (xt_flowoffload): not loaded' ;;
        en:ToolDiag_hw) routerfw_tool_value='Hardware offload flags (eth0 sample):' ;;
        en:ToolDiag_conntrack) routerfw_tool_value='Connection tracking (Conntrack):' ;;
        en:ToolDiag_unavailable) routerfw_tool_value=Unavailable ;;
        en:ToolDiag_nft) routerfw_tool_value='NFT traffic counters (top 20 rules):' ;;
        en:ToolDiag_software) routerfw_tool_value='Software and processes' ;;
        en:ToolDiag_packages) routerfw_tool_value='Installed key packages:' ;;
        en:ToolDiag_services) routerfw_tool_value='Service status:' ;;
        en:ToolDiag_service_stopped) routerfw_tool_value='not running' ;;
        en:ToolDiag_service_missing) routerfw_tool_value='@1@: not installed' ;;
        en:ToolDiag_processes) routerfw_tool_value='Selected processes:' ;;
        en:ToolDiag_cpu) routerfw_tool_value='Processes using the most CPU:' ;;
        en:ToolDiag_wireless) routerfw_tool_value='Wi-Fi and mesh status' ;;
        en:ToolDiag_survey) routerfw_tool_value='Channel utilization (survey):' ;;
        en:ToolDiag_freq) routerfw_tool_value=Frequency ;;
        en:ToolDiag_noise) routerfw_tool_value=Noise ;;
        en:ToolDiag_load) routerfw_tool_value='Channel utilization' ;;
        en:ToolDiag_usteer) routerfw_tool_value='Usteer information:' ;;
        en:ToolDiag_config) routerfw_tool_value=Configuration ;;
        en:ToolDiag_logs) routerfw_tool_value='Critical logs' ;;
        en:ToolDiag_kernel) routerfw_tool_value='Kernel (errors and warnings)' ;;
        en:ToolDiag_events) routerfw_tool_value='System events (filtered)' ;;
        en:ToolDiag_done) routerfw_tool_value='Report saved: @1@' ;;
        en:ToolDiag_private) routerfw_tool_value='Before sharing, review the report for addresses and other private information.' ;;
        ru:ToolDiag_title) routerfw_tool_value='Отчёт диагностики: @1@ (v7)' ;;
        ru:ToolDiag_date) routerfw_tool_value='Дата: @1@' ;;
        ru:ToolDiag_resources) routerfw_tool_value='Системные ресурсы' ;;
        ru:ToolDiag_memory) routerfw_tool_value='Сведения о памяти:' ;;
        ru:ToolDiag_storage) routerfw_tool_value='Накопители:' ;;
        ru:ToolDiag_physical) routerfw_tool_value='Физические интерфейсы и коммутатор' ;;
        ru:ToolDiag_link) routerfw_tool_value='Состояние физического подключения (sysfs):' ;;
        ru:ToolDiag_link_up) routerfw_tool_value='@1@: активно | Скорость: @2@ Мбит/с | Дуплекс: @3@' ;;
        ru:ToolDiag_bridge) routerfw_tool_value='VLAN моста (конфигурация DSA):' ;;
        ru:ToolDiag_interface_errors) routerfw_tool_value='Ошибки интерфейсов:' ;;
        ru:ToolDiag_routing) routerfw_tool_value='Маршрутизация и подключение' ;;
        ru:ToolDiag_policy) routerfw_tool_value='Маршрутизация по правилам (Zapret/VPN):' ;;
        ru:ToolDiag_neighbors) routerfw_tool_value='Соседи (ARP):' ;;
        ru:ToolDiag_connectivity) routerfw_tool_value='Проверка подключения:' ;;
        ru:ToolDiag_ping) routerfw_tool_value='Проверка IP (ping 1.1.1.1): @1@' ;;
        ru:ToolDiag_dns) routerfw_tool_value='Проверка DNS (google.com)' ;;
        ru:ToolDiag_dns_result) routerfw_tool_value='Разрешение DNS: @1@' ;;
        ru:ToolDiag_http) routerfw_tool_value='Проверка HTTP' ;;
        ru:ToolDiag_http_ok) routerfw_tool_value='Подключение HTTP: успешно (код: @1@)' ;;
        ru:ToolDiag_http_fail) routerfw_tool_value='Подключение HTTP: ошибка (результат: @1@)' ;;
        ru:ToolDiag_http_retry) routerfw_tool_value='Повторная проверка google.com с подробной диагностикой…' ;;
        ru:ToolDiag_http_skip) routerfw_tool_value='Утилита curl не найдена. Проверка HTTP пропущена.' ;;
        ru:ToolDiag_firewall) routerfw_tool_value='Межсетевой экран и трафик' ;;
        ru:ToolDiag_flow) routerfw_tool_value='Настройка ускорения потоков: @1@' ;;
        ru:ToolDiag_disabled) routerfw_tool_value='Отключено или неизвестно' ;;
        ru:ToolDiag_flow_probe) routerfw_tool_value='Фактическое состояние ускорения:' ;;
        ru:ToolDiag_sw_loaded) routerfw_tool_value='Модуль программного ускорения (xt_flowoffload): загружен (ссылок: @1@)' ;;
        ru:ToolDiag_sw_not_loaded) routerfw_tool_value='Модуль программного ускорения (xt_flowoffload): не загружен' ;;
        ru:ToolDiag_hw) routerfw_tool_value='Флаги аппаратного ускорения (для eth0):' ;;
        ru:ToolDiag_conntrack) routerfw_tool_value='Отслеживание соединений (Conntrack):' ;;
        ru:ToolDiag_unavailable) routerfw_tool_value='Нет данных' ;;
        ru:ToolDiag_nft) routerfw_tool_value='Счётчики трафика NFT (20 первых правил):' ;;
        ru:ToolDiag_software) routerfw_tool_value='Программы и процессы' ;;
        ru:ToolDiag_packages) routerfw_tool_value='Основные установленные пакеты:' ;;
        ru:ToolDiag_services) routerfw_tool_value='Состояние служб:' ;;
        ru:ToolDiag_service_stopped) routerfw_tool_value='не запущена' ;;
        ru:ToolDiag_service_missing) routerfw_tool_value='@1@: не установлена' ;;
        ru:ToolDiag_processes) routerfw_tool_value='Выбранные процессы:' ;;
        ru:ToolDiag_cpu) routerfw_tool_value='Процессы с наибольшей загрузкой CPU:' ;;
        ru:ToolDiag_wireless) routerfw_tool_value='Состояние Wi-Fi и ячеистой сети' ;;
        ru:ToolDiag_survey) routerfw_tool_value='Загрузка каналов (survey):' ;;
        ru:ToolDiag_freq) routerfw_tool_value='Частота' ;;
        ru:ToolDiag_noise) routerfw_tool_value='Шум' ;;
        ru:ToolDiag_load) routerfw_tool_value='Занятость канала' ;;
        ru:ToolDiag_usteer) routerfw_tool_value='Сведения об Usteer:' ;;
        ru:ToolDiag_config) routerfw_tool_value='Конфигурация' ;;
        ru:ToolDiag_logs) routerfw_tool_value='Критические журналы' ;;
        ru:ToolDiag_kernel) routerfw_tool_value='Ядро (ошибки и предупреждения)' ;;
        ru:ToolDiag_events) routerfw_tool_value='Системные события (с фильтром)' ;;
        ru:ToolDiag_done) routerfw_tool_value='Отчёт сохранён: @1@' ;;
        ru:ToolDiag_private) routerfw_tool_value='Перед отправкой проверьте, нет ли в отчёте адресов и других приватных данных.' ;;
        fa:ToolDiag_title) routerfw_tool_value='گزارش عیب‌یابی: @1@ (v7)' ;;
        fa:ToolDiag_date) routerfw_tool_value='تاریخ: @1@' ;;
        fa:ToolDiag_resources) routerfw_tool_value='منابع سامانه' ;;
        fa:ToolDiag_memory) routerfw_tool_value='جزئیات حافظه:' ;;
        fa:ToolDiag_storage) routerfw_tool_value='فضای ذخیره‌سازی:' ;;
        fa:ToolDiag_physical) routerfw_tool_value='رابط‌های فیزیکی و سوئیچ' ;;
        fa:ToolDiag_link) routerfw_tool_value='وضعیت پیوند فیزیکی (sysfs):' ;;
        fa:ToolDiag_link_up) routerfw_tool_value='@1@: فعال | سرعت: @2@ مگابیت‌برثانیه | حالت دوطرفه: @3@' ;;
        fa:ToolDiag_bridge) routerfw_tool_value='شبکه‌های VLAN پل (پیکربندی DSA):' ;;
        fa:ToolDiag_interface_errors) routerfw_tool_value='خطاهای رابط‌ها:' ;;
        fa:ToolDiag_routing) routerfw_tool_value='مسیریابی و اتصال' ;;
        fa:ToolDiag_policy) routerfw_tool_value='مسیریابی مبتنی بر سیاست (Zapret/VPN):' ;;
        fa:ToolDiag_neighbors) routerfw_tool_value='همسایه‌ها (ARP):' ;;
        fa:ToolDiag_connectivity) routerfw_tool_value='آزمون‌های اتصال:' ;;
        fa:ToolDiag_ping) routerfw_tool_value='آزمون IP (پینگ 1.1.1.1): @1@' ;;
        fa:ToolDiag_dns) routerfw_tool_value='آزمون DNS (google.com)' ;;
        fa:ToolDiag_dns_result) routerfw_tool_value='نتیجهٔ DNS: @1@' ;;
        fa:ToolDiag_http) routerfw_tool_value='آزمون HTTP' ;;
        fa:ToolDiag_http_ok) routerfw_tool_value='اتصال HTTP: موفق (کد: @1@)' ;;
        fa:ToolDiag_http_fail) routerfw_tool_value='اتصال HTTP: ناموفق (نتیجه: @1@)' ;;
        fa:ToolDiag_http_retry) routerfw_tool_value='بررسی دوبارهٔ google.com با جزئیات بیشتر…' ;;
        fa:ToolDiag_http_skip) routerfw_tool_value='curl موجود نیست؛ آزمون HTTP رد شد.' ;;
        fa:ToolDiag_firewall) routerfw_tool_value='دیوار آتش و ترافیک' ;;
        fa:ToolDiag_flow) routerfw_tool_value='پیکربندی شتاب‌دهی جریان: @1@' ;;
        fa:ToolDiag_disabled) routerfw_tool_value='غیرفعال یا نامشخص' ;;
        fa:ToolDiag_flow_probe) routerfw_tool_value='وضعیت واقعی شتاب‌دهی:' ;;
        fa:ToolDiag_sw_loaded) routerfw_tool_value='ماژول شتاب‌دهی نرم‌افزاری (xt_flowoffload): بارگذاری شده (ارجاع‌ها: @1@)' ;;
        fa:ToolDiag_sw_not_loaded) routerfw_tool_value='ماژول شتاب‌دهی نرم‌افزاری (xt_flowoffload): بارگذاری نشده' ;;
        fa:ToolDiag_hw) routerfw_tool_value='پرچم‌های شتاب‌دهی سخت‌افزاری (نمونهٔ eth0):' ;;
        fa:ToolDiag_conntrack) routerfw_tool_value='ردیابی اتصال‌ها (Conntrack):' ;;
        fa:ToolDiag_unavailable) routerfw_tool_value='در دسترس نیست' ;;
        fa:ToolDiag_nft) routerfw_tool_value='شمارنده‌های ترافیک NFT (۲۰ قاعدهٔ نخست):' ;;
        fa:ToolDiag_software) routerfw_tool_value='نرم‌افزار و فرایندها' ;;
        fa:ToolDiag_packages) routerfw_tool_value='بسته‌های کلیدی نصب‌شده:' ;;
        fa:ToolDiag_services) routerfw_tool_value='وضعیت سرویس‌ها:' ;;
        fa:ToolDiag_service_stopped) routerfw_tool_value='در حال اجرا نیست' ;;
        fa:ToolDiag_service_missing) routerfw_tool_value='@1@: نصب نشده' ;;
        fa:ToolDiag_processes) routerfw_tool_value='فرایندهای منتخب:' ;;
        fa:ToolDiag_cpu) routerfw_tool_value='فرایندهای با بیشترین مصرف پردازنده:' ;;
        fa:ToolDiag_wireless) routerfw_tool_value='وضعیت Wi-Fi و شبکهٔ مش' ;;
        fa:ToolDiag_survey) routerfw_tool_value='میزان استفاده از کانال (survey):' ;;
        fa:ToolDiag_freq) routerfw_tool_value='فرکانس' ;;
        fa:ToolDiag_noise) routerfw_tool_value='نویز' ;;
        fa:ToolDiag_load) routerfw_tool_value='میزان استفاده از کانال' ;;
        fa:ToolDiag_usteer) routerfw_tool_value='اطلاعات Usteer:' ;;
        fa:ToolDiag_config) routerfw_tool_value='پیکربندی' ;;
        fa:ToolDiag_logs) routerfw_tool_value='گزارش‌های بحرانی' ;;
        fa:ToolDiag_kernel) routerfw_tool_value='هسته (خطاها و هشدارها)' ;;
        fa:ToolDiag_events) routerfw_tool_value='رویدادهای سامانه (پالایش‌شده)' ;;
        fa:ToolDiag_done) routerfw_tool_value='گزارش ذخیره شد: @1@' ;;
        fa:ToolDiag_private) routerfw_tool_value='پیش از اشتراک‌گذاری، گزارش را برای نشانی‌ها و داده‌های خصوصی بررسی کنید.' ;;
        zh:ToolDiag_title) routerfw_tool_value='诊断报告：@1@（v7）' ;;
        zh:ToolDiag_date) routerfw_tool_value='日期：@1@' ;;
        zh:ToolDiag_resources) routerfw_tool_value='系统资源' ;;
        zh:ToolDiag_memory) routerfw_tool_value='内存详情：' ;;
        zh:ToolDiag_storage) routerfw_tool_value='存储：' ;;
        zh:ToolDiag_physical) routerfw_tool_value='物理接口和交换机' ;;
        zh:ToolDiag_link) routerfw_tool_value='物理链路状态（sysfs）：' ;;
        zh:ToolDiag_link_up) routerfw_tool_value='@1@：已连接 | 速率：@2@ Mbps | 双工：@3@' ;;
        zh:ToolDiag_bridge) routerfw_tool_value='网桥 VLAN（DSA 配置）：' ;;
        zh:ToolDiag_interface_errors) routerfw_tool_value='接口错误：' ;;
        zh:ToolDiag_routing) routerfw_tool_value='路由与连接' ;;
        zh:ToolDiag_policy) routerfw_tool_value='策略路由（Zapret/VPN）：' ;;
        zh:ToolDiag_neighbors) routerfw_tool_value='邻居（ARP）：' ;;
        zh:ToolDiag_connectivity) routerfw_tool_value='连接测试：' ;;
        zh:ToolDiag_ping) routerfw_tool_value='IP 测试（ping 1.1.1.1）：@1@' ;;
        zh:ToolDiag_dns) routerfw_tool_value='DNS 测试（google.com）' ;;
        zh:ToolDiag_dns_result) routerfw_tool_value='DNS 解析：@1@' ;;
        zh:ToolDiag_http) routerfw_tool_value='HTTP 测试' ;;
        zh:ToolDiag_http_ok) routerfw_tool_value='HTTP 连接：成功（状态码：@1@）' ;;
        zh:ToolDiag_http_fail) routerfw_tool_value='HTTP 连接：失败（结果：@1@）' ;;
        zh:ToolDiag_http_retry) routerfw_tool_value='正在重新检查 google.com，并输出详细诊断信息……' ;;
        zh:ToolDiag_http_skip) routerfw_tool_value='未找到 curl，已跳过 HTTP 测试。' ;;
        zh:ToolDiag_firewall) routerfw_tool_value='防火墙和流量' ;;
        zh:ToolDiag_flow) routerfw_tool_value='流量卸载配置：@1@' ;;
        zh:ToolDiag_disabled) routerfw_tool_value='已禁用或未知' ;;
        zh:ToolDiag_flow_probe) routerfw_tool_value='实际卸载状态：' ;;
        zh:ToolDiag_sw_loaded) routerfw_tool_value='软件卸载模块（xt_flowoffload）：已加载（引用数：@1@）' ;;
        zh:ToolDiag_sw_not_loaded) routerfw_tool_value='软件卸载模块（xt_flowoffload）：未加载' ;;
        zh:ToolDiag_hw) routerfw_tool_value='硬件卸载标志（以 eth0 为例）：' ;;
        zh:ToolDiag_conntrack) routerfw_tool_value='连接跟踪（Conntrack）：' ;;
        zh:ToolDiag_unavailable) routerfw_tool_value='不可用' ;;
        zh:ToolDiag_nft) routerfw_tool_value='NFT 流量计数器（前 20 条规则）：' ;;
        zh:ToolDiag_software) routerfw_tool_value='软件和进程' ;;
        zh:ToolDiag_packages) routerfw_tool_value='已安装的主要软件包：' ;;
        zh:ToolDiag_services) routerfw_tool_value='服务状态：' ;;
        zh:ToolDiag_service_stopped) routerfw_tool_value='未运行' ;;
        zh:ToolDiag_service_missing) routerfw_tool_value='@1@：未安装' ;;
        zh:ToolDiag_processes) routerfw_tool_value='所选进程：' ;;
        zh:ToolDiag_cpu) routerfw_tool_value='CPU 占用最高的进程：' ;;
        zh:ToolDiag_wireless) routerfw_tool_value='Wi-Fi 和 Mesh 状态' ;;
        zh:ToolDiag_survey) routerfw_tool_value='信道利用率（survey）：' ;;
        zh:ToolDiag_freq) routerfw_tool_value='频率' ;;
        zh:ToolDiag_noise) routerfw_tool_value='噪声' ;;
        zh:ToolDiag_load) routerfw_tool_value='信道占用率' ;;
        zh:ToolDiag_usteer) routerfw_tool_value='Usteer 信息：' ;;
        zh:ToolDiag_config) routerfw_tool_value='配置' ;;
        zh:ToolDiag_logs) routerfw_tool_value='关键日志' ;;
        zh:ToolDiag_kernel) routerfw_tool_value='内核（错误和警告）' ;;
        zh:ToolDiag_events) routerfw_tool_value='系统事件（已筛选）' ;;
        zh:ToolDiag_done) routerfw_tool_value='报告已保存：@1@' ;;
        zh:ToolDiag_private) routerfw_tool_value='分享前请检查报告中是否含有地址或其他隐私信息。' ;;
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

# === CONFIG ===
[ -f /proc/sys/kernel/hostname ] && HOST=$(cat /proc/sys/kernel/hostname) || HOST="OpenWrt"
LOG="/tmp/diag_${HOST}.md"
printf '# %s\n' "$(routerfw_tool_text ToolDiag_title "$HOST")" > "$LOG"
routerfw_tool_text ToolDiag_date "$(date)" >> "$LOG"

# === HELPERS ===
header() { printf '\n## %s\n' "$1" >> "$LOG"; echo '```' >> "$LOG"; }
footer() { echo '```' >> "$LOG"; }
run() { printf '\n> %s\n' "$1" >> "$LOG"; eval "$1" >> "$LOG" 2>&1; }

# === 1. SYSTEM & HARDWARE ===
header "1. $(routerfw_tool_text ToolDiag_resources)"
run "ubus call system board"
run "uptime"
run "cat /proc/loadavg"
run "free -m"
printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_memory)" >> "$LOG"
grep -E 'Slab|Active|Inactive|Dirty|Mapped' /proc/meminfo >> "$LOG"

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_storage)" >> "$LOG"
df -hT | grep -v "tmpfs" >> "$LOG"
footer

# === 2. INTERFACES (L1/L2) ===
header "2. $(routerfw_tool_text ToolDiag_physical)"

# 1. Sysfs Speed Check (Works without ethtool on DSA)
printf '> %s\n' "$(routerfw_tool_text ToolDiag_link)" >> "$LOG"
# Improved filter to exclude wireless interfaces from this section
for iface in $(ls /sys/class/net/ | grep -vE "lo|br-|mon|bat|wlan|sit|gre|wwan|phy|ap[0-9]|mesh"); do
    OPERSTATE=$(cat /sys/class/net/$iface/operstate 2>/dev/null)
    if [ "$OPERSTATE" = "up" ]; then
        SPEED=$(cat /sys/class/net/$iface/speed 2>/dev/null || echo "?")
        DUPLEX=$(cat /sys/class/net/$iface/duplex 2>/dev/null || echo "?")
        routerfw_tool_text ToolDiag_link_up "$iface" "$SPEED" "$DUPLEX" >> "$LOG"
    elif [ "$OPERSTATE" = "down" ]; then
        # Uncomment to see down interfaces
        # echo "$iface: DOWN" >> "$LOG"
        :
    fi
done

# 2. DSA / VLAN Status (CRITICAL FOR NEW OPENWRT)
if command -v bridge >/dev/null; then
    printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_bridge)" >> "$LOG"
    bridge vlan show 2>/dev/null >> "$LOG"
fi

# 3. Errors check (Universal)
printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_interface_errors)" >> "$LOG"
if command -v ethtool >/dev/null; then
    for iface in $(ls /sys/class/net/ | grep -vE "lo|br-|mon|bat|wlan|sit|gre"); do
        ERR=$(ethtool -S "$iface" 2>/dev/null | grep -E 'drop|error|crc|fail' | grep -v ': 0')
        [ -n "$ERR" ] && echo "--- $iface ---" >> "$LOG" && echo "$ERR" >> "$LOG"
    done
else
    # Fallback to standard RX/TX counters
    grep . /sys/class/net/*/statistics/{rx,tx}_errors 2>/dev/null | grep -v ":0" >> "$LOG"
    grep . /sys/class/net/*/statistics/{rx,tx}_dropped 2>/dev/null | grep -v ":0" >> "$LOG"
fi
footer

# === 3. ROUTING & CONNECTIVITY ===
header "3. $(routerfw_tool_text ToolDiag_routing)"
run "ip route"
printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_policy)" >> "$LOG"
ip rule list >> "$LOG"

# ARP
LAN_IF=$(ip -4 route show | grep '192.168' | grep -v 'reserve' | awk '{print $3}' | head -n 1)
printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_neighbors)" >> "$LOG"
if command -v arp-scan >/dev/null && [ -n "$LAN_IF" ]; then
    arp-scan -I "$LAN_IF" --localnet --ignoredups --retry=1 2>/dev/null >> "$LOG"
else
    ip neigh show | head -n 30 >> "$LOG"
fi

# Fixed Connectivity Check (Split DNS & HTTP)
printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_connectivity)" >> "$LOG"

# 1. IP Check
if ping -c 1 -W 2 1.1.1.1 >/dev/null 2>&1; then
    routerfw_tool_text ToolDiag_ping OK >> "$LOG"
else
    routerfw_tool_text ToolDiag_ping FAIL >> "$LOG"
fi

# 2. DNS Check (Always run)
printf '--- %s ---\n' "$(routerfw_tool_text ToolDiag_dns)" >> "$LOG"
if nslookup google.com >/dev/null 2>&1; then
    routerfw_tool_text ToolDiag_dns_result OK >> "$LOG"
    nslookup google.com 2>&1 | tail -n 5 >> "$LOG"
else
    routerfw_tool_text ToolDiag_dns_result FAIL >> "$LOG"
    nslookup google.com 2>&1 >> "$LOG"
fi

# 3. HTTP/Application Check
printf '--- %s ---\n' "$(routerfw_tool_text ToolDiag_http)" >> "$LOG"
if command -v curl >/dev/null; then
    # Добавил флаг -4, чтобы исключить проблемы IPv6
    # Сменил google.com на 1.1.1.1 (Cloudflare), так как Google часто ломается из-за Zapret
    HTTP_CODE=$(curl -4 -sS -I -m 5 -o /dev/null -w "%{http_code}" https://1.1.1.1 2>&1)
    
    # Проверка на успешные коды (200, 301, 302)
    case "$HTTP_CODE" in
        200|301|302)
            routerfw_tool_text ToolDiag_http_ok "$HTTP_CODE" >> "$LOG"
            ;;
        *)
            # Если в переменную попала ошибка curl (текст), она выведется тут
            routerfw_tool_text ToolDiag_http_fail "$HTTP_CODE" >> "$LOG"
            # Повторный тест с выводом деталей для отладки
            routerfw_tool_text ToolDiag_http_retry >> "$LOG"
            curl -4 -I -m 5 -v https://google.com 2>&1 | grep "curl:" >> "$LOG"
            ;;
    esac
else
    routerfw_tool_text ToolDiag_http_skip >> "$LOG"
fi
footer

# === 4. FIREWALL & TRAFFIC ===
header "4. $(routerfw_tool_text ToolDiag_firewall)"

# Configuration vs Reality Check
FLOW_CONF=$(uci get firewall.defaults.flow_offloading 2>/dev/null)
printf '> %s\n' "$(routerfw_tool_text ToolDiag_flow "${FLOW_CONF:-$(routerfw_tool_text ToolDiag_disabled)}")" >> "$LOG"

printf '> %s\n' "$(routerfw_tool_text ToolDiag_flow_probe)" >> "$LOG"
if [ -d /sys/module/xt_flowoffload ]; then
    REF=$(cat /sys/module/xt_flowoffload/refcnt 2>/dev/null)
    routerfw_tool_text ToolDiag_sw_loaded "$REF" >> "$LOG"
else
    routerfw_tool_text ToolDiag_sw_not_loaded >> "$LOG"
fi
if command -v ethtool >/dev/null; then
    # Check HW offload on WAN/LAN if possible (assuming eth0 for simplicity, script adapts)
    routerfw_tool_text ToolDiag_hw >> "$LOG"
    ethtool -k eth0 2>/dev/null | grep "flow-offload" >> "$LOG"
fi

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_conntrack)" >> "$LOG"
if [ -f /proc/sys/net/netfilter/nf_conntrack_count ]; then
    echo "$(cat /proc/sys/net/netfilter/nf_conntrack_count) / $(cat /proc/sys/net/netfilter/nf_conntrack_max)" >> "$LOG"
elif [ -f /proc/net/nf_conntrack_count ]; then
    echo "$(cat /proc/net/nf_conntrack_count) / $(cat /proc/sys/net/netfilter/nf_conntrack_max)" >> "$LOG"
else
    routerfw_tool_text ToolDiag_unavailable >> "$LOG"
fi

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_nft)" >> "$LOG"
if command -v nft >/dev/null; then
    nft list ruleset | grep "packets" | sort -k4 -n -r | head -n 20 >> "$LOG"
fi
footer

# === 5. PROCESSES & PACKAGES ===
header "5. $(routerfw_tool_text ToolDiag_software)"
printf '> %s\n' "$(routerfw_tool_text ToolDiag_packages)" >> "$LOG"
opkg list-installed | grep -E "kmod-mt76|hostapd|zapret|dnsmasq|firewall|wireguard|openvpn|batman|usteer|ethtool" >> "$LOG"

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_services)" >> "$LOG"
for svc in firewall dnsmasq usteer zapret network uhttpd; do
    if [ -f "/etc/init.d/$svc" ]; then
        # Печатаем имя сервиса + пробел, затем статус, всё в одну строку или через двоеточие
        echo -n "$svc: " >> "$LOG"
        /etc/init.d/$svc status 2>/dev/null >> "$LOG" || routerfw_tool_text ToolDiag_service_stopped >> "$LOG"
    else
        routerfw_tool_text ToolDiag_service_missing "$svc" >> "$LOG"
    fi
done

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_processes)" >> "$LOG"
ps -w | grep -E "zapret|nfqws|tpws|openvpn|wireguard|transmission|usteer|batman" | grep -v grep >> "$LOG"

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_cpu)" >> "$LOG"
top -b -n 1 | head -n 15 >> "$LOG"
footer

# === 6. WIRELESS HEALTH ===
header "6. $(routerfw_tool_text ToolDiag_wireless)"
run "iwinfo"

printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_survey)" >> "$LOG"
for dev in $(iw dev | grep Interface | awk '{print $2}'); do
    iw dev "$dev" survey dump | awk -v dev="$dev" \
        -v rf_freq="$(routerfw_tool_text ToolDiag_freq)" \
        -v rf_noise="$(routerfw_tool_text ToolDiag_noise)" \
        -v rf_load="$(routerfw_tool_text ToolDiag_load)" \
        -v rf_unavailable="$(routerfw_tool_text ToolDiag_unavailable)" '
        BEGIN { best_active=0; found=0; best_noise=rf_unavailable }
        /frequency:/ { 
            if (cur_active > 0 && cur_in_use) {
                if (cur_active > best_active) {
                    best_active = cur_active; best_freq = cur_freq; best_noise = cur_noise
                    best_load = (cur_busy / cur_active) * 100
                    best_tx = (cur_tx / cur_active) * 100
                    best_rx = (cur_rx / cur_active) * 100
                    found = 1
                }
            }
            cur_freq=$2; cur_in_use=($0 ~ /in use/); cur_active=0; cur_busy=0; cur_tx=0; cur_rx=0
            cur_noise=rf_unavailable
        }
        /noise:/ { cur_noise=$2 }
        /active time:/ { cur_active=$4 }
        /busy time:/ { cur_busy=$4 }
        /transmit time:/ { cur_tx=$4 }
        /receive time:/ { cur_rx=$4 }
        END {
            if (found) {
                printf "--- %s ---\n", dev
                printf "  %s: %s MHz | %s: %s dBm\n", rf_freq, best_freq, rf_noise, best_noise
                printf "  %s: %.1f%%\n", rf_load, best_load
                printf "  TX:   %.1f%% | RX: %.1f%%\n", best_tx, best_rx
            }
        }
    ' >> "$LOG"
done

# Batman / Usteer
if command -v batctl >/dev/null; then
    run "batctl n"
    run "batctl tg | head -n 15"
fi
if command -v ubus >/dev/null; then
    printf '\n> %s\n' "$(routerfw_tool_text ToolDiag_usteer)" >> "$LOG"
    ubus call usteer local_info 2>/dev/null >> "$LOG"
    ubus call usteer get_clients 2>/dev/null >> "$LOG"
fi
footer

# === 7. CONFIGURATION (Sanitized) ===
header "7. $(routerfw_tool_text ToolDiag_config)"
for cfg in network wireless firewall dhcp usteer batman-adv; do
    [ -f "/etc/config/$cfg" ] || continue
    echo "--- $cfg ---" >> "$LOG"
    # Добавил private_key и preshared_key в фильтр
    uci export "$cfg" 2>/dev/null | sed -E "s/(option|list) (key|password|secret|psk|users|auth_secret|private_key|preshared_key) (.+)/\1 \2 '[HIDDEN]'/" >> "$LOG"
done
footer

# === 8. LOGS ===
header "8. $(routerfw_tool_text ToolDiag_logs)"
printf '--- %s ---\n' "$(routerfw_tool_text ToolDiag_kernel)" >> "$LOG"
dmesg | grep -iE 'error|fail|warn|oom|panic|throttle' | tail -n 40 >> "$LOG"
printf '\n--- %s ---\n' "$(routerfw_tool_text ToolDiag_events)" >> "$LOG"
# Filter out "promiscuous mode" spam caused by this script itself
logread | grep -vE "BEACON-REQ|BEACON-RESP|BSS-TM-RESP|promiscuous mode|udhcpc: sending renew" | tail -n 60 >> "$LOG"
footer

routerfw_tool_text ToolDiag_done "$LOG"
routerfw_tool_text ToolDiag_private
echo "========================================================================================="
cat "/tmp/diag_${HOST}.md"
# checksum:MD5=78fb910c9d0e4e53babcae6eff016965