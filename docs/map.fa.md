# file: docs/map.fa.md
[Русский](map.md) | [English](map.en.md) | **فارسی** | [简体中文](map.zh.md)

---

# نقشهٔ توسعهٔ پروژهٔ routerFW

مبنای نقشه، درخت منبع و برچسب‌های انتشار در CHANGELOG.md است. تاریخ به‌روزرسانی نقشه: 2026-11-11؛ نسخهٔ این مقطع: 4.71.

![رشد و تکامل پروژه؛ دوره‌ها و شاخه‌بندی نسخه‌ها](https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-growth-dark.svg)

*نمایش دوره‌های توسعه و خانه‌های انتشار با قابلیت‌ها و تاریخ‌های کلیدی، تولیدشده با `system/architecture-tetris.ps1`.*

---

## ۱. خط زمانی بر اساس نسخه‌های اصلی

| دوره | نسخه‌ها | بازه | شرح مرحله |
|---|---|---|---|
| **I** | 1.0 | 2025-12-25 | اولین سازندهٔ کامل (Image Builder) |
| **II** | 2.0 – 2.51 | 2025-12-27 – 29 | Source Builder، پروفایل همه‌کاره، قلاب‌ها، Vermagic و بازکننده |
| **III** | 3.2 – 3.9 | 2026-01-02 – 09 | _Builder یکپارچه، راهنماها، مسیر IPK/APK، RU/EN و جداسازی system/ |
| **IV** | 4.0 – 4.43 | 2026-01-11 – 02-18 | لینوکس (Bash)، محلی‌سازی، وصله‌ها، IB محلی، مهاجرت متغیرها، واژه‌نامه‌های یکپارچه |
| **V** | 4.50 – 4.71 | 2026-03 – 11-09 | پویشگر APK، Docker/Podman، CI/CD، ساخت دسته‌ای IB، بسته‌بند و بازکنندهٔ سخت‌گیرتر، رفع پس‌رفت CALL ویندوز |

---

## ۲. مراحل توسعه

### دورهٔ I: بنیان (1.0)
- Image Builder برای سفارشی‌سازی سریع ایمیج آمادهٔ OpenWrt.
- یک حالت ساخت و یک اسکریپت تک‌سکویی.

### دورهٔ II: ترکیب همه‌کاره (2.0 – 2.51)
- **2.0:** Source Builder (قدیمی 18.04، جدید 22.04)، کش پایدار، `.conf` همه‌کاره (IB و Source)، آینه‌های GitHub و خروجی‌های جداگانه.
- **2.1:** `SRC_EXTRA_CONFIG`، پشتیبانی از انشعاب ImmortalWrt و انتقال منابع به `_unpacker.bat`.
- **2.4:** تنظیم ریز با `SRC_EXTRA_CONFIG`، پروفایل RAX3000M برای ImmortalWrt، بازکنندهٔ پیمانه‌ای و Packer v1.5.
- **2.5:** قلاب‌های هوشمند (`hooks.sh`)، Vermagic Hack و پاک‌سازی هوشمند کش.
- **2.51:** UTF-8 در بسته‌بند و بازکننده، اصلاح قلاب‌های IB و بازآرایی docker-compose.

### دورهٔ III: سکو و کاربردپذیری (3.2 – 3.9)
- **3.2:** `_Builder.bat` یکپارچه (IMAGE/SOURCE در یک منو)، ساخت موازی `[A]`، حذف پرانتزهای تودرتوی CMD، راهنمای پروفایل، منوی پاک‌سازی `[C]`، دانلود اتمی SDK، تلاش مجدد wget/opkg، CCache و خودترمیمی در Source، Vermagic v1.3.1 در hooks.sh و ImmortalWrt.
- **3.3:** Menuconfig `[K]`، فایل دستی `manual_config`، آغاز هوشمند، جمع‌آوری محصول ساخت در تغییر subtarget و اصلاح CRLF/مجوزها در Docker.
- **3.4:** ساخت mt79/RAX3000M eMMC برای Wi‑Fi چینی، تنظیم هسته‌ها با `SRC_CORES` و اصلاح BOM در راهنمای پروفایل.
- **3.5:** حفاظت داده با `personal.flag`، حذف‌نشدن profiles/scripts/firmware_output هنگام بازنشانی و ورود خودکار DEFAULT_PACKAGES در راهنما.
- **3.51:** راهنمای پروفایل v2؛ ImmortalWrt، آینه‌ها (KyaruCloud)، پیمایش Z/Q و ماشین حالت.
- **3.54:** راهنمای v2.2 با ورودی هوشمند، نام‌گذاری خودکار و محافظت در برابر رونویسی.
- **3.6:** بازآرایی؛ انتقال کد سیستمی به `system/`، افزودن docs/ (فهرست و درس‌های 01–04) و بازنویسی README.
- **3.8:** فرایند IPK/APK، پوشش بستهٔ باینری، محیط مجزای پروفایل، بررسی معماری، درستی باینری در ویندوز و پایش پوشهٔ پروفایل.
- **3.9:** RU/EN با تشخیص وزن‌دار، محلی‌سازی _Builder.bat و راهنماها، وصلهٔ WIFI EN و آزمایش اولیهٔ لینوکس.

### دورهٔ IV: چندسکویی و بلوغ (4.0 – 4.43)
- **4.0:** انتقال به Bash با `_Builder.sh`، `_packer.sh` و `_unpacker.sh`؛ نقشهٔ راه ۱ تا ۶، از جمله مستندات دوزبانه.
- **4.02:** هم‌ترازی bat/sh، انتقال تنظیمات Menuconfig به `.conf`، نشانگر M (تنظیم دستی)، بازکنندهٔ انگلیسی و مُهر زمانی پشتیبان تنظیمات.
- **4.04_hotfix:** نشانگرهای H/M، جست‌وجوی محصولات ساخت، اصلاح انتظار «بی‌پایان» دانلود، SRC_EXTRA_CONFIG خودکار در راهنما، UTF-8 بدون BOM و NanoPi R3S.
- **4.09:** هماهنگ‌کننده‌های `ib_builder.sh` و `src_builder.sh`، الگوهای پروفایل، docs/audit.md، LICENSE.en، تلاش مجدد wget/git، اصلاح credsStore و CRLF، تعیین موفقیت بر اساس محصولات ساخت.
- **4.1:** خودترمیمی، پردازش بهتر تنظیمات، پاک‌سازی هوشمند و Wi‑Fi خودکار در hooks.sh و پایداری WSL.
- **4.11:** رفع فوری GCC (seccomp) در Ubuntu 24.04/WSL2، انتقال 18.04 قدیمی به old-releases، رفع git dubious ownership و قالب SRC_EXTRA_CONFIG در راهنما.
- **4.12:** بازآرایی ذخیره‌سازی Menuconfig در bat/sh، تکمیل SRC_EXTRA_CONFIG در پروفایل‌ها، حذف seccomp، بازگشت Dockerfile قدیمی به مخازن رسمی و به‌روزرسانی پروفایل‌های بسته‌بند.
- **4.20:** رفع قفل حجم‌های Docker (توقف کانتینر پیش از حذف)، همسانی bat/sh، chown خروجی‌ها، مسیرهای مطلق در WSL، خروجی رنگی، زمان در [A]، خلاصه پیش از [E]، menuconfig برای نام دستگاه خط‌تیره‌دار، تبدیل libopenssl1.1 به libopenssl در import_ipk و Ctrl+C.
- **4.22:** RAX3000M eMMC و هدف واحد cmcc_rax3000m-emmc-mtk؛ CONFIG_VERSIONOPT و فراداده؛ بسته‌های دیسک/مودم؛ Vermagic Hack 2.0، آینهٔ هش و «ماندن در کانتینر».
- **4.3:** سازوکار وصلهٔ `custom_patches/<profile>` (پوشش آینه‌ای)، نشانگر X و درس 05-patch-sys به RU/EN.
- **4.31:** یادداشت انتشار در CHANGELOG موجود نیست.
- **4.32:** custom_patches و HOST_PATCHES_DIR در .sh، ماندن در کانتینر، پاک‌سازی نمایهٔ بسته، تشخیص هوشمند دستگاه، پشتیبانی .zst/.xz در IB و اصلاح URL/query، CUSTOM_REPOS، libxcrypt/GCC 13+ در hooks.sh، Git LFS و به‌روزرسانی rax3000m_emmc.
- **4.40:** Image Builder محلی در پروفایل (مسیر آرشیو)، پیشنهاد به‌روزرسانی پروفایل پس از ساخت Source، راه‌اندازی دوبارهٔ سریع menuconfig، URLهای درست مخزن در create_profile برای ARCH، فهرست خروجی پس از ساخت و اصلاح بازکردن، مخزن و وصله.
- **4.41:** تغییر PKGS به IMAGE_PKGS و EXTRA_IMAGE_NAME به IMAGE_EXTRA_NAME، مهاجرت خودکار پروفایل در _Builder.bat، سازگاری عقب‌رو در ib_builder.sh، به‌روزرسانی قالب و مستندات.
- **4.42:** migrate_profile_vars() در _Builder.sh، منوی مستقل از بزرگی حروف، Enter=Yes هنگام خروج، اصلاح Docker Credentials (کپی تنظیمات بدون credsStore)، محلی‌سازی کامل _Builder.sh با بیش از ۴۰ کلید L_*، IMAGE_* و fantastic-packages/$ARCH در create_profile.sh، UTF-8 BOM در create_profile.ps1، .dockerignore (از جمله firmware_output)، .gitattributes، docker compose up در .sh، آینه‌های ImmortalWrt در قلاب و راهنما و حذف CR با `tr -d '\r'` از پروفایل.
- **4.43:** فرهنگ‌های یکپارچهٔ ru.env/en.env با جای‌نگهدارنده‌های {C_*}، بارگذارهای bat/sh، قرارداد file-header.mdc، زنجیرهٔ آینهٔ vermagic در hooks.sh v1.7، محدودکردن kmodهای شاخهٔ openwrt-24.10-6.6 و چهار منبع IB برای ImmortalWrt در create_profile.

### دورهٔ V: قابلیت جابه‌جایی محیط اجرا و CI/CD (4.50 – 4.71)
- **4.50+:** پشتیبانی از APK و پویشگر APK برای Image Builder؛ آماده‌سازی پروفایل شاخه‌های تازه‌تر OpenWrt/ImmortalWrt.
- **4.70:** خواندن نسخه از `system/version.env`؛ نمایش حالت ساخت و Docker یا Podman در منو.
- **4.70:** `--runtime=auto|docker|podman`، `-r` و `ROUTERFW_RUNTIME`؛ مسیر جایگزین WSL با `docker.exe` یا `podman.exe`؛ پوشش `docker compose`، `docker-compose`، `podman compose`، `podman-compose` و واسط `.exe`.
- **4.70:** پوشش‌های Compose برای Podman، پسوند اتصال SELinux یعنی `:z/:ro,z`، keep-id در SourceBuilder و واسط env-file برای فرمان ویندوز از Bash.
- **4.70:** بازکردن گزینشی هنگام آغاز به‌جای بررسی طولانی بازیابی در هر اجرا؛ `ROUTERFW_REPAIR=1` بازیابی را تحمیل می‌کند.
- **4.70:** `build-all` در Image Builder روی Bash با پیش‌فرض `ROUTERFW_JOBS=6` و گزارش در `firmware_output/.build_logs/`؛ ساخت دسته‌ای Source Builder پشتیبانی نمی‌شود.
- **4.70:** نسخهٔ `2.7MT` برای `_packer.bat` و `_packer.sh`؛ اعتبارسنجی سخت‌گیرانهٔ Base64/MD5، خروجی قطعی، گزارش درست شکست و کارگر PowerShell برای ویندوز.
- **4.70:** گسترش CI/CD با آزمونگرهای لینوکس/ویندوز، بررسی بسته‌بند و بازکننده و جلوگیری از prune سراسری. گردش‌کار 4.70 آزمون‌های اولیهٔ Docker/Podman هم داشت؛ برای وجود این آزمون‌ها اکنون گردش‌کار فعلی را بررسی کنید.
- **4.71 (2026-11-09):** اصلاح escape آرگومان ویندوز در `CALL` برای Menuconfig و راه‌اندازی پوستهٔ ویرایش پروفایل. پوشش چهار فرمان پوستهٔ درون‌خطی در ۱۶ ترکیب Docker/Podman × افزونه/نسخهٔ مستقل Compose؛ آزمونگر ویندوز با ۵۳ موفق و ۰ شکست. در بررسی انتشار ساخت واقعی میان‌افزار اجرا نشد.

---

## ۳. موضوع‌های کلیدی

| موضوع | نسخه‌ها | خلاصه |
|---|---|---|
| **دو حالت ساخت** | 2.0 → | Image Builder و Source Builder با یک .conf |
| **کش و سرعت** | 2.0, 3.2, 4.09 | کش پایدار، CCache، خودترمیمی و تکرار wget/git |
| **Vermagic** | 2.5, 3.2, 4.22, 4.32, 4.43 | جایگزینی هش هسته، آینه‌ها و شاخهٔ 6.6 |
| **قلاب و وصله** | 2.5, 3.2, 4.3, 4.32 | hooks.sh، custom_patches، dos2unix |
| **پروفایل و راهنماها** | 2.0, 3.2, 3.5–3.54, 4.02–4.43 | create_profile، SRC_EXTRA_CONFIG، ImmortalWrt و مهاجرت IMAGE_* |
| **IPK و بسته‌ها** | 3.8, 3.9, 4.20 | پوشش .ipk/.apk، محیط جداگانهٔ هر پروفایل و libopenssl |
| **راه‌انداز یکپارچه** | 3.2, 4.0 | _Builder.bat → _Builder.sh، منوی M/E/A/C/K |
| **محلی‌سازی** | 3.9, 4.42, 4.43 | RU/EN، فرهنگ‌های L_*، ru.env/en.env و {C_*} |
| **محیط اجرا و سیستم‌عامل** | 2.0–4.71 | Docker/Podman، واسط `.exe` در WSL، حجم‌های پایدار، پسوند SELinux، IB Ubuntu 24/20، SB Ubuntu 24/18، seccomp و credsStore |
| **ساختار مخزن** | 3.6, 4.09, 4.41, 4.42 | system/، docs/، .dockerignore، .gitattributes و مهاجرت متغیرها |
| **CI/CD و کیفیت** | 4.70–4.71 | آزمون لینوکس/ویندوز، ShellCheck، نسخه/محلی‌سازی/BOM، بسته‌بندی قطعی، آزمون اولیهٔ بازکننده و پوشش پس‌رفت CALL |
| **توزیع** | 2.1–4.71 | `_packer` و `_unpacker`، جمع کنترلی/Base64 سخت‌گیرانه، `2.7MT`، نصب شخصی و ترمیم |

---

## ۴. خلاصهٔ انتشارها

| برچسب | تاریخ انتشار | تمرکز اصلی |
|---|---|---|
| 1.0 | 2025-12-25 | نخستین سازنده |
| 2.0 | 2025-12-27 | Source Builder و پروفایل‌های همه‌کاره |
| 2.1 | 2025-12-28 | SRC_EXTRA_CONFIG و _unpacker |
| 2.4 | 2025-12-29 | بازکنندهٔ پیمانه‌ای و پروفایل ImmortalWrt |
| 2.5 | 2025-12-29 | hooks.sh و Vermagic Hack |
| 2.51 | 2025-12-29 | UTF-8 و اصلاح بسته‌بند و بازکننده |
| 3.2 | 2026-01-02 | _Builder.bat یکپارچه، CCache و خودترمیمی |
| 3.3 | 2026-01-03 | Menuconfig [K] و manual_config |
| 3.4 | 2026-01-05 | RAX3000M eMMC mt79 و SRC_CORES |
| 3.5 | 2026-01-05 | personal.flag و DEFAULT_PACKAGES |
| 3.51 | 2026-01-05 | راهنمای v2، ImmortalWrt و آینه‌ها |
| 3.54 | 2026-01-05 | راهنمای v2.2 و نام‌گذاری خودکار |
| 3.6 | 2026-01-07 | system/ و docs/ |
| 3.8 | 2026-01-08 | روند IPK/APK و محیط مجزا |
| 3.9 | 2026-01-09 | RU/EN و نسخهٔ اولیهٔ لینوکس |
| 4.0 | 2026-01-11 | _Builder.sh و چندسکویی |
| 4.02 | 2026-01-12 | Menuconfig → .conf و نشانگر M |
| 4.04_hotfix | 2026-01-13 | دانلود SDK و SRC_EXTRA_CONFIG خودکار |
| 4.09 | 2026-01-14 | ib_builder.sh و src_builder.sh |
| 4.1 | 2026-01-16 | خودترمیمی و پردازش پیکربندی |
| 4.11 | 2026-01-17 | Ubuntu 24.04 و Legacy old-releases |
| 4.12 | 2026-01-19 | ذخیرهٔ Menuconfig و امنیت |
| 4.20 | 2026-01-20 | حجم Docker، هم‌ترازی bat/sh و WSL |
| 4.22 | 2026-02-05 | RAX3000M eMMC، Vermagic 2.0 |
| 4.3 | 2026-02-06 | custom_patches و نشانگر X |
| 4.31 | — | بدون یادداشت انتشار |
| 4.32 | 2026-02-11 | .zst/.xz، GCC 13+ و آینه‌ها |
| 4.40 | 2026-02-18 | IB محلی و به‌روزرسانی خودکار پروفایل |
| 4.41 | 2026-02-18 | مهاجرت IMAGE_PKGS / IMAGE_EXTRA_NAME |
| 4.42 | 2026-02-18 | مهاجرت و محلی‌سازی .sh و docker up |
| 4.43 | 2026-02-18 | ru.env/en.env، سرآیند فایل و آینه‌های vermagic |
| 4.70 | 2026-07-14 | Docker/Podman، CI/CD، بسته‌بند 2.7MT، پروفایل و ساخت دسته‌ای |
| 4.71 | 2026-11-09 | اصلاح Windows CALL/Menuconfig، ۵۳ آزمون Batch و ۱۶ ترکیب آرگومان محیط اجرا و Compose |

---

## ۵. وضعیت در نسخهٔ 4.71

- **سکوها:** ویندوز (.bat و PowerShell) و لینوکس (.sh).
- **حالت‌ها:** Image Builder (ساخت سریع) و Source Builder (کامپایل کامل).
- **محیط اجرا:** Docker یا Podman، حالت `auto`، انتخاب صریح `--runtime` یا `-r` و واسط `.exe` در WSL.
- **زبان‌ها در زمان این مقطع تاریخی:** روسی و انگلیسی با `system/lang/ru.env` و `en.env`. برای انتخاب زبان رابط در نسخهٔ فعلی به [README فارسی](../README.fa.md) مراجعه کنید.
- **پروفایل:** `.conf` همه‌کاره شامل IMAGE_*، SRC_* و گزینه‌های مشترک؛ مهاجرت PKGS/EXTRA_IMAGE_NAME در آغاز.
- **سفارشی‌سازی:** custom_files، custom_packages، src_packages، custom_patches و hooks.sh.
- **انشعاب‌ها:** OpenWrt و ImmortalWrt (از جمله شاخهٔ mt798x 6.6)، چند آینهٔ IB و vermagic.
- **کیفیت:** نسخهٔ 4.71 آزمونگرهای لینوکس و ویندوز و بررسی‌های نحو Bash، ‏ShellCheck، محلی‌سازی، نسخه، BOM و بسته‌بندی را داشت. [گردش‌کار فعلی](https://github.com/iqubik/routerFW/blob/main/.github/workflows/tests.yml) کارهای جداگانهٔ Windows native و Python، لینوکس و آزمون‌های اولیهٔ Docker و Podman دارد؛ ساخت واقعی میان‌افزار اجرا نمی‌شود.

با اضافه‌شدن برچسب‌ها، یادداشت‌های انتشار و ورودی‌های CHANGELOG، ممکن است نقشه به‌روز شود.

## 4.80 (در حال توسعه)

بخش 4.71 وضعیت زمان انتشار آن نسخه را نشان می‌دهد. برای نسخهٔ در حال توسعه، [نصب و انتقال پروفایل‌ها](01-introduction.fa.md) و [تنظیمات Source Builder](04-adv-source-build.fa.md) را ببینید.

### کش مشترک کد منبع Source Builder

فرمان `src build` در BAT و SH از `firmware_output/.sb-download-cache/source-v1` استفاده می‌کند. کلید هر بایگانی `.tar.gz` شامل نشانی مخزن بالادست و شناسهٔ دقیق کامیت است؛ شاخه‌ها و برچسب‌ها ابتدا با مخزن بالادست بررسی می‌شوند. Git داخل کانتینر اجرا می‌شود و به نصب آن روی میزبان نیازی نیست. پروفایل‌ها کش مشترک دارند، اما درخت کاری، feeds، تنظیمات و وصله‌هایشان جداست. Menuconfig و اجراهای پذیرش از این کش استفاده نمی‌کنند. پاک‌سازی یک پروفایل کش را حذف نمی‌کند؛ برای آزاد کردن فضا، پس از توقف ساخت‌ها `source-v1` را حذف کنید.
# checksum:MD5=89f6b15bfd026162b501d9f9b8bf533c