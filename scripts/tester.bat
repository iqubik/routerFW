@echo off
rem file: tester.bat v1.2
rem Автопроверка CLI _Builder.bat.
rem
rem Запуск без аргументов = все тесты.
rem --ci-native-only = все тесты, кроме Python Regression Suite (отдельный CI runner).
rem Запуск с аргументами = только тесты с указанными метками.
rem Метки, содержащие пробелы, необходимо заключать в кавычки.
rem Пример: tester.bat "Localization Keys" help
rem
rem Доступные метки:
rem --- CLI (Коды выхода 0) ---
rem help, -h, --help, state, s, ib help, src help, image help, source help,
rem --lang=EN help, --lang=RU help, -l EN help, -l RU help, HELP
rem
rem --- CLI (Коды выхода 1) ---
rem build (no id), build spaces, build 999999, build no_such,
rem edit 999999, edit spaces, unknown -> profile not found,
rem --state -> profile not found, --lang=XX help, --lang help, -l help,
rem positional 999999, BUILD no id
rem
rem --- Health Checks (Проверки здоровья) ---
rem Localization Keys
rem BOM Signature
rem Shell CALL Arguments
rem

setlocal enabledelayedexpansion
set "TEST_NATIVE_ONLY="
if /i "%~1"=="--ci-native-only" (
  if not "%~2"=="" (
    rem Режим CI нельзя совмещать с выбором отдельных меток.
    >&2 echo [FAIL] ROUTERFW_TEST_SHARD_ARGUMENTS
    exit /b 2
  )
  set "TEST_NATIVE_ONLY=1"
  shift /1
)
rem Защита наследуется инструментами и дочерними Python-тестами.
set "PYTHONDONTWRITEBYTECODE=1"
cd /d "%~dp0..\"
chcp 65001 >nul

set "BAT=_Builder.bat"
set "PASS=0"
set "FAIL=0"
rem Флаг оформления принадлежит текущему тестеру, не запущенным из тестов фикстурам.
set "TESTER_COMPACT=0"
if "!ROUTERFW_TEST_COMPACT!"=="1" set "TESTER_COMPACT=1"
set "ROUTERFW_TEST_COMPACT="
set "ROUTERFW_NO_CLS=1"
set "ROUTERFW_TEST_MODE=1"
call "%~dp0python_runtime.bat"
if not exist "%~dp0..\tmp" mkdir "%~dp0..\tmp" >nul 2>&1
set "TMP=%~dp0..\tmp"
set "TEMP=%~dp0..\tmp"
set "LOG=%~dp0..\tmp\tester_log_win.md"
if defined ROUTERFW_TEST_LOG set "LOG=%ROUTERFW_TEST_LOG%"
set "TASK_DIR="
for /L %%I in (1,1,10) do if not defined TASK_DIR (
  set "TASK_CANDIDATE=%TEMP%\routerfw-tester-bat-!RANDOM!-!RANDOM!"
  mkdir "!TASK_CANDIDATE!" >nul 2>&1 && set "TASK_DIR=!TASK_CANDIDATE!"
)
if not defined TASK_DIR (
  >&2 echo [FAIL] Could not create a temporary test directory.
  exit /b 1
)
set "TEMP_OUT=%TASK_DIR%\check.out"
rem Для тестов CLI не читаем и не мигрируем профили пользователя.
set "CLI_ROOT=!TASK_DIR!\cli"
for %%D in (profiles system\lang custom_files\fixture\etc\uci-defaults custom_packages\fixture src_packages\fixture custom_patches\fixture firmware_output\imagebuilder\fixture firmware_output\sourcebuilder\fixture) do (
    mkdir "!CLI_ROOT!\%%D" >nul 2>&1 || goto cli_setup_failed
)
copy /y "%~dp0..\%BAT%" "!CLI_ROOT!\%BAT%" >nul || goto cli_setup_failed
copy /y "%~dp0..\system\version.env" "!CLI_ROOT!\system\version.env" >nul || goto cli_setup_failed
for %%L in (ru en fa zh) do (
    copy /y "%~dp0..\system\lang\%%L.env" "!CLI_ROOT!\system\lang\%%L.env" >nul || goto cli_setup_failed
)
(
    echo PROFILE_NAME="fixture"
    echo TARGET_PROFILE="fixture"
    echo SRC_ARCH="mips_24kc"
    echo IMAGEBUILDER_URL="https://example.invalid/fixture.tar.zst"
    echo SRC_BRANCH="main"
) > "!CLI_ROOT!\profiles\fixture.conf" || goto cli_setup_failed
(
    echo #!/bin/sh
    echo exit 0
) > "!CLI_ROOT!\custom_files\fixture\etc\uci-defaults\99-permissions.sh" || goto cli_setup_failed

set "TESTER_JOBS=%ROUTERFW_TEST_JOBS%"
if not defined TESTER_JOBS set "TESTER_JOBS=%NUMBER_OF_PROCESSORS%"
if not defined TESTER_JOBS set "TESTER_JOBS=4"
for /f "delims=0123456789" %%A in ("%TESTER_JOBS%") do set "TESTER_JOBS=4"
if %TESTER_JOBS% LSS 1 set "TESTER_JOBS=1"
if %TESTER_JOBS% GTR 8 set "TESTER_JOBS=8"
set "TASK_COUNT=0"
set "TASK_ACTIVE=0"
set "TASK_SEQ=0"
set "TASK_WAIT_FAILED="
set "PARALLEL_PS="
set "PYTHON_PHASE_DIR="
set "PYTHON_PHASE_START_FAILED="
set "PYTHON_PHASE_CMD=$ErrorActionPreference='Stop'; $exe=$env:ROUTERFW_PYTHON_EXE; if(-not $exe -or -not (Test-Path -LiteralPath $exe)){throw 'ROUTERFW_TEST_PYTHON_INVALID'}; $env:ROUTERFW_TEST_COMPACT=$env:TESTER_COMPACT; & $exe -X utf8 -B tests/stream_test_output.py $env:LOG $exe -X utf8 -u -B tests/run_unittest.py; exit $LASTEXITCODE"

echo # tester.bat run %date% %time% > "%LOG%"
echo. >> "%LOG%"
echo Parallel jobs: %TESTER_JOBS% >> "%LOG%"

rem Не подставляем весь %%* в блок: метки могут содержать скобки и стрелку.
set "TEST_ARGS="
:collect_filters
if "%~1"=="" goto filters_ready
set "TEST_FILTER=%~1"
set TEST_ARGS=!TEST_ARGS! "!TEST_FILTER!"
shift
goto collect_filters
:filters_ready
if defined TEST_ARGS (
  set "TEE_LINE=Running filtered tests:!TEST_ARGS!"
  echo !TEE_LINE!
  echo.
)

set "TEE_LINE=" & call :tee
set "TEE_LINE=== routerFW Windows test suite ==="
call :tee
set "TEE_LINE=" & call :tee

rem На полном прогоне делим восемь слотов: шесть Python, два CLI/PS.
rem Отфильтрованные и CI native-only запуски сохраняют штатное поведение.
if "!TESTER_COMPACT!"=="1" if not defined TEST_ARGS if not defined TEST_NATIVE_ONLY if !TESTER_JOBS! GEQ 8 (
  call :start_python_phase
)
rem --- Ожидание: exit 0 ---
call :run 0 "help" help
call :run 0 "-h" -h
call :run 0 "--help" --help
call :run 0 "state" state
call :run 0 "s" s
call :run 0 "ib help" ib help
call :run 0 "src help" src help
call :run 0 "image help" image help
call :run 0 "source help" source help
call :run 0 "--lang=EN help" --lang=EN help
call :run 0 "--lang=RU help" --lang=RU help
call :run 0 "-l EN help" -l EN help
call :run 0 "-l RU help" -l RU help
call :run 0 "--runtime=auto help" --runtime=auto help
call :run 0 "--runtime=docker help" --runtime=docker help
call :run 0 "--runtime=podman help" --runtime=podman help

rem --- Ожидание: exit 1 ---
call :run 1 "build (no id)" build
call :run 1 "build spaces" build "   "
call :run 1 "build 999999" build 999999
call :run 1 "build no_such" build no_such_profile_xyz
call :run 1 "edit 999999" edit 999999
call :run 1 "edit spaces" edit "   "
call :run 1 "unknown -> profile not found" unknown_cmd_xyz
call :run 1 "--state -> profile not found" --state
call :run 1 "--lang=XX help" --lang=XX help
call :run 1 "--lang help" --lang help
call :run 1 "-l help" -l help
call :run 1 "--runtime=bad help" --runtime=bad help
call :run 1 "--runtime help" --runtime help
call :run 1 "-r help" -r help
call :run 1 "positional 999999" 999999
call :run 1 "build path traversal" build ..\evil
call :run 1 "src menuconfig no id" src menuconfig
call :run 1 "ib menuconfig 1" ib menuconfig 1

rem --- Регистр ---
call :run 0 "HELP" HELP
call :run 1 "BUILD no id" BUILD
call :run_env 0 "build forced 0" 0
call :run_env 1 "build forced 1" 1
call :run_env 42 "build forced 42" 42
call :run_env 0 "build-all forced 0" 0 build-all
call :run_env 1 "build-all forced 1" 1 build-all

rem ========== НЕ ТЕСТИРУЕМ (раскомментировать для полного прогона) ==========
rem --- реальные сборки: долгие процессы, проверять вручную; N = существующий профиль ---
rem call :run 0 "build N" build 1
rem call :run 0 "b N" b 1
rem call :run 0 "build name" build myprofile
rem call :run 0 "build-all" build-all
rem call :run 0 "all" all
rem call :run 0 "a" a
rem call :run 0 "ib build N" ib build 1
rem call :run 0 "src build N" src build 1
rem call :run 0 "positional N" 1
rem --- menuconfig: требует id, в SOURCE открывает mc; в IB даёт SOURCE only ---
rem call :run 1 "menuconfig (no id)" menuconfig
rem call :run 1 "menuconfig 999999" menuconfig 999999
rem call :run 1 "ib menuconfig 1 (SOURCE only)" ib menuconfig 1
rem --- import: то же; wizard и clean — интерактивны или меняют систему ---
rem call :run 1 "import (no id)" import
rem call :run 1 "ib import 1 (SOURCE only)" ib import 1
rem --- wizard / profile wizard (запуск create_profile) ---
rem call :run 0 "wizard" wizard
rem call :run 0 "w" w
rem --- clean: очистка меняет кэши/контейнеры; global prune отключён ---
rem call :run 1 "clean 0 1" clean 0 1
rem call :run 1 "clean 7 1 (IMAGE)" clean 7 1
rem call :run 1 "clean 09 1" clean 09 1
rem call :run 1 "clean 4 1 (IMAGE, 4 only SOURCE)" clean 4 1
rem clean без аргументов → интерактивное меню (не проверяем автоматически)
rem clean 9 → global prune disabled (not executed)
rem clean 1 N, clean 2 N ... → реальная очистка (не проверяем)

rem --- Project Health Checks ---
call :wait_all
set "TEE_LINE=" & call :tee
set "TEE_LINE=== Project Health Checks ==="
call :tee
set "TEE_LINE=" & call :tee

rem ВНИМАНИЕ: Ниже исправленные регулярки (одна ^ вместо двух ^^) и полные имена команд PS
call :run_ps 0 "Localization Keys" "$ProgressPreference='SilentlyContinue'; if ( (Compare-Object (gc system/lang/ru.env | Where-Object { $_ -match '^(L_|H_)' } | ForEach-Object { if ($_ -match '^([^=]+)=') { $Matches[1] } }) (gc system/lang/en.env | Where-Object { $_ -match '^(L_|H_)' } | ForEach-Object { if ($_ -match '^([^=]+)=') { $Matches[1] } })).Length -eq 0) { exit 0 } else { exit 1 }"
call :run_ps 0 "BOM Signature" "$BOM_EXPECTED = @('system/create_profile.ps1', 'system/import_ipk.ps1', 'system/apk_scanner.ps1', 'system/lang/helper.ps1'); $NO_BOM_EXPECTED = @('_Builder.sh', 'system/lang/ru.env', 'README.md'); $errors = 0; function Test-BOM($path) { $bytes = gc $path -Enc Byte -Total 3; return ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF); }; foreach ($f in $BOM_EXPECTED) { if (-not (Test-BOM $f)) { Write-Error ('BOM missing in ' + $f); $errors++; } }; foreach ($f in $NO_BOM_EXPECTED) { if (Test-BOM $f) { Write-Error ('Unexpected BOM in ' + $f); $errors++; } }; exit $errors"
rem Встроенный Python игнорирует PYTHONUTF8; ключ -X наследуют и процессы пула.
if not defined PYTHON_PHASE_DIR (
  call :run_ps 0 "Python Regression Suite" "%PYTHON_PHASE_CMD%" live
)
rem Real CALL sites and routing, with container execution replaced by the compose capture hook.
call :run_ps 0 "Shell CALL Arguments" "$ErrorActionPreference='Stop'; $repo=(Get-Location).Path; $q=[char]34; $builder=[IO.File]::ReadAllText((Join-Path $repo '_Builder.bat')); $routing=[regex]::Match($builder,'(?ms)^:RUN_COMPOSE\r?\n.*?(?=^:SET_COMPOSE_FILE_ARGS\r?$)').Value; if(-not $routing){throw 'Compose routing not found'}; $cases=@(); foreach($file in (git ls-files -- '*.bat')){if($file -like '_unpacker*'){continue}; $batFile=Join-Path $repo $file; if(-not [IO.File]::Exists($batFile)){continue}; $n=0; foreach($line in [IO.File]::ReadAllLines($batFile)){$n++; if($line -match '(?i)^\s*(rem\b|::)'){continue}; if($line -match '(?i)\bcall\s+:RUN_COMPOSE\b.*?/bin/(?:bash|sh)\s+-c\s+\x22(.*)\x22\s*$'){$cases+=@{Site=$file+':'+$n; Line=$line; Shell=$Matches[1]}}}}; if(-not $cases.Count){throw 'No inline shell CALL sites found'}; $root=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()); $tmp=Join-Path $root ('routerfw-shell-test-'+[guid]::NewGuid().ToString('N')); [void](New-Item -ItemType Directory -Path $tmp); try{$count=0; foreach($case in $cases){foreach($runtime in @('docker','podman')){foreach($plugin in @('0','1')){$log=Join-Path $tmp 'compose.log'; $script=Join-Path $tmp 'test.bat'; Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue; $vars=@('PROFILE_ID=sample','PROJ_NAME=srcbuild_sample','SERVICE_NAME=builder-src-openwrt','COMPOSE_BASE_FILE=system/docker-compose-src.yaml',('CONTAINER_EXE='+$runtime),('COMPOSE_EXE='+$runtime+'-compose'),('COMPOSE_IS_PLUGIN='+$plugin),('ROUTERFW_TEST_COMPOSE_LOG='+$log)); $prefix=@('@echo off','setlocal EnableDelayedExpansion')+@($vars | ForEach-Object {'set '+$q+$_+$q}); $body=($prefix+@($case.Line,'exit /b',$routing)) -join [Environment]::NewLine; [IO.File]::WriteAllText($script,$body,[Text.UTF8Encoding]::new($false)); & $env:ComSpec /d /c ($q+$script+$q); if($LASTEXITCODE -ne 0){throw ('CALL failed: '+$case.Site)}; $actual=[IO.File]::ReadAllText($log).TrimEnd([char]13,[char]10); if($actual -notmatch '/bin/(?:bash|sh) -c \x22(.*)\x22$'){throw ('Shell command lost: '+$case.Site)}; $actualShell=$Matches[1]; $expected=$case.Shell -replace '\x25+',[string][char]37; if($actualShell -cne $expected){throw ('Shell command corrupted: '+$case.Site+' ('+$runtime+', plugin='+$plugin+')'+[Environment]::NewLine+'Expected: '+$expected+[Environment]::NewLine+'Actual: '+$actualShell)}; $count++}}}; Write-Host ('Shell CALL arguments: '+$count+' checks passed across '+$cases.Count+' call sites.')}finally{if(-not ([IO.Path]::GetFullPath($tmp)).StartsWith($root,[StringComparison]::OrdinalIgnoreCase)){throw 'Test cleanup path escaped the temporary directory'}; Remove-Item -LiteralPath $tmp -Recurse -Force}"
call :run_ps 0 "Version Sync" "$ver=((Get-Content system/version.env | Where-Object { $_ -match '^ROUTERFW_VERSION=' }) -replace '^ROUTERFW_VERSION=','').Trim(); $checks = @((Select-String -Path _Builder.sh -SimpleMatch ('VER_NUM=' + [char]34 + $ver + [char]34)), (Select-String -Path _Builder.bat -SimpleMatch ('set ' + [char]34 + 'VER_NUM=' + $ver + [char]34)), (Select-String -Path README.md -SimpleMatch ('v' + $ver + '+')), (Select-String -Path README.en.md -SimpleMatch ('v' + $ver + '+')), (Select-String -Path docs\\ARCHITECTURE_en.md -SimpleMatch ('Version: ' + $ver + '.')), (Select-String -Path docs\\ARCHITECTURE_ru.md -SimpleMatch ('Версия: ' + $ver + '.'))); if(($checks | Where-Object { $_ }).Count -eq 6){exit 0}else{exit 1}"
call :run_ps 0 "No Global Docker Prune" "$paths = @('_Builder.sh','_Builder.bat','scripts/tester.sh','scripts/tester.bat') + (Get-ChildItem system -Filter *.sh | ForEach-Object FullName) + (Get-ChildItem system -Filter *.ps1 | ForEach-Object FullName); $pattern = ('(docker(\.exe)?|podman) (network|volume|system) pr' + 'une|run_container .* (network|volume|system) pr' + 'une|\$C_EXE .*system pr' + 'une|%%CONTAINER_EXE%% system pr' + 'une'); $matches = Select-String -Path $paths -Pattern $pattern; if($matches){$matches | ForEach-Object { $_.Path + ': ' + $_.Line }; exit 1} else {exit 0}"
rem Долгие независимые проверки работают в личных фикстурах или только читают проект.
rem Если Python запущен раньше, оставляем отдельный бюджет для штатных проверок.
set "PARALLEL_PS=1"
call :run_ps 0 "Source Builder Post-Build Discovery" "& powershell -NoProfile -ExecutionPolicy Bypass -File tests/test_source_post_build_bat.ps1; exit $LASTEXITCODE"
call :run_ps 0 "Runtime Env Override" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $out = cmd /v:on /c 'set ROUTERFW_RUNTIME=podman&& call _Builder.bat help' 2>&1; if(($out -join [Environment]::NewLine) -match 'podman \(TEST MODE\)'){exit 0}else{exit 1}"
call :run_ps 0 "Worktree Diff Default Yes" "$ErrorActionPreference='Stop'; $exe=$env:ROUTERFW_PYTHON_EXE; if(-not $exe -or -not (Test-Path -LiteralPath $exe)){[Console]::Error.WriteLine('ROUTERFW_TEST_PYTHON_INVALID'); exit 1}; & $exe -X utf8 -B -m unittest discover -s tests -p test_worktree_tree.py -k DiffOverwritePromptTests; exit $LASTEXITCODE"
call :run_ps 0 "Runtime Explicit Failure" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $tmp = Join-Path $env:TEMP ('routerfw-test-' + [guid]::NewGuid()); New-Item -ItemType Directory -Path $tmp | Out-Null; try { @('@echo off','exit /b 1') | Set-Content -LiteralPath (Join-Path $tmp 'docker.cmd') -Encoding Ascii; $cmd = 'set ROUTERFW_TEST_MODE=&& set PATH=' + $tmp + ';%PATH%&& call _Builder.bat --runtime=docker help >nul 2>&1'; cmd /v:on /c $cmd; if($LASTEXITCODE -eq 1){exit 0}else{exit 1} } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }"
call :run_ps 0 "Compose Wrapper Docker" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $log = Join-Path $env:TEMP ('routerfw-compose-' + [guid]::NewGuid() + '.log'); try { $cmd = 'set ROUTERFW_TEST_MODE=1&& set ROUTERFW_NO_CLS=1&& set ROUTERFW_TEST_COMPOSE_BASE=system/docker-compose.yaml&& set ROUTERFW_TEST_COMPOSE_ARGS=-p audit up builder-openwrt&& set ROUTERFW_TEST_COMPOSE_LOG=' + $log + '&& call _Builder.bat help >nul 2>&1'; cmd /v:on /c $cmd; if($LASTEXITCODE -ne 0){exit 1}; $line = Get-Content -LiteralPath $log -ErrorAction Stop | Select-Object -First 1; if(($line -match '^docker compose -f system/docker-compose\.yaml -p audit up builder-openwrt$') -and ($line -notmatch 'docker-compose\.yaml .*docker-compose\.yaml')){exit 0}else{exit 1} } finally { Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue }"
call :run_ps 0 "Compose Wrapper Podman" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $log = Join-Path $env:TEMP ('routerfw-compose-' + [guid]::NewGuid() + '.log'); try { $cmd = 'set ROUTERFW_TEST_MODE=1&& set ROUTERFW_NO_CLS=1&& set ROUTERFW_RUNTIME=podman&& set ROUTERFW_TEST_COMPOSE_BASE=system/docker-compose.yaml&& set ROUTERFW_TEST_COMPOSE_ARGS=-p audit up builder-openwrt&& set ROUTERFW_TEST_COMPOSE_LOG=' + $log + '&& call _Builder.bat help >nul 2>&1'; cmd /v:on /c $cmd; if($LASTEXITCODE -ne 0){exit 1}; $line = Get-Content -LiteralPath $log -ErrorAction Stop | Select-Object -First 1; if(($line -match '^podman-compose -f system/docker-compose\.yaml -f system/podman-compose\.yaml -p audit up builder-openwrt$') -and ($line -notmatch 'docker-compose\.yaml .*docker-compose\.yaml')){exit 0}else{exit 1} } finally { Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue }"
call :run_ps 0 "Compose Wrapper Docker Standalone" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $log = Join-Path $env:TEMP ('routerfw-compose-' + [guid]::NewGuid() + '.log'); try { $cmd = 'set ROUTERFW_TEST_MODE=1&& set ROUTERFW_NO_CLS=1&& set ROUTERFW_TEST_COMPOSE_PROVIDER=standalone&& set ROUTERFW_TEST_COMPOSE_BASE=system/docker-compose.yaml&& set ROUTERFW_TEST_COMPOSE_ARGS=-p audit up builder-openwrt&& set ROUTERFW_TEST_COMPOSE_LOG=' + $log + '&& call _Builder.bat help >nul 2>&1'; cmd /v:on /c $cmd; if($LASTEXITCODE -ne 0){exit 1}; $line = Get-Content -LiteralPath $log -ErrorAction Stop | Select-Object -First 1; if($line -match '^docker-compose -f system/docker-compose\.yaml -p audit up builder-openwrt$'){exit 0}else{exit 1} } finally { Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue }"
call :run_ps 0 "Compose Wrapper Podman Standalone" "$ErrorActionPreference='Stop'; Set-Location -LiteralPath $env:CLI_ROOT; $log = Join-Path $env:TEMP ('routerfw-compose-' + [guid]::NewGuid() + '.log'); try { $cmd = 'set ROUTERFW_TEST_MODE=1&& set ROUTERFW_NO_CLS=1&& set ROUTERFW_RUNTIME=podman&& set ROUTERFW_TEST_COMPOSE_PROVIDER=standalone&& set ROUTERFW_TEST_COMPOSE_BASE=system/docker-compose.yaml&& set ROUTERFW_TEST_COMPOSE_ARGS=-p audit up builder-openwrt&& set ROUTERFW_TEST_COMPOSE_LOG=' + $log + '&& call _Builder.bat help >nul 2>&1'; cmd /v:on /c $cmd; if($LASTEXITCODE -ne 0){exit 1}; $line = Get-Content -LiteralPath $log -ErrorAction Stop | Select-Object -First 1; if($line -match '^podman-compose -f system/docker-compose\.yaml -f system/podman-compose\.yaml -p audit up builder-openwrt$'){exit 0}else{exit 1} } finally { Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue }"
set "PARALLEL_PS="
call :run_ps 0 "Build Window Title" "$text = Get-Content -LiteralPath '_Builder.bat' -Raw; if($text -match 'title RouterFW Builder v\x25VER_NUM\x25' -and $text -match 'set \x22CHILD_WINDOW_TITLE=\x25WINDOW_TITLE\x25\x22' -and $text -match 'if defined CHILD_WINDOW_TITLE title \x21CHILD_WINDOW_TITLE\x21'){exit 0}else{exit 1}"
call :run_ps 0 "Worktree Diff Helper Diagnostics" "$ErrorActionPreference='Stop'; $t=Get-Content -LiteralPath 'scripts/capture_worktree_diff.bat' -Raw; if($t -notmatch 'Write-Host .*?-ForegroundColor Green'){throw 'Green artifact path output missing'}; if($t -notmatch 'Get-Content -LiteralPath .*?diff-check\.txt.*?-TotalCount 10'){throw 'Whitespace diagnostics preview missing'}; if($t -notmatch 'CHECK_COMMAND_ERROR'){throw 'Git command errors must remain visible'}; exit 0"
call :run_ps 0 "Worktree Diff Helper ZIP Extension" "$ErrorActionPreference='Stop'; $helper=Get-Content -LiteralPath 'scripts/capture_worktree_diff.bat' -Raw; foreach($eol in @([string][char]10,([string][char]13+[char]10))){$fixture=($helper -replace '\r?\n',$eol); $m=[regex]::Match($fixture,'(?im)^\s*set \x22TEMP_ARCHIVE=(?<path>[^\x22\r\n]+)\x22\r?$'); if(-not $m.Success){exit 1}; if([IO.Path]::GetExtension($m.Groups['path'].Value) -ne '.zip'){exit 1}}; if($helper -notmatch '(?im)publish_worktree_diff\.ps1.*?-Temporary\s+\x22\x25TEMP_ARCHIVE\x25\x22'){exit 1}; if(-not(Test-Path -LiteralPath 'scripts/publish_worktree_diff.ps1')){exit 1}; exit 0"
call :wait_all
if defined PYTHON_PHASE_DIR (
  if not defined TASK_WAIT_FAILED > "!PYTHON_PHASE_DIR!\native.done" echo done
  call :finish_python_phase
)
set "TEE_LINE=" & call :tee
if exist "%TASK_DIR%\timings" (
  set "TEE_LINE=Slowest checks (up to 5):" & call :tee
  for /f "usebackq delims=" %%T in (`powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path $env:TASK_DIR 'timings') | Sort-Object { [long]($_ -split ' ',2)[0] } -Descending | Select-Object -First 5"`) do (
    set "TEE_LINE=[TOP] %%T" & call :tee
  )
  set "TEE_LINE=" & call :tee
)
if "!PASS!,!FAIL!"=="0,0" set "FAIL=1"
set "TESTER_LANG="
for %%E in (SYS_LANG ROUTERFW_LANG LC_ALL LC_MESSAGES LANG) do if not defined TESTER_LANG (
  for /f "tokens=1 delims=_-.@" %%A in ("!%%E!") do (
    for %%L in (ru en fa zh) do if /i "%%A"=="%%L" set "TESTER_LANG=%%L"
  )
)
if not defined TESTER_LANG set "TESTER_LANG=ru"
set "TESTER_COUNTS={passed} / {failed}"
if exist "system\lang\cli.!TESTER_LANG!.env" (
  for /f "usebackq tokens=1,* delims== eol=#" %%K in ("system\lang\cli.!TESTER_LANG!.env") do (
    if "%%K"=="gate_counts" set "TESTER_COUNTS=%%L"
  )
)
set "TESTER_COUNTS=!TESTER_COUNTS:{passed}=%PASS%!"
set "TESTER_COUNTS=!TESTER_COUNTS:{failed}=%FAIL%!"
set "TEE_LINE==== !TESTER_COUNTS! ==="
call :tee
set "TEE_LINE=[ROUTERFW_TEST_SUMMARY v1] pass=!PASS! fail=!FAIL!"
call :tee
set "TEE_LINE=" & call :tee
rem После таймаута воркеры ещё могут писать в этот каталог. Не удаляем их следы.
if not defined TASK_WAIT_FAILED if exist "%TASK_DIR%" rd /s /q "%TASK_DIR%" >nul 2>&1
if not "%FAIL%"=="0" exit /b 1
exit /b 0

:run
set "EXPECT=%~1"
set "LABEL=%~2"
if defined TEST_ARGS (
  set "SHOULD_RUN=0"
  set "LABEL_NO_QUOTES=!LABEL:"=!"
  for %%T in (!TEST_ARGS!) do (
    set "CLEAN_T=%%~T"
    if /i "!CLEAN_T!"=="!LABEL_NO_QUOTES!" set "SHOULD_RUN=1"
  )
  if "!SHOULD_RUN!"=="0" exit /b 0
)
rem Сохраняем кавычки на обоих этапах: edit "   " проверяет пробелы, а не запуск без ID.
call :enqueue_run "%EXPECT%" "%LABEL%" %3 %4 %5 %6 %7 %8 %9
exit /b 0

:start_python_phase
set "PYTHON_PHASE_DIR=%TASK_DIR%\python"
mkdir "!PYTHON_PHASE_DIR!" >nul 2>&1
if errorlevel 1 (
  set "PYTHON_PHASE_DIR="
  exit /b 0
)
set "PYTHON_PHASE_JOBS=!TESTER_JOBS!"
set "PYTHON_WORKER_HEADER=@echo off"
set "PYTHON_WORKER_STATUS=echo"
set "PYTHON_WORKER_DONE=echo done"
(
  echo !PYTHON_WORKER_HEADER!
  echo setlocal DisableDelayedExpansion
  echo set "LOG=!PYTHON_PHASE_DIR!\full.log"
  echo set "ROUTERFW_TEST_JOBS=!PYTHON_PHASE_JOBS!"
  echo set "ROUTERFW_TEST_NATIVE_DONE=!PYTHON_PHASE_DIR!\native.done"
  echo set "PHASE_START=%%TIME%%"
  echo powershell -NoProfile -Command "%%PYTHON_PHASE_CMD%%" ^<nul ^> "!PYTHON_PHASE_DIR!\1.out" 2^>^&1
  echo set "PHASE_RC=%%ERRORLEVEL%%"
  echo ^> "!PYTHON_PHASE_DIR!\1.rc" !PYTHON_WORKER_STATUS! %%PHASE_RC%%;%%PHASE_START%%;%%TIME%%
  echo ^> "!PYTHON_PHASE_DIR!\1.done" !PYTHON_WORKER_DONE!
) > "!PYTHON_PHASE_DIR!\run.cmd"
powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0..\tests\start_batch_phase.ps1" -TaskDir "!PYTHON_PHASE_DIR!" >"!PYTHON_PHASE_DIR!\launch.out" 2>&1
if errorlevel 1 set "PYTHON_PHASE_START_FAILED=1"
set "TESTER_JOBS=2"
set "LABEL=Python Regression Suite"
echo --- Check: !LABEL! ---
exit /b 0

:finish_python_phase
set "LABEL=Python Regression Suite"
>> "!LOG!" echo --- Check: !LABEL! ---
set "GOT=1"
set "TEST_STARTED=!TIME!"
set "TEST_FINISHED=!TEST_STARTED!"
rem Если воркер застрял, отдельный интервал ожидания конечен; его лог не удаляем.
if defined PYTHON_PHASE_START_FAILED (
  type "!PYTHON_PHASE_DIR!\launch.out" >"!TEMP_OUT!"
  cmd /d /c exit 1
) else (
  powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0..\tests\wait_batch_jobs.ps1" -TaskDir "!PYTHON_PHASE_DIR!" -First 1 -Count 1 -TimeoutMs 240000 -StopOwnedPhaseOnTimeout >"!TEMP_OUT!" 2>&1
)
if errorlevel 1 (
  set "TASK_WAIT_FAILED=1"
  set "TEE_LINE=[FAIL] !LABEL!: !PYTHON_PHASE_DIR!" & call :tee
  type "!TEMP_OUT!"
  type "!TEMP_OUT!" >> "!LOG!"
) else (
  if exist "!PYTHON_PHASE_DIR!\1.rc" if exist "!PYTHON_PHASE_DIR!\full.log" if exist "!PYTHON_PHASE_DIR!\1.out" (
    for /f "usebackq tokens=1-3 delims=;" %%A in ("!PYTHON_PHASE_DIR!\1.rc") do (
      set "GOT=%%A"
      set "TEST_STARTED=%%B"
      set "TEST_FINISHED=%%C"
    )
  )
)
if exist "!PYTHON_PHASE_DIR!\1.out" type "!PYTHON_PHASE_DIR!\1.out"
set "PYTHON_PHASE_BYTES=0"
if exist "!PYTHON_PHASE_DIR!\full.log" for %%F in ("!PYTHON_PHASE_DIR!\full.log") do set "PYTHON_PHASE_BYTES=%%~zF"
if not "!PYTHON_PHASE_BYTES!"=="0" (
  type "!PYTHON_PHASE_DIR!\full.log" >> "!LOG!"
) else if exist "!PYTHON_PHASE_DIR!\1.out" (
  type "!PYTHON_PHASE_DIR!\1.out" >> "!LOG!"
)
if "!GOT!"=="0" (
  set "TEE_LINE=[OK] !LABEL!" & call :tee
  set /a PASS+=1
) else (
  set "TEE_LINE=[FAIL] !LABEL! ^(expected exit 0, got !GOT!^)" & call :tee
  set /a FAIL+=1
)
call :report_time "!TEST_STARTED!" "!TEST_FINISHED!"
exit /b 0

:run_ps
if defined TEST_NATIVE_ONLY if /i "%~2"=="Python Regression Suite" exit /b 0
if not defined PARALLEL_PS call :wait_all
set "EXPECT=%~1"
set "LABEL=%~2"
if defined TEST_ARGS (
  set "SHOULD_RUN=0"
  set "LABEL_NO_QUOTES=!LABEL:"=!"
  for %%T in (!TEST_ARGS!) do (
    set "CLEAN_T=%%~T"
    if /i "!CLEAN_T!"=="!LABEL_NO_QUOTES!" set "SHOULD_RUN=1"
  )
  if "!SHOULD_RUN!"=="0" exit /b 0
)
if defined PARALLEL_PS if %TESTER_JOBS% GTR 1 (
  rem Текст команды наследуется через окружение. В .cmd не переписываем её заново:
  rem повторный разбор мог бы раскрыть проценты или потерять спецсимволы.
  call :new_task "%~1" "%~2" Check
  set "PS_TASK_CMD=%~3"
  set "PS_WORKER_HEADER=@echo off"
  set "PS_WORKER_SCOPE=setlocal DisableDelayedExpansion"
  set "PS_WORKER_DONE=echo done"
  (
    echo !PS_WORKER_HEADER!
    echo !PS_WORKER_SCOPE!
    echo cd /d "%~dp0..\"
    echo set "TEST_STARTED=%%TIME%%"
    echo powershell -NoProfile -Command "%%PS_TASK_CMD%%" ^> "!OUT_FILE!" 2^>^&1 ^<nul
    echo set "GOT=%%ERRORLEVEL%%"
    echo ^> "!RC_FILE!" echo %%GOT%%;%%TEST_STARTED%%;%%TIME%%
    echo ^> "!DONE_FILE!" !PS_WORKER_DONE!
  ) > "!TASK_SCRIPT!"
  start "" /b "%ComSpec%" /d /c ""!TASK_SCRIPT!""
  set "PS_TASK_CMD="
  exit /b 0
)
set "TEE_LINE=" & call :tee
set "TEE_LINE=--- Check: !LABEL! ---" & call :tee
set "TEST_STARTED=!TIME!"
if /i "%~4"=="live" (
  rem Длинный Python-набор пишет прогресс сразу в терминал и файл; код выхода не меняется.
  powershell -NoProfile -Command "%~3"
  set "GOT=!errorlevel!"
  set "TEST_FINISHED=!TIME!"
) else (
  powershell -NoProfile -Command "%~3" > "%TEMP_OUT%" 2>&1
  set "GOT=!errorlevel!"
  set "TEST_FINISHED=!TIME!"
  rem Полный вывод сохраняем всегда; в компактном режиме показываем только сбой.
  if not "!TESTER_COMPACT!"=="1" (type "%TEMP_OUT%") else if not "!EXPECT!"=="!GOT!" type "%TEMP_OUT%"
  type "%TEMP_OUT%" >> "%LOG%"
)
set "TEE_LINE=" & call :tee
if "!EXPECT!"=="!GOT!" (
  set "TEE_LINE=[OK] !LABEL!" & call :tee
  set /a PASS+=1
) else (
  set "LABEL_ECHO=!LABEL:>=^>!"
  set "LABEL_ECHO=!LABEL_ECHO:<=^<!"
  set "TEE_LINE=[FAIL] !LABEL_ECHO! ^(expected exit !EXPECT!, got !GOT!^)" & call :tee
  set /a FAIL+=1
)
call :report_time "!TEST_STARTED!" "!TEST_FINISHED!"
exit /b 0

:run_env
set "EXPECT=%~1"
set "LABEL=%~2"
set "FORCED_STATUS=%~3"
set "RUN_CMD=%~4"
if not defined RUN_CMD set "RUN_CMD=build 1"
if defined TEST_ARGS (
  set "SHOULD_RUN=0"
  set "LABEL_NO_QUOTES=!LABEL:"=!"
  for %%T in (!TEST_ARGS!) do (
    set "CLEAN_T=%%~T"
    if /i "!CLEAN_T!"=="!LABEL_NO_QUOTES!" set "SHOULD_RUN=1"
  )
  if "!SHOULD_RUN!"=="0" exit /b 0
)
call :enqueue_env "%EXPECT%" "%LABEL%" "%FORCED_STATUS%" "!RUN_CMD!"
exit /b 0

:tee
if "!TEE_LINE!"=="" (echo. & echo. >> "%LOG%") else (echo !TEE_LINE! & echo !TEE_LINE! >> "%LOG%")
exit /b 0

:report_time
rem CMD clock uses centiseconds. Account for a test crossing midnight.
set "CLOCK_START=%~1"
set "CLOCK_END=%~2"
set "CLOCK_START=!CLOCK_START: =0!"
set "CLOCK_END=!CLOCK_END: =0!"
for /f "tokens=1-4 delims=:., " %%A in ("!CLOCK_START!") do set /a "TEST_MS=-((1%%A-100)*3600000 + (1%%B-100)*60000 + (1%%C-100)*1000 + (1%%D-100)*10)"
for /f "tokens=1-4 delims=:., " %%A in ("!CLOCK_END!") do set /a "TEST_MS+=(1%%A-100)*3600000 + (1%%B-100)*60000 + (1%%C-100)*1000 + (1%%D-100)*10"
if !TEST_MS! LSS 0 set /a TEST_MS+=86400000
set "TEE_LINE=[TIME] !TEST_MS! ms | !LABEL!" & call :tee
>> "%TASK_DIR%\timings" echo !TEST_MS! ms ^| !LABEL!
exit /b 0

:new_task
if !TASK_ACTIVE! GEQ %TESTER_JOBS% call :wait_all
set /a TASK_COUNT+=1
set /a TASK_SEQ+=1
set /a TASK_ACTIVE+=1
set "TASK_EXPECT[!TASK_COUNT!]=%~1"
set "TASK_LABEL[!TASK_COUNT!]=%~2"
set "TASK_KIND[!TASK_COUNT!]=%~3"
set "OUT_FILE=%TASK_DIR%\!TASK_SEQ!.out"
set "RC_FILE=%TASK_DIR%\!TASK_SEQ!.rc"
set "DONE_FILE=%TASK_DIR%\!TASK_SEQ!.done"
set "TASK_SCRIPT=%TASK_DIR%\!TASK_SEQ!.cmd"
set "TASK_OUT[!TASK_COUNT!]=!OUT_FILE!"
set "TASK_RC[!TASK_COUNT!]=!RC_FILE!"
set "TASK_DONE[!TASK_COUNT!]=!DONE_FILE!"
exit /b 0

:enqueue_run
call :new_task "%~1" "%~2" Test
(
  echo @echo off
  echo setlocal
  echo cd /d "!CLI_ROOT!" ^|^| exit /b 99
  echo set "ROUTERFW_NO_CLS=1"
  echo set "ROUTERFW_TEST_MODE=1"
  rem CLI tests must never inherit the console stdin: an accidental prompt would deadlock testgate.
  echo set "TEST_STARTED=%%TIME%%"
  echo call "%BAT%" %3 %4 %5 %6 %7 %8 %9 ^<nul ^> "!OUT_FILE!" 2^>^&1
  echo set "GOT=%%ERRORLEVEL%%"
  echo ^> "!RC_FILE!" echo %%GOT%%;%%TEST_STARTED%%;%%TIME%%
  echo ^> "!DONE_FILE!" echo done
) > "!TASK_SCRIPT!"
start "" /b "%ComSpec%" /c ""!TASK_SCRIPT!""
exit /b 0

:enqueue_env
call :new_task "%~1" "%~2" Test
(
  echo @echo off
  echo setlocal
  echo cd /d "!CLI_ROOT!" ^|^| exit /b 99
  echo set "ROUTERFW_NO_CLS=1"
  echo set "ROUTERFW_TEST_MODE=1"
  echo set "ROUTERFW_TEST_BUILD_STATUS=%~3"
  echo set "TEST_STARTED=%%TIME%%"
  echo call "%BAT%" %~4 ^<nul ^> "!OUT_FILE!" 2^>^&1
  echo set "GOT=%%ERRORLEVEL%%"
  echo ^> "!RC_FILE!" echo %%GOT%%;%%TEST_STARTED%%;%%TIME%%
  echo ^> "!DONE_FILE!" echo done
) > "!TASK_SCRIPT!"
start "" /b "%ComSpec%" /c ""!TASK_SCRIPT!""
exit /b 0

:wait_all
if "%TASK_COUNT%"=="0" exit /b 0
rem Ожидание готовности не зависит от консоли и не задерживает полную пачку до целой секунды.
set /a "TASK_FIRST=TASK_SEQ-TASK_COUNT+1"
powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0..\tests\wait_batch_jobs.ps1" -TaskDir "!TASK_DIR!" -First !TASK_FIRST! -Count !TASK_COUNT! >"!TEMP_OUT!" 2>&1
if errorlevel 1 (
  set "TASK_WAIT_FAILED=1"
  set /a FAIL+=1
  type "!TEMP_OUT!"
  type "!TEMP_OUT!" >> "%LOG%"
  set "TEE_LINE=[FAIL] BAT worker wait failed; diagnostics: !TASK_DIR!" & call :tee
)
for /L %%I in (1,1,%TASK_COUNT%) do (
  set "LABEL=!TASK_LABEL[%%I]!"
  set "EXPECT=!TASK_EXPECT[%%I]!"
  set "OUT=!TASK_OUT[%%I]!"
  set "RC=!TASK_RC[%%I]!"
  set "GOT=255"
  set "TEST_STARTED="
  set "TEST_FINISHED="
  if exist "!TASK_DONE[%%I]!" if exist "!RC!" for /f "usebackq tokens=1-3 delims=;" %%A in ("!RC!") do (
    set "GOT=%%A"
    set "TEST_STARTED=%%B"
    set "TEST_FINISHED=%%C"
  )
  set "TEE_LINE=" & call :tee
  set "TEE_LINE=--- !TASK_KIND[%%I]!: !LABEL! ---" & call :tee
  if exist "!OUT!" (
    if not "!TESTER_COMPACT!"=="1" (type "!OUT!") else if not "!EXPECT!"=="!GOT!" type "!OUT!"
    type "!OUT!" >> "%LOG%"
  )
  set "TEE_LINE=" & call :tee
  if "!EXPECT!"=="!GOT!" (
    set "TEE_LINE=[OK] !LABEL!" & call :tee
    set /a PASS+=1
  ) else (
    set "LABEL_ECHO=!LABEL:>=^>!"
    set "LABEL_ECHO=!LABEL_ECHO:<=^<!"
    set "TEE_LINE=[FAIL] !LABEL_ECHO! ^(expected exit !EXPECT!, got !GOT!^)" & call :tee
    set /a FAIL+=1
  )
  if defined TEST_FINISHED call :report_time "!TEST_STARTED!" "!TEST_FINISHED!"
)
for /L %%I in (1,1,%TASK_COUNT%) do (
  set "TASK_EXPECT[%%I]="
  set "TASK_LABEL[%%I]="
  set "TASK_KIND[%%I]="
  set "TASK_OUT[%%I]="
  set "TASK_RC[%%I]="
  set "TASK_DONE[%%I]="
)
set "TASK_COUNT=0"
set "TASK_ACTIVE=0"
exit /b 0

:cli_setup_failed
>&2 echo [FAIL] ROUTERFW_TEST_FIXTURE_ERROR
exit /b 1
