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
