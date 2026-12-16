# file: docs\ARCHITECTURE_ru.md
<p align="center">
  <b>🇷🇺 Русский</b> | <a href="ARCHITECTURE_en.md">🇺🇸 English</a> | <a href="ARCHITECTURE_fa.md">فارسی</a> | <a href="ARCHITECTURE_zh.md">简体中文</a>
</p>

---

# routerFW — Архитектура и поток процессов

> Версия: 4.80. Обновлено: 2026-12.

---

## 1. Точки входа

```
Пользователь
 ├── Windows → _Builder.bat   (PowerShell/Batch, интерактивное меню или CLI)
 └── Linux   → _Builder.sh    (Bash, интерактивное меню + параллельные сборки или CLI)
```

Оба файла — **паритетные обёртки**: одинаковые меню, одинаковая логика, разный синтаксис оболочки. Они также принимают **аргументы CLI** для неинтерактивного запуска — для скриптов и CI.

**CLI-команды (регистр не учитывается).** Необязательный первый аргумент задаёт режим: `ib` / `image` → Image Builder, `src` / `source` → Source Builder. Далее — команда и аргументы. `build-all` поддерживается только в режиме Image Builder; Source Builder массовую сборку отклоняет:

| Команда (алиасы) | Аргументы | Описание |
|------------------|-----------|----------|
| `build`, `b` | `<id>` | Сборка выбранного профиля (id — номер или имя). |
| `build-all`, `a`, `all` | — | Массовая сборка только в режиме Image Builder; Bash — параллельно (`ROUTERFW_JOBS`, default 6), CLI Windows — последовательно, пункт **A** предлагает выбрать параллельность (по умолчанию 6). В Source Builder команда отклоняется. |
| `edit`, `e` | `[id]` | Редактирование профиля в $EDITOR; без id — интерактивный выбор. |
| `menuconfig`, `k` | `<id>` | Запуск menuconfig (только Source Builder). |
| `import`, `i` | `<id>` | Импорт .ipk/.apk в дерево профиля (только Source Builder, поддержка APK с v4.50). |
| `wizard`, `w` | — | Мастер создания нового профиля. |
| `clean`, `c` | `[тип] [id\|A]` | Очистка: тип 1–6 (Source) или 1–3 (Image); id или A = все. |
| `state`, `s` | — | Флаги профилей: где есть файлы/пакеты/сборки (F/P/S/M/H/X/OI/OS). |
| `check` | `<id>` | Добавить/обновить checksum в profiles/ID.conf. |
| `check-all` | — | Добавить/обновить checksum:MD5 во все файлы из unpacker. |
| `check-clear` | `[<id>]` | Очистить checksum:MD5 из всех файлов или одного профиля. |
| `help`, `-h`, `--help` | — | Вывод справки по CLI. |
| *(позиционно)* | `<id>` | Одно число = сборка профиля с этим индексом. |

В массовой SH-сборке ImageBuilder каждый профиль запускается без ввода. Проверка APK не переименовывает пакеты и останавливает только профиль с ошибкой. Лимит одного профиля задаёт `ROUTERFW_IB_TIMEOUT_SECONDS` (по умолчанию 2700 секунд). При завершении удаляются контейнеры и сеть только этого Compose-проекта, без удаления томов. Источник Docker подтверждается по `daemon_id` в записи `[ROUTERFW_RUNTIME]` в журнале.

**Выбор контейнерного рантайма:** `--runtime=auto|docker|podman`, короткий ключ `-r auto|docker|podman` или переменная окружения `ROUTERFW_RUNTIME`. В режиме `auto`, если доступны и Docker, и Podman, интерактивный запуск спрашивает пользователя, что использовать; неинтерактивные команды выбирают доступный вариант без меню. В WSL Bash-версия умеет fallback на `docker.exe` / `podman.exe`, если нативный Linux CLI недоступен.

**Локальные проверки и CI.** GitHub Actions запускает `scripts/tester.sh` на `ubuntu-24.04`. На `windows-2025` запускаются две части `scripts/tester.bat`: `--ci-native-only` и `"Python Regression Suite"`. Итоговый `windows-tests` требует успеха обеих. Отдельно проверяются контейнеры: Docker использует кэш BuildKit и проверяет извлечение нескольких форматов rootfs на фикстурах; Podman запускается через `.github/scripts/podman-smoke.sh` с отдельным кэшем слоёв.

- Windows: `scripts/tester.bat` — полный Windows-набор. `ROUTERFW_TEST_SKIP_PACKER=1` пропускает упаковку и явно означает неполный прогон.
- Linux: `bash ./scripts/tester.sh` — проверки без запуска контейнеров; `bash ./scripts/tester.sh --ci` — весь набор, включая Docker и Podman.
- Отдельные контейнерные проверки: `bash ./scripts/tester.sh "Docker Smoke"` и `bash ./scripts/tester.sh "Podman Smoke"`. Их же вызывают соответствующие CI jobs.

Smoke-проверки действительно собирают образы сборщиков, проверяют запись в IB/SRC-тома, права пользователя и совместимость glibc. Они требуют доступные рантаймы, Compose, Python 3 и сеть; отсутствие зависимости является ошибкой выбранной проверки. Каждая проверка использует собственный Compose-проект и удаляет только свои контейнеры, тома и выходные файлы. Это не сборка прошивки и не запуск Menuconfig. Для проверки поведения чистого checkout запускайте тестеры в отдельной свежей рабочей копии. Логи: `tmp/tester_log_win.md` / `tmp/tester_log_lin.md`; CI загружает их и при ошибках.

---

## 2. Последовательность запуска (обе платформы)

```
СТАРТ
  │
  ├─ [1] Bash: trap EXIT → cleanup_runtime; SIGINT/SIGTERM → cleanup_interrupt
  │
  ├─ [2] Детектор языка (взвешенная оценка: LANG env +4, locale +3, timezone +2; в WSL ещё +5 по Get-WinSystemLocale)
  │        └─ загружает system/lang/{ru|en|fa|zh}.env  →  устанавливает переменные L_* / H_*
  │
  ├─ [3] Разбор runtime: ROUTERFW_RUNTIME / --runtime / -r → auto, docker или podman
  │
  ├─ [4] resolve_runtime:
  │        Docker: docker compose / docker-compose / docker.exe compose
  │        Podman: podman compose / podman-compose / podman.exe compose
  │        auto: при двух доступных движках интерактивно спрашивает пользователя
  │
  ├─ [5] Bash + нативный Docker: временный DOCKER_CONFIG; контекст и TLS сохраняются
  │        если есть config.json: python3 на хосте исключает auths, credsStore и credHelpers
  │        docker.exe использует конфигурацию Windows без этой обработки
  │
  ├─ [6] Выборочная распаковка (_unpacker.sh / _unpacker.bat):
  │        при bootstrap, ROUTERFW_REPAIR=1 или если нет ключевых файлов.
  │        Обновление пользователь запускает новым распаковщиком после закрытия Builder.
  │        Распаковщик определяет версию, делает резервные копии служебных файлов и ведёт
  │        журнал в .routerfw-update/. При конфликте замена требует B; Enter/0 отменяет.
  │        В существующих профилях добавляются только недостающие SRC_PREBUILT*, без
  │        восстановления удалённых профилей. Кэши и тома не участвуют в транзакции.
  │
  ├─ [7] Инициализация папок (profiles/, custom_files/, firmware_output/, custom_packages/,
  │                            src_packages/, custom_patches/;
  │                            firmware_output/imagebuilder/ и firmware_output/sourcebuilder/,
  │                            плюс подкаталоги по профилю imagebuilder/<профиль>, sourcebuilder/<профиль> — на обеих платформах с 4.45)
  │
  ├─ [8] Миграция переменных профилей  PKGS→IMAGE_PKGS, EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME
  │        (идемпотентно, выполняется при каждом запуске)
  │
  └─ [9] Маппинг архитектур  SRC_ARCH автозаполняется по SRC_TARGET/SRC_SUBTARGET
          только для профилей, где SRC_ARCH отсутствует
```

**Локализация (шаг [2]):** строки интерфейса вынесены в словари `system/lang/ru.env`, `system/lang/fa.env`, `system/lang/zh.env` и `system/lang/en.env` (единый псевдо-формат: `KEY={C_VAL}текст{C_RST}`, без кавычек; `#` — комментарий). Два независимых загрузчика подставляют плейсхолдеры цветов (`{C_VAL}`, `{C_RST}`, `{C_ERR}` и др.) в значения и присваивают переменные `L_*` / `H_*`:
- **_Builder.sh** — функция `load_lang()`: построчное чтение, замена плейсхолдеров через `${val//\{C_VAL\}/$C_VAL}` и т.д., `printf -v "$key"` для установки переменных.
- **_Builder.bat** — цикл `for /f` по файлу: `tokens=1,* delims==`, затем отложенная подстановка `!_v:{C_VAL}=%C_VAL%!` и т.д. (требуется `setlocal enabledelayedexpansion`). При отсутствии файла для выбранного языка используется `system/lang/en.env`.

---

## 3. Команды интерактивного меню

```
Главное меню
  ├─ [номер]      Собрать выбранный профиль
  ├─ [M]         Переключить режим сборки: IMAGE ↔ SOURCE
  ├─ [E]         Редактор: открыть папку профиля и профиль в $EDITOR
  ├─ [A]         Массовая сборка профилей только в режиме IMAGE
  │              Bash: параллельно (ROUTERFW_JOBS, по умолчанию 6); Windows: CLI последовательно, меню A предлагает выбрать лимит (по умолчанию 6)
  │              SOURCE build-all отклоняется обоими билдерами
  ├─ [K]         Menuconfig (только Source Builder)
  ├─ [C]         Мастер очистки (кэш, тома, полный сброс)
  ├─ [W]         Мастер создания нового профиля  →  system/create_profile.sh / .ps1  (выход: 0, как в главном меню)
  ├─ [I]         Импорт .ipk/.apk-пакетов        →  system/import_ipk.sh / .ps1 (поддержка APK с v4.50)
  │               [I] → [A]  Импорт для всех профилей, подтверждения отдельно для каждого
  │                         → Общая сводка по профилям и пакетам
  ├─ [S]         APK Scanner — валидация и переименование .apk  →  system/apk_scanner.sh / .ps1 (с v4.70)
  │               [S] → [A]  Все профили: только проверка, без переименования
  ├─ [F]         Check All — обновить checksum:MD5 во всех файлах unpacker
  ├─ [P]         Вызвать _packer.bat / _packer.sh (упаковка ресурсов)
  ├─ [T]          TestGate → scripts/testgate.bat (Windows / WSL)
  ├─ [Z]          Проверка прошивок → scripts/firmware-check.bat / .sh
  └─ [0]         Выход
```

**Скрытые команды.** `F` обновляет MD5 в файлах из списка распаковщика, а не проверяет прошивку. `P` требует соответствующий пакер в корне. `T` и `Z` требуют лаунчеры в `scripts/`; без них ввод отклоняется. В обычной поставке этих инструментов разработки нет. В WSL `T` вызывает Windows TestGate через `cmd.exe`; в нативном Linux используйте `bash ./scripts/tester.sh` из репозитория.

### Система индикаторов профиля `[F P S M H X | OI OS]`

В главном меню отображается "хирургическая" панель ресурсов, позволяющая мгновенно оценить состав профиля:

| Индикатор | Описание |
|-----------|----------|
| **F** (Files) | Наличие файлового оверлея (`custom_files/%ID%/`). Здесь хранятся конфиги и файлы, попадающие в корень роутера. |
| **P** (Packages) | Наличие сторонних `.ipk` или `.apk` пакетов в `custom_packages/%ID%/` для импорта. |
| **S** (Source) | Наличие исходного кода пакетов (`src_packages/%ID%/`). |
| **M** (Manual Config) | Обнаружен активный файл `manual_config` — сохраненный результат сессии Menuconfig. |
| **H** (Hooks) | Обнаружен скрипт автоматизации `hooks.sh` в `custom_files/%ID%/`. |
| **X** (Patches) | Обнаружены патчи исходного кода (`custom_patches/%ID%/`). |
| **OI** | Наличие готовой прошивки от Image Builder (`firmware_output/imagebuilder/%ID%/`). |
| **OS** | Наличие готовой прошивки от Source Builder (`firmware_output/sourcebuilder/%ID%/`). |

---

## 4. APK Scanner — валидация пакетов (Image Builder)

```
system/apk_scanner.sh / system/apk_scanner.ps1  (v1.0, с v4.70)
  │
  ├─ Запуск: АВТО (перед запуском выбранного compose runtime в IB-режиме,
  │                при наличии .apk в custom_packages/)
  │           или РУЧНОЙ (кнопка [S] в главном меню → выбор профиля)
  │
  ├─ Параметры:  $1 = PROFILE_ID,  $2 = TARGET_ARCH,  env: APK_SCANNER_LANG=RU|EN|FA|ZH
  │        (PowerShell: -ProfileId, -TargetArch, -Lang)
  │        [S] → [A]: --check-only (SH) / -CheckOnly (BAT) → Общая сводка по профилям и пакетам
  │
  ├─ [1] Поиск *.apk в custom_packages/<профиль>/
  │        └─ Нет файлов → выход 0 (тихо)
  │
  ├─ [2] Для каждого APK:
  │        Docker / Podman: alpine:latest → apk adbdump
  │        │
  │        ├─ Файл в /data (только чтение); из WSL через .exe: stdin → /tmp/routerfw-scan.apk
  │        ├─ Построчно: name, version, arch
  │        └─ Ошибка чтения → следующий APK; итоговый код 1
  │
  ├─ [3] Валидация архитектуры:
  │        ├─ pkg_arch == "all" || "noarch"  →  УНИВЕРСАЛЬНАЯ (пропуск, OK)
  │        ├─ pkg_arch == target_arch        →  СОВПАДЕНИЕ (OK)
  │        └─ pkg_arch ≠ target_arch        →  ПРЕДУПРЕЖДЕНИЕ (не блокировка)
  │
  ├─ [4] Сверка имени файла с метаданными:
  │        Ожидаемый формат:  <name>-<version>.apk
  │        ├─ Совпадает  →  «Имя соответствует» (OK)
  │        ├─ В режиме [S] → [A] несовпадение имени даёт предупреждение без запроса
  │        └─ Не совпадает → Prompt: «Переименовать? [Y/n]»
  │              ├─ Y  →  mv / Rename-Item  →  «✓ Переименован»
  │              └─ n  →  «Пропущено» (предупреждение)
  │
  └─ [5] Итог:  «ГОТОВО: проверено N, переименовано M, предупреждений W»
          ├─ Успешные переименования  →  exit 0 (НЕ считаются предупреждениями)
          ├─ Отказ от переименования  →  exit 1 (предупреждение)
          └─ Arch mismatch            →  exit 1 (предупреждение)
```

**Интеграция в build_routine():**
```
build_routine(profile.conf)  [IB-режим]
  │
  ├─ Извлечение SRC_ARCH из конфига профиля
  │
  ├─ Если custom_packages/<профиль>/*.apk существуют:
  │     ├─ Запуск apk_scanner.sh / .ps1
  │     │     APK_SCANNER_LANG="$SYS_LANG"  (sh)   или   -Lang "!SYS_LANG!"  (bat)
  │     ├─ exit 0 → продолжение сборки
  │     └─ exit 1 → prompt: «Продолжить сборку? [Y/n]»
  │           ├─ Y → continue
  │           └─ n → abort
  │
  └─ run_compose up  →  стандартный IB-процесс через Docker или Podman
```

**Почему `alpine:latest` не удаляется:** Это служебный образ для сканирования. `run --rm` очищает контейнеры, но образ остаётся для повторных запусков. Занимает ~7 МБ.

**Зависимости:** выбранный контейнерный runtime (Docker или Podman) для `apk adbdump`, доступ к `alpine:latest` (pull при первом запуске). Не требует `unzip`, `jq` или других утилит — всё внутри контейнера Alpine.

---

## 5. Процесс сборки — режим IMAGE BUILDER

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ Читает переменные профиля: IMAGEBUILDER_URL, IMAGE_PKGS, IMAGE_EXTRA_NAME,
  │                              ROOTFS_SIZE, KERNEL_SIZE, CUSTOM_REPOS, CUSTOM_KEYS,
  │                              DISABLED_SERVICES
  │
  ├─ Проверка Legacy: URL содержит /17. /18. /19.  → builder-oldwrt (Ubuntu 20.04)
  │                    иначе                         → builder-openwrt (Ubuntu 24.04)
  │
  ├─ Экспорт переменных: SELECTED_CONF, HOST_FILES_DIR, HOST_PKGS_DIR, HOST_OUTPUT_DIR
  │
  ├─ run_compose -f system/docker-compose.yaml up --build
  │     (для Podman добавляется system/podman-compose.yaml;
  │      mount suffix: :z / :ro,z; при .exe bridge используется --env-file)
  │     │
  │     │  Монтирование томов:
  │     │    imagebuilder-cache:/cache
  │     │    ipk-cache:/builder_workspace/dl
  │     │    custom_packages/<профиль>:/input_packages   ← .ipk/.apk файлы [ПРИВАТНО]
  │     │    custom_files/<профиль>:/overlay_files       ← файловый оверлей [ПРИВАТНО]
  │     │    firmware_output:/output
  │     │    profiles:/profiles
  │     │
  │     └─ запускает: /bin/bash /ib_builder.sh
  │
  │  По умолчанию APK-подписи не проверяются, в том числе для сетевых APK.
  │  VERIFY_APK_SIGNATURES=1 включает проверку; сканер метаданных её не заменяет.
  │               │
  │               ├─ [1] Нормализация профиля (удаление BOM, удаление \r)
  │               ├─ [2] Очистка рабочей области без удаления dl/ и скачивание/кэширование ImageBuilder (.tar.zst или .tar.xz)
  │               │        URL → ib_download.py → /cache/ + /output/.ib-archive-cache/v1
  │               │        Локальный путь → firmware_output/... → /cache/
  │               ├─ [3] Распаковка ImageBuilder (tar -I zstd или tar -xJf, --strip-components=1)
  │               ├─ [4] Исправление OpenSSL (копирование openssl.cnf для legacy SSL)
  │               ├─ [5] Копирование .ipk/.apk → packages/ и аккуратная чистка локальных индексов пакетов
  │               ├─ [6] Установка ROOTFS_SIZE / KERNEL_SIZE в .config
  │               ├─ [7] Скачивание ключей подписи (CUSTOM_KEYS)
  │               ├─ [8] Добавление кастомных репозиториев (CUSTOM_REPOS → repositories.conf)
  │               ├─ [9] Подготовка оверлея (/tmp/clean_overlay, удаление hooks.sh/README.md)
  │               │        + общая политика прав system/overlay_permissions.sh (см. урок 9)
  │               ├─[10] make image  (2 попытки; при ошибке загрузки официальных индексов
  │               │        первый повтор переключает только OpenWrt feeds на archive.openwrt.org)
  │               └─[11] Копирование артефактов → firmware_output/imagebuilder/<профиль>/<метка времени>/
  │
  └─ Runtime-aware исправление прав вывода до UID хост-пользователя
```

**Экспорт IB.** Коллекция сохраняет плоскую структуру, исключает `packages/` и публикуется только после успешного копирования и записи `sha256sums` и снимка. Один лишь набор метаданных или пакетов не считается прошивкой. Совпадающие имена файлов останавливают экспорт, а не перезаписывают результат.

---

## 6. Процесс сборки — режим SOURCE BUILDER

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ Читает переменные профиля: SRC_REPO, SRC_BRANCH, SRC_TARGET, SRC_SUBTARGET,
  │                              SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                              ROOTFS_SIZE, KERNEL_SIZE, SRC_PREBUILT* (необязательно)
  │
  ├─ Проверка Legacy: ветка содержит 19.07 / 18.06  → builder-src-oldwrt (Ubuntu 18.04)
  │                    иначе                          → builder-src-openwrt (Ubuntu 24.04)
  │
  ├─ run_compose -f system/docker-compose-src.yaml up --build
  │     (для Podman добавляется system/podman-compose-src.yaml;
  │      SourceBuilder использует keep-id uid/gid для build-пользователя)
  │     │
  │     │  Монтирование томов (постоянные именованные volumes runtime):
  │     │    src-workdir:/home/build/openwrt        ← дерево исходников OpenWrt
  │     │    src-dl-cache:/home/build/openwrt/dl    ← кэш скачанных архивов (монтируется уже при первом запуске)
  │     │    src-ccache:/ccache                      ← кэш компилятора (20 ГБ)
  │     │    profiles:/profiles
  │     │    src_packages/<профиль>:/input_packages  ← исходные пакеты [ПРИВАТНО]
  │     │    custom_patches/<профиль>:/patches        ← патчи [ПРИВАТНО]
  │     │    custom_files/<профиль>:/overlay_files   ← файловый оверлей [ПРИВАТНО]
  │     │    firmware_output/sourcebuilder/<профиль>:/output
  │     │    firmware_output/.sb-download-cache:/sb-download-cache
  │     │
  │     └─ запускает: /bin/bash /src_builder.sh  (от root, затем sudo -u build)
  │               │
  │               ├─ [1] flock src-workdir → source_fix_permissions (find … -exec chown -h build:build …)
  │               ├─ [2] Проверка SRC_REPO/ветки, fetch, проверка HEAD == FETCH_HEAD commit
  │               │        смена upstream в заполненном workdir блокируется без удаления данных
  │               │        /src_workdir.py sync /input_packages → package/custom-imports/
  │               ├─ [3] Зеркалирование стандартных фидов (git.openwrt.org → github.com)
  │               ├─ [4] Feeds update/install: SHA256 конфига + репозиторий/ветка/коммит
  │               │        + TTL 24 ч (SRC_FEEDS_MAX_AGE_HOURS); сбой не отмечается успешным
  │               ├─ [5] Патчи (/patches → дерево; SHA256-манифест ранее добавленных untracked-файлов)
  │               ├─ [6] Синхронизация /overlay_files → files/ без --delete, исключая hooks.sh
  │               │        и пустые каталоги источника; новые каталоги записываются в NUL-манифест
  │               │        и удаляются через rmdir только пустыми. Старые неизвестные каталоги сохраняются.
  │               ├─ [7] Проверка include/kernel-defaults.mk и маркеров Vermagic;
  │               │        выполнение hooks.sh, если он задан. Источник правки — текущий
  │               │        checkout и патч профиля, а не старый файл .bak
  │               ├─ [8] Учёт новых файлов и каталогов hooks в files/; генерация .config из переменных профиля
  │               │        (или использование manual_config, если присутствует)
  │               ├─ [9] make defconfig → сверка Vermagic
  │               ├─[10] Необязательные готовые инструменты (SRC_PREBUILT=off|auto|required)
  │               │        профили: auto; мастер: off; сверка commit/target и Kconfig
  │               │        индекс OpenWrt GPG / ImmortalWrt usign; SHA-256; запись в snapshot
  │               │        auto: проверка повторного использования или подготовка заново;
  │               │        required: без перехода к штатным инструментам при отказе
  │               ├─[11] make download (с повтором)
  │               ├─[12] Для внешнего GCC: make toolchain/install
  │               ├─[13] make -j<SRC_CORES> → одна попытка make -j1 V=s при ошибке параллельной сборки
  │               │        (кроме исходного SRC_CORES=debug); fallback не исправляет EROFS/EIO
  │               └─[14] Безразрушительный экспорт артефактов (rsync -a, не mv) → firmware_output/sourcebuilder/<профиль>/<метка времени>/
  │
  ├─ Runtime-aware исправление прав вывода под UID хоста, как в Image Builder
  ├─ После сборки: один новый каталог + CONFIG_IB=y + архив → предложение обновить IMAGEBUILDER_URL в профиле
  └─ После сборки: предложение интерактивной оболочки (run_compose run --rm -it /bin/bash)
```

Поставляемые профили используют `SRC_PREBUILT=auto`, а мастер создаёт профили с `off`. В режиме `auto` cross-toolchain и LLVM подбираются по идентификатору официального релиза и проверенному индексу. OCI host tools ждут подтверждения происхождения. После успешной сборки совместимое дерево можно переиспользовать. В `auto` смена хука или патча запускает подготовку чистого дерева с сохранением `dl` и CCache. Неопознанное состояние не перезаписывается. Общие кэши исходников, готовых инструментов и загрузок лежат отдельно от томов профиля. Подробности в [уроке 4](04-adv-source-build.md#-готовые-компоненты-source-builder-src_prebuilt).

---


**Экспорт SB (общий для BAT и SH):** после успешного `make` копируется дерево прошивок `bin/targets/<target>/<subtarget>/`, **исключая только корневой `packages/`**. Остальные вложенные каталоги, произвольные имена/расширения и пустые каталоги сохраняются. Имена файлов не уплощаются; одноимённые файлы на разных путях не конфликтуют. Копирование недеструктивное (`rsync -a` с исключением `/packages`), кэш и исходные результаты не очищаются. Перед атомарной публикацией отдельного каталога с временной меткой проверяется побайтовое совпадение всех обычных файлов, сохранность каталогов и относительных безопасных символьных ссылок, количество элементов и SHA256 всего опубликованного набора. Старый upstream-файл `sha256sums` сохраняется как `.routerfw-upstream.sha256sums`; новый `sha256sums` охватывает каждый опубликованный обычный файл и `build.config`. Абсолютные, битые и выходящие за пределы BIN_DIR ссылки, неизвестные типы файлов, зарезервированные имена, I/O-ошибки и повторные метки времени вызывают явный отказ, а не потерю данных. Экспорт только метаданных или `packages/` без основного payload также запрещён.

**Граница гарантии:** проверка доказывает отсутствие потерь **при копировании существующих после `make` файлов выбранного BIN_DIR, кроме исключённых сборочных пакетов `packages/`**. Она не доказывает, что OpenWrt сформировал все ожидаемые образы, и не определяет свежесть файлов, оставшихся от старой инкрементальной сборки. Не применяем автоматическое удаление `bin/targets` ради «чистоты»: это может нарушить stamps и инкрементальный режим. Каталог `bin/packages/<architecture>/` находится вне выбранного BIN_DIR и не входит в этот snapshot.


## 7. Процесс Menuconfig (только Source Builder)

```
Меню [K]  →  run_menuconfig(profile.conf)
  │
  ├─ Генерирует firmware_output/sourcebuilder/<профиль>/_menuconfig_runner.sh
  ├─ run_compose run --rm -it builder-src-openwrt /bin/bash
  │     │
  │     └─ src_builder.sh --menuconfig → _menuconfig_runner.sh:
  │           ├─ /src_workdir.py menu: проверка origin и checkout, обновление неполных feeds
  │           ├─ src_packages → package/custom-imports/; ./scripts/feeds install -a
  │           ├─ подготовка .config из переменных профиля
  │           ├─ make menuconfig  (интерактивный TUI)
  │           ├─ make defconfig → diffconfig.sh → /output/manual_config
  │           └─ опционально: остаться в контейнере (/bin/bash)
  │
  └─ После menuconfig: предложение применить manual_config → SRC_EXTRA_CONFIG в профиле
        (perl-регулярка заменяет существующий блок SRC_EXTRA_CONFIG или дописывает в конец)
```

Menuconfig удерживает ту же блокировку `src-workdir`, что и сборка SB того же профиля в том же рантайме, и не инициализирует неизвестное непустое дерево. Если применить настройки не удалось, не считается, что профиль обновлён; `manual_config` остаётся доступным.

---

## 8. scripts/hooks.sh — хук перед сборкой (Source Builder)

```
hooks.sh  (HOOKS_VERSION=1.7, запускается внутри контейнера перед make defconfig)
  │
  ├─ 1: пример правки файлов; 1.1–1.4: Wi-Fi и условные исправления Flash, Rust, libxcrypt
  ├─ 2: настройка дополнительных feeds
  └─ 3: попытка согласовать Vermagic с релизом
        ├─ получить официальный хеш, если он доступен для выбранной ветки
        └─ при применении изменить include/kernel-defaults.mk и записать .last_vermagic
После defconfig сам Source Builder сверяет результат. Шаблон не гарантирует совместимость kmod.
```

---

## 9. Система профилей

```
profiles/*.conf  (общий формат для Image Builder и Source Builder)
  │
  ├─ Переменные Image Builder:  IMAGEBUILDER_URL, IMAGE_PKGS, IMAGE_EXTRA_NAME,
  │                              CUSTOM_REPOS, CUSTOM_KEYS, DISABLED_SERVICES
  ├─ Переменные Source Builder: SRC_REPO, SRC_BRANCH, SRC_TARGET, SRC_SUBTARGET,
  │                              SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                              TARGET_PROFILE, PROFILE_NAME
  └─ Общие переменные:          ROOTFS_SIZE, KERNEL_SIZE
```

---

## 10. Контейнерные образы и Compose

```
Image Builder:
  system/dockerfile         → Ubuntu 24.04  (builder-openwrt)
  system/dockerfile.legacy  → Ubuntu 20.04  (builder-oldwrt)

Source Builder:
  system/src.dockerfile         → Ubuntu 24.04  (builder-src-openwrt)
  system/src.dockerfile.legacy  → Ubuntu 18.04  (builder-src-oldwrt)

Compose:
  system/docker-compose.yaml      → базовый Image Builder compose
  system/docker-compose-src.yaml  → базовый Source Builder compose
  system/podman-compose.yaml      → Podman override для Image Builder
  system/podman-compose-src.yaml  → Podman override для Source Builder
```

---

## 11. Гитигнорируемые (приватные) директории

```
custom_files/     ← SSH-ключи, пароли, /etc/shadow, приватные конфиги — НИКОГДА не коммитить
custom_packages/  ← .ipk-бинари, лицензионные/ограниченные пакеты  — НИКОГДА не коммитить
src_packages/     ← исходные пакеты                                  — НИКОГДА не коммитить
custom_patches/   ← проприетарные патчи                              — НИКОГДА не коммитить
firmware_output/  ← скомпилированная прошивка (10+ ГБ)              — НИКОГДА не коммитить
nl_test/ nw_test/ ← тестовые распаковки дистрибутива; не источник истины
```

---

## 12. Пакер / Дистрибутив / Генерируемые артефакты

```
_packer.sh / _packer.bat  (v2.7MT)
  └─ Упаковывает проект в самораспаковывающийся однофайловый дистрибутив
        _unpacker.sh  (Linux)   ← НЕ ЧИТАТЬ (огромная base64-нагрузка)
        _unpacker.bat (Windows) ← НЕ ЧИТАТЬ (огромная base64-нагрузка)

```

В Linux и Windows тест создаёт изолированный архив, запускает распаковщик и сверяет данные и строку MD5. При отмене, сбое кодирования (Linux), отсутствии хеша или блока (Windows) либо ошибке архивации проверяется сохранность прежнего распаковщика. Эти проверки не доказывают воспроизводимость полного дистрибутива или отказ при любом повреждении архива.

---

## 13. Полная карта процессов (Mermaid)

См. [ARCHITECTURE_diagram_ru.md](ARCHITECTURE_diagram_ru.md): **§1** Старт · **§2** Главное меню (все команды) · **§3** Сборка + пост-действия · **§4** Cleanup Wizard · **§5** Поток Menuconfig + легенда. EN-диаграммы: [ARCHITECTURE_diagram_en.md](ARCHITECTURE_diagram_en.md).
# checksum:MD5=6d2806ecaf174fe991df878853b029e8