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
        exchange += [(menu, "K"), (profile, "0"), (menu, "I"), (profile, "0"),
                     (menu, "0"), (exit_prompt, "Y")]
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

    def test_hidden_testgate_checks_root_and_returns_to_main_menu(self):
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
                gate = root / ("testgate.bat" if windows_gate else "testgate.sh")
                if present:
                    gate.write_bytes(
                        b"@echo off\r\necho GATE_MARKER %~2\r\nexit /b 23\r\n" if windows_gate
                        else b"printf 'GATE_MARKER %s\\n' \"$SYS_LANG\"\nexit 23\n")
                # Автоматизация не запускает настоящий TestGate рекурсивно.
                # Заглушка проверяет именно ветку T, передачу языка и возврат даже после FAIL.
                env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                           ROUTERFW_RUNTIME="docker", TERM="dumb")
                if bat:
                    exchanges = [(menu, b"t\r\n"), (pause if present else invalid, b"\r\n"),
                                 (menu, b"0\r\n"), (exit_prompt, b"Y\r\n")]
                    proc = run_prompt(command + ["--lang=EN"], cwd=root, env=env,
                                      exchanges=exchanges, timeout=30)
                else:
                    proc = subprocess.run(command + ["--lang=EN"], cwd=root, env=bash_environment(env),
                                          input=b"t\n\n0\nY\n" if present else b"T\n0\nY\n",
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=25)
                out = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
                self.assertEqual(proc.returncode, 0, out[-1800:])
                self.assertNotRegex(out, r"(?m)\[T\] ")
                self.assertEqual(out.count("GATE_MARKER EN"), int(present))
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
