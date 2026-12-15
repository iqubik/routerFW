#!/usr/bin/env python3
# file: tests/test_ib_package_staging.py
"""Exercise the actual Image Builder package stage in a disposable SDK."""
from pathlib import Path
import os
import shutil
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

    def apply_apk_makefile_compat(self):
        source = (ROOT / "system/ib_builder.sh").read_text(encoding="utf-8")
        stage = source.split("# BEGIN IB APK MAKEFILE COMPAT\n", 1)[1].split("# END IB APK MAKEFILE COMPAT", 1)[0]
        command = [bash_executable(), "-c", 'error() { echo "$*" >&2; exit 1; }; hui() { echo "$*"; };\n' + stage]
        return subprocess.run(command, cwd=self.root, env=bash_environment(), timeout=10,
                              capture_output=True, check=True)

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"),
                         "GNU Make ABI regression runs on Linux/WSL")
    def test_apk_abi_suffix_ignores_neighboring_tags_without_dropping_the_abi(self):
        makefile = self.root / "Makefile"
        makefile.write_bytes(
            b"APK=staging_dir/host/bin/apk\n"
            b"define GetABISuffix\n"
            b"$(shell $(APK) query --fields tags --match provides $(1) | grep openwrt:abiversion | awk -F= '{print $$2; exit}')\n"
            b"endef\n"
            b"probe:\n\t@printf '%s\\n' 'libubus$(call GetABISuffix,libubus)=2' 'plain$(call GetABISuffix,plain)' 'libfoo$(call GetABISuffix,libfoo)'\n"
        )
        apk = self.root / "staging_dir/host/bin/apk"
        apk.write_bytes(
            b"#!/bin/sh\ncase \"$*\" in\n"
            b'  *libubus) echo "Tags: openwrt:abiversion=20251202 openwrt:section=libs";;\n'
            b'  *plain) echo "Tags: openwrt:section=utils";;\n'
            b'  *libfoo) echo "Tags: openwrt:section=libs unrelated:openwrt:abiversion=bogus openwrt:abiversion=1.2~rc1";;\n'
            b"  *) exit 99;;\nesac\n"
        )
        def make_probe():
            return subprocess.check_output(["make", "-s", "probe"], cwd=self.root, timeout=10).splitlines()

        self.assertIn(b"openwrt:section", make_probe()[0])
        self.apply_apk_makefile_compat()
        self.assertEqual(make_probe(), [b"libubus20251202=2", b"plain", b"libfoo1.2~rc1"])
        patched = makefile.read_bytes()
        self.apply_apk_makefile_compat()
        self.assertEqual(makefile.read_bytes(), patched)

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"),
                         "GNU Make version-pin regression runs on Linux/WSL")
    def test_apk_version_pins_are_local_to_each_package(self):
        makefile = self.root / "Makefile"
        # Exact upstream FormatPackages, plus an already-correct ABI helper:
        # each compatibility change must be independently applicable.
        original = b"""define GetABISuffix
$(if $(filter libu,$(1)),20251202)
endef
define FormatPackages
$(strip $(foreach pkg,$(strip $(subst ",,$(1))),
  $(eval pkg_name:=$(firstword $(subst =, ,$(pkg))))
  $(if $(findstring =,$(pkg)),$(eval pkg_ver:==$(lastword $(subst =, ,$(pkg)))))
  $(pkg_name)$(call GetABISuffix,$(pkg_name))$(pkg_ver)
))
endef
probe:
	@printf '%s\\n' '$(call FormatPackages,foo=1.2-r1 bar)' '$(call FormatPackages,bar foo=1.2-r1)' '$(call FormatPackages,libu baz=3~rc1 libu=2 bar)' '$(call FormatPackages,bar)'
"""
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                makefile.write_bytes(original.replace(b"\n", eol))
                def probe():
                    return subprocess.check_output(["make", "-s", "probe"], cwd=self.root,
                                                   timeout=10).splitlines()
                self.assertEqual(probe()[0], b"foo=1.2-r1 bar=1.2-r1")
                self.apply_apk_makefile_compat()
                self.assertEqual(probe(), [b"foo=1.2-r1 bar", b"bar foo=1.2-r1",
                                           b"libu20251202 baz=3~rc1 libu20251202=2 bar", b"bar"])
                patched = makefile.read_bytes()
                self.assertEqual(patched.count(eol), original.count(b"\n"))
                self.assertTrue(patched.startswith(original.split(b"define FormatPackages")[0].replace(b"\n", eol)))
                self.apply_apk_makefile_compat()
                self.assertEqual(makefile.read_bytes(), patched)

    @unittest.skipIf(os.name == "nt", "embedded Python and APK SDK behavior runs on Linux/WSL")
    def test_apk_makefile_compat_leaves_custom_format_unchanged(self):
        makefile = self.root / "Makefile"
        original = b"define FormatPackages\n  $(strip $(1))\nendef\n"
        makefile.write_bytes(original)
        self.apply_apk_makefile_compat()
        self.assertEqual(makefile.read_bytes(), original)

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
