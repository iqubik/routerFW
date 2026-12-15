#!/usr/bin/env python3
"""Exercise the actual launcher language selectors without a container runtime."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401 - keep test fixtures in the repo scratch area


REPO = Path(__file__).resolve().parents[1]
MARKERS = {
    # Operators and parentheses must remain display data, not CMD syntax.
    "FA": "راهنمای آزمایشی | مسیر (نمونه) & ۱",
    "ZH": "帮助示例 | 路径（示例） & 1",
}


class RuntimeChoiceTests(unittest.TestCase):
    def assert_choices(self, invoke):
        for answer, runtime in (("", "docker"), ("d", "docker"), ("p", "podman"), ("P", "podman")):
            with self.subTest(answer=answer):
                result = invoke(answer)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("[D] Docker", result.stdout)
                self.assertIn("[p] Podman", result.stdout)
                self.assertIn(f"CHOSEN={runtime}", result.stdout)

    @unittest.skipUnless(os.name == "nt", "requires native CMD")
    def test_batch_color_shortcut_preserves_literal_and_both_token_forms(self):
        source = (REPO / "_Builder.bat").read_text(encoding="utf-8-sig")
        start = source.index("\n:SELECT_LANGUAGE_DICTIONARY\n")
        end = source.index("\n:QUEUED_BUILD\n", start)
        routine = source[start:end]
        harness = r"""
@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "REQUESTED_LANG=EN"
set "C_VAL=<VAL>"
set "C_OK=<OK>"
call :SELECT_LANGUAGE_DICTIONARY
set L_FIXTURE_
exit /b
"""
        data = (
            'L_FIXTURE_LITERAL="quoted" | plain & string (123)\n'
            'L_FIXTURE_BOTH=%c_val% / {C_OK}\n'
            'L_FIXTURE_EMPTY_COLOR=left{C_RST}right\n'
        )
        with tempfile.TemporaryDirectory(prefix="routerfw-color-tokens-") as work:
            folder = Path(work)
            catalog = folder / "system/lang/en.env"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(data, encoding="utf-8")
            (folder / "test.bat").write_bytes((harness + routine + "\n").replace("\n", "\r\n").encode())
            result = subprocess.run(["cmd.exe", "/d", "/c", "test.bat"], cwd=folder,
                                    capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'L_FIXTURE_LITERAL="quoted" | plain & string (123)', result.stdout)
        self.assertIn(b"L_FIXTURE_BOTH=<VAL> / <OK>", result.stdout)
        self.assertIn(b"L_FIXTURE_EMPTY_COLOR=leftright", result.stdout)

    def test_choice_label_is_the_same_in_four_locales(self):
        for lang in ("en", "ru", "fa", "zh"):
            entries = (REPO / f"system/lang/{lang}.env").read_text(encoding="utf-8").splitlines()
            prompt, = (line for line in entries if line.startswith("L_RUNTIME_SELECT_PROMPT="))
            with self.subTest(lang=lang):
                self.assertIn("[D/p]", prompt)

    def test_bash_runtime_prompt_enter_accepts_docker(self):
        source = (REPO / "_Builder.sh").read_text(encoding="utf-8")
        function = source.split("\nprompt_runtime_choice() {", 1)[1].split("\nresolve_runtime()", 1)[0]
        script = ("prompt_runtime_choice() {" + function
                  + "\nL_RUNTIME_SELECT_DOCKER=Docker; L_RUNTIME_SELECT_PODMAN=Podman\n"
                  "prompt_runtime_choice\n"
                  'printf "CHOSEN=%s\\n" "$RUNTIME_MENU_CHOICE"\n')

        def invoke(answer):
            # Send POSIX LF even when Git Bash is invoked from Windows.
            raw = subprocess.run([bash_executable(), "-c", script], input=(answer + "\n").encode(),
                                 capture_output=True, timeout=10, env=bash_environment(os.environ.copy()))
            return subprocess.CompletedProcess(raw.args, raw.returncode, raw.stdout.decode("utf-8", "replace"))

        self.assert_choices(invoke)

    @unittest.skipUnless(os.name == "nt", "requires native CMD")
    def test_batch_runtime_prompt_enter_accepts_docker(self):
        source = (REPO / "_Builder.bat").read_text(encoding="utf-8-sig")
        function = source.split("\n:PROMPT_RUNTIME_CHOICE\n", 1)[1].split("\n:TRY_RUNTIME_DOCKER", 1)[0]
        script = ("@echo off\nsetlocal EnableDelayedExpansion\n"
                  "set L_RUNTIME_SELECT_DOCKER=Docker\nset L_RUNTIME_SELECT_PODMAN=Podman\n"
                  "set L_RUNTIME_SELECT_PROMPT=Runtime [D/p]:\n"
                  "call :PROMPT_RUNTIME_CHOICE\necho CHOSEN=!RUNTIME_MENU_CHOICE!\n"
                  "exit /b\n:PROMPT_RUNTIME_CHOICE\n" + function)
        with tempfile.TemporaryDirectory(prefix="routerfw-runtime-choice-") as directory:
            (Path(directory) / "runtime-choice.bat").write_bytes(script.replace("\n", "\r\n").encode())

            def invoke(answer):
                return subprocess.run(["cmd.exe", "/d", "/c", "runtime-choice.bat"], cwd=directory,
                                      input=answer + "\n", capture_output=True, text=True, timeout=10)

            self.assert_choices(invoke)

class LauncherLocaleTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="routerfw-locale-")
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        (self.root / "system/lang").mkdir(parents=True)
        (self.root / "profiles").mkdir()
        (self.root / "profiles/fixture.conf").write_text(
            'PROFILE_NAME="fixture"\nTARGET_PROFILE="fixture"\nSRC_ARCH="test"\n',
            encoding="utf-8",
        )
        # Проверяем выбор языка при обычном запуске уже созданного профиля.
        defaults = self.root / "custom_files/fixture/etc/uci-defaults"
        defaults.mkdir(parents=True)
        (defaults / "99-permissions.sh").write_bytes(b"#!/bin/sh\nexit 0\n")
        for filename in ("_Builder.sh", "_Builder.bat", "system/version.env"):
            shutil.copy2(REPO / filename, self.root / filename)
        for lc in ("en", "ru"):
            source = (REPO / f"system/lang/{lc}.env").read_text(encoding="utf-8")
            localized = "\n".join(
                "L_DETECT_TITLE=FIXTURE_LOCALE_DETECTOR" if line.startswith("L_DETECT_TITLE=") else line
                for line in source.splitlines()
            )
            (self.root / f"system/lang/{lc}.env").write_bytes((localized + "\n").encode())
        english = (self.root / "system/lang/en.env").read_text(encoding="utf-8")
        for code, marker in MARKERS.items():
            body = "\n".join(
                "L_CLI_HELP_HEAD=" + marker if line.startswith("L_CLI_HELP_HEAD=")
                else "L_LANG_NAME=" + code if line.startswith("L_LANG_NAME=") else line
                for line in english.splitlines()
            )
            (self.root / f"system/lang/{code.lower()}.env").write_bytes((body + "\n").encode())
        (self.root / "system/create_profile.sh").write_bytes(
            b'#!/usr/bin/env bash\nprintf "child-locale:%s\\n" "$SYS_LANG"\n'
        )
        (self.root / "system/create_profile.ps1").write_bytes(
            b'Write-Output ("child-locale:" + $env:SYS_LANG)\r\n'
        )

    def invoke(self, platform, *args, lang="C", lc_messages=None, lc_all=None):
        env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                   FORCE_LANG="AUTO", LANG=lang, TERM="dumb")
        for name, value in (("LC_ALL", lc_all), ("LC_MESSAGES", lc_messages)):
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        if platform == "sh":
            command = [bash_executable(), "-c", 'exec "$BASH" ./_Builder.sh "$@"',
                       "routerfw-locale-test", *args]
            env = bash_environment(env)
        else:
            command = ["cmd.exe", "/d", "/c", "call", "_Builder.bat", *args]
        result = subprocess.run(command, input=b"\n", stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=30, cwd=self.root, env=env)
        return result.returncode, result.stdout.decode("utf-8", "replace")

    def check_forced_selection(self, platform):
        options = {
            ("--lang=fa", "help"): "FA",
            ("help", "--lang", "zH"): "ZH",
            ("-l", "Fa", "help"): "FA",
            ("--lang=FA", "help", "-l", "zh"): "ZH",
            ("-l", "fa", "help", "--lang=ZH"): "ZH",
            ("help", "--lang="): None,
            ("--lang", "XX", "help"): None,
        }
        for args, code in options.items():
            with self.subTest(args=args):
                rc, out = self.invoke(platform, *args)
                self.assertEqual(rc == 0, code is not None, out[-1200:])
                if code is not None:
                    self.assertIn(MARKERS[code], out)
                    self.assertNotIn(MARKERS["FA" if code == "ZH" else "ZH"], out)
                    self.assertIn("build-all", out)
                    self.assertNotIn("FIXTURE_LOCALE_DETECTOR", out)
        for code in MARKERS:
            rc, out = self.invoke(platform, "--lang=" + code, "wizard")
            self.assertEqual(rc, 0, out[-1200:])
            self.assertIn("child-locale:" + code, out)

    def test_bash_forced_selection(self):
        self.check_forced_selection("sh")

    @unittest.skipUnless(os.name == "nt", "requires native CMD and PowerShell")
    def test_batch_forced_selection(self):
        self.check_forced_selection("bat")
        rc, output = self.invoke("bat", "help")
        self.assertEqual(rc, 0, output[-1200:])
        self.assertIn("FIXTURE_LOCALE_DETECTOR", output)

    @unittest.skipIf(os.name == "nt", "POSIX locale precedence is tested on Linux")
    def test_bash_autodetect_uses_locale_precedence_and_exact_tags(self):
        cases = (
            ({"lang": "fa_IR.UTF-8"}, "FA"),
            ({"lang": "fa-IR"}, "FA"),
            ({"lang": "zh_CN.UTF-8"}, "ZH"),
            ({"lang": "zh-SG"}, "ZH"),
            ({"lang": "zh-Hans"}, "ZH"),
            ({"lang": "zh-Hans-CN"}, "ZH"),
            ({"lang": "fa_IR.UTF-8", "lc_messages": "zh-Hans"}, "ZH"),
            ({"lang": "fa_IR.UTF-8", "lc_messages": "zh-Hans", "lc_all": "fa"}, "FA"),
            ({"lang": "fa_IR.UTF-8", "lc_messages": "zh-Hans", "lc_all": "zh_TW.UTF-8"}, None),
            ({"lang": "zh-HK"}, None),
            ({"lang": "zh-Hant-HK"}, None),
            ({"lang": "fa-AF"}, None),
        )
        for settings, code in cases:
            with self.subTest(settings=settings):
                rc, out = self.invoke("sh", "help", **settings)
                self.assertEqual(rc, 0, out[-1200:])
                self.assertIn("FIXTURE_LOCALE_DETECTOR", out)
                for lang, marker in MARKERS.items():
                    self.assertEqual(marker in out, lang == code, out[-1200:])
        rc, out = self.invoke("sh", "--lang=EN", "help", lang="fa_IR.UTF-8")
        self.assertEqual(rc, 0, out[-1200:])
        self.assertNotIn(MARKERS["FA"], out)

    def test_missing_optional_dictionary_falls_back_in_launcher_and_child(self):
        (self.root / "system/lang/zh.env").unlink()
        rc, out = self.invoke("sh", "--lang=zh", "wizard")
        self.assertEqual(rc, 0, out[-1200:])
        self.assertIn("Missing locale dictionary for ZH; using EN.", out)
        self.assertIn("child-locale:EN", out)


if __name__ == "__main__":
    unittest.main()
