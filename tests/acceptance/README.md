# Приёмка representative

Замеры времени прогонов `_Builder.bat` и `_Builder.sh` на 2026-12-04 вынесены в
[отдельную сводку](timings-20261204.md); [English version](timings-20261204.en.md).

Экспериментальные Prebuilt A/B замеры A1/A0 и B1/B0 за 2026-12-05 описаны в
[отдельном отчёте](prebuilt-timings-20261206.md); [English version](prebuilt-timings-20261206.en.md).

Эта матрица задаёт 11 сценариев из `representative.json`; это не декартово произведение.
Новые изолированные end-to-end сборки и аудит подтверждены для R01–R04, R06–R09 и R11;
R10 собран и прошёл проверки артефактов. Первичный аудит ABI оставил
`UNVERIFIED` из-за отсутствующего vermagic. Независимая сверка с upstream
подтвердила ABI и дала `VERIFIED_RECHECK`. В R05 строгий аудит прошёл 18/18.
Первичный acceptance run остаётся `FAIL`: ожидаемый SHA hook-marker в тогдашней спецификации был неверен.
После исправления SHA те же сохранённые байты перепроверены текущим evaluator: 7/7 postconditions PASS;
исходный run report сохранён без переписывания, перепроверка — отдельным evidence.
Исторические отчёты и smoke-аудиты
не подменяют новые сборки. Все upstream tag refs в JSON закреплены за проверенными commit SHA;
`preflight` повторно разрешает ref и прекращает запуск при несовпадении. Исторические отчёты ниже — только инвентаризация, не доказательство
приёмки.

Каждый существующий профиль в сценарии закреплён нормализованным SHA256: различия
Windows line endings и UTF-8 BOM не создают ложный drift. Намеренное изменение
профиля требует явного обновления pin-а после проверки его diff.

Текущая приёмка требует нативного запуска через BAT или SH: прямой Compose остаётся
диагностикой и не закрывает релизный прогон лаунчера. PASS привязан к готовому
preflight, журналу нативного запуска, строгой проверке и каждому сохранённому образу
сценария. Закреплённые профиль и файлы повторно проверяются при staging.

## Текущее покрытие репозитория

Проверенный локальный inventory на 2026-11-14:

- 22 профиля;
- 31 имеющаяся пара `builder + profile` (22 IB, 9 SB);
- 73 коллекции выходных данных;
- 597 файл-кандидатов (включая bootloader и сопутствующие компоненты);
- 186 файлов с именами конечных factory/sysupgrade/recovery/initramfs образов,
  70 уникальных имён и 182 SHA256;
- 79 JSON-отчётов аудитора: 34 `pass`, 42 `fail`, 3 `partial`; 71 привязан к SHA
  образа, 8 старых отчётов не привязаны к конкретным байтам. Включены 15
  свежих ограниченных recheck-отчётов для 14 уникальных исторических образов;
  часть их общего `fail` вызвана отсутствием build snapshot, а не невозможностью
  распаковать rootfs. Имеется 25 уникальных пар profile/image; старую сводку 70
  отчётов в текущем дереве повторить не удалось.

Эти числа нельзя свести к прежним `54 образа` и `40 успешных + 15 ошибок`:
audit JSON не содержит SHA256 исходного образа и не связывает отчёт с точной
коллекцией. Одинаковое имя встречается в нескольких сборках с разными байтами.
Поэтому `54/55` остаётся неразрешённым: источник той старой выборки и 15 спорных
строк отсутствует, а имена не являются идентификаторами образов. Recheck rootfs
не считается PASS для end-to-end сборки. Последний smoke-аудит 2026-11-14 занял 72.7 s: rootfs
извлечён для всех шести образов R06–R08, включая S1010 factory; сценарии остаются
`UNVERIFIED` из-за отсутствующих исторических build snapshot. Полный inventory с относительными путями и digest лежит
в `coverage_plan.json`. Таблица восстановленных образцов и оставшихся пробелов инспектора
по исторической выборке вынесена в [`inspector_gaps.md`](inspector_gaps.md).

## Матрица сценариев

| ID | Режим и профиль | Цель / ABI / пакетный менеджер | Ключевое доказательство | Состояние |
|---|---|---|---|---|
| R01 | SB, `cmcc_rax3000m_25126_ow_full` | OpenWrt 25.12.6, mediatek/filogic, aarch64_cortex-a53, APK | Чистый контроль без routerFW overlay/hooks; snapshot, ABI, rootfs и export | PASS; новая изолированная сборка и строгий firmware audit |
| R02 | SB, вариант R01 | Та же цель и ABI | `CONFIG_KERNEL_TASKSTATS`; kernel ABI hash отличается от R01, kernel package и модули согласованы | PASS; новая изолированная сборка и строгий firmware audit |
| R03 | IB, профиль R01 | OpenWrt 25.12.6, mediatek/filogic, aarch64_cortex-a53, APK | Уникальный локальный `routerfw-acceptance-local-apk` 1.0-r1 с закреплённым SHA256 и rootfs marker | PASS; локальный APK и его содержимое проверены в образе |
| R04 | IB, профиль R01 | OpenWrt 25.12.6, mediatek/filogic, aarch64_cortex-a53, APK | Подпись Fantastic feed/keyring, точная версия внешнего пакета и установка в rootfs | PASS; 17/17 проверок, 173 пакета, 61 модуль согласован с kernel ABI, rootfs 1310 объектов |
| R05 | SB, isolated fixture profile `acceptance_iw_25122_filogic` | ImmortalWrt 25.12.2, `cmcc_rax3000m`, mediatek/filogic, aarch64_cortex-a53, APK | Закреплённые upstream feeds; custom files, package, patch и hook с postconditions; штатный vermagic ↔ kernel ABI | Build + audit PASS 18/18; corrected postcondition recheck 7/7 PASS. Первичный acceptance run остаётся FAIL из-за неверного expected SHA; оба отчёта сохранены |
| R06 | IB, `radxa_rock_5t_25122_ow_full` | OpenWrt 25.12.2, rockchip/armv8, aarch64_generic, APK | Минимальный образ, custom marker в rootfs, формат и SHA256 | PASS; ext4 и squashfs sysupgrade, strict audit |
| R07 | IB, `giga_24104_immortal_full` | ImmortalWrt 24.10.4, ramips/mt7621, mipsel_24kc, opkg | Overlay marker, package DB, module ABI и factory wrapper | PASS; 17 проверок, 186/186 пакетов, rootfs 1775 объектов |
| R08 | IB, `rt_s1010_23056_for_breed` | OpenWrt 23.05.6, ramips/mt7620, mipsel_24kc, opkg | S1010 factory + sysupgrade и точная модель | PASS; оба формата и strict audit, image-specific factory manifest закреплён |
| R09 | IB, `zbt_wr8305rt_22037_full` | OpenWrt 22.03.7, ramips/mt7620, mipsel_24kc, opkg | Export, package DB, legacy kernel hash и rootfs snapshot | PASS; 17 проверок, 139/139 пакетов, rootfs 1336 объектов |
| R10 | IB, `tplink_841n_v9_190710_full` | OpenWrt 19.07.10, ar71xx/tiny, mips_24kc, opkg | Factory/sysupgrade, точная модель, IPK база и legacy modules | UNVERIFIED: сборка и strict build validation прошли; 90/90 пакетов и rootfs подтверждены, но 45 модулей не содержат vermagic |
| R11 | IB, `tplink_tl_wr1043nd_v2_24105_ow_full` | OpenWrt 24.10.5, ath79/generic, mips_24kc, opkg | Factory/sysupgrade, модель, пакетный профиль и kernel ABI | PASS; оба образа и strict audit; неиспользуемый Fantastic feed/key выдаёт ошибки загрузки |

### Последние изолированные повторы R06–R08

14.11.2026 сценарии R06–R08 были повторно собраны параллельно в независимых Compose-проектах, с отдельными output и volumes. `run.json` сохраняет этапы `[TIME]` и TOP-5 `[TOP]`; каждый выбранный образ прошёл 17/17 проверок.

- R06: общее время acceptance 243.410 s; `make image` 137.251 s, получение/проверка SDK 18.921 s. Оба sysupgrade SHA совпали с предыдущим R06. Отчёт: `artifacts/acceptance/20261114-r06-parallel-check/run.json`.
- R07: общее время acceptance 308.012 s; IB build 283.896 s, `make image` 149.310 s, получение/проверка SDK 127.762 s. Проверены 186/186 пакетов и 108 vermagic-модулей. Отчёт: `artifacts/acceptance/20261114-r07-parallel-check/run.json`.
- R08: общее время acceptance 154.876 s; `make image` 74.219 s, получение/проверка SDK 45.957 s. Factory-specific manifest и оба образа прошли проверку. `mksquashfs` сообщил, что pseudo-file `dev` пропущен; это не повлияло на успешный аудит. Отчёт: `artifacts/acceptance/20261114-r08-parallel-check/run.json`.

Новый `coverage_plan.json` содержит агрегат найденных run reports и отдельные postcondition rechecks: recheck PASS не стирает первичный FAIL, а scenario `UNVERIFIED` остаётся таким в сводке. Это сохраняет различие между итогом сборочного прогона и последующей перепроверкой его сохранённых байтов.

Для внешних feeds и пакетов действуют такие же требования к revision, filename,
version, ABI и SHA256. Изолированный Compose executor реализован: он строит из
минимального Docker context, использует отдельные временные профили, output и
именованные volumes, сохраняет build log, запускает строгую валидацию и аудит,
а затем удаляет только свой scratch и volumes. Для сценариев, где артефакты
собраны, strict validation и image audit идут независимо: даже при FAIL профиля
сохраняется rootfs и диагностические результаты каждого образа.

На 14.11.2026 R04 прошёл новую изолированную сборку с закреплённым OpenWrt 25.12.6
Image Builder и подписью Fantastic APK feed; точная версия `luci-app-tn-netports`
подтверждена в rootfs. Отчёт: `artifacts/acceptance/20261114-r04-verified/run.json`.
В R05 закреплены source feeds из `feeds.conf.default` ImmortalWrt v25.12.2; custom package
является локальной fixture, а не внешним Fantastic APK. Профиль не задаёт vermagic override,
поэтому критерий — штатное совпадение модулей с kernel package ABI; online preflight READY.
Первая E2E сборка завершилась за 4983 с, аудит — 17/18: custom package не попал в Kconfig,
поскольку Source Builder копировал fixture после `make defconfig`; копирование перенесено до
defconfig. В следующем запуске package выбирался, но пустой source tree провалил стандартный
`Build/Compile`; fixture получил no-op цель. Также добавлен alias `dnsmasq` → `dnsmasq-full`
для фактического пакетного имени ImmortalWrt. Итоговый прогон завершился за 5456 с: parallel
make сначала упал на `dnsmasq/nodhcpv6`, штатный serial retry собрал образ; аудит прошёл 18/18,
custom file, package, hook, patch и vermagic прошли все 7 postconditions. Первичный run report
содержит FAIL из-за ошибочного ожидаемого SHA hook-marker; после исправления условия те же байты
перепроверены текущим evaluator и прошли. Build: `artifacts/acceptance/20261114-r05-all-custom-final/run.json`;
recheck: `artifacts/acceptance/20261114-r05-all-custom-final/postcondition-recheck.json`.
IB поддерживает `VERIFY_APK_SIGNATURES=1` и завершает сборку ошибкой, если не удаётся
получить закреплённый ключ. В R10 устранено противоречие между исключениями профиля и
обязательными зависимостями `opkg`/firewall; сборка, package DB и manifest теперь
совпадают (90/90). Vermagic для 45 legacy-модулей отсутствует, поэтому ABI остаётся
`UNVERIFIED`. R11 собирается, однако его профиль содержит Fantastic
URLs, с которых key и индексы недоступны; сценарий не заявляет проверку этого feed.
Image Builder URL/SHA pins добавлены для R06–R11 и проверяются builder-ом до распаковки.
Полный `run representative`
остаётся all-or-nothing и правильно не стартует, пока все 11 сценариев не READY.
Используйте уникальный `--run-id`; пользовательские профили и firmware
collections не перезаписываются.

Preflight проверяет свободное место на диске с репозиторием: минимум 50 ГиБ для Source Builder и 25 ГиБ для ImageBuilder.

Команды из корня репозитория:

```text
scripts/acceptance.bat plan
scripts/acceptance.bat preflight R01
scripts/acceptance.bat smoke
scripts/acceptance.bat run representative
scripts/acceptance.bat run R02 --reference-report <R01-recheck.json> --run-id <unique-id>
scripts/acceptance.bat report <run-id>
```

На Linux те же команды доступны через `scripts/acceptance.sh`. Для локального
контракта используются offline-флаги preflight; ни `plan`, ни тестовый suite не
собирают OpenWrt.

## Ограниченные сборки и smoke

Предварительный smoke инспектора выполнен на имеющихся форматах; затем проведены
новые сборки R06 и R08, поэтому эти результаты больше не опираются на исторические
образы без snapshot:

1. R06: два sysupgrade образа `.img.gz`; оба rootfs распознаны, marker найден, package
   DB совпала с manifest (134/134), kernel ABI согласован, по 957 rootfs entries.
   Run: `artifacts/acceptance/run-20261114-r06-radxa-verified/run.json`.
2. R08: factory `.img` и sysupgrade `.bin`; обе модели подтверждены и прошли по 17/17
   checks. В factory используется отдельный SHA-pinned manifest на 137 пакетов:
   factory initramfs имеет легитимный пакетный состав, отличный от основного manifest
   sysupgrade. Run: `artifacts/acceptance/run-20261114-r08-s1010-locked/run.json`.
3. R07: новая ImmortalWrt сборка с overlay; обе factory/sysupgrade images созданы,
   выбранный factory wrapper распознан, installed package DB/manifest совпали (186/186),
   vermagic kernel hash совпал, marker найден; rootfs 1775 объектов.
   Run: `artifacts/acceptance/run-20261114-r07-giga-overlay-alias-fix/run.json`.
4. R09: новая OpenWrt 22.03.7 сборка; SHA, package DB/manifest (139/139), image identity,
   legacy kernel release/hash и rootfs прошли 17/17 проверок, 1336 объектов.
   Run: `artifacts/acceptance/run-20261114-r09-zbt-vermagic-fix/run.json`.
5. R10: после удаления взаимоисключающих исключений обе legacy images успешно
   собраны; strict build validation прошёл, rootfs (1021 объект), образ и IPK DB/
   manifest (90/90) совпали. Все 45 модулей не содержат vermagic, поэтому ABI и
   общий acceptance честно остаются `UNVERIFIED`. Run:
   `artifacts/acceptance/run-20261114-r10-tplink-dependency-corrected/run.json`.
6. R11: factory и sysupgrade успешно собраны и проверены. Build log отдельно содержит
   недоступность Fantastic key/index; это не блокировало текущий upstream package set,
   но не доказывает работоспособность custom feed.
   Run: `artifacts/acceptance/run-20261114-r11-1043nd-package-parser-fix/run.json`.
7. Негативные extractor и security регрессии входят в Python TestGate и прошли вместе
   с текущей версией изменений.

TestGate 14.11.2026, финальный запуск `artifacts/testgate/20261114_183903`: BAT 58/58
(1:39.605), WSL 58/58 (1:22.833), общее время 1:39.698. Python Regression Suite:
223 теста; BAT пропустил 32, WSL — 12 (ограничения среды). Suite занял 33.685 s
в BAT и 18.539 s в WSL.

Контрактные тесты мастера профилей входят в общий Python Regression Suite. Они
используют локальные upstream fixtures, сверяют одинаковые golden-профили и
негативные случаи в PowerShell и Bash, включая неизвестные target/subtarget,
пустые или повреждённые данные и защиту от случайной перезаписи. Bash-контракт
вызывает production `source_details`, package parser, renderer и safe writer;
сеть и полноценные сборки не запускаются.

Дополнительно на 14.11.2026 Docker audit image собран локально; форматные фикстуры
SquashFS, ext4, EROFS, JFFS2, UBI, CPIO, gzip CPIO, Zstd, XZ и TAR извлечены успешно.
Отдельный `scripts/tester.sh "Docker Smoke"` в WSL прошёл для IB и SB контейнеров. Harness
восстанавливает владельца output до UID/GID хоста, полученного до запуска контейнера,
поскольку Windows-backed bind mount внутри Docker Desktop сообщает владельцем root.
Тестовые Compose volumes и project resources удалены cleanup trap.

## R01: фактическая сборка

14 ноября 2026 выполнен изолированный SB build на pinned OpenWrt commit и пяти
pinned feeds. Сборка завершилась с кодом 0 за 2820 с. SHA256, 170 записей package
manifest, snapshot/config, установленная база APK, 61 module vermagic, оба выбранных
образа и rootfs snapshots прошли аудит. Первичный acceptance report отметил FAIL
только из-за общего postcondition, который ошибочно требовал IB `custom_packages`
для SB. После разделения evidence по типам builder оба сохранённых audit report и
все postconditions повторно проверены как PASS:
`artifacts/acceptance/run-20261114-r01-retry/r01-postcondition-recheck.json`.

Это повторная оценка сохранённых артефактов, не повторная сборка. Полная холодная
сборка R01 заняла 47 минут: `make download` — 8:21, `make world compile` — 33:55,
feeds refresh/check — 2:46, source fetch/checkout — 1:22. На compile пришлось 19 926
cacheable calls и 2473 hits (12,41%).

### R02: изменение kernel config и ABI

R02 прошёл online preflight и новую изолированную SB сборку с сохранённым R01
recheck в качестве проверенной базы. Вариант добавляет `CONFIG_KERNEL_TASKSTATS=y`
в staged `SRC_EXTRA_CONFIG`; OpenWrt принял настройку и включил `CONFIG_TASKSTATS=y`,
`CONFIG_TASK_DELAY_ACCT=y` и `CONFIG_TASK_IO_ACCOUNTING=y` в kernel `.config.set`.
Kernel package hash изменился с R01 `b23f08a5de5474f621e152c2c4d8bd45` на R02
`399ad4a80ef3f70c574996e07200d8b4`. Строка module `vermagic` осталась
`6.12.112 SMP mod_unload aarch64`, поскольку upstream OpenWrt фиксирует
`KERNELRELEASE`; сравнивается проверенный package ABI hash, а не release string.

Сборка завершилась с кодом 0 за 2837 с; `make world compile` — 1963 с,
`make download` — 570 с, feeds refresh/check — 170 с, fetch/checkout — 96 с.
На compile зарегистрировано 19 929 cacheable calls и 2473 hits (12,40%). Строгий
firmware audit прошёл 18/18 проверок; APK база и manifest совпали (170/170),
61 модуль согласован с kernel package, rootfs содержит 1262 объекта. Итоговый
acceptance status и ABI postcondition — PASS:
`artifacts/acceptance/run-20261114-r02-taskstats/run.json`. Первый R02 вариант с
правкой generic kernel fragment сохранён как FAIL: он не изменил итоговый ABI.

Первичный live preflight всей матрицы сохранён в
`artifacts/acceptance/run-20261114-final-matrix-preflight/run.json`: R01–R03 и
R06–R11 индивидуально READY. Старый preflight R05
`artifacts/acceptance/run-20261114-r05-profile-fixture-preflight.json` фиксирует
состояние до закрепления feeds. Актуальный READY preflight R05:
`artifacts/acceptance/run-20261114-r05-locked-preflight.json`.
Исправленный R10 имеет READY preflight и проходит
сборку/аудит артефактов, но остаётся `UNVERIFIED` из-за отсутствующих vermagic
данных в 45 legacy-модулях.

## Offline итоговая приёмка

Отдельная приёмка штатного Bash Builder выполняется из Linux/WSL:

```bash
ROUTERFW_RUNTIME=docker scripts/acceptance.sh run representative --frontend sh
scripts/acceptance.sh matrix-report --frontend sh
```

Для каждой сборки staging сохраняет закреплённые входы и создаёт отдельный
Compose-проект. Команда и результат `_Builder.sh` записываются в отчёт, а
SH-ведомость учитывает только такие прогоны. Исторический отчёт прямого
запуска Compose хранится отдельно. R04 сохраняет проверку подписей и
закреплённый SHA256 пакета. Для прогона 3 декабря обновлены только commit
Fantastic и SHA256 индекса после сверки неизменившихся пакета и ключа.

Оборванный запуск можно продолжить с новым идентификатором, не перекомпилируя
сценарии, чьи логи и снимки уже доказывают успешный запуск `_Builder.sh`:

```bash
ROUTERFW_RUNTIME=docker scripts/acceptance.sh run representative --frontend sh \
  --run-id sh-representative-resume-20261203 --resume-from sh-representative-20261203
```

Для каждого повторно используемого сценария проверяются исходный progress,
уникальный Compose project в логе, exit code, профиль, target и snapshot SHA256;
после этого строгая validation и аудит образов запускаются заново. Остальные
сценарии собираются штатно через `_Builder.sh`. Неподтверждённый или неоднозначный
выход отклоняется и не засчитывается матрицей.

`scripts/acceptance.py matrix-report` сводит сохранённые отчёты без запуска сборок.
Он сверяет сценарий и pinned source/profile, build snapshot и target config,
SHA256 сохранённых байтов образов, строгую validation, firmware audit и rootfs tree.
Для каждого образа ведомость содержит SHA256 эффективного staged-профиля.
После смены профиля прежний результат учитывается как исторический только при
совпадении обеих контрольных сумм из `historical_profile_evidence`: исходного
профиля из preflight и эффективного профиля из snapshot. Если запуск сохранил
отдельный файл эффективного профиля, его байты также должны совпасть.
`current_profile_matrix` отдельно показывает покрытие текущих профилей.
Явные настройки prebuilt из окружения передаются в acceptance Compose, сохраняются
в отчёте запуска и сверяются со snapshot. В режиме `required` fallback не засчитывается.
Подготовка компонентов и проверка прошивки могут завершиться успешно, пока фактическое
использование компонентов остаётся `UNVERIFIED`. Поле `prebuilt_release_gate` отражает
эту границу отдельно от исторической ведомости. Новые `run.json` сохраняют commit routerFW,
признак изменённого дерева и SHA256 объявленных входов сборки и оценки. Смена этих входов
во время прогона закрывает результат с ошибкой.

Для полного `build.config` snapshot хранит `build_config_sha256`. Историческое поле
`config_sha256` по-прежнему относится к `config.buildinfo`. Acceptance проверяет сохранённую
подпись офлайн по собственному каталогу доверия. В Windows он может использовать GPG
и OpenSSL из Git for Windows, если они доступны.

В JSON и Markdown выводятся `historical_acceptance`, `current_source_acceptance`,
`current_imagebuilder_acceptance`, `current_representative_acceptance` и
`prebuilt_release_gate`. Source Builder gate охватывает R01/R02/R05; Image Builder
gate — остальные восемь сценариев. R10 может дать `PASS_WITH_LEGACY_WAIVER` только
после отдельной проверенной upstream-сверки; это исключение отражается в отчёте и
не превращает ABI в обычный PASS. `current_representative_acceptance` объединяет обе
точки входа и сохраняет ту же политику R10. При повторном аудите сохраняется
идентификатор исходного сборщика, а идентификатор текущего аудитора записывается отдельно.

`SRC_PREBUILT=off` означает, что routerFW не запускает автоматический prebuilt resolver.
Само по себе это не запрещает пользовательские настройки внешнего toolchain в OpenWrt.
Acceptance отмечает только отключённый resolver при snapshot, связанном хешем с полным
`build.config`; это не является доказательством холодной сборки компилятора из исходников.
Строгий cold-source benchmark требует отдельного контракта, чистых build/staging каталогов,
наблюдения фактических вызовов компилятора и сопоставимого начального состояния CCache.
Пока этот контракт не реализован и проверен на полных сборках, не следует заявлять
доказанное ускорение или source-built GCC/LLVM.

Для отдельной приёмки prebuilt используются свежие рабочие тома и те же исходные
ревизии для сравниваемых сборок. Исторический результат representative не заменяет
эти проверки.

| Сценарий | Критерий |
| --- | --- |
| P01, source-only | Штатная сборка проходит аудит. Резолвер не обращается к prebuilt-инфраструктуре. |
| P02, host tools | Происхождение OCI подтверждено и сборка использует готовые инструменты. |
| P03, LLVM | При действительной потребности в BPF сборка вызывает готовый Clang и не компилирует LLVM. |
| P04, GCC | При выключенном IB сборка вызывает внешний GCC и не компилирует GCC/Binutils. |
| P05, host tools + LLVM | Готовые компоненты используются, а Image Builder присутствует в экспорте. |
| P06, все компоненты | При выключенном IB подтверждён каждый компонент. |
| P07–P08, повреждение и сеть | Нарушение целостности отклоняется. В `auto` доступен штатный путь после успешного отката. |
| P09–P10, повтор и смена режима | Проверенный архив используется из кэша. Подготовленный рабочий том не принимается повторно без доказательства целостности. |
| P11, ImmortalWrt с hooks/patches | Пользовательские входы применяются на штатном пути сборки. |
Для R01/R05 первичный `FAIL` остаётся неизменным; их отдельный текущий recheck
может дать только `VERIFIED_RECHECK`. R10 без независимого ABI-доказательства
остаётся `UNVERIFIED`. Среди полных успешных комплектов доказательств агрегатор
предпочитает текущую ревизию профиля, затем самый поздний запуск. Если подходящего
комплекта нет, он показывает конкретные причины.

`scripts/acceptance.py plan` — только inventory, не приёмка; по умолчанию он
пишет в игнорируемый `artifacts/acceptance/coverage_plan.json` и явно выводит
`acceptance_verdict: not evaluated`. Для финального отчёта используется
`matrix-report`; динамические результаты хранятся под `artifacts/acceptance/`.

Матрица явно оставляет исключения: R05 SB all-on не включает Fantastic (он
проверен отдельно в R04), два неидентифицированных исторических ITB, RAX
multiprofile образ без rootfs, старые сборки без snapshot и предупреждение о
Fantastic URL в профиле R11. Они не повышаются до PASS по наличию старых файлов.

Финальный отчёт: 8 `PASS`, 3 `VERIFIED_RECHECK` (R01, R05, R10).
Полная матрица имеет статус `PASS_WITH_VERIFIED_RECHECKS`. Прежние статусы R10 выше относятся к первичному аудиту.

Независимая сверка R10 использовала официальный OpenWrt 19.07.10 Image Builder
для `ar71xx/tiny` и опубликованные SHA256 архива и `vmlinux.bin`.
У обоих образов все 45 модулей совпали по SHA256 с содержимым upstream IPK,
которые требуют точный ABI `4.14.275-1-4ef8e0e6aa9131bd383750a46edb4287`.
Распакованные ядра отличаются от опубликованного ядра только строкой командной
строки платы и консоли. Матрица применяет recheck только при совпадении SHA256
обоих образов и обоих слепков rootfs с закреплённым отчётом
`fixtures/r10-upstream-abi-evidence.json`. Первичный отчёт и проверка vermagic
сохраняют свой исходный результат.
Docker smoke `artifacts/acceptance/smoke-final-hardening-20261114` извлёк все
6 выбранных R06–R08 образов и распознал rootfs; статус отчёта остался
`UNVERIFIED`, так как использованные старые коллекции не содержат build snapshot.
Повторный smoke `smoke-final-hardening-20261114-postconditions` дал тот же
результат: 6/6 образов прошли извлечение/rootfs identity, но 3 сценария остались
`UNVERIFIED` из-за отсутствующих build snapshot. Hosted CI не проверялся: изменения
не опубликованы и отдельного SHA для CI нет.
SHA-пинованные текстовые фикстуры закреплены за LF в `.gitattributes`; APK исключены
из текстовой нормализации, регрессия проверяет хеши после checkout.
Архив доказательств без firmware-бинарников:
`artifacts/acceptance/acceptance-evidence-20261114.zip`.
# Приёмка Windows Builder

Из корня репозитория в Windows:

```powershell
tools/runtime/python313/python.exe -B scripts/acceptance.py run representative --frontend bat --run-id bat-representative
tools/runtime/python313/python.exe -B scripts/acceptance.py matrix-report --frontend bat
```

BAT запускает настоящий CLI `_Builder.bat` в подготовленном рабочем дереве
с отдельным Compose-проектом. Отчёт BAT сохраняется в
`artifacts/acceptance/final-matrix-bat.json` и учитывает только свидетельства BAT.
Прямые запуски Compose и SH остаются в отдельных отчётах.
R02 может ссылаться на отдельно завершённый R01, если текущая повторная проверка
постусловий, хеши и сохранённые байты образов, а также источник запуска совпадают.
Это позволяет не пересобирать R01 только ради одного отчёта; базовые данные BAT
и SH смешивать нельзя.

## Приёмка SH — 2026-12-04

Первоначальная сводка SH от 2026-12-04 содержала 10 PASS и
`VERIFIED_RECHECK` для R10. Актуальный статус приведён ниже.
R04 повторно собран через `_Builder.sh` в отдельном Compose-проекте приёмки;
прошли проверки архива Image Builder, подписанного индекса Fantastic, SHA256
пакета, установленного пакета, аудита прошивки и дерева rootfs. Отчёт:
`artifacts/acceptance/sh-r04-isolated-fixed-20261204/run.json`.

Компактный архив свидетельств SH — `artifacts/acceptance/sh-evidence-20261204.zip`.
В нём обновлённая матрица, отчёты R04 и данные rootfs без бинарников прошивки
и пакетов. После исправления изоляции лаунчеров локальный TestGate
`artifacts/testgate/20261204_141503` прошёл 58/58 проверок и для BAT, и для WSL;
Python-регрессии прошли 241 тест с пропусками, зависящими от платформы.

После каждого завершённого SH-сценария `run.json` и `progress.json` сохраняются
атомарно. При прерывании возобновление повторно использует только завершённые
сценарии с проверенными логом, snapshot и выходной коллекцией; активный сценарий
собирается заново. Повреждённые или не соответствующие схеме отчёты отклоняются.
При повторном прерывании ссылка остаётся привязана к исходному запуску, который
создал коллекцию. Перед повторным аудитом набор образов и SHA256 сверяются с
исходным `run.json`. Для Image Builder лог должен подтверждать проверку архива,
а URL и SHA256 из snapshot должны совпадать с lock сценария.

Для R04 оркестратор скачивает индекс Fantastic и APK с проверкой SHA256.
Image Builder получает эти файлы через отдельное монтирование только для чтения
и повторно проверяет хеши. APK использует локальную копию подписанного индекса
внешнего фида. После установки сборщик сравнивает хеш идентичности пакета из
базы rootfs со значением из этого индекса. Сводка требует строки
`[LOCKED APK INPUT]` в логе и установленную версию пакета в аудите rootfs.
Старые отчёты без этого доказательства не закрывают R04 при пересведении.
Новые сборки и аудит R04 прошли через оба лаунчера. Отчёты сохранены в
`artifacts/acceptance/bat-r04-final-20261204/run.json` и
`artifacts/acceptance/sh-r04-final-20261204/run.json`. Два последовательных
возобновления SH повторно прошли аудит той же исходной коллекции.

## Проверка сохранённых доказательств

При сведении SHA256 дерева rootfs вычисляется из записей заново, а источник
Source Builder берётся из build snapshot после сверки с lock и preflight.
Повторно использованный SH-результат сверяется с исходным логом, коллекцией
и набором образов из исходного отчёта. Для исторических R01 и R03 отсутствует
исходный `run.json`, но сохранённые первоначальные аудиты `FAIL` привязывают
SHA256 исходных образов к последующему успешному аудиту. Их итоговый статус
`VERIFIED_RECHECK`. Проверки R02 по базовому R01 продолжают действовать.

Текущее сведение BAT даёт 10 PASS и один `VERIFIED_RECHECK` (R10).
Сведение SH даёт 7 PASS, три `VERIFIED_RECHECK` (R01, R03 и R10)
и один `UNVERIFIED` (R05). Исходный отчёт SH R05 содержит ошибку запуска
аудита и не содержит SHA256 образа. Для закрытия нужен независимый
первоначальный SHA256 или отдельный SH-прогон R05 с полным аудитом.
