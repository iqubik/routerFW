#!/usr/bin/env python3
# file: tests/test_ib_package_staging.py
"""Exercise the actual Image Builder package stage in a disposable SDK."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


class ImageBuilderPackageStaging(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.inputs = self.root / "input"
        self.packages = self.root / "packages"
        self.inputs.mkdir()
        self.packages.mkdir()
        # A bundled APK must not conceal a failed copy of the user's APK.
        (self.packages / "base.apk").write_bytes(b"bundled")
        (self.packages / "packages.adb").write_bytes(b"old index")
        apk = self.root / "staging_dir/host/bin/apk"
        apk.parent.mkdir(parents=True)
        apk.write_bytes(b'#!/bin/sh\nprintf "%s\\n" "$*" >> checked\n')
        apk.chmod(0o755)

    def invoke(self, prelude=""):
        source = (ROOT / "system/ib_builder.sh").read_text(encoding="utf-8")
        stage = source.split("# BEGIN IB PACKAGE STAGING\n", 1)[1].split("# END IB PACKAGE STAGING", 1)[0]
        stage = stage.replace("/input_packages", "input")
        script = (
            "set -e\n"
            'hui() { printf "%s\\n" "$*"; }\n'
            'error() { echo "$*" >&2; exit 1; }\n'
            'log() { echo "$*"; }\n'
            'warn() { echo "$*" >&2; }\n'
            + prelude + "\n" + stage + 'echo READY\n'
        )
        return subprocess.run([bash_executable(), "-c", script], cwd=self.root, timeout=15,
                              capture_output=True, text=True, env=bash_environment())

    def test_copy_failure_with_bundled_apk_stops_before_validation(self):
        (self.inputs / "requested.apk").write_bytes(b"local")
        result = self.invoke("cp() { return 1; }")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Ib_PackageCopy", result.stderr)
        self.assertFalse((self.root / "checked").exists())

    def test_empty_input_is_not_silently_removed(self):
        for suffix in ("apk", "ipk"):
            with self.subTest(suffix=suffix):
                package = self.inputs / ("empty." + suffix)
                package.touch()
                result = self.invoke()
                package.unlink()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("Ib_PackageInvalid " + package.name, result.stderr)

    def test_cannot_invalidate_stale_ipk_index(self):
        (self.inputs / "example.ipk").write_bytes(b"ipk")
        (self.packages / "Packages").write_bytes(b"old")
        result = self.invoke("rm() { return 1; }")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Ib_PackageIndex", result.stderr)

    def test_ipk_copy_refreshes_only_ipk_indexes(self):
        (self.inputs / "legacy.ipk").write_bytes(b"ipk")
        (self.root / "repositories.conf").write_bytes(b"option check_signature\nsrc example\n")
        indexes = ("Packages", "Packages.gz", "Packages.manifest", "Packages.sig")
        for index in indexes:
            (self.packages / index).write_bytes(b"old")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.packages / "legacy.ipk").read_bytes(), b"ipk")
        for index in indexes:
            self.assertFalse((self.packages / index).exists())
        self.assertEqual((self.packages / "packages.adb").read_bytes(), b"old index")
        self.assertEqual((self.root / "repositories.conf").read_bytes(), b"src example\n")

    def test_empty_input_preserves_sdk_and_success_refreshes_only_apk_index(self):
        (self.packages / "Packages").write_bytes(b"old")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.packages / "packages.adb").is_file())
        (self.inputs / "requested.apk").write_bytes(b"local")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.packages / "packages.adb").exists())
        self.assertEqual((self.packages / "Packages").read_bytes(), b"old")
        self.assertEqual((self.packages / "requested.apk").read_bytes(), b"local")
        self.assertEqual(set((self.root / "checked").read_text().splitlines()),
                         {"adbdump packages/base.apk", "adbdump packages/requested.apk"})
