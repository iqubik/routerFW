#!/bin/bash
# file: scripts/hooks.sh
# ======================================================================================
#  Универсальный скрипт-хук для Source Builder // Universal hook script for Source Builder
HOOKS_VERSION="1.7"
# ======================================================================================
#
#  ИЗМЕНЕНИЕ: Комментарии внутри скрипта были улучшены для максимальной ясности.
#  CHANGE: In-script comments improved for maximum clarity.
#
#  ОПИСАНИЕ: // DESCRIPTION:
#  Этот скрипт является мощным инструментом для глубокой настройки процесса сборки.
#  This script is a powerful tool for deep customization of the build process.
#  Он выполняется внутри Docker-контейнера и позволяет вносить изменения "на лету"
#  непосредственно перед основной фазой компиляции.
#  It runs inside Docker and allows "on-the-fly" changes before the main compilation.
#
#  КОНТЕКСТ ВЫПОЛНЕНИЯ (src_builder.sh): // EXECUTION CONTEXT:
#  Скрипт запускается в строго определенный момент: // Script runs at a specific stage:
#    1. git clone/fetch: Исходный код OpenWrt скачан и обновлен. // OpenWrt source downloaded.
#    2. ./scripts/feeds update/install: Стандартные фиды установлены. // Standard feeds installed.
#    3. >> ЗАПУСК hooks.sh << : Модификация исходников или фидов. // >> START hooks.sh << : Source modification.
#    4. make defconfig: Генерируется финальный .config. // Final .config generation.
#    5. make: Начинается основная компиляция. // Main compilation starts.
#
#  КЛЮЧЕВЫЕ ВОЗМОЖНОСТИ ШАБЛОНА: // KEY TEMPLATE FEATURES:
#    - Модификация файлов: Правка DTS, Makefile, C-кода. // File modification: DTS, Makefile, C-code.
#    - Скрипты первого запуска: Создание uci-defaults. // First-run scripts: uci-defaults creation.
#    - Управление фидами: Добавление репозиториев. // Feed management: Adding repositories.
#    - Vermagic Hack: Совместимость с официальными kmod. // Vermagic Hack: Official kmod compatibility.
#    - Умная очистка кэша: Сброс при необходимости. // Smart cache cleaning: Reset if needed.
#
# ======================================================================================

# ======================================================================================
#  БЛОК 0: ИНИЦИАЛИЗАЦИЯ И ЛОГИРОВАНИЕ // BLOCK 0: INITIALIZATION & LOGGING
# ======================================================================================
# Настройка переменных для цветного вывода. // Setup variables for color output.
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# ВАЖНО: Отключаем интерактивный ввод пароля для Git // IMPORTANT: Disable Git interactive prompts
export GIT_TERMINAL_PROMPT=0

# The mounted catalog is preferred. The template is often copied on its own,
# so keep an embedded fallback snapshot of the Hook_* build-catalog entries.
# Update the matching rows in both when changing a hook message.
hook_i18n_init() {
    local catalog key en ru fa zh
    local lang=${SYS_LANG:-${ROUTERFW_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}}
    lang=${lang%%[_.@-]*}
    case "$lang" in
        ru|RU) lang=ru ;;
        fa|FA) lang=fa ;;
        zh|ZH) lang=zh ;;
        *) lang=en ;;
    esac
    declare -gA HOOK_TEXT=()
    for catalog in /routerfw-lang "${BASH_SOURCE[0]%/*}/../system/lang"; do
        if [ -r "$catalog/helper.sh" ] && [ -r "$catalog/build.$lang.env" ]; then
            # shellcheck source=/dev/null
            if source "$catalog/helper.sh" && hui_init "$lang" build && [[ -v HUI_MESSAGES[Hook_Start] ]]; then
                for key in "${!HUI_MESSAGES[@]}"; do
                    [[ "$key" != Hook_* ]] || HOOK_TEXT[$key]=${HUI_MESSAGES[$key]}
                done
                return 0
            fi
        fi
    done
    while IFS='|' read -r key en ru fa zh; do
        case "$lang" in
            ru) HOOK_TEXT[$key]=$ru ;;
            fa) HOOK_TEXT[$key]=$fa ;;
            zh) HOOK_TEXT[$key]=$zh ;;
            *) HOOK_TEXT[$key]=$en ;;
        esac
    done <<'ROUTERFW_HOOK_CATALOG'
Hook_Start|>>> Running hooks.sh script (Universal v@1@)...|>>> Запускаю hooks.sh (универсальная версия @1@)…|>>> اجرای hooks.sh (نسخهٔ عمومی @1@)…|>>> 正在运行 hooks.sh（通用版 @1@）…
Hook_CheckSignature|Checking and setting build signature...|Проверяю и добавляю отметку о сборке…|در حال بررسی و افزودن نشان ساخت…|正在检查并写入构建标记…
Hook_AddSignature|Adding signature to @1@...|Добавляю отметку в @1@…|در حال افزودن نشان به @1@…|正在向 @1@ 写入标记…
Hook_ReadmeDone|SUCCESS: README updated.|Готово: README обновлён.|انجام شد: README به‌روز شد.|完成：已更新 README。
Hook_ReadmeFailed|Failed to write signature to file!|Не удалось записать отметку в файл.|نوشتن نشان در پرونده ناموفق بود.|无法将标记写入文件。
Hook_WifiCheck|Checking Wi-Fi configuration (Auto-enable)...|Проверяю возможность автовключения Wi-Fi…|در حال بررسی امکان فعال‌سازی خودکار Wi-Fi…|正在检查 Wi-Fi 自动启用配置…
Hook_WifiX86|For x86 platform, Wi-Fi auto-enable is skipped.|На x86 автовключение Wi-Fi пропускаю.|فعال‌سازی خودکار Wi-Fi روی x86 انجام نمی‌شود.|在 x86 平台跳过 Wi-Fi 自动启用。
Hook_WifiCreate|Creating first boot script: @1@|Создаю скрипт первого запуска: @1@|در حال ساخت اسکریپت راه‌اندازی نخست: @1@|正在创建首次启动脚本：@1@
Hook_WifiDone|SUCCESS: Wi-Fi activation script added to image.|Готово: скрипт включения Wi-Fi добавлен в образ.|انجام شد: اسکریپت فعال‌سازی Wi-Fi به تصویر افزوده شد.|完成：已将 Wi-Fi 启用脚本加入镜像。
Hook_WifiFailed|Failed to create Wi-Fi activation script!|Не удалось создать скрипт включения Wi-Fi.|ساخت اسکریپت فعال‌سازی Wi-Fi ناموفق بود.|无法创建 Wi-Fi 启用脚本。
Hook_RustCheck|>>> Checking Rust configuration (LLVM CI Fix)...|>>> Проверяю настройки Rust, связанные с LLVM из CI…|>>> در حال بررسی تنظیمات Rust مربوط به LLVM از CI…|>>> 正在检查 Rust 的 CI LLVM 配置…
Hook_RustAlready|Rust LLVM download is already disabled. Skipping.|Загрузка LLVM для Rust уже отключена. Ничего не меняю.|بارگیری LLVM برای Rust از قبل غیرفعال است؛ تغییری انجام نمی‌شود.|Rust 的 LLVM 下载已禁用，不作更改。
Hook_RustPatch|Patching Rust Makefile to disable CI LLVM download...|Изменяю Makefile Rust, чтобы отключить загрузку LLVM из CI…|در حال وصله‌کردن Makefile مربوط به Rust برای غیرفعال‌کردن بارگیری LLVM از CI…|正在修改 Rust Makefile 以禁用 CI LLVM 下载…
Hook_RustDone|SUCCESS: Makefile modified. LLVM will be built locally.|Готово: Makefile изменён. LLVM будет собран локально.|انجام شد: Makefile تغییر کرد؛ LLVM به‌صورت محلی ساخته می‌شود.|完成：Makefile 已修改，将在本机编译 LLVM。
Hook_RustClean|Cleaning Rust package to apply changes...|Очищаю результаты сборки Rust, чтобы изменения вступили в силу…|در حال پاک‌کردن خروجی ساخت Rust برای اعمال تغییرات…|正在清理 Rust 的构建输出以应用更改…
Hook_RustFailed|Failed to modify Rust Makefile!|Не удалось изменить Makefile Rust.|تغییر Makefile مربوط به Rust ناموفق بود.|无法修改 Rust Makefile。
Hook_RustFlag|Flag 'download-ci-llvm=true' not found in Makefile. Manual check required.|В Makefile нет флага 'download-ci-llvm=true'. Проверьте конфигурацию вручную.|پرچم 'download-ci-llvm=true' در Makefile نیست؛ پیکربندی را دستی بررسی کنید.|Makefile 中未找到 'download-ci-llvm=true'，请手动检查配置。
Hook_RustMissing|Rust Makefile not found at @1@. Skipping fix.|Makefile Rust по пути @1@ не найден. Исправление пропускаю.|Makefile مربوط به Rust در @1@ پیدا نشد؛ اصلاح انجام نمی‌شود.|在 @1@ 未找到 Rust Makefile，跳过修复。
Hook_LibCheck|>>> Checking libxcrypt configuration (GCC 13+ format-nonliteral fix)...|>>> Проверяю конфигурацию libxcrypt для GCC 13+ (format-nonliteral)…|>>> در حال بررسی تنظیمات libxcrypt برای GCC 13+ و format-nonliteral…|>>> 正在检查 libxcrypt 配置（GCC 13+ format-nonliteral）…
Hook_LibPatch|Patching libxcrypt Makefile to add -Wno-error=format-nonliteral...|Добавляю -Wno-error=format-nonliteral в Makefile libxcrypt…|در حال افزودن -Wno-error=format-nonliteral به Makefile مربوط به libxcrypt…|正在向 libxcrypt Makefile 添加 -Wno-error=format-nonliteral…
Hook_LibDone|SUCCESS: libxcrypt Makefile patched.|Готово: Makefile libxcrypt исправлен.|انجام شد: Makefile مربوط به libxcrypt وصله شد.|完成：已修补 libxcrypt Makefile。
Hook_LibClean|Cleaning libxcrypt package to apply changes...|Очищаю результаты сборки libxcrypt, чтобы изменения вступили в силу…|در حال پاک‌کردن خروجی ساخت libxcrypt برای اعمال تغییرات…|正在清理 libxcrypt 的构建输出以应用更改…
Hook_LibFailed|Failed to patch libxcrypt Makefile!|Не удалось исправить Makefile libxcrypt.|وصله‌کردن Makefile مربوط به libxcrypt ناموفق بود.|无法修补 libxcrypt Makefile。
Hook_LibAlready|libxcrypt Makefile already patched. Skipping.|Makefile libxcrypt уже исправлен. Ничего не меняю.|Makefile مربوط به libxcrypt از قبل وصله شده است؛ تغییری انجام نمی‌شود.|libxcrypt Makefile 已修补，不作更改。
Hook_LibMissing|libxcrypt Makefile not found at @1@. Skipping fix.|Makefile libxcrypt по пути @1@ не найден. Исправление пропускаю.|Makefile مربوط به libxcrypt در @1@ پیدا نشد؛ اصلاح انجام نمی‌شود.|在 @1@ 未找到 libxcrypt Makefile，跳过修复。
Hook_FeedCheck|>>> Checking and integrating external feeds...|>>> Проверяю и подключаю внешние репозитории пакетов…|>>> در حال بررسی و افزودن مخزن‌های بیرونی بسته‌ها…|>>> 正在检查并接入外部软件源…
Hook_FeedAlready|Feed '@1@' already exists. Skipping.|Репозиторий «@1@» уже подключён. Ничего не меняю.|مخزن «@1@» از قبل وجود دارد؛ تغییری انجام نمی‌شود.|软件源“@1@”已存在，不作更改。
Hook_FeedAdd|Adding feed: @1@ -> @2@|Добавляю репозиторий @1@: @2@|در حال افزودن مخزن @1@: @2@|正在添加软件源 @1@：@2@
Hook_FeedIntegrate|Integrating packages from '@1@'...|Подключаю пакеты из «@1@»…|در حال افزودن بسته‌ها از «@1@»…|正在接入“@1@”中的软件包…
Hook_FeedRetry|First update attempt for '@1@' failed. Retrying...|Первая попытка обновить «@1@» не удалась. Повторяю…|نخستین تلاش به‌روزرسانی «@1@» ناموفق بود؛ تلاش دوباره…|首次更新“@1@”失败，正在重试…
Hook_FeedDone|SUCCESS: Packages from '@1@' installed.|Готово: пакеты из «@1@» установлены.|انجام شد: بسته‌ها از «@1@» نصب شدند.|完成：已安装“@1@”中的软件包。
Hook_FeedFailed|Critical error: Failed to update feed '@1@'.|Критическая ошибка: не удалось обновить репозиторий «@1@».|خطای بحرانی: به‌روزرسانی مخزن «@1@» ناموفق بود.|严重错误：无法更新软件源“@1@”。
Hook_VermagicCheck|>>> Checking if Vermagic Hack is needed...|>>> Проверяю, нужен ли патч vermagic…|>>> در حال بررسی نیاز به وصلهٔ vermagic…|>>> 正在检查是否需要 vermagic 补丁…
Hook_Distro|Detected distro: @1@|Обнаружен дистрибутив: @1@|توزیع شناسایی‌شده: @1@|检测到的发行版：@1@
Hook_Snapshot|SNAPSHOT/Master build. Vermagic Hack is not applied.|Сборка SNAPSHOT или master. Патч vermagic не применяется.|ساخت SNAPSHOT یا master است؛ وصلهٔ vermagic اعمال نمی‌شود.|这是 SNAPSHOT 或 master 构建，不应用 vermagic 补丁。
Hook_Restore|Restoring original Makefile...|Восстанавливаю исходный Makefile…|در حال بازگردانی Makefile اصلی…|正在恢复原始 Makefile…
Hook_Special|Special branch '@1@' detected. Getting Vermagic from kmods page only (no snapshot manifest).|Обнаружена особая ветка «@1@». Беру vermagic только со страницы kmods, не из манифеста snapshot.|شاخهٔ ویژهٔ «@1@» شناسایی شد؛ vermagic فقط از صفحهٔ kmods گرفته می‌شود، نه از مانیفست snapshot.|检测到特殊分支“@1@”。仅从 kmods 页面获取 vermagic，不使用快照清单。
Hook_Kmods|Trying kmods: @1@|Проверяю kmods: @1@|در حال بررسی kmods: @1@|正在尝试 kmods：@1@
Hook_MirrorHash|Hash obtained from mirror: @1@|Хеш получен с зеркала: @1@|هش از سرور آینه دریافت شد: @1@|已从镜像站获取哈希：@1@
Hook_KmodsEmpty|Kmods page did not return hash for 6.6.95. Vermagic Hack skipped for this branch.|На странице kmods нет хеша для 6.6.95. Патч vermagic для этой ветки пропускаю.|صفحهٔ kmods هش 6.6.95 را نداد؛ وصلهٔ vermagic برای این شاخه اعمال نمی‌شود.|kmods 页面没有提供 6.6.95 的哈希，跳过此分支的 vermagic 补丁。
Hook_Target|Target version: @1@ (@2@ / @3@)|Целевая версия: @1@ (@2@ / @3@)|نسخهٔ هدف: @1@ (@2@ / @3@)|目标版本：@1@（@2@ / @3@）
Hook_TryManifest|Trying manifest: @1@|Проверяю манифест: @1@|در حال بررسی مانیفست: @1@|正在尝试读取清单：@1@
Hook_FallbackMirrors|Release manifest not found. Trying snapshots on mirrors...|Манифест релиза не найден. Ищу snapshot на зеркалах…|مانیفست انتشار پیدا نشد؛ snapshot را روی سرورهای آینه بررسی می‌کنم…|未找到发布版清单，正在镜像站上查找快照…
Hook_DownloadManifest|Downloading manifest from: @1@|Загружаю манифест: @1@|در حال بارگیری مانیفست از: @1@|正在从此处下载清单：@1@
Hook_FallbackSnapshot|Release manifest not found. Trying snapshots...|Манифест релиза не найден. Проверяю snapshot…|مانیفست انتشار پیدا نشد؛ snapshot بررسی می‌شود…|未找到发布版清单，正在尝试快照…
Hook_ManifestMissing|Manifest not found on any mirror.|Манифест не найден ни на одном зеркале.|مانیفست روی هیچ سرور آینه‌ای پیدا نشد.|所有镜像站均未找到清单。
Hook_ManifestSkipped|Manifest still not found! Vermagic Hack will be skipped.|Манифест так и не найден. Патч vermagic не применяется.|مانیفست پیدا نشد؛ وصلهٔ vermagic اعمال نمی‌شود.|仍未找到清单，不应用 vermagic 补丁。
Hook_HashInvalid|Invalid or empty kernel hash obtained. Vermagic Hack skipped.|Хеш ядра пуст или некорректен. Патч vermagic не применяется.|هش هسته خالی یا نامعتبر است؛ وصلهٔ vermagic اعمال نشد.|内核哈希为空或无效，已跳过 vermagic 补丁。
Hook_OfficialHash|Official Vermagic Hash: @1@|Официальный хеш vermagic: @1@|هش رسمی vermagic: @1@|官方 vermagic 哈希：@1@
Hook_CacheChanged|Hash changed. Deep cache cleaning...|Хеш изменился. Очищаю кэш ядра…|هش تغییر کرده است؛ در حال پاک‌سازی حافظهٔ نهان هسته…|哈希已更改，正在清理内核缓存…
Hook_CacheReset|Caches fully reset.|Кэши очищены.|حافظه‌های نهان پاک شدند.|缓存已清理。
Hook_CacheKept|Kernel hash unchanged. Cache will be used.|Хеш ядра не изменился. Использую кэш.|هش هسته تغییر نکرده است؛ از حافظهٔ نهان استفاده می‌شود.|内核哈希未更改，将使用缓存。
Hook_FirstPatch|First patch. Saving the current Makefile.|Первое применение патча. Сохраняю текущий Makefile.|نخستین اعمال وصله؛ Makefile فعلی ذخیره می‌شود.|首次应用补丁，正在备份当前 Makefile。
Hook_Applying|Applying Vermagic patch (@1@)...|Применяю патч vermagic (@1@)…|در حال اعمال وصلهٔ vermagic (@1@)…|正在应用 vermagic 补丁（@1@）…
Hook_PatchDone|SUCCESS: Makefile modified.|Готово: Makefile изменён.|انجام شد: Makefile تغییر کرد.|完成：Makefile 已修改。
Hook_PatchError|Patching error!|Ошибка применения патча.|اعمال وصله ناموفق بود.|应用补丁失败。
Hook_NoHashMethod|Could not detect hashing method.|Не удалось распознать способ вычисления хеша.|روش محاسبهٔ هش شناسایی نشد.|无法识别哈希计算方式。
Hook_TargetMissing|File @1@ not found.|Файл @1@ не найден.|پروندهٔ @1@ پیدا نشد.|找不到文件 @1@。
Hook_End|>>> Script hooks.sh finished.|>>> Скрипт hooks.sh завершён.|>>> اسکریپت hooks.sh پایان یافت.|>>> hooks.sh 已完成。
ROUTERFW_HOOK_CATALOG
}

hook_text() {
    local key=$1 value token index
    shift
    value=${HOOK_TEXT[$key]}
    while [[ "$value" =~ @([1-9][0-9]*)@ ]]; do
        token=${BASH_REMATCH[0]} index=${BASH_REMATCH[1]}
        printf '%s%s' "${value%%"$token"*}" "${!index}"
        value=${value#*"$token"}
    done
    printf '%s' "$value"
}

hook_i18n_init
# Вспомогательные функции для вывода сообщений. // Helper functions for logging.
log() { echo -e "${CYAN}[HOOK]${NC} $1"; }
warn() { echo -e "${YELLOW}[HOOK] WARNING: $1${NC}"; }
err()  { echo -e "${RED}[HOOK] ERROR: $1${NC}"; }
log "$(hook_text Hook_Start "${HOOKS_VERSION}")"

# ======================================================================================
#  БЛОК 1: ДЕМОНСТРАЦИЯ МОДИФИКАЦИИ ФАЙЛОВ // BLOCK 1: FILE MODIFICATION DEMO
# ======================================================================================
# Этот блок показывает, как безопасно изменять файлы. // This block shows how to safely modify files.
# Ключевой аспект - идемпотентность (проверка на дубликаты). // Key aspect: idempotency (check for duplicates).
# ======================================================================================
log "$(hook_text Hook_CheckSignature)" # Проверка и установка автографа сборки...
TARGET_FILE=$(find . -maxdepth 1 -name "README*" | head -n 1)
[ -z "$TARGET_FILE" ] && TARGET_FILE="README.md" && touch "$TARGET_FILE"
TIMESTAMP=$(date "+%Y-%m-%d %H:%M:%S")
SIGNATURE="Build processed by SourceBuilder"

# Проверяем, что подпись отсутствует, и только тогда добавляем. // Check if signature is missing before adding.
if ! grep -Fq "$SIGNATURE" "$TARGET_FILE"; then
    log "$(hook_text Hook_AddSignature "$TARGET_FILE")" # Добавляем автограф в файл...
    echo "" >> "$TARGET_FILE"
    echo "--- $SIGNATURE on $TIMESTAMP ---" >> "$TARGET_FILE"
    # Валидация записи для надежности // Record validation for reliability
    if grep -Fq "$SIGNATURE" "$TARGET_FILE"; then
        echo -e "${GREEN}       $(hook_text Hook_ReadmeDone)${NC}" # УСПЕХ: README обновлен.
    else
        err "$(hook_text Hook_ReadmeFailed)" # Не удалось записать автограф в файл!
    fi
fi

# ======================================================================================
#  БЛОК 1.1: АВТО-ВКЛЮЧЕНИЕ WI-FI (ЧЕРЕЗ UCI-DEFAULTS) // BLOCK 1.1: AUTO-ENABLE WI-FI
# ======================================================================================
# Назначение: Обеспечить работающий Wi-Fi "из коробки". // Purpose: Ensure Wi-Fi works out-of-the-box.
# Метод: Создание скрипта в /etc/uci-defaults. // Method: Create script in /etc/uci-defaults.
# ======================================================================================
log "$(hook_text Hook_WifiCheck)" # Проверка конфигурации Wi-Fi...
# Исключаем платформы (например, x86). // Exclude platforms like x86.
if [[ "$SRC_TARGET" == "x86" ]]; then
    warn "$(hook_text Hook_WifiX86)" # Для x86 авто-включение Wi-Fi пропущено.
else
    # Путь /files/ соответствует корню / в прошивке. // /files/ path matches root / in firmware.
    UCI_DEFAULTS_DIR="files/etc/uci-defaults"
    SCRIPT_NAME="99-enable-wifi"
    # Создаем директорию, если её нет // Create directory if missing
    mkdir -p "$UCI_DEFAULTS_DIR"
    log "$(hook_text Hook_WifiCreate "$UCI_DEFAULTS_DIR/$SCRIPT_NAME")" # Создание сценария первой загрузки...

    # Генерируем скрипт активации. // Generate activation script.
    cat <<EOF > "$UCI_DEFAULTS_DIR/$SCRIPT_NAME"
#!/bin/sh
# Включаем все найденные радио-модули // Enable all found radio modules
for radio in \$(uci show wireless | grep =device | cut -d. -f2); do
    uci set wireless.\$radio.disabled='0'
done
uci commit wireless
/sbin/wifi reload
exit 0
EOF
    # Скрипт в uci-defaults ДОЛЖЕН быть исполняемым. // Script must be executable.
    chmod +x "$UCI_DEFAULTS_DIR/$SCRIPT_NAME"

    if [ -f "$UCI_DEFAULTS_DIR/$SCRIPT_NAME" ]; then
        echo -e "${GREEN}       $(hook_text Hook_WifiDone)${NC}" # УСПЕХ: Скрипт добавлен.
    else
        err "$(hook_text Hook_WifiFailed)" # Не удалось создать скрипт активации!
    fi
fi

# ======================================================================================
#  БЛОК 1.2: АВТОМАТИЧЕСКИЙ ПАТЧ ДЛЯ 16MB FLASH // BLOCK 1.2: AUTO-PATCH FOR 16MB FLASH
# ======================================================================================
# Назначение: Подготовка для устройств с перепаянной флеш-памятью. // Purpose: Hack for 16MB flash mods.
# Применимо для: ramips (mt7621/7628/7688). // Applicable for: ramips platforms.
# ======================================================================================
# if [[ "$SRC_TARGET" == "ramips" && "$SRC_SUBTARGET" == "mt76x8" ]]; then
#     log ">>> Checking hardware Flash limits (16MB Hack)..." # Проверка аппаратных лимитов Flash памяти...
#     DTS_FILE="target/linux/ramips/dts/mt7628an.dtsi"
#     MK_FILE="target/linux/ramips/image/mt76x8.mk"
#     # --- Модификация Device Tree (DTS) --- // DTS Modification
#     if [ -f "$DTS_FILE" ] && ! grep -q "0xfb0000" "$DTS_FILE"; then
#         log "DTS: Increasing 'firmware' partition size..." # DTS: Увеличиваю размер раздела 'firmware'...
#         [ ! -f "${DTS_FILE}.bak" ] && cp "$DTS_FILE" "${DTS_FILE}.bak"
#         sed -i 's/<0x7b0000>/<0xfb0000>/g' "$DTS_FILE"
#         if grep -q "0xfb0000" "$DTS_FILE"; then 
#             echo -e "${GREEN}       SUCCESS: DTS updated.${NC}" # УСПЕХ: DTS обновлен.
#         else 
#             err "Modification error in $DTS_FILE" # Ошибка модификации...
#         fi
#     fi
#     # --- Модификация лимитов Makefile --- // Makefile limits modification
#     if [ -f "$MK_FILE" ] && ! grep -Eiq "16064k|15872k" "$MK_FILE"; then
#         log "MK: Removing 'Image too big' limit..." # MK: Снятие ограничения 'Image too big'...
#         [ ! -f "${MK_FILE}.bak" ] && cp "$MK_FILE" "${MK_FILE}.bak"
#         sed -i -e 's/7872k/15872k/g' -e 's/8064k/16064k/g' "$MK_FILE"
#         echo -e "${GREEN}       SUCCESS: Build limits updated.${NC}" # УСПЕХ: Лимиты сборщика обновлены.
#     fi
# fi

# ======================================================================================
#  БЛОК 1.3: ИСПРАВЛЕНИЕ СБОРКИ RUST (LLVM CI 404 FIX) // BLOCK 1.3: RUST BUILD FIX
# ======================================================================================
# Назначение: Решение проблемы с ошибкой 404 при скачивании LLVM. // Purpose: Fix 404 error on LLVM download.
# Действие: Принудительное включение локальной сборки LLVM. // Action: Force local LLVM build.
# ======================================================================================
RUST_MK="feeds/packages/lang/rust/Makefile"

if [ -f "$RUST_MK" ]; then
    log "$(hook_text Hook_RustCheck)" # Проверка конфигурации Rust...

    # 1. Проверяем, применено ли уже исправление (идемпотентность). // Check if fix is already applied.
    if grep -q "llvm.download-ci-llvm=false" "$RUST_MK"; then
        log "$(hook_text Hook_RustAlready)" # Загрузка LLVM уже отключена. Пропуск.
    else
        # 2. Ищем, включена ли загрузка (значение true). // Check if download is enabled (true).
        if grep -q "llvm.download-ci-llvm=true" "$RUST_MK"; then
            log "$(hook_text Hook_RustPatch)" # Патчим Makefile, отключаем загрузку...
            
            # Создаем бэкап, если его нет // Create backup if missing
            [ ! -f "${RUST_MK}.bak" ] && cp "$RUST_MK" "${RUST_MK}.bak"

            # Заменяем true на false // Replace true with false
            sed -i 's/llvm.download-ci-llvm=true/llvm.download-ci-llvm=false/g' "$RUST_MK"

            # 3. Валидация изменений // Validation
            if grep -q "llvm.download-ci-llvm=false" "$RUST_MK"; then
                echo -e "${GREEN}       $(hook_text Hook_RustDone)${NC}" # УСПЕХ: Makefile изменен.
                
                # ВАЖНО: Очистка пакета, чтобы сбросить старую конфигурацию // IMPORTANT: Clean package to reset config
                log "$(hook_text Hook_RustClean)"
                make package/feeds/packages/rust/clean >/dev/null 2>&1
            else
                err "$(hook_text Hook_RustFailed)" # Не удалось изменить Makefile!
            fi
        else
            warn "$(hook_text Hook_RustFlag)" # Флаг не найден. Требуется ручная проверка.
        fi
    fi
else
    # Если файла нет, возможно, фиды еще не установлены // If file missing, feeds might not be installed
    warn "$(hook_text Hook_RustMissing "$RUST_MK")" # Файл Rust Makefile не найден. Пропуск.
fi

# ======================================================================================
#  БЛОК 1.4: ИСПРАВЛЕНИЕ СБОРКИ LIBCRYPT (GCC 13+) // BLOCK 1.4: LIBCRYPT BUILD FIX
# ======================================================================================
# Назначение: Решение проблемы с ошибкой "-Werror=format-nonliteral".
# Purpose: Fix "-Werror=format-nonliteral" build error with modern compilers.
# ======================================================================================
LIBCRYPT_MK="feeds/packages/libs/libxcrypt/Makefile"

if [ -f "$LIBCRYPT_MK" ]; then
    log "$(hook_text Hook_LibCheck)"

    # Проверяем, не был ли патч применен ранее.
    if ! grep -q "Wno-error=format-nonliteral" "$LIBCRYPT_MK"; then
        log "$(hook_text Hook_LibPatch)"
        
        # Создаем бэкап, если его нет
        [ ! -f "${LIBCRYPT_MK}.bak" ] && cp "$LIBCRYPT_MK" "${LIBCRYPT_MK}.bak"

        # Добавляем флаг компилятора после строки с определением пакета
        sed -i "/PKG_NAME:=libxcrypt/a TARGET_CFLAGS += -Wno-error=format-nonliteral" "$LIBCRYPT_MK"

        # Валидация
        if grep -q "Wno-error=format-nonliteral" "$LIBCRYPT_MK"; then
            echo -e "${GREEN}       $(hook_text Hook_LibDone)${NC}"
            # Очистка пакета, чтобы изменения применились
            log "$(hook_text Hook_LibClean)"
            make package/feeds/packages/libxcrypt/clean >/dev/null 2>&1
        else
            err "$(hook_text Hook_LibFailed)"
        fi
    else
        log "$(hook_text Hook_LibAlready)"
    fi
else
    warn "$(hook_text Hook_LibMissing "$LIBCRYPT_MK")"
fi

# ======================================================================================
#  БЛОК 2: SMART FEED MANAGER
# ======================================================================================
# Назначение: Управление внешними репозиториями пакетов. // Purpose: Manage external package feeds.
# Функция add_feed инкапсулирует логику добавления. // add_feed function encapsulates addition logic.
# ======================================================================================
log "$(hook_text Hook_FeedCheck)" # Проверка и интеграция внешних фидов...
add_feed() {
    local FEED_NAME="$1"
    local FEED_URL="$2"
    local FEED_FILE="feeds.conf.default"

    # 1. Проверка, не добавлен ли фид ранее. // Check if feed exists.
    if grep -qE "^src-git ${FEED_NAME} " "$FEED_FILE" || grep -Fq "$FEED_URL" "$FEED_FILE"; then
        log "$(hook_text Hook_FeedAlready "$FEED_NAME")" # Фид уже присутствует. Пропуск.
    else
        log "$(hook_text Hook_FeedAdd "$FEED_NAME" "$FEED_URL")" # Добавляем фид...
        echo "src-git ${FEED_NAME} ${FEED_URL}" >> "$FEED_FILE"

        # 2. Обновление и установка пакетов ТОЛЬКО из этого фида. // Update/Install ONLY this feed.
        log "$(hook_text Hook_FeedIntegrate "$FEED_NAME")" # Интеграция пакетов...
        if ! ./scripts/feeds update "$FEED_NAME"; then
            warn "$(hook_text Hook_FeedRetry "$FEED_NAME")" # Первая попытка неудачна. Повтор.
            sleep 3
            ./scripts/feeds update "$FEED_NAME"
        fi

        # 3. Финальная проверка и установка. // Final check and install.
        if ./scripts/feeds install -a -p "$FEED_NAME"; then
            echo -e "${GREEN}       $(hook_text Hook_FeedDone "$FEED_NAME")${NC}" # УСПЕХ: Пакеты установлены.
        else
            err "$(hook_text Hook_FeedFailed "$FEED_NAME")" # Ошибка: Не удалось обновить фид.
            sed -i "/${FEED_NAME}/d" "$FEED_FILE" # Rollback
        fi
    fi
}

# --- СПИСОК РЕПОЗИТОРИЕВ ДЛЯ ДОБАВЛЕНИЯ --- // REPOSITORY LIST TO ADD
# add_feed "amneziawg" "https://github.com/amnezia-vpn/amneziawg-openwrt.git"

# ======================================================================================
#  БЛОК 3: VERMAGIC HACK И УМНАЯ ОЧИСТКА КЭША // BLOCK 3: VERMAGIC HACK & SMART CACHE CLEAN
# ======================================================================================
# Назначение: Обеспечить совместимость с официальными kmod. // Purpose: Ensure kmod compatibility.
# Решение: Подмена vermagic в процессе сборки. // Solution: Patch vermagic during build.
# ======================================================================================
log "$(hook_text Hook_VermagicCheck)" # Проверка необходимости Vermagic Hack...
CLEAN_VER=$(echo "$SRC_BRANCH" | sed 's/^v//')
VERMAGIC_MARKER=".last_vermagic"
TARGET_MK="include/kernel-defaults.mk"
BACKUP_MK="include/kernel-defaults.mk.bak"

# 1. Определяем дистрибутив (OpenWrt/ImmortalWrt). // Determine distro type.
if grep -riq "immortalwrt" include/version.mk package/base-files/files/etc/openwrt_release 2>/dev/null; then
    DISTRO_NAME="immortalwrt"
    # Зеркала: PKU (релизы 24.10.4), SJTU (24.10-SNAPSHOT kmods 6.6.95 → 3ca4b8cb...a86cab), Official, KyaruCloud
    IW_MIRRORS=( "https://mirrors.pku.edu.cn/immortalwrt" "https://mirrors.sjtug.sjtu.edu.cn/immortalwrt" "https://downloads.immortalwrt.org" "https://immortalwrt.kyarucloud.moe" )
    log "$(hook_text Hook_Distro IMMORTALWRT)" # Обнаружен дистрибутив: IMMORTALWRT
else
    DISTRO_NAME="openwrt"
    DOWNLOAD_DOMAIN="downloads.openwrt.org"
    log "$(hook_text Hook_Distro OPENWRT)" # Обнаружен дистрибутив: OPENWRT
fi

# 2. Пропускаем SNAPSHOT/master сборки. // Skip SNAPSHOT/master builds.
if [[ "$CLEAN_VER" == *"SNAPSHOT"* ]] || [[ "$CLEAN_VER" == *"master"* ]]; then
    warn "$(hook_text Hook_Snapshot)" # Сборка SNAPSHOT. Hack не применяется.
    if [ -f "$BACKUP_MK" ]; then
        log "$(hook_text Hook_Restore)" # Восстанавливаем оригинальный Makefile...
        cp -f "$BACKUP_MK" "$TARGET_MK"
    fi
else
    # Для релизных сборок пытаемся получить хэш. // For release builds, try to get the hash.
    KERNEL_HASH=""

    # 3. СПЕЦИАЛЬНЫЙ СЛУЧАЙ: Ветки с именем релиза в формате openwrt-24.10-6.6 (ядро 6.6.95).
    #    Хэш берём ТОЛЬКО со страницы kmods (формат 6.6.95-1-<32hex>). Snapshot-manifest даёт хэш
    #    другого ядра → несовместимые kmod и "Hash changed" при каждой сборке.
    if [[ "$CLEAN_VER" == "openwrt-24.10-6.6" ]]; then
        warn "$(hook_text Hook_Special "$CLEAN_VER")"
        KMODS_PATH="releases/24.10-SNAPSHOT/targets/${SRC_TARGET}/${SRC_SUBTARGET}/kmods/"
        for BASE in "${IW_MIRRORS[@]}"; do
            KMODS_URL="${BASE}/${KMODS_PATH}"
            log "$(hook_text Hook_Kmods "$KMODS_URL")"
            KERNEL_HASH=$(curl -s --fail --connect-timeout 15 "$KMODS_URL" | grep -oE "6\.6\.95-1-[0-9a-f]{32}" | head -n 1 | cut -d"-" -f3)
            if [[ "$KERNEL_HASH" =~ ^[0-9a-f]{32}$ ]]; then
                log "$(hook_text Hook_MirrorHash "$KERNEL_HASH")"; break
            fi
            KERNEL_HASH=""
        done
        if [ -z "$KERNEL_HASH" ]; then
            warn "$(hook_text Hook_KmodsEmpty)"
        fi
    fi

    # 4. СТАНДАРТНЫЙ СЛУЧАЙ: Если хэш не был получен ранее, скачиваем манифест (релиз или snapshot).
    #    Для openwrt-24.10-6.6 НЕ используем манифест — только kmods (блок 3); иначе подставится чужой snapshot-хэш.
    if [ -z "$KERNEL_HASH" ] && [[ "$CLEAN_VER" != "openwrt-24.10-6.6" ]]; then
        log "$(hook_text Hook_Target "$CLEAN_VER" "$SRC_TARGET" "$SRC_SUBTARGET")" # Целевая версия...
        MANIFEST_DATA=""

        if [[ "$DISTRO_NAME" == "immortalwrt" ]] && [[ -n "${IW_MIRRORS+x}" ]]; then
            # ImmortalWrt: пробуем зеркала по порядку (PKU → Official → KyaruCloud)
            for BASE in "${IW_MIRRORS[@]}"; do
                MANIFEST_URL="${BASE}/releases/${CLEAN_VER}/targets/${SRC_TARGET}/${SRC_SUBTARGET}/${DISTRO_NAME}-${CLEAN_VER}-${SRC_TARGET}-${SRC_SUBTARGET}.manifest"
                log "$(hook_text Hook_TryManifest "$MANIFEST_URL")"
                MANIFEST_DATA=$(curl -s --fail --connect-timeout 15 "$MANIFEST_URL")
                [ -n "$MANIFEST_DATA" ] && break
            done
            if [ -z "$MANIFEST_DATA" ]; then
                warn "$(hook_text Hook_FallbackMirrors)"
                for BASE in "${IW_MIRRORS[@]}"; do
                    MANIFEST_URL="${BASE}/snapshots/targets/${SRC_TARGET}/${SRC_SUBTARGET}/${DISTRO_NAME}-${SRC_TARGET}-${SRC_SUBTARGET}.manifest"
                    MANIFEST_DATA=$(curl -s --fail --connect-timeout 15 "$MANIFEST_URL")
                    [ -n "$MANIFEST_DATA" ] && break
                done
            fi
        else
            # OpenWrt или один URL
            MANIFEST_URL="https://${DOWNLOAD_DOMAIN}/releases/${CLEAN_VER}/targets/${SRC_TARGET}/${SRC_SUBTARGET}/${DISTRO_NAME}-${CLEAN_VER}-${SRC_TARGET}-${SRC_SUBTARGET}.manifest"
            log "$(hook_text Hook_DownloadManifest "$MANIFEST_URL")"
            MANIFEST_DATA=$(curl -s --fail "$MANIFEST_URL")
            if [ -z "$MANIFEST_DATA" ]; then
                warn "$(hook_text Hook_FallbackSnapshot)"
                MANIFEST_URL="https://${DOWNLOAD_DOMAIN}/snapshots/targets/${SRC_TARGET}/${SRC_SUBTARGET}/${DISTRO_NAME}-${SRC_TARGET}-${SRC_SUBTARGET}.manifest"
                MANIFEST_DATA=$(curl -s --fail "$MANIFEST_URL")
            fi
        fi

        if [ -n "$MANIFEST_DATA" ]; then
            # Извлекаем хэш ядра (vermagic). // Extract kernel hash.
            KERNEL_HASH=$(echo "$MANIFEST_DATA" | grep -m 1 '^kernel - ' | grep -oE '[0-9a-f]{32}' | head -n 1)
        else
            warn "$(hook_text Hook_ManifestMissing)" # Манифест не найден.
            err "$(hook_text Hook_ManifestSkipped)" # Манифест не найден.
        fi
    fi

    # 5. ПРОВЕРКА ХЭША И ОСНОВНАЯ ЛОГИКА
    if [[ ! "$KERNEL_HASH" =~ ^[0-9a-f]{32}$ ]]; then
        err "$(hook_text Hook_HashInvalid)" # Некорректный хэш.
    else
        echo -e "${GREEN}       $(hook_text Hook_OfficialHash "$KERNEL_HASH")${NC}" # Официальный хэш...
        OLD_HASH=""
        [ -f "$VERMAGIC_MARKER" ] && OLD_HASH=$(cat "$VERMAGIC_MARKER")

        # 5.1. УМНАЯ ОЧИСТКА КЭША. // SMART CACHE CLEANING.
        if [ "$OLD_HASH" != "$KERNEL_HASH" ]; then
            if [[ "${ROUTERFW_KERNEL_LIFECYCLE:-0}" != 1 ]]; then
                warn "$(hook_text Hook_CacheChanged)" # Хеш изменился. Глубокая очистка...
                make target/linux/clean > /dev/null 2>&1
                rm -rf tmp/.packageinfo tmp/.targetinfo tmp/.config-target.in
                find build_dir/target-* -maxdepth 1 -type d -name "linux-*" -exec rm -rf {} + 2>/dev/null
                rm -rf staging_dir/target-*/pkginfo/kernel.default.install 2>/dev/null
                if [[ "$CLEAN_VER" == "19.07"* ]]; then rm -rf staging_dir/target-*/root-* 2>/dev/null; fi
            fi
            echo "$KERNEL_HASH" > "$VERMAGIC_MARKER"
            log "$(hook_text Hook_CacheReset)" # Кэши полностью сброшены.
        else
            log "$(hook_text Hook_CacheKept)" # Хеш не изменился. Кэш используется.
        fi

        # 5.2. Патчинг Makefile // Patching Makefile
        if [ -f "$TARGET_MK" ]; then
            PATCH_STRATEGY=""
            SEARCH_PATTERN=""
            # Определение типа синтаксиса // Detect syntax type
            if grep -Fq '$(MKHASH) md5' "$TARGET_MK"; then
                PATCH_STRATEGY="modern"; SEARCH_PATTERN='\$(MKHASH) md5'
            elif grep -Fq 'mkhash md5' "$TARGET_MK"; then
                PATCH_STRATEGY="legacy_mkhash"; SEARCH_PATTERN='mkhash md5'
            elif grep -Fq 'md5sum' "$TARGET_MK" && grep -Fq '.vermagic' "$TARGET_MK"; then
                PATCH_STRATEGY="legacy_md5sum"; SEARCH_PATTERN='md5sum | cut -d . .'
            fi

            if [ -z "$PATCH_STRATEGY" ] && [ -f "$BACKUP_MK" ]; then
                cp -f "$BACKUP_MK" "$TARGET_MK"
                # Re-detect...
                if grep -Fq '$(MKHASH) md5' "$TARGET_MK"; then PATCH_STRATEGY="modern"; SEARCH_PATTERN='\$(MKHASH) md5'; fi
            fi

            if [ -n "$PATCH_STRATEGY" ]; then
                if [ ! -f "$BACKUP_MK" ]; then
                    warn "$(hook_text Hook_FirstPatch)" # Первый патч. Сохраняем текущий Makefile.
                    cp "$TARGET_MK" "$BACKUP_MK"
                else
                    cp -f "$BACKUP_MK" "$TARGET_MK"
                fi
                log "$(hook_text Hook_Applying "$PATCH_STRATEGY")" # Применяем патч...
                if [ "$PATCH_STRATEGY" == "legacy_md5sum" ]; then
                    sed -i "s/md5sum | cut -d ' ' -f1/echo $KERNEL_HASH/g" "$TARGET_MK"
                else
                    sed -i "s/$SEARCH_PATTERN/echo $KERNEL_HASH/g" "$TARGET_MK"
                fi
                if grep -q "$KERNEL_HASH" "$TARGET_MK"; then
                    echo -e "${GREEN}       $(hook_text Hook_PatchDone)${NC}" # УСПЕХ: Makefile модифицирован.
                else
                    err "$(hook_text Hook_PatchError)"; exit 1
                fi
            else
                warn "$(hook_text Hook_NoHashMethod)" # Не удалось определить метод хэширования.
            fi
        else
            err "$(hook_text Hook_TargetMissing "$TARGET_MK")"; exit 1 # Файл не найден.
        fi
    fi
fi
# ======================================================================================
#  ФИНАЛ // FINAL
# ======================================================================================
log "$(hook_text Hook_End)" # Сценарий hooks.sh завершен.
exit 0
# checksum:MD5=989607f350baeda574b8f863010524fd