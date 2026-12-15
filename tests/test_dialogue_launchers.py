#!/usr/bin/env python3
"""Exercise the real Bash launcher before destructive or persistent actions."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401


REPO = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == "nt", "Bash dialogue and POSIX container stub are exercised on Linux")
class LauncherDialogueTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="routerfw-dialogue-")
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.bin = self.root / "stubs"
        self.bin.mkdir()
        (self.root / "profiles").mkdir()
        (self.root / "system/lang").mkdir(parents=True)
        for filename in ("_Builder.sh", "system/version.env", "system/lang/en.env"):
            shutil.copy2(REPO / filename, self.root / filename)
        self.profile = self.root / "profiles/fixture.conf"
        self.profile.write_text(
            'PROFILE_NAME="fixture"\nTARGET_PROFILE="fixture"\nSRC_TARGET="test"\n'
            'SRC_ARCH="test"\nSRC_BRANCH="openwrt-25.12"\n',
            encoding="utf-8",
        )
        self.docker_log = self.root / "docker-calls.log"
        docker = self.bin / "docker"
        docker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$ROUTERFW_DIALOGUE_TEST_LOG"\n')
        docker.chmod(0o755)
        self.ib_output = self.root / "firmware_output/imagebuilder/fixture"
        self.ib_output.mkdir(parents=True)
        (self.ib_output / "sample.bin").write_bytes(b"fixture")

    def invoke(self, stdin, *args):
        env = bash_environment(dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
            ROUTERFW_RUNTIME="docker", ROUTERFW_DIALOGUE_TEST_LOG=str(self.docker_log),
            PATH=str(self.bin) + os.pathsep + os.environ["PATH"], TERM="dumb"))
        return subprocess.run([bash_executable(), "./_Builder.sh", "--lang=EN", *args],
            text=True, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=10, cwd=self.root, env=env)

    def configure_cleanup_engine(self, *, fail="", unlabelled=False):
        docker = self.bin / "docker"
        docker.write_text("""#!/bin/sh
printf '%s\\n' "$*" >> "$ROUTERFW_DIALOGUE_TEST_LOG"
case "$*" in
  'ps -aq --filter label=com.docker.compose.project=build_fixture')
    [ '__FAIL__' = ps ] && exit 42
    printf '%s\\n' abcdef123456 ;;
  'ps -aq --filter label=com.docker.compose.project=build_neighbour')
    printf '%s\\n' bcdef1234567 ;;
  'volume ls -q')
    [ '__FAIL__' = list ] && exit 42
    printf '%s\\n' build_fixture_imagebuilder-cache build_fixture_neighbour_imagebuilder-cache srcbuild_fixture_src-workdir ;;
  'volume ls -q --filter label=com.docker.compose.project=build_fixture')
    [ '__UNLABELLED__' = yes ] || printf '%s\\n' build_fixture_imagebuilder-cache ;;
  'rm -f abcdef123456')
    [ '__FAIL__' = rm ] && exit 42 ;;
  'volume rm build_fixture_imagebuilder-cache')
    [ '__FAIL__' = volume ] && exit 42 ;;
esac
exit 0
""".replace("__FAIL__", fail).replace("__UNLABELLED__", "yes" if unlabelled else "no"))

    def test_full_reset_runtime_isolated_to_exact_project_and_mode(self):
        self.configure_cleanup_engine()
        (self.root / "profiles/fixture_neighbour.conf").write_bytes(self.profile.read_bytes())
        neighbour = self.ib_output.parent / "fixture_neighbour"
        neighbour.mkdir()
        (neighbour / "keep").touch()
        result = self.invoke("", "ib", "clean", "3", "fixture")
        self.assertEqual(result.returncode, 0, result.stdout)
        calls = self.docker_log.read_text().splitlines()
        self.assertIn("ps -aq --filter label=com.docker.compose.project=build_fixture", calls)
        self.assertIn("rm -f abcdef123456", calls)
        self.assertIn("volume rm build_fixture_imagebuilder-cache", calls)
        self.assertEqual([line for line in calls if line.startswith(("rm ", "volume rm"))],
                         ["rm -f abcdef123456", "volume rm build_fixture_imagebuilder-cache"])
        self.assertNotIn("name=^", "\n".join(calls))
        self.assertTrue((neighbour / "keep").is_file())
        self.assertFalse((self.ib_output / "sample.bin").exists())

    def test_runtime_failure_never_erases_output_or_reports_success(self):
        for fail in ("ps", "rm", "list", "volume", "unlabelled"):
            with self.subTest(stage=fail):
                self.configure_cleanup_engine(fail=fail, unlabelled=(fail == "unlabelled"))
                result = self.invoke("", "ib", "clean", "3", "fixture")
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("Cleanup stopped", result.stdout)
                self.assertNotIn("Full cleanup completed", result.stdout)
                self.assertTrue((self.ib_output / "sample.bin").is_file())

    def test_interactive_full_reset_preview_and_empty_confirmation_do_not_delete(self):
        result = self.invoke("c\n3\n1\n\n\n0\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Build output to remove: firmware_output/imagebuilder/fixture", result.stdout)
        self.assertIn("Cleanup cancelled. No data removed.", result.stdout)
        self.assertTrue((self.ib_output / "sample.bin").is_file())
        self.assertFalse(self.docker_log.exists())

    def test_interactive_all_profiles_preview_and_explicit_confirmation(self):
        result = self.invoke("c\n3\na\nYES\n\n0\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Build output to remove: firmware_output/imagebuilder/*", result.stdout)
        self.assertIn("every profile", result.stdout)
        self.assertFalse((self.ib_output / "sample.bin").exists(), result.stdout)
        self.assertTrue(self.profile.is_file())
        self.assertIn("volume ls", self.docker_log.read_text())

    def test_interactive_non_full_cleanup_for_all_needs_a_confirmation(self):
        result = self.invoke("c\n1\na\n\n\n0\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("imagebuilder-cache", result.stdout)
        self.assertIn("Cleanup cancelled. No data removed.", result.stdout)
        self.assertFalse(self.docker_log.exists())

    def test_interactive_single_profile_cleanup_requires_yes_before_runtime(self):
        self.configure_cleanup_engine()
        for action, answer in (("c\n1", ""), ("m\nc\n2", "N")):
            with self.subTest(action=action):
                result = self.invoke(f"{action}\n1\n{answer}\n\n0\n\n")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("Cleanup cancelled. No data removed.", result.stdout)
                self.assertFalse(self.docker_log.exists(), result.stdout)
        result = self.invoke("c\n1\n1\nYES\n\n0\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("volume rm build_fixture_imagebuilder-cache", self.docker_log.read_text().splitlines())
        self.assertTrue((self.ib_output / "sample.bin").is_file())

    def test_reset_refuses_output_ancestor_symlink_before_touching_volumes(self):
        outside = self.root / "outside"
        original = self.root / "firmware_output"
        original.rename(outside)
        original.symlink_to(outside, target_is_directory=True)
        result = self.invoke("", "ib", "clean", "3", "fixture")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Could not clear the selected build output.", result.stdout)
        self.assertTrue((outside / "imagebuilder/fixture/sample.bin").is_file())
        self.assertFalse(self.docker_log.exists())

    def test_reset_refuses_unrelated_all_named_profile_as_wildcard(self):
        self.profile.rename(self.root / "profiles/ALL.conf")
        result = self.invoke("", "ib", "clean", "3", "1")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertTrue((self.ib_output / "sample.bin").is_file())
        self.assertFalse(self.docker_log.exists())

    def test_invalid_cli_cleanup_does_not_stop_containers(self):
        result = self.invoke("", "ib", "clean", "6", "fixture")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(self.docker_log.exists())

    def test_full_source_reset_prints_saved_config_warning_on_cancel(self):
        saved = self.root / "firmware_output/sourcebuilder/fixture/manual_config"
        saved.parent.mkdir(parents=True)
        saved.write_text("CONFIG_TEST=y")
        result = self.invoke("m\nc\n6\n1\n\n\n0\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Any saved manual_config inside this output is also removed.", result.stdout)
        self.assertTrue(saved.exists())
        self.assertFalse(self.docker_log.exists())

    def test_existing_menuconfig_decline_leaves_profile_and_saved_config_unchanged(self):
        saved = self.root / "firmware_output/sourcebuilder/fixture/manual_config"
        saved.parent.mkdir(parents=True)
        original = self.profile.read_bytes()
        saved.write_bytes(b"CONFIG_TEST=y\n")
        result = self.invoke("\n", "src", "menuconfig", "1")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("firmware_output/sourcebuilder/fixture/manual_config", result.stdout)
        self.assertIn("Open the saved configuration? [y/N]", result.stdout)
        self.assertEqual(saved.read_bytes(), b"CONFIG_TEST=y\n")
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertFalse(self.docker_log.exists())

    def test_cli_numbered_cleanup_does_not_prompt(self):
        result = self.invoke("", "ib", "clean", "3", "1")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("to proceed. Enter alone cancels", result.stdout)
        self.assertFalse((self.ib_output / "sample.bin").exists(), result.stdout)


if __name__ == "__main__":
    unittest.main()
