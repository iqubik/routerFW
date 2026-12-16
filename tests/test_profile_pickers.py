#!/usr/bin/env python3
"""Check that every picker uses the main profile table without invoking an action."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
from prompt_support import run_prompt
import temp_support  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def seed_permissions(root, profile):
    # Проверяем меню уже настроенного профиля, а не установку стандартного хука.
    script = root / "custom_files" / profile / "etc/uci-defaults/99-permissions.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes(b"#!/bin/sh\nexit 0\n")


class ProfilePickers(unittest.TestCase):
    def test_real_main_menu_maintenance_and_picker_routes_without_changes(self):
        bat = os.name == "nt"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        command = (["cmd.exe", "/d", "/c", "call", builder] if bat else
                   [bash_executable(), "./" + builder])
        # Не подставляем вызовы рендерера: идём по клавишам главного экрана
        # и отменяем каждое действие, не запуская редактор и не меняя кэши.
        menu = "⚡ \x1b[0m".encode()
        profile = b"Profile number: \x1b[0m"
        exit_prompt = b"Exit the program? (Y/n):\x1b[0m"
        exchange = [(menu, "E"), (profile, "0"), (menu, "C"), (menu, "1"), (profile, "0")]
        if bat:
            exchange.append((menu, "0"))  # BAT возвращается в список действий очистки.
        exchange += [(menu, "M"), (menu, "C"), (menu, "1"), (profile, "0")]
        if bat:
            exchange.append((menu, "0"))
        exchange += [(menu, "K"), (profile, "0"), (menu, "K"), (profile, "1"),
                     (b"Open the saved configuration? [y/N]", ""), (b"Cancelled.", ""),
                     (menu, "I"), (profile, "0"), (menu, "0"), (exit_prompt, "Y")]
        with tempfile.TemporaryDirectory(prefix="routerfw-real-menu-") as directory:
            root = Path(directory)
            (root / "system/lang").mkdir(parents=True)
            for name in (builder, "system/version.env", "system/lang/en.env"):
                shutil.copyfile(ROOT / name, root / name)
            for name, body in {
                "profiles/sample.conf": b'SRC_ARCH="aarch64_cortex-a53"\n',
                "custom_files/sample/etc/uci-defaults/99-permissions.sh": b"#!/bin/sh\n",
                "firmware_output/imagebuilder/sample/keep.bin": b"keep IB",
                "firmware_output/sourcebuilder/sample/keep.bin": b"keep SB",
                "firmware_output/sourcebuilder/sample/manual_config": b"CONFIG_TEST=y\n",
            }.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
            for name in ("custom_packages/sample", "src_packages/sample", "custom_patches/sample"):
                (root / name).mkdir(parents=True)
            def snapshot():
                return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            original = snapshot()
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                       ROUTERFW_RUNTIME="docker", TERM="dumb")
            if bat:
                proc = run_prompt(command + ["--lang=EN"], cwd=root, env=env, timeout=70,
                                  exchanges=[(prompt, (answer + "\r\n").encode())
                                             for prompt, answer in exchange])
            else:
                proc = subprocess.run(command + ["--lang=EN"], cwd=root, env=bash_environment(env),
                                      input="".join(answer + "\n" for _, answer in exchange).encode(),
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45)
            self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
            self.assertEqual(snapshot(), original)
        screens = ANSI.sub("", proc.stdout.decode("utf-8", "replace")).split("┌─")[1:]
        warning = next(screen for screen in screens if "Saved configuration found:" in screen)
        self.assertIn("MENUCONFIG /", warning)
        self.assertIn("[EN]", warning)
        self.assertIn("SOURCE BUILDER", warning)
        self.assertIn("manual_config", warning)
        self.assertIn("Cancelled.", warning)
        actions = [screen for screen in screens if "CLEANUP AND MAINTENANCE MENU" in screen]
        for mode, last in (("IMAGE BUILDER", 3), ("SOURCE BUILDER", 6)):
            with self.subTest(mode=mode):
                screen = next(screen for screen in actions if mode in screen)
                self.assertIn("[EN]", screen)
                self.assertIn("└─", screen)
                self.assertEqual(re.findall(r"^\s*\[([1-6])\] ", screen, re.MULTILINE),
                                 [str(n) for n in range(1, last + 1)])
                self.assertIn("[9] Global Docker prune has been disabled for safety.", screen)
                self.assertIn("[0] Back", screen)
        for title in ("PROFILE EDITOR", "MENUCONFIG /", "PACKAGE IMPORT"):
            with self.subTest(title=title):
                screen = next(screen for screen in screens if title in screen)
                self.assertRegex(screen, r"ID +Profile +Architecture +Resources \| Builds")
                self.assertRegex(screen, r"\[ 1\] sample +aarch64_cortex-a53")
                self.assertNotIn("sample.conf", screen)
                self.assertIn("[0] Back", screen)

    @unittest.skipIf(os.name == "nt", "SH snapshot test")
    def test_sh_picker_uses_main_snapshot_until_return(self):
        source = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        boundary = '    done < <(printf \'%s\\n\' profiles/*.conf | LC_ALL=C sort)\n'
        self.assertEqual(source.count(boundary), 1)
        # Меняем диск после первой отрисовки, до ввода. Сам селектор не подменяем.
        source = source.replace(boundary, boundary + """
    if [[ -z ${fixture_updated:-} ]]; then
        fixture_updated=1
        printf 'SRC_ARCH="mips_24kc"\\n' > profiles/sample.conf
        printf 'build\\n' > firmware_output/imagebuilder/sample/after.bin
        printf 'SRC_ARCH="mips_24kc"\\n' > profiles/added.conf
    fi
""")
        with tempfile.TemporaryDirectory(prefix="routerfw-sh-snapshot-") as directory:
            root = Path(directory)
            (root / "system/lang").mkdir(parents=True)
            (root / "profiles").mkdir()
            (root / "profiles/sample.conf").write_bytes(b'SRC_ARCH="aarch64_cortex-a53"\n')
            for name in ("system/version.env", "system/lang/en.env"):
                shutil.copyfile(ROOT / name, root / name)
            (root / "_Builder.sh").write_bytes(source.encode())
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                       ROUTERFW_RUNTIME="docker", TERM="dumb")
            proc = subprocess.run([bash_executable(), "./_Builder.sh", "--lang=EN"],
                                  cwd=root, env=bash_environment(env), input=b"E\n0\n0\nY\n",
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
        out = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
        self.assertEqual(proc.returncode, 0, out[-2000:])
        first, picker, refreshed = out.split("┌─")[1:]
        pattern = r"(?m)^\s*\[\s*\d+\] sample .*$"
        original, = re.findall(pattern, first)
        self.assertIn("aarch64_cortex-a53", original)
        self.assertNotIn("OI", original)
        self.assertEqual(re.findall(pattern, picker), [original])
        self.assertNotRegex(picker, r"\[\s*\d+\] added")
        self.assertRegex(refreshed, r"\[ 1\] added +mips_24kc")
        self.assertRegex(refreshed, r"\[ 2\] sample +mips_24kc +\[.* \| OI ")

    def test_bulk_package_actions_keep_architecture_and_continue_after_failure(self):
        self.exercise_bulk_package_summary("EN")

    def test_bulk_package_summary_keeps_labels_with_older_russian_catalog(self):
        self.exercise_bulk_package_summary("RU")

    def exercise_bulk_package_summary(self, lang):
        bat = os.name == "nt"
        russian = lang == "RU"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        command = (["cmd.exe", "/d", "/c", "call", builder] if bat else
                   [bash_executable(), "./" + builder])
        menu = "⚡ \x1b[0m".encode()
        scan_prompt = "Номер профиля" if russian else "Profile ID"
        import_prompt = "Номер профиля" if russian else "Profile number"
        exit_prompt = "Выйти из программы? (Y/n)" if russian else "Exit the program? (Y/n)"
        with tempfile.TemporaryDirectory(prefix="routerfw-bulk-menu-") as directory:
            root = Path(directory)
            (root / "system/lang").mkdir(parents=True)
            (root / "profiles").mkdir()
            for name in (builder, "system/version.env", "system/lang/en.env"):
                shutil.copyfile(ROOT / name, root / name)
            if not bat:
                launcher = root / builder
                body = launcher.read_bytes()
                clear_hook = b"clear_menu_screen() {\n"
                self.assertEqual(body.count(clear_hook), 1)
                launcher.write_bytes(body.replace(clear_hook, clear_hook + b"    printf '[Fixture: clear]\\n'\n"))
            if russian:
                locale = (ROOT / "system/lang/ru.env").read_bytes()
                new_keys = (b"L_PKG_", b"L_APK_SCAN_ALL=", b"L_IMPORT_ALL=", b"L_APK_SCAN_ISSUES=")
                legacy = b"".join(line for line in locale.splitlines(keepends=True)
                                  if not line.startswith(new_keys))
                (root / "system/lang/ru.env").write_bytes(legacy)
            # Удалять нужно только последнее расширение: иначе board.config.conf
            # попадёт в каталог соседнего профиля boardig с другой архитектурой.
            profiles = (("board.config", "aarch64_generic"), ("boardig", "mips_24kc"),
                        ("zeta", "x86_64"), ("zulu", "aarch64_generic"))
            for name, arch in profiles:
                (root / "profiles" / (name + ".conf")).write_bytes(f"SRC_ARCH='{arch}'\n".encode())
                seed_permissions(root, name)
                custom = root / "custom_packages" / name
                custom.mkdir(parents=True)
                (custom / "keep.apk").write_bytes(b"fixture")
            for tool in ("apk_scanner", "import_ipk"):
                scan = tool == "apk_scanner"
                suffix = ".ps1" if bat else ".sh"
                if bat:
                    stub = 'param([string]$ProfileID,[string]$TargetArch,[string]$Lang,[switch]$CheckOnly)\n'
                    if scan:
                        stub += 'if (-not $CheckOnly -or $Lang -ne $env:SYS_LANG) { exit 91 }\n'
                    else:
                        stub += 'if ($CheckOnly) { exit 91 }; Write-Output "Confirm import"; if ([Console]::ReadLine() -ne "y") {exit 92}\n'
                    failed_stats = "3 2 0 2" if scan else "3 0 1 1"
                    stub += ('$stats = switch ($ProfileID) { "board.config" {"2 2 0 0"}; "boardig" {"'
                             + failed_stats + '"}; "zeta" {"0 0 0 0"}; "zulu" {@("1 1 0 0", "1 1 0 0")} }; '
                             'if ($stats) {[IO.File]::WriteAllLines($env:ROUTERFW_PACKAGE_STATS, [string[]]@($stats))}\n')
                    stub += ('if ($ProfileID -eq "board.config") { [IO.File]::WriteAllLines('
                             '"$($env:ROUTERFW_PACKAGE_STATS).details", [string[]]@("      [OK] alpha-package.apk")) }; '
                             'if ($ProfileID -eq "boardig") { [IO.File]::WriteAllLines('
                             '"$($env:ROUTERFW_PACKAGE_STATS).details", [string[]]@("      [ISSUE] beta-package.apk")) }\n')
                    stub += f'Write-Output ("FIXTURE {tool} {{0}} {{1}}" -f $ProfileID, $TargetArch)\n'
                    stub += 'if ($ProfileID -eq "boardig") { exit 17 }; exit 0\n'
                else:
                    stub = ('[[ $3 == --check-only && $APK_SCANNER_LANG == "$SYS_LANG" ]] || exit 91\n' if scan else
                            '[[ $ROUTERFW_IMPORT_MENU_WAITS == 1 && -z $3 ]] || exit 91\n'
                            'read -r approval && [[ $approval == y ]] || exit 92\n')
                    failed_stats = "3 2 0 2" if scan else "3 0 1 1"
                    stub += ('case $1 in board.config) stats="2 2 0 0";; boardig) stats="' + failed_stats
                             + '";; zeta) stats="0 0 0 0";; zulu) stats=$\'1 1 0 0\\n1 1 0 0\';; esac\n'
                             '[[ -z $stats ]] || printf "%s\\n" "$stats" > "$ROUTERFW_PACKAGE_STATS"\n')
                    stub += ('case $1 in board.config) printf "      [OK] alpha-package.apk\\n";; '
                             'boardig) printf "      [ISSUE] beta-package.apk\\n";; esac '
                             '> "$ROUTERFW_PACKAGE_STATS.details"\n'
                             '[[ -s $ROUTERFW_PACKAGE_STATS.details ]] || rm -f -- "$ROUTERFW_PACKAGE_STATS.details"\n')
                    stub += f'printf "FIXTURE {tool} %s %s\\n" "$1" "$2"\n'
                    stub += '[[ $1 != boardig ]] || exit 17\n'
                (root / "system" / (tool + suffix)).write_bytes(stub.encode())
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                       ROUTERFW_RUNTIME="docker", TERM="dumb")
            if bat:
                pause = ("Нажмите Enter для продолжения..." if russian else "Press Enter to continue...").encode()
                prompts = [
                    (menu, "S"), ((scan_prompt + ": \x1b[0m").encode(), "a"),
                    (pause, ""), (menu, "M"), (menu, "I"),
                    ((import_prompt + ": \x1b[0m").encode(), "A"),
                    (b"Confirm import", "y"), (b"Confirm import", "y"),
                    (b"Confirm import", "y"), (b"Confirm import", "y"),
                    (pause, ""), (menu, "0"), ((exit_prompt + ":\x1b[0m").encode(), "Y"),
                ]
                proc = run_prompt(command + [f"--lang={lang}"], cwd=root, env=env, timeout=70,
                                  exchanges=[(prompt, (answer + "\r\n").encode())
                                             for prompt, answer in prompts])
            else:
                proc = subprocess.run(command + [f"--lang={lang}"], cwd=root, env=bash_environment(env),
                                      input=b"S\na\n\nM\nI\nA\ny\ny\ny\ny\n\n0\nY\n",
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45)
            self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
            for path in (root / "custom_packages").glob("*/keep.apk"):
                self.assertEqual(path.read_bytes(), b"fixture")
        out = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
        expected = (
            ("Итоги работы с пакетами", "Профилей с предупреждениями или ошибками: 1/4",
             "Профилей без пакетов: 1    Профилей без отчёта: 1", "Найдено пакетов: 5    Проверено: 4",
             "Предупреждений: 2    Не обработано: 1", "Найдено пакетов: 5    Импортировано: 2",
             "Пропущено: 1", "Ошибок пакетов: 1    Не обработано: 1")
            if russian else
            ("Package operation summary", "Profiles with warnings or errors: 1/4",
             "Profiles without packages: 1    Profiles without a report: 1", "Packages found: 5    Checked: 4",
             "Warnings: 2    Not processed: 1", "Packages found: 5    Imported: 2",
             "Skipped: 1", "Package errors: 1    Not processed: 1"))
        for row in expected:
            self.assertIn(row, out)
        self.assertEqual(out.count(expected[0]), 2, out)
        actions = (("Сканировать все профили (без изменений)", "Импортировать пакеты для всех профилей")
                   if russian else ("Scan all profiles (read-only)", "Import packages for all profiles"))
        for action in actions:
            self.assertIn("[A] " + action, out)
        if not bat:
            scan_tail = out.split("FIXTURE apk_scanner zulu aarch64_generic", 1)[1].split(expected[0], 1)[0]
            import_tail = out.split("FIXTURE import_ipk zulu aarch64_generic", 1)[1].split(expected[0], 1)[0]
            self.assertNotIn("[Fixture: clear]", scan_tail)
            self.assertIn("[Fixture: clear]", import_tail)
        details = "По профилям" if russian else "By profile"
        self.assertEqual(out.count(details), 2)
        for report in out.split(details)[1:]:
            self.assertRegex(report, r"(?m)^\s+board\.config\r?\n\s+\[OK\] alpha-package\.apk")
            self.assertRegex(report, r"(?m)^\s+boardig\r?\n\s+\[ISSUE\] beta-package\.apk")
        self.assertEqual(re.findall(r"(?m)^FIXTURE (\S+) (\S+) (\S+)", out), [
            (tool, name, arch)
            for tool in ("apk_scanner", "import_ipk")
            for name, arch in profiles
        ])
        self.assertIn("До новых встреч" if russian else "See you soon", out)

    @unittest.skipUnless(os.name == "posix" and shutil.which("script"), "requires a POSIX PTY")
    def test_sh_checksum_menu_clears_screen_before_running_checksums(self):
        import hashlib

        with tempfile.TemporaryDirectory(prefix="routerfw-checksum-menu-") as directory:
            root = Path(directory)
            (root / "system/lang").mkdir(parents=True)
            (root / "profiles").mkdir()
            for filename in ("_Builder.sh", "system/version.env", "system/lang/en.env"):
                shutil.copyfile(ROOT / filename, root / filename)
            (root / "profiles/demo.conf").write_bytes(b'SRC_ARCH="aarch64_cortex-a53"\n')
            (root / "_unpacker.sh").write_bytes(b"# BEGIN_B64_ fixture.txt\n")
            payload = b"fixture\n"
            target = root / "fixture.txt"
            target.write_bytes(payload)
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_RUNTIME="docker", TERM="xterm-256color")
            env.pop("ROUTERFW_NO_CLS", None)
            proc = subprocess.run(
                ["script", "-qec", "bash ./_Builder.sh --lang=EN", "/dev/null"],
                cwd=root, env=bash_environment(env), input=b"f\n\n0\nY\n",
                capture_output=True, timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout[-2000:] + proc.stderr)
            start = proc.stdout.index(b"[CHECKSUM]")
            args = ["clear"] if any(env.get(k) for k in (
                "WT_SESSION", "WSL_INTEROP", "WSL_DISTRO_NAME")) else ["clear", "-x"]
            erase = subprocess.check_output(args, env=env)
            self.assertTrue(proc.stdout[:start].endswith(erase + b"\x1b[36m"))
            if "-x" in args:
                self.assertNotIn(b"\x1b[3J", proc.stdout)
            self.assertIn(b"See you soon", proc.stdout)
            footer = b"# checksum:MD5=" + hashlib.md5(payload).hexdigest().encode()
            self.assertEqual(target.read_bytes().strip(), (payload + footer).strip())

    def test_hidden_testgate_checks_scripts_and_returns_to_main_menu(self):
        bat = os.name == "nt"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        command = (["cmd.exe", "/d", "/c", "call", builder] if bat else
                   [bash_executable(), "./" + builder])
        menu = "⚡ \x1b[0m".encode()
        pause = b"Press Enter to continue... \x1b[0m"
        invalid = b"Input error.\x1b[0m"
        exit_prompt = b"Exit the program? (Y/n):\x1b[0m"
        cases = ["native", "absent"]
        if (temp_support.WSL and re.match(r"^/mnt/[A-Za-z]/", ROOT.as_posix())
                and shutil.which("cmd.exe") and shutil.which("wslpath")):
            cases.append("bridge")
        for kind in cases:
            present = kind != "absent"
            windows_gate = bat or kind == "bridge"
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(
                    prefix="routerfw-hidden-testgate-",
                    dir=ROOT / "tmp" if kind == "bridge" else None) as directory:
                root = Path(directory)
                (root / "system/lang").mkdir(parents=True)
                for name in (builder, "system/version.env", "system/lang/en.env"):
                    shutil.copyfile(ROOT / name, root / name)
                (root / "profiles").mkdir()
                (root / "profiles/sample.conf").write_bytes(b'SRC_ARCH="aarch64_cortex-a53"\n')
                seed_permissions(root, "sample")
                (root / "scripts").mkdir()
                gate = root / "scripts" / ("testgate.bat" if windows_gate else "testgate.sh")
                if present:
                    gate.write_bytes(
                        b"@echo off\r\necho GATE_MARKER %~2\r\nexit /b 23\r\n" if windows_gate
                        else b"printf 'GATE_MARKER %s\\n' \"$SYS_LANG\"\nexit 23\n")
                # Автоматизация не запускает настоящий TestGate рекурсивно.
                # Заглушка проверяет именно ветку T, передачу языка и возврат даже после FAIL.
                env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                           ROUTERFW_RUNTIME="docker", TERM="dumb")
                use_pty = not bat and present and shutil.which("script")
                if use_pty:
                    env.pop("ROUTERFW_NO_CLS", None)
                    env["TERM"] = "xterm-256color"
                if bat:
                    exchanges = [(menu, b"t\r\n"), (pause if present else invalid, b"\r\n"),
                                 (menu, b"0\r\n"), (exit_prompt, b"Y\r\n")]
                    proc = run_prompt(command + ["--lang=EN"], cwd=root, env=env,
                                      exchanges=exchanges, timeout=30)
                else:
                    launch = ([use_pty, "-qec", "bash ./_Builder.sh --lang=EN", "/dev/null"] if use_pty
                              else command + ["--lang=EN"])
                    proc = subprocess.run(launch, cwd=root, env=bash_environment(env),
                                          input=b"t\n\n0\nY\n" if present else b"T\n0\nY\n",
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=25)
                    if use_pty:
                        marker = b"GATE_MARKER EN"
                        if proc.stdout.count(marker) != 1:
                            detail = ""
                            if kind == "bridge":
                                # Separate a failed cmd.exe bridge/fixture from a redraw failure.
                                try:
                                    probe = subprocess.run(
                                        ["cmd.exe", "/d", "/c", "call", r"scripts\testgate.bat", "--lang", "EN"],
                                        cwd=root, env=bash_environment(env), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8,
                                    )
                                    detail = f"\nDirect bridge probe: exit={probe.returncode}, output={probe.stdout[-512:]!r}"
                                except (OSError, subprocess.TimeoutExpired) as error:
                                    detail = f"\nDirect bridge probe error: {error}"
                            tail = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))[-8192:]
                            self.fail(f"{kind}: expected one TestGate marker, exit={proc.returncode}\n{tail}{detail}")
                        before = proc.stdout.split(marker, 1)[0]
                        args = ["clear"] if any(env.get(k) for k in (
                            "WT_SESSION", "WSL_INTEROP", "WSL_DISTRO_NAME")) else ["clear", "-x"]
                        clear = subprocess.check_output(args, env=env)
                        self.assertGreaterEqual(before.count(clear), 1)
                        self.assertIn(b"TestGate", before.rsplit(clear, 1)[1])
                        if "-x" in args:
                            self.assertNotIn(b"\x1b[3J", proc.stdout)
                out = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
                self.assertEqual(proc.returncode, 0, out[-1800:])
                self.assertNotRegex(out, r"(?m)\[T\] ")
                self.assertEqual(out.count("GATE_MARKER EN"), int(present))
                if present and not bat:
                    before_gate = out.split("GATE_MARKER EN", 1)[0]
                    self.assertRegex(before_gate, r"TestGate \[EN\]")
                    self.assertIn("└", before_gate.split("TestGate [EN]", 1)[1])
                elif not present:
                    self.assertNotIn("TestGate [EN]", out)
                self.assertEqual("Input error." in out, not present)
                self.assertIn("See you soon", out)

    def test_native_table_actions_and_cli_edit_cancel(self):
        bat = os.name == "nt"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        source = (ROOT / builder).read_text(encoding="utf-8")
        # Показываем экраны в одной тестовой копии после штатного чтения списка.
        # Не подменяем рендерер и не вызываем действия. Последним идёт реальный edit без ID.
        if bat:
            marker = "if defined CLI_CMD goto CLI_DISPATCH"
            preview = r"""
if defined profile[999].row exit /b 6
set "CLI_CMD="
call :PRINT_PROFILE_ROW sample.conf sample 1
call :SHOW_PROFILE_PICKER APK
set "MODE_TITLE=!L_MODE_SRC!"
call :SHOW_PROFILE_PICKER IMPORT
call :SHOW_PROFILE_PICKER MENUCONFIG
set "CLEAN_TYPE=SRC_SOFT"
set "CLEAN_DESC=!L_CLEAN_SRC_SOFT!"
call :SHOW_PROFILE_PICKER CLEAN
set "CLEAN_TYPE=SRC_WORK"
set "CLEAN_DESC=!L_CLEAN_SRC_HARD!"
call :SHOW_PROFILE_PICKER CLEAN
set "MODE_TITLE=!L_MODE_IMG!"
set "profile[1].row=stale"
set "CLI_CMD=EDIT"
"""
            cmd = ["cmd.exe", "/d", "/c", "call", builder]
        else:
            marker = "        dispatch_cli\n"
            preview = """
        show_profile_picker APK
        MODE_TITLE=$L_MODE_SRC
        show_profile_picker IMPORT
        show_profile_picker MENUCONFIG
        show_profile_picker CLEAN "$L_CLEAN_SRC_SOFT" 0
        show_profile_picker CLEAN "$L_CLEAN_SRC_HARD" 1
        MODE_TITLE=$L_MODE_IMG
"""
            cmd = [bash_executable(), "./" + builder]
        self.assertEqual(source.count(marker), 1)
        source = source.replace(marker, preview + marker)
        with tempfile.TemporaryDirectory(prefix="routerfw-picker-") as directory:
            root = Path(directory)
            (root / "system/lang").mkdir(parents=True)
            for name in ("system/version.env", "system/lang/en.env"):
                shutil.copyfile(ROOT / name, root / name)
            (root / builder).write_bytes((source.replace("\n", "\r\n") if bat else source).encode())
            (root / "custom_packages/sample/empty").mkdir(parents=True)
            for name in ("profiles/sample.conf", "custom_files/sample/hooks.sh",
                         "custom_files/sample/etc/uci-defaults/99-permissions.sh",
                         "src_packages/sample/sub/Makefile", "custom_patches/sample/test.patch",
                         "firmware_output/imagebuilder/sample/sub/image.bin",
                         "firmware_output/sourcebuilder/sample/manual_config"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'SRC_ARCH="aarch64_cortex-a53"\n')
            def snapshot():
                return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            original = snapshot()
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                       ROUTERFW_RUNTIME="docker", TERM="dumb")
            if bat:
                env["profile[999].row"] = "stale"
            proc = subprocess.run(cmd + ["--lang=EN", "edit"], cwd=root,
                                  env=env if bat else bash_environment(env),
                                  input=b"0\r\n" if bat else b"0\n", timeout=30,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
            self.assertEqual(proc.returncode, 0, output[-1000:])
            self.assertEqual(snapshot(), original)
        screens = output.split("┌─")[1:]
        self.assertEqual(len(screens), 6, output[-1500:])
        for index, title in enumerate(("APK Scanner", "PACKAGE IMPORT", "MENUCONFIG /",
                                       "CLEAN", "CLEAN", "PROFILE EDITOR")):
            screen = screens[index]
            with self.subTest(title=title, index=index):
                self.assertIn(title, screen)
                self.assertIn("└─", screen)
                self.assertIn("IMAGE BUILDER" if index in (0, 5) else "SOURCE BUILDER", screen)
                self.assertRegex(screen, r"ID +Profile +Architecture +Resources \| Builds")
                self.assertRegex(screen, r"\[ 1\] sample +aarch64_cortex-a53 +\[F·SMHX \| OI OS\]")
                self.assertIn("[0] Back", screen)
                self.assertEqual("[A] All profiles" in screen, index == 4)
