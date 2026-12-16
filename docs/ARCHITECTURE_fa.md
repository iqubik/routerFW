# file: docs/ARCHITECTURE_fa.md
<p align="center">
  <a href="ARCHITECTURE_ru.md">🇷🇺 Русский</a> | <a href="ARCHITECTURE_en.md">🇺🇸 English</a> | <b>فارسی</b> | <a href="ARCHITECTURE_zh.md">简体中文</a>
</p>

---

# معماری و جریان پردازش routerFW

> نسخهٔ مرجع: 4.80؛ آخرین به‌روزرسانی معماری پایه: 2026-12.

---

## ۱. نقطه‌های ورود اصلی

```
کاربر
 ├── ویندوز → _Builder.bat (PowerShell/Batch؛ منوی تعاملی یا CLI)
 └── لینوکس → _Builder.sh (Bash؛ منوی تعاملی با ساخت موازی، یا CLI)
```

هر دو راه‌انداز از نظر قابلیت برابرند: منو و منطق یکسان، با نحو پوستهٔ متفاوت. آرگومان خط فرمان را هم برای اجرای غیرتعاملی در اسکریپت و CI می‌پذیرند.

**فرمان‌های CLI مستقل از بزرگی حروف‌اند.** آرگومان نخست اختیاری، حالت ساخت را تعیین می‌کند: `ib` یا `image` برای Image Builder و `src` یا `source` برای Source Builder. پس از آن فرمان و آرگومان‌هایش می‌آیند:

| فرمان (نام مستعار) | آرگومان‌ها | توضیح |
|-------------------|-----------|-------------|
| `build`، `b` | `<id>` | ساخت پروفایل انتخاب‌شده (شناسه شماره یا نام است). |
| `build-all`، `a`، `all` | — | فقط Image Builder؛ Bash موازی (پیش‌فرض `ROUTERFW_JOBS` برابر ۶) و خط فرمان ویندوز ترتیبی است؛ گزینهٔ **A** شمار ساخت هم‌زمان را می‌پرسد (پیش‌فرض ۶). در Source Builder رد می‌شود. |
| `edit`، `e` | `[id]` | ویرایش پروفایل در $EDITOR؛ بدون شناسه، انتخاب تعاملی. |
| `menuconfig`، `k` | `<id>` | اجرای menuconfig، فقط Source Builder. |
| `import`، `i` | `<id>` | ورود .ipk/.apk به درخت پروفایل؛ فقط Source Builder. پشتیبانی APK از v4.50. |
| `wizard`، `w` | — | راهنمای ساخت پروفایل جدید. |
| `clean`، `c` | `[type] [id\|A]` | پاک‌سازی؛ نوع ۱–۶ در Source یا ۱–۳ در Image؛ شناسه یا A برای همه. |
| `state`، `s` | — | نمایش علامت‌های وضعیت پروفایل F/P/S/M/H/X/OI/OS؛ فایل، بسته و خروجی ساخت. |
| `check` | `<id>` | افزودن یا به‌روزرسانی جمع کنترلی در profiles/ID.conf. |
| `check-all` | — | افزودن یا به‌روزرسانی checksum:MD5 در فایل‌های بازکننده. |
| `check-clear` | `[<id>]` | پاک‌کردن checksum:MD5 از همهٔ فایل‌ها یا یک پروفایل. |
| `help`، `-h`، `--help` | — | چاپ راهنمای CLI. |
| *آرگومان موقعیتی* | `<id>` | یک شماره یعنی ساخت پروفایل با همان شماره. |

در ساخت دسته‌ای ImageBuilder در SH هر پروفایل بدون ورودی اجرا می‌شود. بررسی فقط‌خواندنی APK نام پرونده‌ها را تغییر نمی‌دهد و خطا فقط همان پروفایل را متوقف می‌کند. مهلت پیش‌فرض هر پروفایل ۲۷۰۰ ثانیه است و با `ROUTERFW_IB_TIMEOUT_SECONDS` تنظیم می‌شود. پس از ساخت فقط کانتینرها و شبکهٔ پروژهٔ Compose مربوط پاک می‌شوند؛ ولوم‌ها حفظ می‌شوند. شناسهٔ موتور Docker در رکورد `[ROUTERFW_RUNTIME]` ثبت می‌شود.

**انتخاب محیط اجرای کانتینر:** `--runtime=auto|docker|podman`، شکل کوتاه `-r auto|docker|podman` یا متغیر `ROUTERFW_RUNTIME`. در `auto`، اگر Docker و Podman هر دو باشند، اجرای تعاملی از کاربر می‌پرسد و فرمان غیرتعاملی بدون بازکردن منو یکی را انتخاب می‌کند. در WSL در نبود فرمان‌های بومی لینوکس، Bash می‌تواند از `docker.exe` یا `podman.exe` استفاده کند.

**مجوزهای فایل در IB/SB:** [درس ۹](09-file-permissions.fa.md) سیاست مشترک مجوز `custom_files`، استثناهای امن و اعتبارسنجی محیط آماده‌سازی را توضیح می‌دهد.

**آزمون محلی و CI.** در GitHub Actions، اسکریپت `scripts/tester.sh` روی `ubuntu-24.04` اجرا می‌شود. در `windows-2025` دو بخش `scripts/tester.bat` با `--ci-native-only` و `"Python Regression Suite"` اجرا می‌شوند. موفقیت `windows-tests` مستلزم موفقیت هر دو است. در آزمون‌های جداگانهٔ کانتینر، Docker از کش BuildKit و نمونه‌های قالب rootfs استفاده می‌کند و Podman با کش مستقل لایه‌ها از طریق `.github/scripts/podman-smoke.sh` اجرا می‌شود.

- ویندوز: `scripts/tester.bat` مجموعهٔ کامل ویندوز را اجرا می‌کند. `ROUTERFW_TEST_SKIP_PACKER=1` عمداً بسته‌بندی را رد می‌کند و نتیجه کامل نیست.
- لینوکس: `bash ./scripts/tester.sh` بدون راه‌اندازی کانتینر بررسی می‌کند؛ `bash ./scripts/tester.sh --ci` کل مجموعه، شامل Docker و Podman، را اجرا می‌کند.
- آزمون مجزا: `bash ./scripts/tester.sh "Docker Smoke"` و `bash ./scripts/tester.sh "Podman Smoke"`. همان فرمان‌ها در کارهای CI اجرا می‌شوند.

آزمون اولیه ایمیج‌های سازنده را می‌سازد و نوشتن در حجم IB/SRC، مجوز کاربر و سازگاری glibc را می‌سنجد. به محیط اجرای سالم، Compose، Python 3 و شبکه نیاز دارد؛ نبود وابستگی باعث شکست آزمون انتخابی است. هر آزمون پروژهٔ Compose خود را دارد و فقط کانتینر، حجم و خروجی خودش را حذف می‌کند. این آزمون‌ها میان‌افزار نمی‌سازند و Menuconfig را باز نمی‌کنند. برای بازتولید وضعیت checkout تمیز، از یک کپی کاری جدا و تازه استفاده کنید. گزارش‌ها: `tmp/tester_log_win.md` و `tmp/tester_log_lin.md`؛ CI حتی در شکست آن‌ها را بارگذاری می‌کند.

---

## ۲. ترتیب آغاز به کار (هر دو سکو)

```
آغاز
  │
  ├─ [1] Bash: trap EXIT → cleanup_runtime; SIGINT/SIGTERM → cleanup_interrupt
  │
  ├─ [2] تشخیص زبان: گزینهٔ CLI، localeهای FA/ZH و امتیازدهی RU (LANG +4، locale +3، منطقهٔ زمانی +2؛ WSL: Get-WinSystemLocale +5)
  │        └─ بارگذاری system/lang/{ru|en|fa|zh}.env ← مقداردهی L_* / H_*
  │
  ├─ [3] پردازش محیط اجرا: ROUTERFW_RUNTIME / --runtime / -r → auto، docker یا podman
  │
  ├─ [4] resolve_runtime:
  │        Docker: docker compose / docker-compose / docker.exe compose
  │        Podman: podman compose / podman-compose / podman.exe compose
  │        auto: در حالت تعاملی، اگر هر دو موتور حاضر باشند از کاربر بپرس
  │
  ├─ [5] Bash و Docker بومی: DOCKER_CONFIG موقت با حفظ زمینه و TLS
  │        در صورت وجود config.json، حذف auths و credsStore و credHelpers با python3 میزبان
  │        docker.exe بدون این مرحله از تنظیمات ویندوز استفاده می‌کند
  │
  ├─ [6] بازکردن گزینشی (_unpacker.sh / _unpacker.bat):
  │        در راه‌اندازی، با ROUTERFW_REPAIR=1 یا وقتی فایل کلیدی وجود ندارد.
  │        برای ارتقا، کاربر Builder را می‌بندد و بازکنندهٔ تازه را مستقیم اجرا می‌کند.
  │        بازکننده نسخه را تشخیص می‌دهد، پشتیبان می‌گیرد و تغییرها را در
  │        .routerfw-update/ ثبت می‌کند. در تداخل، B تأیید و Enter/0 لغو می‌کند.
  │        فقط SRC_PREBUILT* غایب به پروفایل‌های موجود اضافه می‌شود؛
  │        پروفایل‌های حذف‌شده، کش و ولوم‌های ساخت دست‌نخورده می‌مانند.
  │
  ├─ [7] ایجاد پوشه‌ها (profiles/، custom_files/، firmware_output/، custom_packages/،
  │                  src_packages/، custom_patches/؛
  │                  firmware_output/imagebuilder/ و firmware_output/sourcebuilder/،
  │                  به‌علاوهٔ زیرپوشهٔ imagebuilder/<profile> و sourcebuilder/<profile> از 4.45 در هر دو سکو)
  │
  ├─ [8] مهاجرت متغیر پروفایل PKGS→IMAGE_PKGS، EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME
  │        (تکرارپذیر و در هر راه‌اندازی)
  │
  └─ [9] نگاشت معماری؛ پرکردن SRC_ARCH از SRC_TARGET/SRC_SUBTARGET
          فقط در پروفایل فاقد SRC_ARCH
```

**محلی‌سازی (گام [2]):** رشته‌های رابط در فرهنگ‌های `system/lang/ru.env`، `en.env`، `fa.env` و `zh.env` هستند (قالب یکسان `KEY={C_VAL}text{C_RST}`، بدون نقل‌قول؛ `#` برای توضیح). دو بارگذار جداگانه جای‌نگهدارندهٔ رنگ مانند `{C_VAL}`، `{C_RST}` و `{C_ERR}` را جایگزین و متغیرهای `L_*` و `H_*` را مقداردهی می‌کنند:
- **_Builder.sh:** تابع `load_lang()` خط‌به‌خط می‌خواند، با `${val//\{C_VAL\}/$C_VAL}` و مانند آن رنگ را جایگزین می‌کند و با `printf -v "$key"` متغیر می‌سازد.
- **_Builder.bat:** حلقهٔ `for /f` با `tokens=1,* delims==` فایل را می‌خواند و با `!_v:{C_VAL}=%C_VAL%!` و موارد مشابه جایگزینی تأخیری انجام می‌دهد؛ به `setlocal enabledelayedexpansion` نیاز دارد. اگر فایل زبان انتخابی موجود نباشد، `system/lang/en.env` استفاده می‌شود.

---

## ۳. فرمان‌های منوی تعاملی

```
منوی اصلی
  ├─ [شماره]       ساخت پروفایل انتخاب‌شده
  ├─ [M]          تغییر حالت ساخت: IMAGE ↔ SOURCE
  ├─ [E]          ویرایش: گشودن پوشه و پروفایل در $EDITOR
  ├─ [A]          ساخت همهٔ پروفایل‌ها فقط در حالت IMAGE
  │               Bash: موازی (`ROUTERFW_JOBS`، پیش‌فرض ۶)؛ ویندوز: خط فرمان ترتیبی؛ منوی A شمار ساخت هم‌زمان را می‌پرسد (پیش‌فرض ۶)
  │               SOURCE build-all در هر دو سازنده رد می‌شود
  ├─ [K]          Menuconfig فقط در Source Builder
  ├─ [C]          راهنمای پاک‌سازی (کش، حجم‌ها، بازنشانی کامل)
  ├─ [W]          راهنمای پروفایل جدید → system/create_profile.sh / .ps1 (خروج: 0 مانند منوی اصلی)
  ├─ [I]          واردکردن .ipk/.apk → system/import_ipk.sh / .ps1 (APK از v4.50)
  │               [I] → [A]  وارد کردن بسته‌ها برای همهٔ پروفایل‌ها با تأیید جداگانه برای هر پروفایل
  │                         → خلاصهٔ پروفایل‌ها و بسته‌ها
  ├─ [S]          پویشگر و نام‌گذاری .apk → system/apk_scanner.sh / .ps1 (از v4.70)
  │               [S] → [A]  همهٔ پروفایل‌ها: فقط بررسی، بدون تغییر نام
  ├─ [F]          به‌روزرسانی checksum:MD5 همهٔ فایل‌های بازکننده
  ├─ [P]          اجرای _packer.bat / _packer.sh برای بسته‌بندی منابع
  ├─ [T]          TestGate → scripts/testgate.bat (Windows / WSL)
  ├─ [Z]          بررسی میان‌افزار → scripts/firmware-check.bat / .sh
  └─ [0]          خروج
```

**فرمان‌های پنهان.** `F` مقدار MD5 فایل‌های فهرست بازکننده را به‌روز می‌کند، نه آنکه میان‌افزار را بررسی کند. `P` به بسته‌ساز متناظر در ریشه نیاز دارد. بدون اجراگرهای `scripts/`، فرمان‌های `T` و `Z` نامعتبرند. این ابزارهای توسعه در توزیع عادی نیستند. در WSL، فرمان `T` از طریق `cmd.exe` ابزار TestGate ویندوز را اجرا می‌کند؛ در لینوکس بومی از `bash ./scripts/tester.sh` در مخزن استفاده کنید.

### نشانگرهای پروفایل `[F P S M H X | OI OS]`

منوی اصلی نشانگرهای منابع هر پروفایل را برای بررسی سریع نمایش می‌دهد:

| نشانگر | توضیح |
|-----------|-------------|
| **F** (Files) | پوشش فایل در `custom_files/%ID%/` حاضر است؛ تنظیمات و فایل‌ها به ریشهٔ روتر می‌روند. |
| **P** (Packages) | بستهٔ ثالث `.ipk` یا `.apk` در `custom_packages/%ID%/` برای واردکردن یافت شد. |
| **S** (Source) | کد منبع بسته در `src_packages/%ID%/` موجود است. |
| **M** (Manual Config) | `manual_config` فعال، یعنی نتیجهٔ ذخیره‌شدهٔ Menuconfig، موجود است. |
| **H** (Hooks) | اسکریپت خودکارسازی `hooks.sh` در `custom_files/%ID%/`. |
| **X** (Patches) | وصلهٔ کد منبع در `custom_patches/%ID%/`. |
| **OI** | میان‌افزار Image Builder در `firmware_output/imagebuilder/%ID%/`. |
| **OS** | میان‌افزار Source Builder در `firmware_output/sourcebuilder/%ID%/`. |

---

## ۴. پویشگر APK: اعتبارسنجی بسته در Image Builder

```
system/apk_scanner.sh / system/apk_scanner.ps1  (v1.0، از v4.70)
  │
  ├─ اجرا: خودکار، پیش از Compose در حالت IB،
  │        وقتی در custom_packages/ فایل .apk باشد؛
  │        یا دستی با دکمهٔ [S] منوی اصلی و انتخاب پروفایل
  │
  ├─ پارامترها: $1 = PROFILE_ID، $2 = TARGET_ARCH، متغیر APK_SCANNER_LANG=RU|EN|FA|ZH
  │        (PowerShell: -ProfileId, -TargetArch, -Lang)
  │        [S] → [A]: --check-only (SH) / -CheckOnly (BAT) → خلاصهٔ پروفایل‌ها و بسته‌ها
  │
  ├─ [1] جست‌وجوی *.apk در custom_packages/<profile>/
  │        └─ نبود فایل → exit 0 بدون پیام
  │
  ├─ [2] برای هر APK:
  │        Docker / Podman: alpine:latest → apk adbdump
  │        │
  │        ├─ اتصال فقط‌خواندنی /data؛ در WSL با فایل ‎.exe‎: stdin → /tmp/routerfw-scan.apk
  │        ├─ خواندن سطربه‌سطر: name، version، arch
  │        └─ خطای خواندن ← ادامه با APK بعدی؛ کد خروج نهایی ۱
  │
  ├─ [3] اعتبارسنجی معماری:
  │        ├─ pkg_arch == "all" || "noarch"  →  همگانی (رد بررسی، تأیید)
  │        ├─ pkg_arch == target_arch        →  هم‌خوان (تأیید)
  │        └─ pkg_arch ≠ target_arch        →  هشدار غیرمسدودکننده
  │
  ├─ [4] مقایسهٔ نام فایل با فراداده:
  │        قالب مورد انتظار: <name>-<version>.apk
  │        ├─ هم‌خوان → نام درست (تأیید)
  │        ├─ در حالت [S] → [A] نام ناهماهنگ فقط هشدار می‌دهد؛ پرسشی مطرح نمی‌شود
  │        └─ ناهماهنگ → پرسش تغییر نام [Y/n]
  │              ├─ Y → mv / Rename-Item → ✓ تغییر نام
  │              └─ n → بدون تغییر (هشدار)
  │
  └─ [5] خلاصه: N پویش، M تغییرنام، W هشدار
          ├─ تغییر نام موفق → exit 0 (هشدار نیست)
          ├─ رد تغییر نام   → exit 1 (هشدار)
          └─ ناهماهنگی معماری → exit 1 (هشدار)
```

**یکپارچگی با build_routine():**
```
build_routine(profile.conf)  [حالت IB]
  │
  ├─ استخراج SRC_ARCH از پیکربندی پروفایل
  │
  ├─ اگر custom_packages/<profile>/*.apk موجود باشد:
  │     ├─ اجرای apk_scanner.sh / .ps1
  │     │     APK_SCANNER_LANG="$SYS_LANG"  (sh) یا -Lang "!SYS_LANG!"  (bat)
  │     ├─ exit 0 → ادامهٔ ساخت
  │     └─ exit 1 → پرسش ادامهٔ ساخت [Y/n]
  │           ├─ Y → ادامه
  │           └─ n → توقف
  │
  └─ run_compose up → اجرای معمول IB با Docker یا Podman
```

**چرا `alpine:latest` حذف نمی‌شود؟** این ایمیج خدماتیِ پویش است. `run --rm` کانتینرها را پاک می‌کند، ولی ایمیج حدوداً ۷ مگابایتی برای اجراهای بعدی می‌ماند.

**وابستگی‌ها:** Docker یا Podman انتخاب‌شده برای `apk adbdump` و دسترسی به `alpine:latest` (در اجرای نخست دریافت می‌شود). `unzip`، `jq` یا ابزارهای دیگر نیاز نیست؛ پردازش داخل کانتینر Alpine است.

---

## ۵. جریان ساخت در حالت Image Builder

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ خواندن متغیر پروفایل: IMAGEBUILDER_URL، IMAGE_PKGS، IMAGE_EXTRA_NAME،
  │                       ROOTFS_SIZE, KERNEL_SIZE, CUSTOM_REPOS, CUSTOM_KEYS,
  │                       DISABLED_SERVICES
  │
  ├─ بررسی حالت قدیمی: URL شامل /17. یا /18. یا /19. → builder-oldwrt (Ubuntu 20.04)
  │                 در غیر این صورت                 → builder-openwrt (Ubuntu 24.04)
  │
  ├─ صادرکردن متغیرهای SELECTED_CONF، HOST_FILES_DIR، HOST_PKGS_DIR، HOST_OUTPUT_DIR
  │
  ├─ run_compose -f system/docker-compose.yaml up --build
  │     (برای Podman، system/podman-compose.yaml اضافه می‌شود؛
  │      پسوند اتصال :z / :ro,z است؛ واسط .exe از --env-file استفاده می‌کند)
  │     │
  │     │  اتصال حجم‌ها:
  │     │    imagebuilder-cache:/cache
  │     │    ipk-cache:/builder_workspace/dl
  │     │    custom_packages/<profile>:/input_packages     ← فایل‌های .ipk/.apk [خصوصی]
  │     │    custom_files/<profile>:/overlay_files         ← پوشش فایل [خصوصی]
  │     │    firmware_output:/output
  │     │    profiles:/profiles
  │     │
  │     └─ اجرا: /bin/bash /ib_builder.sh
  │
  │  بررسی امضای APK به‌طور پیش‌فرض حتی برای بسته‌های شبکه خاموش است.
  │  با VERIFY_APK_SIGNATURES=1 فعال می‌شود؛ پویشگر فراداده جایگزین آن نیست.
  │               │
  │               ├─ [1] عادی‌سازی پروفایل (حذف BOM و \r)
  │               ├─ [2] پاک‌سازی فضای کاری بدون حذف dl/ و دریافت یا کش ImageBuilder (.tar.zst یا .tar.xz)
  │               │        URL → ib_download.py → /cache/ + /output/.ib-archive-cache/v1
  │               │        مسیر محلی → firmware_output/... → /cache/
  │               ├─ [3] بازکردن ImageBuilder (tar -I zstd یا tar -xJf، --strip-components=1)
  │               ├─ [4] اصلاح OpenSSL (کپی openssl.cnf برای SSL قدیمی)
  │               ├─ [5] کپی .ipk/.apk سفارشی به packages/ و پاک‌سازی محتاطانهٔ نمایهٔ بستهٔ محلی
  │               ├─ [6] تنظیم ROOTFS_SIZE / KERNEL_SIZE در .config
  │               ├─ [7] دانلود کلیدهای امضا (CUSTOM_KEYS)
  │               ├─ [8] افزودن مخزن سفارشی (CUSTOM_REPOS → repositories.conf)
  │               ├─ [9] آماده‌سازی پوشش (/tmp/clean_overlay بدون hooks.sh/README.md)
  │               ├─[10] make image (دو تلاش؛ اگر دانلود نمایهٔ رسمی بسته شکست خورد،
  │               │        اولین تکرار فقط خوراک‌های OpenWrt را به archive.openwrt.org هدایت می‌کند)
  │               └─[11] کپی خروجی‌ها به firmware_output/imagebuilder/<profile>/<timestamp>/
  │
  └─ اصلاح مجوز خروجی با UID میزبان، مطابق محیط اجرا
```

**خروجی‌های IB.** ساختار مجموعه تخت می‌ماند و `packages/` کپی نمی‌شود. مجموعه تنها بعد از کپی موفق و نوشتن گزارش ساخت و `sha256sums` منتشر می‌شود. وجود صرفاً فراداده یا بسته‌ها به معنی تولید میان‌افزار نیست. نام تکراری فایل باعث توقف انتشار می‌شود، نه بازنویسی خروجی.

---

## ۶. جریان ساخت در حالت Source Builder

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ خواندن متغیر پروفایل: SRC_REPO، SRC_BRANCH، SRC_TARGET، SRC_SUBTARGET،
  │                       SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                       ROOTFS_SIZE، KERNEL_SIZE، و SRC_PREBUILT* اختیاری
  │
  ├─ بررسی قدیمی‌بودن: شاخه شامل 19.07 یا 18.06 → builder-src-oldwrt (Ubuntu 18.04)
  │                 در غیر این صورت             → builder-src-openwrt (Ubuntu 24.04)
  │
  ├─ run_compose -f system/docker-compose-src.yaml up --build
  │     (برای Podman، system/podman-compose-src.yaml اضافه می‌شود؛
  │      Source Builder برای کاربر ساخت از keep-id uid/gid استفاده می‌کند)
  │     │
  │     │  اتصال حجم‌های نام‌دارِ پایدار محیط اجرا:
  │     │    src-workdir:/home/build/openwrt        ← درخت منبع OpenWrt
  │     │    src-dl-cache:/home/build/openwrt/dl    ← کش tarballهای دریافت‌شده (از اجرای نخست)
  │     │    src-ccache:/ccache                      ← کش کامپایلر (۲۰ گیگابایت)
  │     │    profiles:/profiles
  │     │    src_packages/<profile>:/input_packages  ← بستهٔ منبع [خصوصی]
  │     │    custom_patches/<profile>:/patches        ← وصله [خصوصی]
  │     │    custom_files/<profile>:/overlay_files   ← پوشش فایل [خصوصی]
  │     │    firmware_output/sourcebuilder/<profile>:/output
  │     │    firmware_output/.sb-download-cache:/sb-download-cache
  │     │
  │     └─ اجرا: /bin/bash /src_builder.sh (ابتدا root، سپس sudo -u build)
  │               │
  │               ├─ [1] flock src-workdir → source_fix_permissions (find … -exec chown -h build:build …)
  │               ├─ [2] اعتبارسنجی SRC_REPO/شاخه، دریافت و بررسی برابری کامیت HEAD با FETCH_HEAD
  │               │        تغییر بالادست در پوشهٔ کاریِ پُر بدون حذف داده رد می‌شود
  │               │        /src_workdir.py sync /input_packages → package/custom-imports/
  │               ├─ [3] آینهٔ خوراک‌های استاندارد (git.openwrt.org → github.com)
  │               ├─ [4] تازه‌سازی و نصب feed: SHA256 پیکربندی + مخزن/شاخه/کامیت
  │               │        + TTL بیست‌وچهارساعته (SRC_FEEDS_MAX_AGE_HOURS)؛ شکست کش نمی‌شود
  │               ├─ [5] وصله‌ها (/patches به منبع؛ وضعیت مالکیت SHA256 فایل ثبت‌نشدهٔ اضافه)
  │               ├─ [6] همگام‌سازی /overlay_files به files/ بدون --delete؛ به‌جز hooks.sh
  │               │        و پوشهٔ خالی منبع؛ پوشهٔ جدید در manifest جداشده با NUL ثبت می‌شود
  │               │        و تنها پوشهٔ خالیِ متعلق به سازنده با rmdir حذف می‌شود، نه پوشهٔ قدیمی ناشناخته
  │               ├─ [7] بررسی include/kernel-defaults.mk و نشانگرهای Vermagic؛
  │               │        اجرای hooks.sh در صورت وجود. مرجع، نسخهٔ فعلی کد و وصلهٔ پروفایل است،
  │               │        نه نسخهٔ قدیمی .bak
  │               ├─ [8] ردیابی فایل و پوشهٔ تولیدشده توسط قلاب و تولید .config از پروفایل
  │               │        (یا در صورت وجود از manual_config استفاده کن)
  │               ├─ [9] make defconfig → تطبیق Vermagic
  │               ├─[10] ابزار آمادهٔ اختیاری (SRC_PREBUILT=off|auto|required)
  │               │        پروفایل‌ها: auto؛ راهنما: off؛ بررسی کامیت، هدف و Kconfig
  │               │        نمایهٔ OpenWrt GPG یا ImmortalWrt usign، بررسی SHA-256 و ثبت در snapshot
  │               │        auto: بررسی امکان استفادهٔ مجدد یا آماده‌سازی تازه؛
  │               │        required: در صورت خطا بازگشت به ابزار داخل درخت مجاز نیست
  │               ├─[11] make download با تلاش مجدد
  │               ├─[12] برای GCC خارجی: make toolchain/install
  │               ├─[13] make -j<SRC_CORES> → یک بار make -j1 V=s پس از شکست موازی
  │               │        (مگر SRC_CORES=debug از ابتدا)؛ تکرار EROFS/EIO را رفع نمی‌کند
  │               └─[14] صدور غیرتخریبی (rsync -a، نه mv) → firmware_output/sourcebuilder/<profile>/<timestamp>/
  │
  ├─ اصلاح مجوز خروجی با UID میزبان و بر اساس محیط اجرا مانند Image Builder
  ├─ پس از ساخت: یک خروجی جدید + CONFIG_IB=y + آرشیو → پیشنهاد اصلاح IMAGEBUILDER_URL
  └─ پس از ساخت: پیشنهاد پوستهٔ تعاملی (run_compose run --rm -it /bin/bash)
```

پروفایل‌های عرضه‌شده از `SRC_PREBUILT=auto` استفاده می‌کنند؛ راهنمای ساخت پروفایل همچنان `off` را تنظیم می‌کند. در حالت `auto`، یافتن زنجیره‌ابزار و LLVM بر هویت انتشار رسمی و نمایهٔ جمع کنترلی تأییدشده متکی است. ابزارهای میزبان OCI در انتظار مدرک منشأ تولیدکننده‌اند. پس از ساخت موفق می‌توان دوباره از درخت سازگار استفاده کرد. در `auto`، تغییر هوک یا وصله باعث آماده‌سازی درخت تازه با حفظ `dl` و CCache می‌شود. وضعیت ناشناخته بازنویسی نمی‌شود. کش‌های مشترک منبع، اجزای آماده و دانلودها از ولوم‌های پروفایل جدا هستند. [درس ۴](04-adv-source-build.fa.md#-prebuilt-source-builder-components-src_prebuilt) را ببینید.

---


**صدور محصولات ساخت SB در BAT و SH:** پس از `make` موفق، صادرکننده درخت میان‌افزار را از `bin/targets/<target>/<subtarget>/` کپی می‌کند و **فقط `packages/` سطح اول را کنار می‌گذارد**. مسیرهای تودرتوی دیگر، پسوندهای دلخواه و پوشه‌های خالی حفظ می‌شوند. مسیر نسبی باقی می‌ماند؛ نام پایهٔ یکسان در پوشه‌های مختلف تداخل نیست. خروجی‌گیری با `rsync -a` غیرتخریبی و استثنای `/packages`، محصولات و کش‌های ساخت را حفظ می‌کند. پیش از انتشار اتمی در پوشهٔ دارای مُهر زمان، همسانی بایت‌به‌بایت فایل‌های عادی، پیوندهای نسبی امن، پوشه‌ها، تعداد ورودی‌ها و manifest بازگشتی SHA256 بررسی می‌شود. `sha256sums` بالادستی با نام `.routerfw-upstream.sha256sums` حفظ می‌شود و `sha256sums` منتشرشده همهٔ فایل‌های عادی، از جمله `build.config`، را پوشش می‌دهد. پیوند مطلق، شکسته یا خارج‌شونده، نوع فایل ناشناخته، برخورد با نام رزروشده، خطای ورودی/خروجی و مُهر زمانی موجود به شکست امن می‌انجامد. درختی که فقط فراداده یا `packages/` دارد میان‌افزار موفق به شمار نمی‌آید.

**مرز تضمین:** انتقال بدون اتلاف **همهٔ فایل‌های موجود در BIN_DIR انتخابی بعد از `make`، به‌جز بسته‌های ساخت در `packages/` که عمداً مستثنا می‌شوند** بررسی می‌شود. نمی‌توان اثبات کرد بالادست همهٔ ایمیج‌های مورد انتظار را ساخته یا محصول دست‌نخوردهٔ ساخت افزایشی تازه است. `bin/targets` را خودکار پاک نکنید؛ مُهرهای ساخت افزایشی بی‌اعتبار می‌شوند و روند می‌شکند. `bin/packages/<architecture>/` خارج از BIN_DIR انتخاب‌شده است و در این تصویر وضعیت نیست.


## ۷. جریان Menuconfig (فقط Source Builder)

```
منو [K] → run_menuconfig(profile.conf)
  │
  ├─ تولید firmware_output/sourcebuilder/<profile>/_menuconfig_runner.sh
  ├─ run_compose run --rm -it builder-src-openwrt /bin/bash
  │     │
  │     └─ src_builder.sh --menuconfig → _menuconfig_runner.sh:
  │           ├─ /src_workdir.py menu: بررسی origin و نسخهٔ کد، به‌روزرسانی خوراک‌های ناقص
  │           ├─ src_packages → package/custom-imports/; ./scripts/feeds install -a
  │           ├─ ساخت .config از متغیرهای پروفایل
  │           ├─ make menuconfig (رابط تعاملی متنی)
  │           ├─ make defconfig → diffconfig.sh → /output/manual_config
  │           └─ اختیاری: ماندن در کانتینر (/bin/bash)
  │
  └─ پس از menuconfig: پیشنهاد اعمال manual_config در SRC_EXTRA_CONFIG پروفایل
        (عبارت منظم perl بلوک موجود SRC_EXTRA_CONFIG را جایگزین می‌کند یا می‌افزاید)
```

Menuconfig در همان محیط اجرا قفل `src-workdir` را با ساخت SB همان پروفایل مشترک دارد و درخت کاری ناشناختهٔ غیرخالی را از نو راه‌اندازی نمی‌کند. اگر اعمال تنظیمات ناموفق باشد، موفقیت گزارش نمی‌شود و `manual_config` باقی می‌ماند.

---

## ۸. scripts/hooks.sh: قلاب پیش از ساخت در Source Builder

```
hooks.sh (HOOKS_VERSION=1.7؛ در کانتینر پیش از make defconfig اجرا می‌شود)
  │
  ├─ ۱: نمونهٔ ویرایش فایل؛ ۱.۱ تا ۱.۴: Wi-Fi و اصلاحات مشروط فلش، Rust و libxcrypt
  ├─ ۲: تنظیم خوراک‌های اضافی
  └─ ۳: تلاش برای هماهنگی Vermagic با نسخه
        ├─ یافتن هش رسمی در صورت وجود برای شاخهٔ انتخابی
        └─ هنگام اعمال، تغییر include/kernel-defaults.mk و ثبت .last_vermagic
پس از defconfig خود Source Builder نتیجه را بررسی می‌کند. الگو سازگاری kmod را تضمین نمی‌کند.
```

---

## ۹. سامانهٔ پروفایل

```
profiles/*.conf (مشترک بین Image Builder و Source Builder)
  │
  ├─ متغیرهای Image Builder: IMAGEBUILDER_URL، IMAGE_PKGS، IMAGE_EXTRA_NAME،
  │                        CUSTOM_REPOS, CUSTOM_KEYS, DISABLED_SERVICES
  ├─ متغیرهای Source Builder: SRC_REPO، SRC_BRANCH، SRC_TARGET، SRC_SUBTARGET،
  │                        SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                        TARGET_PROFILE, PROFILE_NAME
  └─ متغیرهای مشترک: ROOTFS_SIZE، KERNEL_SIZE
```

---

## ۱۰. ایمیج‌های کانتینر و Compose

```
Image Builder:
  system/dockerfile         → Ubuntu 24.04  (builder-openwrt)
  system/dockerfile.legacy  → Ubuntu 20.04  (builder-oldwrt)

Source Builder:
  system/src.dockerfile         → Ubuntu 24.04  (builder-src-openwrt)
  system/src.dockerfile.legacy  → Ubuntu 18.04  (builder-src-oldwrt)

Compose:
  system/docker-compose.yaml      → Compose پایهٔ Image Builder
  system/docker-compose-src.yaml  → Compose پایهٔ Source Builder
  system/podman-compose.yaml      → جایگزین Podman برای Image Builder
  system/podman-compose-src.yaml  → جایگزین Podman برای Source Builder
```

---

## ۱۱. پوشه‌های خصوصیِ مستثناشده در Git

```
custom_files/     ← کلید SSH، گذرواژه، /etc/shadow و تنظیم خصوصی؛ هرگز commit نکنید
custom_packages/  ← باینری .ipk و بستهٔ مجوزدار/محدود؛ هرگز commit نکنید
src_packages/     ← بستهٔ منبع؛ هرگز commit نکنید
custom_patches/   ← وصلهٔ اختصاصی؛ هرگز commit نکنید
firmware_output/  ← میان‌افزار کامپایل‌شده (۱۰+ گیگابایت)؛ هرگز commit نکنید
nl_test/ nw_test/ ← پوشهٔ آزمون بازکردن (تصویر توزیع)، نه مرجع اصلی
```

---

## ۱۲. بسته‌بند، توزیع و محصولات تولیدی

```
_packer.sh / _packer.bat  (v2.7MT)
  └─ بسته‌بندی پروژه در توزیع خودبازشوندهٔ تک‌فایلی
        _unpacker.sh  (لینوکس) ← نخوانید، payload بزرگ base64 است
        _unpacker.bat (ویندوز) ← نخوانید، payload بزرگ base64 است

```

در لینوکس و ویندوز، آزمون در پوشه‌ای مجزا بایگانی می‌سازد، بازکننده را اجرا می‌کند و محتوای بازیابی‌شده و خط پایانی MD5 را می‌سنجد. همچنین بررسی می‌کند که در صورت انصراف، خطای کدگذاری (لینوکس)، نبود هش یا قطعه‌ای از داده (ویندوز) یا خطای ساخت بایگانی، بازکنندهٔ قبلی دست‌نخورده بماند. این آزمون‌ها تکرارپذیری ساخت کل بستهٔ توزیع یا رد همهٔ انواع بایگانی خراب را اثبات نمی‌کنند.

---

## ۱۳. نقشهٔ کامل فرایند (Mermaid)

[نمودارهای معماری](ARCHITECTURE_diagram_fa.md): **۱** آغاز، **۲** همهٔ گزینه‌های منوی اصلی، **۳** روال ساخت و کارهای پس از آن، **۴** پاک‌سازی، **۵** جریان Menuconfig و راهنما. [نمودارهای روسی](ARCHITECTURE_diagram_ru.md).
# checksum:MD5=5d95be8fd4454f2198816aadc3a7999a