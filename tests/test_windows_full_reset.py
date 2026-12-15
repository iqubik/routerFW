"""Tests for Windows full reset; all filesystem mutations are in fixtures."""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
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

    @staticmethod
    def profile_prompt():
        return read_catalog(LANG / "en.env")["L_PROFILE_NUMBER"] + ": "

    def run_batch(self, choice, target, answer, all_profiles=False, cli=False, select_profile=False,
                  runtime_status=0):
        def section(first, after):
            return f":{first}\n" + BAT.split(f"\n:{first}\n", 1)[1].split(f"\n:{after}\n", 1)[0]

        pieces = (
            section("PRINT_PROFILE_COLUMNS", "CHECK_DIR"),
            section("SELECT_PROFILE_FOR_CLEAN", "CONFIRM_CLEAN"),
            section("CONFIRM_CLEAN", "CLEAN_RUNTIME_PROJECT"),
            section("EXEC_SRC_SOFT", "WIZARD"),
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
        # В основном меню CMD готовит снимок строк до открытия окна очистки.
        prepare_rows = (
            'for /L %%i in (1,1,!count!) do for %%P in ("!profile[%%i]!") '
            'do call :PRINT_PROFILE_ROW "%%~nxP" "%%~nP" %%i >nul\n'
        ) if select_profile else ""
        content = (
            "@echo off\nsetlocal EnableDelayedExpansion\nchcp 65001 >nul\n"
            + prepare_rows + f"goto {entry}\n" + "\n".join(pieces) +
            "\n:CLEAN_MENU\n"
            + ("echo NEXT_PICKER\ncall :SHOW_PROFILE_PICKER CLEAN\n" if select_profile else "") +
            "exit /b 0\n:RUN_COMPOSE\nexit /b 0\n"
            ":CLEAN_RUNTIME_PROJECT\n>> projects.txt echo !BUILD_MODE!:!CLEAN_PROFILE!\n"
            f"exit /b {runtime_status}\n"
        )
        catalog = read_catalog(LANG / "en.env")
        for key in set(re.findall(r"!([LH]_[A-Z0-9_]+)!", content)):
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

    def test_cli_partial_cleanup_returns_on_back_or_eof(self):
        # Проверяем выход из очистки, а не первичную миграцию профиля.
        (self.root / "profiles/fixture.conf").write_bytes(b'SRC_ARCH="test"\n')
        defaults = self.root / "custom_files/fixture/etc/uci-defaults"
        defaults.mkdir(parents=True)
        (defaults / "99-permissions.sh").write_bytes(b"#!/bin/sh\nexit 0\n")
        for relative in ("_Builder.bat", "system/lang/en.env", "system/version.env"):
            dst = self.root / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, dst)
        for args in (["clean"], ["clean", "1"]):
            for answer in (b"", b"0\r\n"):
                with self.subTest(args=args, answer=answer):
                    result = subprocess.run(
                        ["cmd.exe", "/d", "/c", "call", "_Builder.bat", "--lang=EN", *args],
                        cwd=self.root, env=dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1"),
                        input=answer, capture_output=True, timeout=12,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])
                    self.assertIn(b"CLEANUP AND MAINTENANCE MENU", result.stdout)
                    self.assertEqual(result.stdout.count(b"Choose what to clear:"), 1)
                    self.assertTrue((self.outputs / "imagebuilder/fixture/sample.bin").is_file())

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
        self.assertEqual((self.root / "projects.txt").read_text().splitlines(),
                         ["IMAGE:fixture", "IMAGE:fixture.conf.inner"])
        self.assertFalse((self.outputs / "imagebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())


    def test_interactive_profile_metacharacters_do_not_execute_or_widen_scope(self):
        result = self.run_batch("SRC_ALL", "fixture",
                                ((self.profile_prompt(), "1&md X"), (self.profile_prompt(), "1"), (self.confirm_prompt(), "YES")),
                                select_profile=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"[ 1] fixture ", result.stdout)
        self.assertIn(b"[A] All profiles", result.stdout)
        self.assertFalse((self.root / "X").exists())
        self.assertFalse((self.outputs / "sourcebuilder/fixture").exists())
        self.assertTrue((self.outputs / "sourcebuilder/other/sample.bin").is_file())
        self.assertTrue((self.outputs / "imagebuilder/fixture/sample.bin").is_file())

    def test_invalid_interactive_input_followed_by_eof_does_not_remove_anything(self):
        result = self.run_batch("SRC_ALL", "fixture", ((self.profile_prompt(), "invalid"),), select_profile=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"[ 1] fixture ", result.stdout)
        self.assertIn(b"[A] All profiles", result.stdout)
        self.assertFalse((self.root / "X").exists())
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())

    def test_next_picker_after_full_reset_reflects_remaining_outputs(self):
        # Не возвращаемся на главный экран: в BAT после очистки остаёмся в подменю.
        (self.outputs / "sourcebuilder/fixture/manual_config").write_bytes(b"CONFIG_TEST=y\n")
        for choice, target, old, new in (("SRC_ALL", "1", "M·· | OI OS", "··· | OI ··"),
                                         ("IMG_ALL", "A", "··· | OI ··", "··· | ·· ··")):
            with self.subTest(choice=choice):
                result = self.run_batch(choice, "fixture",
                                        ((self.profile_prompt(), target), (self.confirm_prompt(), "YES")),
                                        select_profile=True)
                output = result.stdout.decode("utf-8", "replace")
                self.assertEqual(result.returncode, 0, output)
                before, after = output.split("NEXT_PICKER")
                self.assertIn(old, next(line for line in before.splitlines() if "[ 1] fixture " in line))
                self.assertIn(new, next(line for line in after.splitlines() if "[ 1] fixture " in line))

    def test_runtime_failure_is_nonzero_and_preserves_output(self):
        result = self.run_batch("SRC_ALL", "1", (), cli=True, runtime_status=42)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b"Cleanup stopped.", result.stderr)
        self.assertTrue((self.outputs / "sourcebuilder/fixture/sample.bin").is_file())
        self.assertTrue((self.outputs / "sourcebuilder/other/sample.bin").is_file())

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
        self.assertEqual(actions.count("call :FULL_RESET_OUTPUT\nif errorlevel 1 goto CLEAN_OUTPUT_ERROR"), 1)
        self.assertIn(":CLEAN_FULL_RESET\ncall :CLEAN_RUNTIME_TARGETS\n"
                      "if errorlevel 1 goto CLEAN_RUNTIME_ERROR\ncall :FULL_RESET_OUTPUT", actions)
        self.assertNotRegex(actions, r"(?m)^ +echo [^\n]* \(Full\)\.\.\.")
        self.assertIn('call :ADD_FILE "system/cleanup_output.ps1"', (ROOT / "_packer.bat").read_text())

    def test_cleanup_resolves_exact_compose_labels_and_checks_engine_errors(self):
        block = BAT.split("\n:CLEAN_RUNTIME_PROJECT\n", 1)[1].split("\n:EXEC_SRC_SOFT\n", 1)[0]
        self.assertIn("com.docker.compose.project", block)
        self.assertIn("io.podman.compose.project", block)
        self.assertIn("'label='+$key+'='+$project", block)
        self.assertNotIn("name=^", block)
        self.assertIn("CLEAN_VOLUME_OWNERSHIP_UNKNOWN", block)
        self.assertIn("CLEAN_RUNTIME_COMMAND_FAILED", block)


@unittest.skipUnless(PS, "PowerShell required")
class ResetRuntime(FullResetFixture):
    def run_runtime(self, failure="", engine="docker", ownership="exact", project="srcbuild_fixture", tag="src-workdir"):
        section = BAT.split("\n:CLEAN_RUNTIME_PROJECT\n", 1)[1].split("\n:EXEC_SRC_SOFT\n", 1)[0]
        command_parts = re.findall(r'(?m)^    "([^"\n]+)"(?: \^)?$', section)
        self.assertEqual(len(command_parts), 9)
        script = self.root / "cleanup-test.ps1"
        script.write_text(" ".join(command_parts), encoding="utf-8")
        log = self.root / "calls.jsonl"
        fake = self.root / "fake-runtime.py"
        fake.write_text(
            "import json, os, sys\n"
            "args = sys.argv[1:]\n"
            "with open(os.environ['FAKE_LOG'], 'a', encoding='utf-8') as fp:\n"
            "    print(json.dumps(args), file=fp)\n"
            "kind = ' '.join(args[:2])\n"
            "if kind == os.environ.get('FAKE_FAILURE'): sys.exit(42)\n"
            "prefix = os.environ['CLEAN_COMPOSE_PROJECT']\n"
            "tag = os.environ['CLEAN_VOLUME_TAGS']\n"
            "if kind == 'volume ls' and os.environ['FAKE_OWNERSHIP'] != 'absent':\n"
            "    if '--filter' not in args: print(prefix+'_'+tag); print(prefix+'2_'+tag)\n"
            "    elif args[-1] == 'label=com.docker.compose.project='+prefix and os.environ['FAKE_OWNERSHIP'] == 'exact': print(prefix+'_'+tag)\n"
            "if os.environ['FAKE_OWNERSHIP'] != 'absent' and args[:3] == ['ps','-aq','--filter'] and args[-1] in ('label=com.docker.compose.project='+prefix, 'label=io.podman.compose.project='+prefix): print('aaaabbbbcccc')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            runner = self.root / f"{engine}.bat"
            runner.write_bytes((f'@echo off\r\n"{sys.executable}" -B "%~dp0fake-runtime.py" %*\r\n'
                                'exit /b %errorlevel%\r\n').encode())
        else:
            runner = self.root / engine
            runner.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{fake}" "$@"\n')
            runner.chmod(0o700)
        env = os.environ | {
            "CONTAINER_EXE": str(runner), "CLEAN_COMPOSE_PROJECT": project,
            "CLEAN_VOLUME_TAGS": tag, "FAKE_LOG": str(log),
            "FAKE_FAILURE": failure, "FAKE_OWNERSHIP": ownership, "CLEAN_PROFILE": "fixture",
            "L_LOCK_REL": "Releasing containers for", "L_VOL_SEARCH_PROF": "Searching volume for profile:",
            "L_VOL_DEL": "Removed volume", "L_R_NOTHING": "Nothing to clean.",
        }
        result = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                env=env, cwd=self.root, capture_output=True, timeout=25)
        self.assertTrue(log.is_file(), (result.stdout, result.stderr))
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        return result, calls

    def test_exact_project_and_volume_mutations_only(self):
        result, calls = self.run_runtime()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(["ps", "-aq", "--filter", "label=com.docker.compose.project=srcbuild_fixture"], calls)
        self.assertEqual([x for x in calls if x[0] == "rm" or x[:2] == ["volume", "rm"]],
                         [["rm", "-f", "aaaabbbbcccc"], ["volume", "rm", "srcbuild_fixture_src-workdir"]])

    def test_success_reports_only_resources_actually_removed(self):
        result, _ = self.run_runtime(project="build_fixture", tag="imagebuilder-cache")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"Releasing containers for fixture", result.stdout)
        self.assertIn(b"aaaabbbbcccc", result.stdout)
        self.assertIn(b"Removed volume build_fixture_imagebuilder-cache", result.stdout)
        self.assertNotIn(b"build_fixture2_imagebuilder-cache", result.stdout)

    def test_empty_profile_reports_nothing_to_clean(self):
        result, calls = self.run_runtime(ownership="absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"fixture: Nothing to clean.", result.stdout)
        self.assertNotIn(b"Removed volume", result.stdout)
        self.assertFalse(any(x[0] == "rm" or x[:2] == ["volume", "rm"] for x in calls))

    def test_podman_checks_both_abis_and_deduplicates_container_ids(self):
        result, calls = self.run_runtime(engine="podman")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(["ps", "-aq", "--filter", "label=io.podman.compose.project=srcbuild_fixture"], calls)
        self.assertEqual(calls.count(["rm", "-f", "aaaabbbbcccc"]), 1)

    def test_runtime_discovery_failure_stops_before_removal(self):
        result, calls = self.run_runtime(failure="volume ls")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"CLEAN_RUNTIME_COMMAND_FAILED", result.stderr)
        self.assertEqual(calls, [["volume", "ls", "-q"]])

    def test_unowned_exact_volume_stops_before_removal(self):
        result, calls = self.run_runtime(ownership="unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"CLEAN_VOLUME_OWNERSHIP_UNKNOWN", result.stderr)
        self.assertFalse(any(x[0] == "rm" or x[:2] == ["volume", "rm"] for x in calls))

    def test_removal_failure_is_reported(self):
        result, calls = self.run_runtime(failure="volume rm")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls[-1], ["volume", "rm", "srcbuild_fixture_src-workdir"])
        self.assertIn(b"aaaabbbbcccc", result.stdout)
        self.assertNotIn(b"Removed volume", result.stdout)
        self.assertIn(b"srcbuild_fixture_src-workdir", result.stderr)
        self.assertIn(b"CLEAN_RUNTIME_COMMAND_FAILED", result.stderr)
