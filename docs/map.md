# file: docs\map.md
<p align="center">
  <b>🇷🇺 Русский</b> | <a href="map.en.md"><b>🇺🇸 English</b></a> | <a href="map.fa.md"><b>فارسی</b></a> | <a href="map.zh.md"><b>简体中文</b></a>
</p>

---

# Карта развития проекта routerFW

Составлено по CHANGELOG.md (теги релизов) и текущему состоянию исходников. Дата обновления карты: 2026-11-11. Версия этого исторического среза: 4.71; текущую версию см. в `system/version.env`.

![Рост и развитие — деление по эпохам, почкование версий](https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-growth-dark.svg)

*Визуализация: эпохи развития, в каждой — ячейки релизов с ключевыми фичами и датами. Генерируется скриптом `system/architecture-tetris.ps1`.*

---

## 1. Временная шкала (по мажорным версиям)

| Эпоха   | Версии      | Период        | Суть этапа |
|--------|-------------|---------------|------------|
| **I**  | 1.0         | 2025-12-25    | Первый полноценный сборщик (Image Builder) |
| **II** | 2.0 – 2.51  | 2025-12-27 – 29 | Source Builder, универсальные профили, хуки, Vermagic, распаковщик |
| **III**| 3.2 – 3.9   | 2026-01-02 – 09 | Единый _Builder, мастера, IPK/APK-конвейер, RU/EN, изоляция system/ |
| **IV** | 4.0 – 4.43  | 2026-01-11 – 02-18 | Linux (Bash), локализация, патчи, локальный IB, миграция переменных, единые словари |
| **V**  | 4.50 – 4.71 | 2026-03 – 11-09 | APK Scanner, Docker/Podman runtime, CI/CD, Image Builder mass build, hardened packer/unpacker, Windows CALL regression fix |

---

## 2. Фазы развития (эпохи)

### Эпоха I — Основание (1.0)
- Запуск Image Builder для быстрой кастомизации готовых образов OpenWrt.
- Один режим сборки, один платформенный скрипт.

### Эпоха II — Универсальный комбайн (2.0 – 2.51)
- **2.0:** Source Builder (Legacy 18.04 / Modern 22.04), Persistence Cache, универсальные `.conf` (IB + Source), зеркала GitHub, раздельные папки вывода.
- **2.1:** `SRC_EXTRA_CONFIG`, поддержка форков (ImmortalWrt), вынос ресурсов в `_unpacker.bat`.
- **2.4:** Тонкая настройка через `SRC_EXTRA_CONFIG`, профиль RAX3000M ImmortalWrt, модульный распаковщик, Packer v1.5.
- **2.5:** Smart Hooks (`hooks.sh`), Vermagic Hack, умная очистка кэша.
- **2.51:** UTF-8 в packer/unpacker, исправление попадания hooks в IB, рефакторинг docker-compose.

### Эпоха III — Платформа и юзабилити (3.2 – 3.9)
- **3.2:** Единый `_Builder.bat` (IMAGE/SOURCE в одном меню), параллельная сборка `[A]`, отказ от вложенных скобок CMD; мастер профилей; Clean Menu `[C]`; атомарная загрузка SDK, wget/opkg retry; CCache, Self-Healing в Source; hooks.sh Vermagic v1.3.1, ImmortalWrt.
- **3.3:** Menuconfig `[K]`, ручной конфиг `manual_config`, Smart Init; сбор артефактов при смене subtarget; CRLF/права в Docker.
- **3.4:** Сборки mt79/RAX3000M eMMC (китайский Wi‑Fi), контроль ядер `SRC_CORES`, фикс Profile Wizard (BOM).
- **3.5:** Защита данных — `personal.flag`, исключение profiles/scripts/firmware_output из сброса; автоимпорт DEFAULT_PACKAGES в мастере.
- **3.51:** Profile Wizard v2 — ImmortalWrt, зеркала (KyaruCloud), навигация Z/Q, State Machine.
- **3.54:** Wizard v2.2 — умный ввод, автоименование, защита от перезаписи.
- **3.6:** Рефакторинг — всё системное в `system/`; docs/ (index, 01–04); README рерайт.
- **3.8:** IPK/APK-конвейер — обёртка бинарных пакетов, sandbox по профилю, проверка архитектуры, Binary Integrity (Windows), мониторинг папок профиля.
- **3.9:** RU/EN (взвешенная детекция языка), локализация _Builder.bat и мастеров; WIFI EN patch; Linux Alpha.

### Эпоха IV — Кроссплатформенность и зрелость (4.0 – 4.43)
- **4.0:** Порт на Bash — `_Builder.sh`, `_packer.sh`, `_unpacker.sh`; дорожная карта 1–6 (включая двуязычность).
- **4.02:** Синхронизация bat/sh; перенос настроек из Menuconfig в `.conf`; индикатор M (Manual Config); Unpacker на EN; timestamp для backup конфигов.
- **4.04_hotfix:** Индикаторы H/M, поиск любых артефактов; фикс «вечного ожидания» загрузки; авто SRC_EXTRA_CONFIG в мастере; UTF-8 без BOM; NanoPi R3S.
- **4.09:** Оркестраторы `ib_builder.sh` / `src_builder.sh`; шаблоны профилей; docs/audit.md, LICENSE.en; ретраи wget/git; фикс credsStore, CRLF; определение успеха по артефактам.
- **4.1:** Самовосстановление, улучшенный парсинг конфигов; hooks.sh (умная очистка, авто Wi‑Fi); стабильность WSL.
- **4.11:** HOTFIX GCC (seccomp) на Ubuntu 24.04/WSL2; Legacy 18.04 → old-releases; git dubious ownership; формат SRC_EXTRA_CONFIG в мастере.
- **4.12:** Переработка сохранения menuconfig (bat/sh); полные SRC_EXTRA_CONFIG в профилях; снятие seccomp; Legacy Dockerfile на официальные репы; обновление packer-профилей.
- **4.20:** Фикс блокировки Docker-томов (остановка контейнеров перед удалением); паритет bat/sh; chown артефактов, абсолютные пути в WSL; цветовой вывод, время в [A], сводка перед [E]; menuconfig с дефисами в имени устройства; import_ipk libopenssl1.1→libopenssl; Ctrl+C.
- **4.22:** RAX3000M eMMC — один таргет cmcc_rax3000m-emmc-mtk; CONFIG_VERSIONOPT, метаданные; пакеты дисков/модемов; Vermagic Hack 2.0, зеркала для хэша; «Stay in Container».
- **4.3:** Система патчей `custom_patches/<profile>` (зеркальный оверлей), индикатор X; docs 05-patch-sys (RU/EN).
- **4.31:** (нет релиз-нот в CHANGELOG)
- **4.32:** custom_patches и HOST_PATCHES_DIR в .sh; Stay in Container; Clean Package Index; Smart Device Detection; Image Builder — .zst/.xz, фикс URL/query; CUSTOM_REPOS; libxcrypt/GCC 13+ в hooks.sh; Git LFS; обновление rax3000m_emmc.
- **4.40:** Локальный Image Builder в профиле (путь к архиву); автообновление профиля после Source-сборки (предложение подставить IB); быстрый повторный menuconfig; правильные ссылки на репозитории в create_profile (ARCH); список собранных файлов после сборки; фикс распаковки, репозиториев и патчей.
- **4.41:** Переименование PKGS→IMAGE_PKGS, EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME; автомиграция профилей в _Builder.bat; обратная совместимость в ib_builder.sh; шаблон и документация.
- **4.42:** migrate_profile_vars() в _Builder.sh; регистронезависимый ввод меню; Enter=Yes при выходе; Docker Credentials Fix (копирование config без credsStore); полная локализация _Builder.sh (L_*), 40+ ключей; create_profile.sh IMAGE_*, fantastic-packages/$ARCH; UTF-8 BOM в create_profile.ps1; .dockerignore (firmware_output и др.); .gitattributes; docker compose up в .sh; зеркала ImmortalWrt в hooks и мастерах; tr -d '\r' для профиля.
- **4.43:** Единые словари ru.env/en.env с плейсхолдерами {C_*}; загрузчики в bat/sh; конвенция file-header.mdc; hooks.sh v1.7 — цепочка зеркал vermagic, ветка openwrt-24.10-6.6 только kmods; create_profile 4 источника IB для ImmortalWrt.

### Эпоха V — Runtime portability и CI/CD (4.50 – 4.71)
- **4.50+:** Поддержка APK-пакетов и APK Scanner для Image Builder; подготовка профилей под новые OpenWrt/ImmortalWrt ветки.
- **4.70:** Версия берётся из `system/version.env`; меню показывает текущий режим и движок сборки: Docker или Podman.
- **4.70:** `--runtime=auto|docker|podman`, `-r` и `ROUTERFW_RUNTIME`; WSL fallback на `docker.exe` / `podman.exe`; compose-wrapper для `docker compose`, `docker-compose`, `podman compose`, `podman-compose` и `.exe` bridge.
- **4.70:** Podman overlay compose-файлы, SELinux bind suffix `:z/:ro,z`, keep-id для SourceBuilder и env-file bridge для Windows CLI из Bash.
- **4.70:** Выборочная распаковка при старте вместо долгой проверки каждого запуска; `ROUTERFW_REPAIR=1` для принудительного ремонта.
- **4.70:** Bash Image Builder `build-all` использует `ROUTERFW_JOBS=6` по умолчанию; логи пишутся в `firmware_output/.build_logs/`. Source Builder `build-all` не поддерживается.
- **4.70:** `_packer.bat` и `_packer.sh` обновлены до `2.7MT`: строгая Base64/MD5-проверка, детерминированность, корректные ошибки, PowerShell worker в Windows.
- **4.70:** CI/CD был расширен Linux/Windows тестерами, проверками упаковщика/распаковщика и запретом global prune. В 4.70 workflow также содержал Docker/Podman smoke; проверьте текущий workflow перед тем, как считать эти job действующими.
- **4.71 (2026-11-09):** исправлено экранирование аргументов Windows `CALL` для Menuconfig и запуска shell из редактора профиля. Добавлены регрессионные проверки четырёх inline shell-команд в 16 сочетаниях Docker/Podman × Compose plugin/standalone; Windows tester: 53 passed, 0 failed. Реальная сборка прошивок в релизной проверке не выполнялась.

---

## 3. Ключевые направления (темы)

| Тема | Версии | Кратко |
|------|--------|--------|
| **Два режима сборки** | 2.0 → | Image Builder + Source Builder, один .conf |
| **Кэш и скорость** | 2.0, 3.2, 4.09 | Persistence Cache, CCache, Self-Healing, retry wget/git |
| **Vermagic** | 2.5, 3.2, 4.22, 4.32, 4.43 | Подмена хэша ядра, зеркала, ветка 6.6 |
| **Хуки и патчи** | 2.5, 3.2, 4.3, 4.32 | hooks.sh, custom_patches, dos2unix |
| **Профили и мастера** | 2.0, 3.2, 3.5–3.54, 4.02–4.43 | create_profile, SRC_EXTRA_CONFIG, ImmortalWrt, миграция IMAGE_* |
| **IPK и пакеты** | 3.8, 3.9, 4.20 | Оборачивание .ipk/.apk, sandbox по профилю, libopenssl |
| **Единый лаунчер** | 3.2, 4.0 | _Builder.bat → _Builder.sh, меню M/E/A/C/K |
| **Локализация** | 3.9, 4.42, 4.43 | RU/EN, L_* словари, ru.env/en.env, {C_*} |
| **Runtime и ОС** | 2.0–4.71 | Docker/Podman, WSL `.exe` bridge, persistent volumes, SELinux bind suffix, IB Ubuntu 24/20, SB Ubuntu 24/18, seccomp, credsStore |
| **Структура репо** | 3.6, 4.09, 4.41, 4.42 | system/, docs/, .dockerignore, .gitattributes, миграция переменных |
| **CI/CD и качество** | 4.70–4.71 | Linux/Windows suites, ShellCheck, version/localization/BOM checks, packer determinism, unpacker smoke, Batch CALL regression coverage |
| **Дистрибутив** | 2.1–4.71 | `_packer` / `_unpacker`, strict checksum/Base64, `2.7MT`, персональная установка и repair |

---

## 4. Сводная таблица релизов

| Тег | Дата (published) | Ключевой фокус |
|-----|------------------|----------------|
| 1.0 | 2025-12-25 | Первый сборщик |
| 2.0 | 2025-12-27 | Source Builder, универсальные профили |
| 2.1 | 2025-12-28 | SRC_EXTRA_CONFIG, _unpacker |
| 2.4 | 2025-12-29 | Модульный unpacker, ImmortalWrt профиль |
| 2.5 | 2025-12-29 | hooks.sh, Vermagic Hack |
| 2.51 | 2025-12-29 | UTF-8, фиксы packer/unpacker |
| 3.2 | 2026-01-02 | Единый _Builder.bat, CCache, Self-Healing |
| 3.3 | 2026-01-03 | Menuconfig [K], manual_config |
| 3.4 | 2026-01-05 | RAX3000M eMMC mt79, SRC_CORES |
| 3.5 | 2026-01-05 | personal.flag, DEFAULT_PACKAGES |
| 3.51 | 2026-01-05 | Wizard v2, ImmortalWrt, зеркала |
| 3.54 | 2026-01-05 | Wizard v2.2, автоименование |
| 3.6 | 2026-01-07 | system/, docs/ |
| 3.8 | 2026-01-08 | IPK/APK-конвейер, sandbox |
| 3.9 | 2026-01-09 | RU/EN, Linux Alpha |
| 4.0 | 2026-01-11 | _Builder.sh, кроссплатформенность |
| 4.02 | 2026-01-12 | Menuconfig → .conf, индикатор M |
| 4.04_hotfix | 2026-01-13 | Загрузка SDK, авто SRC_EXTRA_CONFIG |
| 4.09 | 2026-01-14 | ib_builder.sh, src_builder.sh |
| 4.1 | 2026-01-16 | Самовосстановление, парсинг конфигов |
| 4.11 | 2026-01-17 | Ubuntu 24.04, Legacy old-releases |
| 4.12 | 2026-01-19 | Сохранение menuconfig, безопасность |
| 4.20 | 2026-01-20 | Тома Docker, паритет bat/sh, WSL |
| 4.22 | 2026-02-05 | RAX3000M eMMC, Vermagic 2.0 |
| 4.3 | 2026-02-06 | custom_patches, индикатор X |
| 4.31 | — | (нет релиз-нот) |
| 4.32 | 2026-02-11 | .zst/.xz, GCC 13+, зеркала |
| 4.40 | 2026-02-18 | Локальный IB, автообновление профиля |
| 4.41 | 2026-02-18 | IMAGE_PKGS / IMAGE_EXTRA_NAME, миграция |
| 4.42 | 2026-02-18 | Миграция в .sh, локализация .sh, docker up |
| 4.43 | 2026-02-18 | ru.env/en.env, file-header, vermagic mirrors |
| 4.70 | 2026-07-14 | Docker/Podman runtime, CI/CD, packer 2.7MT, профили и массовые сборки |
| 4.71 | 2026-11-09 | Windows CALL/Menuconfig fixes, 53 Batch tests, 16 runtime/Compose argument combinations |

---

## 5. Текущее состояние (на момент 4.71)

- **Платформы:** Windows (.bat, PowerShell), Linux (.sh).
- **Режимы:** Image Builder (быстрая сборка), Source Builder (полная компиляция).
- **Runtime:** Docker или Podman; `auto`-режим, явные ключи `--runtime` / `-r`, WSL fallback на `.exe`.
- **Языки:** Русский, английский (словари `system/lang/ru.env`, `en.env`).
- **Профили:** Универсальные `.conf` (IMAGE_*, SRC_*, общие); миграция PKGS/EXTRA_IMAGE_NAME при старте.
- **Кастомизация:** custom_files, custom_packages, src_packages, custom_patches, hooks.sh.
- **Форки:** OpenWrt, ImmortalWrt (в т.ч. ветки mt798x 6.6), несколько зеркал IB и vermagic.
- **Качество:** в историческом срезе 4.71 проверялись тестеры Linux/Windows, синтаксис Bash, ShellCheck, локализация, версия, BOM и упаковка. В [текущем CI](https://github.com/iqubik/routerFW/blob/main/.github/workflows/tests.yml) есть отдельные Windows native/Python, Linux и smoke-проверки Docker и Podman. Реальные прошивки этот workflow не собирает.

Карта может обновляться при появлении новых тегов, релиз-нот и записей в CHANGELOG.

---

# Карта роста проекта RouterFW

Данная выжимка подготовлена на основе истории изменений (CHANGELOG) для создания анимации развития проекта.

## 🚀 Этап 1: Фундамент (v1.0)
**Период:** Декабрь 2025
*   **Старт:** Выход первой полной версии сборщика.
*   **Фокус:** Быстрая кастомизация готовых образов OpenWrt через ImageBuilder.
*   **База:** Скрипты для упаковки (`_packer`) и распаковки (`_unpacker`) прошивок.

## 🛠 Этап 2: Глубокая кастомизация (v2.0)
**Период:** Конец декабря 2025
*   **Прорыв:** Внедрение **Source Builder** — сборка прошивки из исходного кода (C/C++).
*   **Технология:** Появление **Persistence Cache** (сокращение времени повторной сборки с 40 до 3 минут).
*   **Универсальность:** Переход на единые профили (`.conf`), подходящие для обоих режимов сборки.
*   **Автоматизация:** Запуск первого генератора профилей, парсящего сайт OpenWrt.

## 🕹 Этап 3: Единая экосистема и UX (v3.2)
**Период:** Начало января 2026
*   **Консолидация:** Все инструменты объединены в один центральный контроллер — `_Builder.bat`.
*   **Интерфейс:** Появление интерактивного текстового меню (TUI) с переключением режимов "на лету".
*   **Масштабирование:** Поддержка параллельной сборки всех профилей одновременно.
*   **Обслуживание:** Добавлен "Мастер Очистки" (Clean Menu) для умного управления кэшем и Docker-томами.
*   **Помощник:** Запуск продвинутого Profile Wizard с валидацией ввода в реальном времени.

## 🐧 Этап 4: Кроссплатформенность и Глобализация (v4.0)
**Период:** Январь 2026
*   **Linux Dawn:** Полный порт всех скриптов на Bash (`.sh`). Проект становится кроссплатформенным (Windows/Linux).
*   **Языковой барьер:** Полноценная поддержка английского языка (RU/EN) в интерфейсе и документации.
*   **Инженерные хаки:**
    *   **Vermagic Hack:** Совмещение официальных репозиториев с кастомными ядрами.
    *   **IPK Injection:** Вшивание бинарных пакетов напрямую в процесс сборки из исходников.
*   **Новая нумерация:** Переход на систему версий, основанную на датах.

## 💎 Этап 5: Современные стандарты и Мощность (v4.50+)
**Период:** Март 2026 — июль 2026
*   **APK Support:** Полная поддержка нового пакетного менеджера APK для актуальных версий OpenWrt.
*   **Extroot Evolution:** Автоматизация расширения памяти роутера доведена до идеала.
*   **Диагностика:** Глубокий анализ прошивок (Kernel/Vermagic info) прямо в процессе сборки.
*   **AI-Ready:** Интеграция правил для AI-ассистентов (Cursor/Gemini) для помощи разработчикам.
*   **Runtime Choice:** Docker и Podman стали равноправными движками сборки, включая WSL fallback на `.exe`.
*   **CI/CD:** Linux, Windows, Docker smoke и Podman smoke проверяют не только тестеры, но и packer/unpacker.
*   **Оптимизация:** Быстрее массовые сборки, меньше лишней проверки unpacker при старте, стабильнее контейнерное окружение.

---
*Эта карта отражает эволюцию RouterFW от простого скрипта до мощного комбайна для создания профессиональных прошивок.*

## 4.80 (в разработке)

Версия 4.71 выше описана на момент выпуска. Для рабочей версии см. [установку и перенос профилей](01-introduction.md) и [настройку Source Builder](04-adv-source-build.md).

### Общий кэш исходников Source Builder

`src build` в BAT и SH использует `firmware_output/.sb-download-cache/source-v1`. Ключ архива `.tar.gz` включает адрес upstream и точный коммит; ветки и теги сначала сверяются с upstream. Git работает внутри контейнера, устанавливать его на хосте не нужно. Кэш общий для профилей, но рабочие деревья, feeds, настройки и патчи не смешиваются. Menuconfig и прогоны приёмки этот кэш не используют. Очистка отдельного профиля архивы не удаляет; если нужно освободить место, удалите `source-v1` после остановки сборок.
# checksum:MD5=ccdca64d77376960152c919b4fd0df39