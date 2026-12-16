# file: docs/ARCHITECTURE_diagram_fa.md
<p align="center">
  <a href="ARCHITECTURE_diagram_ru.md">🇷🇺 Русский</a> | <a href="ARCHITECTURE_diagram_en.md">🇺🇸 English</a> | <b>فارسی</b> | <a href="ARCHITECTURE_diagram_zh.md">简体中文</a>
</p>

---

# نمودارهای فرایند routerFW

> نمودارهای فارسی بر مبنای نسخهٔ 4.80.
>
> متن: [معماری فارسی](ARCHITECTURE_fa.md)؛ [نمودارهای روسی](ARCHITECTURE_diagram_ru.md).

---

## ۱. ترتیب آغاز به کار

> **سکو:** نمودار جریان مشترک _Builder.sh و _Builder.bat را نشان می‌دهد. Bash قلاب پاک‌سازی دارد؛ ویندوز از _unpacker.bat و ابزارهای PowerShell بهره می‌گیرد. منطق انتخاب `auto`، `docker` یا `podman` مشترک است.

```mermaid
flowchart TD
    START([_Builder.sh / _Builder.bat]) --> TRAP["Bash: trap EXIT → cleanup_runtime\nSIGINT / SIGTERM → cleanup_interrupt"]
    TRAP --> COLORS[رنگ‌های ANSI\nC_KEY, C_LBL, C_ERR, C_RST...]
    COLORS --> LANG_DET[تشخیص زبان\nامتیازهای RU: LANG +4، locale +3، TZ +2\nWSL: +5 Get-WinSystemLocale → SYS_LANG]
    LANG_DET --> LOAD_LANG["system/lang: ru.env, en.env, fa.env, zh.env → L_*, H_*"]
    LOAD_LANG --> LANG_OUT[نمایش نتیجهٔ تشخیص\nامتیاز و نتیجه]
    LANG_OUT --> RUNTIME_PARSE[پردازش محیط اجرا\nROUTERFW_RUNTIME / --runtime / -r\nauto, docker, podman]
    RUNTIME_PARSE --> RUNTIME_RESOLVE{resolve_runtime\nDocker یا Podman Compose؟}
    RUNTIME_RESOLVE --> |خیر| EXIT_RUNTIME[خطای RUNTIME\nخواندن ورودی، exit 1]
    RUNTIME_RESOLVE --> |بله| DOCKER_CFG{محیط اجرا Docker است؟}
    DOCKER_CFG --> |بله| DOCKER_FIX["Bash و Docker بومی: DOCKER_CONFIG موقت\nconfig.json با python3 میزبان بدون auths، credsStore، credHelpers"]
    DOCKER_CFG --> |خیر| UNPACK_NEED{بازکردن لازم است؟\nآغاز، ترمیم یا نبود فایل اصلی}
    DOCKER_FIX --> UNPACK_NEED
    UNPACK_NEED --> |بله| RUN_UNPACK["_unpacker.sh / _unpacker.bat<br/>بازکننده حالت را انتخاب می‌کند"]
    MANUAL_UNPACK["اجرای مستقیم بازکنندهٔ جدید"] --> UNPACK_ROUTE{"بررسی نصب"}
    UNPACK_ROUTE --> |بدون نصب| UNPACK_FRESH["نصب بستهٔ کامل"]
    UNPACK_ROUTE --> |همان انتشار| UNPACK_REPAIR["ترمیم فایل‌های برنامه<br/>personal.flag مجموعهٔ پروفایل‌ها را حفظ می‌کند"]
    UNPACK_ROUTE --> |نسخهٔ قدیمی شناخته‌شده| UNPACK_UPGRADE["طرح جایگزینی فایل‌های برنامه<br/>در تداخل: B با پشتیبان یا لغو"]
    UNPACK_UPGRADE --> |بی‌تداخل یا B| UNPACK_APPLY["پشتیبان‌گیری و ثبت تغییرها<br/>افزودن فقط SRC_PREBUILT* غایب"]
    UNPACK_UPGRADE --> |لغو| UNPACK_CANCEL["بدون تغییر"]
    UNPACK_ROUTE --> |ارتقای نیمه‌تمام| UNPACK_RECOVER["تکمیل یا بازگردانی از روی دفتر ثبت"]
    UNPACK_ROUTE --> |نصب ناشناس یا بازگشت به نسخهٔ قدیمی| UNPACK_REJECT["نصب دست‌نخورده بماند"]
    UNPACK_NEED --> |خیر| INIT_DIRS
    RUN_UNPACK --> INIT_DIRS[check_dir\nprofiles, custom_files, firmware_output\ncustom_packages, src_packages, custom_patches\n+ imagebuilder/, sourcebuilder/\n+ imagebuilder/<id>, sourcebuilder/<id>]
    INIT_DIRS --> PATCH_ARCH[patch_architectures\nفقط در نبود SRC_ARCH]
    PATCH_ARCH --> MIGRATE[migrate_profile_vars\nPKGS→IMAGE_PKGS\nEXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME]
    MIGRATE --> MENU_LOOP[حلقهٔ نمایش منو]
```

---

## ۲. همهٔ انتخاب‌های منوی اصلی

```mermaid
flowchart TD
    MENU([منوی اصلی\nجدول پروفایل‌ها + F,P,S,M,H,X,OI,OS\nآماده‌سازی پوشهٔ پروفایل با هر نمایش\ncreate_perms_script])
    MENU --> CHOICE{ورودی کاربر}

    CHOICE --> |0| EXIT[تأیید خروج\nY/n, sleep 3, exit 0]
    CHOICE --> |M| SWITCH[BUILD_MODE =\nIMAGE ↔ SOURCE]
    SWITCH --> MENU

    CHOICE --> |E| E_LIST[ویرایش: فهرست پروفایل‌ها\nبه ترتیب شماره]
    E_LIST --> E_ID{ID 1..N\nor 0}
    E_ID --> |0| MENU
    E_ID --> |1..N| E_ANALYZE[تحلیل‌گر: custom_files\ncustom_packages, src_packages\nخروجی SB/IB]
    E_ANALYZE --> E_EDIT["$EDITOR (nano)\nprofiles/<id>.conf"]
    E_EDIT --> MENU

    CHOICE --> |A| A_MODE{حالت IMAGE؟}
    A_MODE --> |خیر| A_BLOCKED[ساخت دسته‌ای Source غیرفعال است\nبازگشت به منو]
    A_MODE --> |بله| A_RUN["BAT / SH: تعداد ساخت‌های هم‌زمان<br/>Enter: ROUTERFW_JOBS یا ۶؛ 0: بازگشت"]
    A_RUN --> |0| MENU
    A_RUN --> |1…N| A_PREP["آماده‌سازی تصویرهای modern / legacy<br/>firmware_output/.build_logs/"]
    A_PREP --> A_WAIT["در حال ساخت، در صف، نتیجه و زمان هر پروفایل<br/>profiles.tsv"]
    A_WAIT --> MENU

    CHOICE --> |K| K_CHECK{حالت SOURCE؟}
    K_CHECK --> |خیر| MENU
    K_CHECK --> |بله| K_LIST[Menuconfig: فهرست پروفایل‌ها]
    K_LIST --> K_ID{ID or 0}
    K_ID --> |0| MENU
    K_ID --> |1..N| K_MC[run_menuconfig\n→ manual_config اعمال شود؟]
    K_MC --> MENU

    CHOICE --> |I| I_CHECK{SOURCE?}
    I_CHECK --> |خیر| MENU
    I_CHECK --> |بله| I_LIST[ورود IPK/APK: فهرست پروفایل‌ها]
    I_LIST --> I_ID{ID}
    I_ID --> |0| MENU
    I_ID --> |1..N| I_RUN[import_ipk: .sh p_id p_arch / .ps1 -ProfileID -TargetArch\ncustom_packages → src_packages]
    I_ID --> |A| I_ALL["وارد کردن بسته‌ها برای همهٔ پروفایل‌ها با تأیید جداگانه برای هر پروفایل"]
    I_ALL --> PACKAGE_TOTALS["خلاصهٔ پروفایل‌ها و بسته‌ها"]
    PACKAGE_TOTALS --> MENU
    I_RUN --> MENU

    CHOICE --> |W| W_RUN[create_profile.sh / .ps1\nراهنما ← فایل جدید profiles/name.conf\n exit: 0]
    W_RUN --> MENU

    CHOICE --> |C| CLEAN_WIZ[راهنمای پاک‌سازی\nنمودار 4]
    CLEAN_WIZ --> MENU

    CHOICE --> |F| F_RUN[بررسی همه\nبه‌روزرسانی checksum:MD5 در همهٔ فایل‌های بازکننده]
    F_RUN --> MENU

    CHOICE --> |P| P_RUN["_packer.bat / _packer.sh"]
    P_RUN --> MENU
    CHOICE --> |T| T_RUN["scripts/testgate.bat (Windows / WSL)"]
    CHOICE --> |Z| Z_RUN["scripts/firmware-check.bat / .sh"]
    T_RUN & Z_RUN --> MENU
    T_RUN & Z_RUN --> |نبود اجراگر| TOOL_MISSING["عمل نامعتبر"]
    TOOL_MISSING --> MENU

    CHOICE --> |S| S_CHECK2{Mode\nIMAGE?}
    S_CHECK2 --> |خیر| MENU
    S_CHECK2 --> |بله| S_LIST2[پویشگر APK: فهرست پروفایل‌ها]
    S_LIST2 --> S_ID2{ID}
    S_ID2 --> |0| MENU
    S_ID2 --> |A| S_ALL2["همهٔ پروفایل‌ها: فقط بررسی، بدون تغییر نام"]
    S_ALL2 --> PACKAGE_TOTALS
    S_ID2 --> |1..N| S_RUN2[apk_scanner: .sh p_id p_arch / .ps1 -ProfileID -TargetArch -Lang\nاعتبارسنجی و تغییر نام]
    S_RUN2 --> MENU

    CHOICE --> |1..N معتبر| BUILD[build_routine\nپروفایل N\nنمودار 3]
    BUILD --> MENU

    CHOICE --> |نامعتبر| ERR[L_ERR_INPUT\nsleep 1]
    ERR --> MENU
```

<a id="command-line-interface-windows"></a>

### رابط خط فرمان در ویندوز

اجرای همراه آرگومان، پس از مقداردهی اولیه و ساخت فهرست پروفایل‌ها، مستقیماً اقدام انتخابی را انجام می‌دهد و منوی تعاملی باز نمی‌شود.

**حالت ساخت (Image Builder یا Source Builder):**
- **پیشوند اختیاری فرمان:** `ib` یا `image` برای Image Builder و `src` یا `source` برای Source Builder. بدون پیشوند، پیش‌فرض **Image Builder** است.
- **ساخت پروفایل ۱ در IB:** `_Builder.bat ib build 1` یا `_Builder.bat build 1`. در لینوکس به‌جای `_Builder.bat` از `./_Builder.sh` استفاده کنید.
- **ساخت پروفایل ۱ در Source:** `_Builder.bat src build 1`.
- **ساخت همهٔ پروفایل‌ها:** فقط `_Builder.bat ib build-all`. فرمان `src build-all` رد می‌شود.
برای انتخاب حالت در یک فرمان، از پیشوند `ib` یا `src` استفاده کنید. دکمهٔ **M** فقط در منوی تعاملی حالت را تغییر می‌دهد.

**محیط اجرا:** `--runtime=auto|docker|podman`، `-r auto|docker|podman` یا `ROUTERFW_RUNTIME`. در حالت `auto` اگر هر دو محیط موجود باشند، اجرای تعاملی انتخاب را می‌پرسد. در نبود CLI بومی، Bash در WSL می‌تواند `docker.exe` یا `podman.exe` را به کار ببرد.

**زبان رابط:** `--lang=RU`، `--lang=EN`، `--lang=FA` یا `--lang=ZH`؛ شکل کوتاه `-l FA` و نظایر آن هم در هر جای فرمان پذیرفته می‌شود. بدون پرچم، تشخیص خودکار است.

| فرمان | کوتاه | آرگومان | اقدام |
|--------|--------|-----------|--------|
| `build` | `b` | \<id\>، شماره یا نام پروفایل | ساخت یک پروفایل |
| `build-all` | `a`، `all` | — | فقط Image Builder؛ Bash موازی، خط فرمان ویندوز ترتیبی، منوی A شمار ساخت هم‌زمان را می‌پرسد (پیش‌فرض ۶)، رد در Source Builder |
| `edit` | `e` | [id] | ویرایش پروفایل؛ بدون شناسه، انتخاب تعاملی |
| `menuconfig` | `k` | \<id\> | Menuconfig فقط در SOURCE |
| `import` | `i` | \<id\> | ورود IPK/APK فقط در SOURCE؛ APK از v4.50 |
| `wizard` | `w` | — | راهنمای ساخت پروفایل |
| `clean` | `c` | [type] [target] | پاک‌سازی: نوع ۱–۶ SRC یا ۱–۳ IMG؛ prune سراسری غیرفعال؛ هدف شماره یا A |
| `state` | `s` | — | جدول پروفایل و نشانگرهای F,P,S,M,H,X,OI,OS |
| `check` | — | `<id>` | افزودن یا به‌روزرسانی جمع کنترلی profiles/ID.conf |
| `check-all` | — | — | افزودن یا به‌روزرسانی checksum:MD5 همهٔ فایل‌های بازکننده |
| `check-clear` | — | `[<id>]` | پاک‌کردن checksum:MD5 از همهٔ فایل‌ها یا یک پروفایل |
| `help` | `-h`، `--help` | — | راهنما و خروج |

**آرگومان موقعیتی:** `_Builder.bat 2` معادل `build 2` (حالت پیش‌فرض IB) است. بزرگی حروف در نام فرمان اثر ندارد.

**نمونه‌ها:** `_Builder.bat build 1`، `_Builder.bat ib build 1`، `_Builder.bat src build 1`، `_Builder.bat ib build-all`، `_Builder.bat clean 2 3`، `_Builder.bat check 1`، `_Builder.bat check-all`، `_Builder.bat edit myrouter`، `_Builder.bat --help`.

**آزمون CLI:** `scripts/tester.bat` و `scripts/tester.sh` سازنده‌ها را با آرگومان اجرا و خروجی و کد خروج را می‌سنجند؛ فقط بررسی‌های بی‌خطر (بدون ساخت، پاک‌سازی یا menuconfig) انجام می‌شود. گزارش‌ها در `.gitignore` هستند.

---

## ۲٫۵. پویشگر APK: اعتبارسنجی و تغییر نام

```mermaid
flowchart TD
    S_START([پویشگر APK\napk_scanner.sh / .ps1])
    S_START --> S_LANG[زبان: APK_SCANNER_LANG=RU/EN/FA/ZH\nیا پارامتر -Lang]
    S_LANG --> S_PARAMS[ورودی: PROFILE_ID، TARGET_ARCH]
    S_PARAMS --> S_SCAN{*.apk in\ncustom_packages/<profile>/ ?}
    S_SCAN --> |خیر| S_EXIT_OK[exit 0 بدون پیام]
    S_SCAN --> |بله| S_FOR[برای هر APK]

    S_FOR --> S_DUMP["Docker / Podman: apk adbdump\n/data · WSL .exe: stdin"]
    S_DUMP --> S_PARSE{آیا فراداده خوانده شد؟}
    S_PARSE --> |خیر| S_ERR["خطا در خواندن فراداده"]
    S_PARSE --> |بله| S_EXTRACT["name, version, arch"]

    S_EXTRACT --> S_ARCH{بررسی معماری}
    S_ARCH --> |noarch/all| S_ARCH_UNIV["همگانی ← تأیید"]
    S_ARCH --> |match| S_ARCH_OK["منطبق ← تأیید"]
    S_ARCH --> |mismatch| S_ARCH_WARN["هشدار غیرمسدودکننده"]

    S_ARCH_UNIV & S_ARCH_OK & S_ARCH_WARN --> S_NAME{نام فایل با فراداده یکسان است؟}
    S_NAME --> |matches| S_NAME_OK["نام منطبق ← تأیید"]
    S_NAME --> |خیر| S_READ_ONLY{فقط بررسی؟}
    S_READ_ONLY --> |بله| S_SKIP
    S_READ_ONLY --> |خیر| S_PROMPT["تغییر نام؟\nY/n"]
    S_PROMPT --> S_YES{Y?}
    S_YES --> |بله| S_REN[mv / Rename-Item\n✓ نام تغییر کرد]
    S_YES --> |خیر| S_SKIP["رد شد ← هشدار"]

    S_NAME_OK & S_REN & S_SKIP & S_ARCH_WARN & S_ERR --> S_SUMMARY["خلاصه: N پویش‌شده\nM تغییرنام، W هشدار"]
    S_SUMMARY --> S_EXIT{هشدار یا خطایی وجود دارد؟}
    S_EXIT --> |خیر| S_EXIT_OK
    S_EXIT --> |بله| S_EXIT_WARN[exit 1]
```

### یکپارچگی پویشگر با build_routine در حالت IB

```mermaid
flowchart TD
    BR_IB([build_routine\nحالت IB])
    BR_IB --> BR_ARCH[استخراج SRC_ARCH از profiles/<id>.conf]
    BR_ARCH --> BR_APK{.apk files in\ncustom_packages/<profile>/ ?}
    BR_APK --> |خیر| BR_COMPOSE[run_compose up\nروند استاندارد IB]
    BR_APK --> |بله| BR_SCAN[اجرای apk_scanner\nAPK_SCANNER_LANG=$SYS_LANG  sh\n-Lang !SYS_LANG!  bat]
    BR_SCAN --> BR_SCAN_EXIT{کد خروج؟}
    BR_SCAN_EXIT --> |0| BR_COMPOSE
    BR_SCAN_EXIT --> |1| BR_PROMPT["ساخت ادامه یابد؟\nY/n"]
    BR_PROMPT --> BR_CONT{Y?}
    BR_CONT --> |بله| BR_COMPOSE
    BR_CONT --> |خیر| BR_ABORT[abort, بازگشت به منو]
```

### دکمهٔ [S] در منوی اصلی

```mermaid
flowchart TD
    MENU([منوی اصلی])
    MENU --> CHOICE{Input}
    CHOICE --> |S| S_CHECK{Mode\nIMAGE?}
    S_CHECK --> |خیر| S_NOAPK["Scanner works\nin حالت IB only"]
    S_NOAPK --> MENU
    S_CHECK --> |بله| S_LIST["فهرست پروفایل‌ها برای انتخاب ID"]
    S_LIST --> S_ID{ID}
    S_ID --> |0| MENU
    S_ID --> |A| S_ALL["همهٔ پروفایل‌ها: فقط بررسی، بدون تغییر نام\n--check-only / -CheckOnly"]
    S_ALL --> S_TOTALS["خلاصهٔ پروفایل‌ها و بسته‌ها"]
    S_TOTALS --> MENU
    S_ID --> |1..N| S_RUN[apk_scanner: .sh p_id p_arch / .ps1 -ProfileID -TargetArch -Lang\ncustom_packages/<profile>/*.apk]
    S_RUN --> S_RESULT{"exit 0 or 1?\nنمایش خلاصه"}
    S_RESULT --> MENU
```

---

## ۳. جریان ساخت و اقدامات پس از ساخت

```mermaid
flowchart TD
    BR([build_routine\nprofile.conf])
    BR --> READ_PROFILE["خواندن متغیرهای پروفایل\nIMAGE یا SRC"]
    READ_PROFILE --> LEGACY{"تشخیص نسخهٔ قدیمی\nURL 17/18/19 یا شاخهٔ 19.07/18.06؟"}
    LEGACY --> |yes img| OLD_IMG["builder-oldwrt\nUbuntu 20.04"]
    LEGACY --> |no img| NEW_IMG["builder-openwrt\nUbuntu 24.04"]
    LEGACY --> |yes src| OLD_SRC["builder-src-oldwrt\nUbuntu 18.04"]
    LEGACY --> |no src| NEW_SRC["builder-src-openwrt\nUbuntu 24.04"]

    OLD_IMG & NEW_IMG --> IB["ib_builder.sh\nحجم‌ها: cache, ipk-cache\noverlay_files, input_packages"]
    IB --> IB_STEPS["دریافت یا کش ImageBuilder\nبازکردن و اصلاح OpenSSL\nکپی .ipk / .apk، ROOTFS/KERNEL\nCUSTOM_KEYS, CUSTOM_REPOS\nmake image: تا ۲ تلاش"]
    IB_STEPS --> IB_OUT["کپی به\nfirmware_output/imagebuilder/<id>/<ts>"]
    IB_OUT --> IB_CHOWN["chown بر اساس محیط اجرا\nHOST_OUTPUT_DIR"]
    IB_CHOWN --> BR_END([بازگشت])

    OLD_SRC & NEW_SRC --> SB["src_builder.sh\nحجم‌ها: workdir, dl-cache, ccache\npatches, overlay_files"]
    SB --> SB_CHECK["بررسی درخت کاری و ورودی‌ها<br/>تغییر هوک یا وصله در auto: درخت تازه با حفظ dl و CCache"]
    SB_CHECK --> SB_GIT["Git: source-v1 / origin → checkout<br/>src_workdir.py sync → package/custom-imports/<br/>feeds → patches → files/ → hooks.sh"]
    SB_GIT --> SB_STEPS["make defconfig → Vermagic<br/>SRC_PREBUILT: پروفایل‌ها auto، راهنما off<br/>بررسی و آماده‌سازی GCC و LLVM سازگار<br/>required: توقف بدون بازگشت به ابزار داخلی<br/>make download → make -jN / debug: make -j1 V=s"]
    SB_STEPS --> SB_OUT["کپی به\nfirmware_output/sourcebuilder/<id>/<ts>"]
    SB_OUT --> SB_CHOWN["chown بر اساس محیط اجرا\nHOST_OUTPUT_DIR"]
    SB_CHOWN --> SB_OK{"ساخت موفق؟"}
    SB_OK --> |خیر| SB_FATAL["L_BUILD_FATAL"]
    SB_FATAL --> SB_SHELL_Q2
    SB_OK --> |بله| IB_TAR{"دقیقاً یک خروجی جدید؟\nCONFIG_IB=y و آرشیو ImageBuilder؟"}
    IB_TAR --> |بله| SB_Q1["پرسش برای به‌روزرسانی\nIMAGEBUILDER_URL? y/N"]
    SB_Q1 --> SB_UPDATE{"Y?"}
    SB_UPDATE --> |بله| SB_WRITE["ویرایش profiles/<id>.conf\nافزودن یا توضیح‌کردن IMAGEBUILDER_URL"]
    SB_UPDATE --> |خیر| SB_SHELL_Q2
    SB_WRITE --> SB_SHELL_Q2["در کانتینر بمانید؟ Y/n"]
    IB_TAR --> |خیر| SB_SHELL_Q2
    SB_SHELL_Q2 --> SB_STAY{"Y?"}
    SB_STAY --> |بله| SB_RUN["run_compose run\n--rm -it /bin/bash"]
    SB_STAY --> |خیر| BR_END
    SB_RUN --> BR_END
```

---

## ۴. راهنمای پاک‌سازی

```mermaid
flowchart TD
    CW([cleanup_wizard\nBUILD_MODE])
    CW --> CW_MODE{BUILD_MODE?}
    CW_MODE --> |SOURCE| SRC_MENU[1=make clean\n2=src-workdir\n3=src-dl-cache\n4=src-ccache\n5=rm tmp\n6=بازنشانی کامل\n9=prune سراسری غیرفعال\n0=بازگشت]
    CW_MODE --> |IMAGE| IMG_MENU[1=imagebuilder-cache\n2=ipk-cache\n3=بازنشانی کامل\n9=prune سراسری غیرفعال\n0=بازگشت]

    SRC_MENU --> C_SEL[انتخاب 1-6، 9 یا 0]
    IMG_MENU --> C_SEL
    C_SEL --> |0| CW_BACK([بازگشت به منو])
    C_SEL --> |9| PRUNE[prune سراسری غیرفعال\nبازگشت امن]
    PRUNE --> CW_BACK
    C_SEL --> |1-6 or 1-3| T_SEL[هدف: شمارهٔ پروفایل\nیا A برای همه]
    T_SEL --> REL[release_locks\ntarget_id]
    REL --> ALL_OK{هدف همه است؟}
    ALL_OK --> |yes + 1 or 5| SOFT_ERR[L_CLEAN_SOFT_ALL_ERR\nفقط یک پروفایل]
    SOFT_ERR --> CW_BACK
    ALL_OK --> |no or 2,3,4,6| EXEC
    T_SEL --> EXEC{اقدام}

    EXEC --> |SRC 1| SRC_SOFT[run_compose run\nmake clean]
    EXEC --> |SRC 2| SRC_WORK[cleanup_logic\nsrc-workdir]
    EXEC --> |SRC 3| SRC_DL[cleanup_logic\nsrc-dl-cache]
    EXEC --> |SRC 4| SRC_CC[cleanup_logic\nsrc-ccache]
    EXEC --> |SRC 5| SRC_TMP[run_compose run\nrm -rf tmp/]
    EXEC --> |SRC 6| SRC_FULL[workdir+dl+ccache\nrm firmware_output/sourcebuilder/id]
    EXEC --> |IMG 1| IMG_SDK[cleanup_logic\nimagebuilder-cache]
    EXEC --> |IMG 2| IMG_IPK[cleanup_logic\nipk/apk-cache]
    EXEC --> |IMG 3| IMG_FULL[هر دو کش\nrm firmware_output/imagebuilder/id]

    SRC_SOFT & SRC_WORK & SRC_DL & SRC_CC & SRC_TMP & SRC_FULL --> DONE[Enter را بزنید]
    IMG_SDK & IMG_IPK & IMG_FULL --> DONE
    DONE --> CW_BACK
```

---

## ۵. جریان Menuconfig

```mermaid
flowchart TD
    K_START([K → run_menuconfig\nprofile])
    K_START --> K_GEN[تولید _menuconfig_runner.sh\nin firmware_output/sourcebuilder/id/]
    K_GEN --> K_RUN[run_compose run\n--rm -it\nاسکریپت راه‌انداز]
    K_RUN --> K_RUNNER["src_workdir.py menu → package/custom-imports/<br/>feeds install -a → .config → make menuconfig<br/>make defconfig → diffconfig.sh → manual_config"]
    K_RUNNER --> K_OUT[خروج از کانتینر]
    K_OUT --> K_HAVE{manual_config\nموجود است؟}
    K_HAVE --> |خیر| K_CLEAN[rm _menuconfig_runner.sh\nEnter را بزنید]
    K_HAVE --> |بله| K_APPLY[در پروفایل اعمال شود؟ Y/n]
    K_APPLY --> K_YES{Y?}
    K_YES --> |بله| K_PERL[SH: Perl / BAT: PowerShell — جایگزینی با perl\nSRC_EXTRA_CONFIG در پروفایل\nmv manual_config → applied_config_ts.bak]
    K_YES --> |خیر| K_DISC[mv manual_config\n→ discarded_config_ts.bak]
    K_PERL --> K_CLEAN
    K_DISC --> K_CLEAN
    K_CLEAN --> K_END([بازگشت به منو])
```

---

## راهنمای نشانگرهای منو

| نشانگر | مفهوم |
|--------|---------|
| F | `custom_files/<id>` خالی نیست. |
| P | `custom_packages/<id>` خالی نیست. |
| S | `src_packages/<id>` خالی نیست. |
| M | `manual_config` در `sourcebuilder/<id>` موجود است. |
| H | `hooks.sh` در `custom_files/<id>` است. |
| X | `custom_patches/<id>` خالی نیست. |
| OI | `firmware_output/imagebuilder/<id>` فایل دارد. |
| OS | `firmware_output/sourcebuilder/<id>` فایل دارد. |
# checksum:MD5=a8ffd623fcd43946704bb76d0b9086db