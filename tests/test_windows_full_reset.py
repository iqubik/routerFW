"""Tests for Windows full reset; all filesystem mutations are in fixtures."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from prompt_support import run_prompt
from test_locale_catalogs import read_catalog

ROOT = Path(__file__).resolve().parents[1]
PS = shutil.which("powershell") or shutil.which("pwsh")
BAT = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
LANG = ROOT / "system/lang"


class FullResetFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="routerfw-full-reset-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "system").mkdir()
        shutil.copyfile(ROOT / "system/cleanup_output.ps1", self.root / "system/cleanup_output.ps1")
        self.outputs = self.root / "firmware_output"
        for mode in ("sourcebuilder", "imagebuilder"):
            for name in ("fixture", "other", ".retained", "ALL"):
                directory = self.outputs / mode / name
                directory.mkdir(parents=True)
                (directory / "sample.bin").write_bytes(b"fixture")
        (self.root / "profiles").mkdir()
        (self.root / "profiles/fixture.conf").write_bytes(b"config")
        (self.root / "custom_files").mkdir()
        (self.root / "custom_files/user-input").write_bytes(b"keep")

    def selection(self, mode, target, all_profiles=False):
        env = os.environ.copy()
        env["CLEAN_RESET_MODE"] = mode
        env["TARGET_PROFILE_ID"] = target
        env.pop("CLEAN_TARGET_ALL", None)
        if all_profiles:
            env["CLEAN_TARGET_ALL"] = "1"
        return env

    def run_ps(self, *args, **kwargs):
        env = self.selection(*args)
        command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(self.root / "system/cleanup_output.ps1")]
        if kwargs.get("check_only"):
            command.append("-CheckOnly")
        return subprocess.run(command, env=env, cwd=self.root, capture_output=True, timeout=20)

    def verify_inputs(self):
        self.assertTrue((self.root / "profiles/fixture.conf").is_file())
        self.assertTrue((self.root / "custom_files/user-input").is_file())


@unittest.skipUnless(PS, "PowerShell required")
class ResetPowerShell(FullResetFixture):
    def test_selected_profile_in_each_mode_only(self):
        for mode in ("sourcebuilder", "imagebuilder"):
            with self.subTest(mode=mode):
                output = self.outputs / mode
                self.assertEqual(self.run_ps(mode, "fixture", check_only=True).returncode, 0)
                self.assertTrue((output / "fixture/sample.bin").is_file())
                actual = self.run_ps(mode, "fixture")
                self.assertEqual(actual.returncode, 0, actual.stderr)
                self.assertFalse((output / "fixture").exists())
                self.assertTrue((output / "other/sample.bin").is_file())
        self.verify_inputs()

    def test_all_profiles_keep_mode_root_other_mode_and_dot_entries(self):
        root = self.outputs / "imagebuilder"
        (root / "plain.bin").write_bytes(b"fixture")
        completed = self.run_ps("imagebuilder", "ALL", True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual({p.name for p in root.iterdir()}, {".retained"})
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())
        self.verify_inputs()

    def test_unknown_profile_is_noop_but_ambiguous_all_and_unsafe_paths_fail(self):
        self.assertEqual(self.run_ps("imagebuilder", "missing").returncode, 0)
        for profile in ("ALL", "all", ".", "..", "fixture.", "../sourcebuilder", "NUL"):
            result = self.run_ps("imagebuilder", profile)
            self.assertNotEqual(result.returncode, 0, (profile, result))
        self.assertTrue((self.outputs / "imagebuilder/fixture/sample.bin").is_file())

    def test_reparse_point_fails_before_deleting_any_selected_output(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "sentinel.bin").write_bytes(b"outside")
        link = self.outputs / "imagebuilder/fixture/link"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(str(error))
        result = self.run_ps("imagebuilder", "ALL", True)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"RESET_REPARSE_POINT", result.stderr)
        self.assertTrue((outside / "sentinel.bin").is_file())
        self.assertTrue((self.outputs / "imagebuilder/other/sample.bin").is_file())


@unittest.skipUnless(os.name == "nt" and PS, "native Windows cmd.exe and PowerShell required")
class ResetBatch(FullResetFixture):
    @staticmethod
    def confirm_prompt():
        return read_catalog(LANG / "en.env")["L_CONFIRM_YES"] + ": "

    def run_batch(self, choice, target, answer, all_profiles=False, cli=False, select_profile=False):
        def section(first, after):
            return f":{first}\n" + BAT.split(f"\n:{first}\n", 1)[1].split(f"\n:{after}\n", 1)[0]

        pieces = (
            section("SELECT_PROFILE_FOR_CLEAN", "CONFIRM_CLEAN"),
            section("CONFIRM_CLEAN", "HELPER_DEL_VOLUME"),
            section("EXEC_SRC_ALL", "WIZARD"),
            section("IS_SAFE_PROFILE_TOKEN", "CLI_BUILD"),
            section("CLI_CLEAN", "MENUCONFIG_SELECTION"),
        )
        mode = "SOURCE" if choice == "SRC_ALL" else "IMAGE"
        env = self.selection("sourcebuilder", target, all_profiles)
        for key in ("CLI_CLEAN_YES", "CLEAN_RESET_MODE"):
            env.pop(key, None)
        env.update(CLEAN_TYPE=choice, TARGET_PROFILE_NAME=target, ROUTERFW_NO_CLS="1",
                   BUILD_MODE=mode, count="3")
        env["profile[1]"] = "fixture.conf"
        env["profile[2]"] = "ALL.conf"
        env["profile[3]"] = "fixture.conf.inner.conf"
        if cli:
            env.update(CLI_ARG1="6" if mode == "SOURCE" else "3",
                       CLI_ARG2="A" if all_profiles else target)
        entry = "CLI_CLEAN" if cli else ("SELECT_PROFILE_FOR_CLEAN" if select_profile else "CONFIRM_CLEAN")
        content = (
            "@echo off\nsetlocal EnableDelayedExpansion\nchcp 65001 >nul\n"
            f"goto {entry}\n" + "\n".join(pieces) +
            "\n:CLEAN_MENU\nexit /b 0\n:RUN_COMPOSE\nexit /b 0\n"
            ":HELPER_DEL_VOLUME\nexit /b 0\n:HELPER_RELEASE_LOCKS\nexit /b 0\n"
        )
        catalog = read_catalog(LANG / "en.env")
        for key in set(re.findall(r"!(L_[A-Z0-9_]+)!", content)):
            env[key] = catalog[key]
        script = self.root / "fixture.bat"
        script.write_bytes(content.replace("\n", "\r\n").encode())
        command = ["cmd.exe", "/d", "/c", script.name]
        if cli:
            return subprocess.run(command, cwd=self.root, env=env, input=b"",
                                  capture_output=True, timeout=25)
        exchanges = [
            (prompt.encode(), response.encode() + b"\r\n")
            for prompt, response in answer
        ]
        return run_prompt(command, cwd=self.root, env=env, exchanges=exchanges, timeout=25)

    def test_preview_cancel_and_confirm_one_profile(self):
        result = self.run_batch("SRC_ALL", "fixture", ((self.confirm_prompt(), ""),))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"Build output to remove: firmware_output/sourcebuilder/fixture", result.stdout)
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())
        result = self.run_batch("SRC_ALL", "fixture", ((self.confirm_prompt(), "YES"),))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.outputs / "sourcebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/other/sample.bin").is_file())

    def test_cli_all_preview_and_no_interactive_input(self):
        result = self.run_batch("IMG_ALL", "ALL", (), all_profiles=True, cli=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"Build output to remove: firmware_output/imagebuilder/*", result.stdout)
        self.assertFalse((self.outputs / "imagebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())


    def test_interactive_profile_metacharacters_do_not_execute_or_widen_scope(self):
        result = self.run_batch("SRC_ALL", "fixture",
                                (("[1-3 / A]: ", "1&md X"), ("[1-3 / A]: ", "1"), (self.confirm_prompt(), "YES")),
                                select_profile=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "X").exists())
        self.assertFalse((self.outputs / "sourcebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/other/sample.bin").is_file())
        self.assertTrue((self.outputs / "imagebuilder/fixture/sample.bin").is_file())

    def test_invalid_interactive_input_followed_by_eof_does_not_remove_anything(self):
        result = self.run_batch("SRC_ALL", "fixture", (("[1-3 / A]: ", "invalid"),), select_profile=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "X").exists())
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())

    def test_cli_selected_profile_resolves_index_and_only_removes_that_output(self):
        result = self.run_batch("SRC_ALL", "1", (), cli=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"Build output to remove: firmware_output/sourcebuilder/fixture", result.stdout)
        self.assertFalse((self.outputs / "sourcebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/other/sample.bin").is_file())
        self.assertTrue((self.outputs / "imagebuilder/fixture/sample.bin").is_file())

    def test_cli_dotted_profile_only_strips_final_conf_extension(self):
        expected = self.outputs / "sourcebuilder/fixture.conf.inner"
        sibling = self.outputs / "sourcebuilder/fixture.inner"
        expected.mkdir()
        sibling.mkdir()
        result = self.run_batch("SRC_ALL", "fixture.conf.inner", (), cli=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(expected.exists())
        self.assertTrue(sibling.is_dir())

    def test_cli_profile_named_all_is_not_the_all_profiles_action(self):
        result = self.run_batch("SRC_ALL", "2", (), cli=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"Could not clear the selected build output.", result.stderr)
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())
        self.assertTrue((self.outputs / "sourcebuilder/ALL/sample.bin").is_file())


class ResetWiring(unittest.TestCase):
    def test_execution_only_after_confirmation_and_only_in_full_reset(self):
        gate, actions = BAT.split("\n:EXEC_SRC_ALL\n", 1)
        self.assertLess(gate.index('if /i not "!confirm!"=="YES"'), gate.index("call :FULL_RESET_OUTPUT -CheckOnly"))
        actions = actions.split("\n:WIZARD\n", 1)[0]
        self.assertEqual(actions.count("call :FULL_RESET_OUTPUT\nif errorlevel 1 goto CLEAN_OUTPUT_ERROR"), 2)
        self.assertNotRegex(actions, r"(?m)^ +echo [^\n]* \(Full\)\.\.\.")
        self.assertIn('call :ADD_FILE "system/cleanup_output.ps1"', (ROOT / "_packer.bat").read_text())
