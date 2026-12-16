"""Offline regression for firmware artifact validation."""

import hashlib
import importlib.util
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import shutil
import sys
import subprocess
import tempfile
import unittest
from unittest import mock

import temp_support
sys.dont_write_bytecode = True

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_build.py"
SPEC = importlib.util.spec_from_file_location("routerfw_validate_build", SCRIPT)
assert SPEC and SPEC.loader
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)


class FirmwareValidationTests(unittest.TestCase):
    def test_quick_and_full_verification_reject_malformed_package_metadata(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)
            manifest = output / "image.manifest"
            for body, expected in (("base-files", False), ("base-files - ", False),
                                   ("base-files - 1\nbase-files - 1", False),
                                   ("base-files - 1", True)):
                manifest.write_text(body + "\n", encoding="utf-8-sig")
                for quick in (False, True):
                    with self.subTest(body=body, quick=quick):
                        results = dict((name, ok) for name, ok, _ in
                                       validator.verify(output, None, metadata_only=quick))
                        self.assertIs(results["package manifest"], expected)


    def test_manifest_module_resolves_in_flat_audit_container_layout(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            mount = root / "repo/scripts/validate_build.py"
            mount.parent.mkdir(parents=True)
            shutil.copyfile(SCRIPT, mount)
            flat = root / "opt/routerfw-audit"
            flat.mkdir(parents=True)
            shutil.copyfile(SCRIPT.parent / "firmware_audit/package_manifest.py", flat / "package_manifest.py")
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c",
                 "import runpy,sys; sys.path.insert(0,sys.argv[1]); "
                 "assert callable(runpy.run_path(sys.argv[2])['read_package_manifest'])",
                 str(flat), str(mount)],
                cwd=root, capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_explicit_package_exclusion_overrides_positive_selection(self):
        expected, excluded = validator.profile_packages({"SRC_PACKAGES": "keep remove -remove"})
        self.assertEqual(expected, {"keep"})
        self.assertEqual(excluded, {"remove"})

    def test_profile_package_parser_handles_continuations_and_libustream_abi_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "profiles").mkdir()
            profile = root / "profiles" / "demo.conf"
            profile.write_text('PROFILE_NAME="demo"\nTARGET_PROFILE="demo"\n'
                               'COMMON_LIST="base-files dnsmasq libustream-wolfssl libustream-openssl \\\nkmod-usb2"\n'
                               'IMAGE_PKGS="$COMMON_LIST"\nSRC_PACKAGES="$IMAGE_PKGS"\n', encoding="utf-8")
            output = root / "output"
            output.mkdir()
            image = output / "demo.bin"
            image.write_bytes(b"firmware")
            manifest = output / "demo.manifest"
            manifest.write_text("base-files - 1\ndnsmasq-full - 1\nlibustream-wolfssl20201210 - 1\n"
                                "libustream-openssl20201210 - 1\nkmod-usb2 - 1\n",
                                encoding="utf-8")
            metadata = {"profiles": {"demo": {"images": [{"name": image.name,
                        "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}}}
            metadata_file = output / "profiles.json"
            metadata_file.write_text(json.dumps(metadata), encoding="utf-8")
            snapshot = {"profile_id": "demo", "target_profile": "demo",
                        "profile_sha256": hashlib.sha256(profile.read_bytes()).hexdigest()}
            snapshot_file = output / validator.SNAPSHOT
            snapshot_file.write_text(json.dumps(snapshot), encoding="utf-8")
            sums = output / "sha256sums"
            files = (image, manifest, metadata_file, snapshot_file)
            sums.write_text("".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()} *{path.name}\n" for path in files),
                encoding="utf-8")
            original_root = validator.ROOT
            validator.ROOT = root
            try:
                checks = dict((name, ok) for name, ok, _ in
                              validator.verify(output, "demo", strict_profile=True))
            finally:
                validator.ROOT = original_root
            self.assertTrue(checks["current profile packages"])

    def test_strict_packages_follow_the_builder_and_assignment_order(self):
        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(validator, "ROOT", Path(scratch)):
            root = Path(scratch)
            (root / "profiles").mkdir()
            profile = root / "profiles" / "demo.conf"
            output = root / "artifacts"
            output.mkdir()
            config = output / "config.buildinfo"
            config.write_text("CONFIG_TARGET_demo=y\n", encoding="utf-8")
            profile.write_text('COMMON="base"\nIMAGE_PKGS="$COMMON $SRC_PACKAGES ib -skip"\n'
                               'SRC_PACKAGES="$COMMON sb"\nCOMMON="later"\n', encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            for mode, wanted, other in (("imagebuilder", "ib", "sb"), ("sourcebuilder", "sb", "ib")):
                for names, passed in ((["base", wanted], True), (["base", other], False),
                                      (["base", wanted, "skip"], mode == "sourcebuilder")):
                    with self.subTest(mode=mode, names=names):
                        (output / "demo.manifest").write_text(
                            "".join(f"{name} - 1\n" for name in names), encoding="utf-8")
                        validator.finalize(capture, output, mode, config)
                        checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, "demo", True)}
                        self.assertEqual(checks["current profile packages"][0], passed, checks)

    def test_package_fallback_is_mode_specific(self):
        values = {"PKGS": "old-ib", "IMAGE_PKGS": "", "SRC_PACKAGES": "sb"}
        self.assertEqual(validator.profile_packages(values, "imagebuilder"), ({"old-ib"}, set()))
        self.assertEqual(validator.profile_packages(values), ({"sb"}, set()))
        self.assertEqual(validator.profile_packages({"IMAGE_PKGS": "ib"}, "sourcebuilder"), (set(), set()))

    def test_strict_source_block_checks_inline_disabled_and_package_symbols(self):
        with tempfile.TemporaryDirectory() as scratch, mock.patch.object(validator, "ROOT", Path(scratch)):
            root = Path(scratch)
            (root / "profiles").mkdir()
            profile = root / "profiles/demo.conf"
            output = root / "output"
            output.mkdir()
            config = output / "build.config"
            capture = root / "capture.json"
            for block, broken, repaired, symbol in (
                    ("'CONFIG_TARGET_demo=y'", "CONFIG_TARGET_other=y", "CONFIG_TARGET_demo=y", "CONFIG_TARGET_demo"),
                    ("'CONFIG_PACKAGE_kmod-usb-core=y\n# CONFIG_DEBUG is not set'",
                     "CONFIG_PACKAGE_kmod-usb-core=y\nCONFIG_DEBUG=y",
                     "CONFIG_PACKAGE_kmod-usb-core=y\n# CONFIG_DEBUG is not set", "CONFIG_DEBUG"),
                    ('"CONFIG_PACKAGE_libstdcpp++=y\\nCONFIG_PACKAGE_pkg-1.0=y"',
                     "CONFIG_PACKAGE_libstdcpp++=y", "CONFIG_PACKAGE_libstdcpp++=y\nCONFIG_PACKAGE_pkg-1.0=y",
                     "CONFIG_PACKAGE_pkg-1.0")):
                with self.subTest(symbol=symbol):
                    profile.write_text(f"export SRC_EXTRA_CONFIG={block}\n", encoding="utf-8")
                    validator.capture(profile, "demo", [], capture)
                    for text, expected in ((broken, False), (repaired, True)):
                        config.write_text(text + "\n", encoding="utf-8")
                        validator.finalize(capture, output, "sourcebuilder", config)
                        checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, "demo", True)}
                        self.assertTrue(checks["full Source Builder config snapshot"][0])
                        ok, detail = checks["current profile build options"]
                        self.assertEqual(ok, expected, detail)
                        if not expected:
                            self.assertIn(symbol, detail)

    def test_source_block_does_not_bleed_into_ib_or_keep_overridden_values(self):
        text = ("CONFIG_STANDALONE=y\n# CONFIG_IGNORED is not set\n"
                "SRC_EXTRA_CONFIG='CONFIG_OLD=y'\n"
                "SRC_EXTRA_CONFIG='CONFIG_DEVICE_a-b=y\n# CONFIG_DEBUG is not set' # active\n")
        self.assertEqual(validator.profile_kconfig_options(text, "imagebuilder"), {"CONFIG_STANDALONE": "y"})
        self.assertEqual(validator.profile_kconfig_options(text, "sourcebuilder"),
                         {"CONFIG_STANDALONE": "y", "CONFIG_DEVICE_a-b": "y", "CONFIG_DEBUG": "n"})

    def test_menuconfig_literal_apostrophes_survive_source_block_validation(self):
        exported = r"""SRC_EXTRA_CONFIG='CONFIG_VERSION_DIST="Joe'\''s '\''Net'\''"
CONFIG_PACKAGE_wifi-tools=y'"""
        self.assertEqual(validator.profile_kconfig_options(exported, "sourcebuilder"), {
            "CONFIG_VERSION_DIST": "\"Joe's 'Net'\"",
            "CONFIG_PACKAGE_wifi-tools": "y",
        })
        self.assertEqual(validator.profile_kconfig_options(exported, "imagebuilder"), {})
        with self.assertRaisesRegex(ValueError, "unsupported"):
            validator.profile_kconfig_options("SRC_EXTRA_CONFIG='CONFIG_VALUE=one'other", "sourcebuilder")

    def test_dynamic_source_block_is_not_silently_counted_as_verified(self):
        text = 'SRC_EXTRA_CONFIG="$OTHER"\n'
        with self.assertRaisesRegex(ValueError, "dynamic SRC_EXTRA_CONFIG"):
            validator.profile_kconfig_options(text, "sourcebuilder")
        self.assertEqual(validator.profile_kconfig_options(text, "imagebuilder"), {})

    def test_both_build_modes_publish_snapshot_support(self):
        root = Path(__file__).resolve().parents[1]
        for compose in ("docker-compose.yaml", "docker-compose-src.yaml"):
            text = (root / "system" / compose).read_text(encoding="utf-8")
            self.assertNotIn("validate_build.py", text)
        for script in ("ib_builder.sh", "src_builder.sh"):
            text = (root / "system" / script).read_text(encoding="utf-8")
            self.assertIn("snapshot_runtime capture", text)
            self.assertIn("snapshot_runtime finalize", text)
            self.assertIn('"rootfs_overlay": overlay_inventory(overlay)', text)
            self.assertIn('"hooks": {"present": hook_file.is_file()', text)
            if script == "ib_builder.sh":
                export = text.split("# BEGIN IB ARTIFACT EXPORT", 1)[1].split(
                    "# END IB ARTIFACT EXPORT", 1)[0]
                self.assertLess(export.index('cp -- .config "$stage/config.buildinfo"'),
                                export.index('snapshot_runtime finalize'))
                self.assertLess(export.index('snapshot_runtime finalize'), export.index('mv -nT'))
                self.assertIn('ib_export_artifacts bin/targets "$TARGET_DIR"', text)
        self.assertNotIn("scripts/validate_build.py", (root / "_packer.sh").read_text(encoding="utf-8"))
        self.assertNotIn("scripts/validate_build.py", (root / "_packer.bat").read_text(encoding="utf-8-sig"))
        for packer in ("_packer.sh", "_packer.bat"):
            text = (root / packer).read_text(encoding="utf-8-sig" if packer.endswith(".bat") else "utf-8")
            self.assertNotIn("scripts/firmware_audit/", text)
            self.assertNotIn("scripts/audit_firmware.py", text)

    def test_container_snapshot_runtime_is_embedded_in_builders(self):
        root = Path(__file__).resolve().parents[1]
        pattern = re.compile(
            r"snapshot_runtime\(\) \{\r?\npython3 -B - \"\$@\" "
            r"<<'PY_ROUTERFW_SNAPSHOT'\r?\n(.*?)\r?\nPY_ROUTERFW_SNAPSHOT\r?\n\}",
            re.DOTALL,
        )
        for name, mode in (("ib_builder.sh", "imagebuilder"),
                           ("src_builder.sh", "sourcebuilder")):
            with self.subTest(builder=name), tempfile.TemporaryDirectory(prefix="routerfw-runtime-") as scratch:
                work = Path(scratch)
                source = (root / "system" / name).read_text(encoding="utf-8")
                match = pattern.search(source)
                self.assertIsNotNone(match, name)
                helper = work / "snapshot_runtime.py"
                helper.write_text(match.group(1) + "\n", encoding="utf-8")
                profile = work / "profile.conf"
                profile.write_text('PROFILE_NAME="demo"\nTARGET_PROFILE="demo"\n', encoding="utf-8")
                inputs = work / "custom_files"
                inputs.mkdir()
                (inputs / "probe.txt").write_text("fixture\n", encoding="utf-8")
                hook = inputs / "hooks.sh"
                hook.write_text("#!/bin/sh\n", encoding="utf-8")
                overlay = work / "effective_files"
                overlay.mkdir()
                (overlay / "probe.txt").write_text("fixture\n", encoding="utf-8")
                output = work / "artifacts"
                output.mkdir()
                image = output / "demo.bin"
                image.write_bytes(b"firmware")
                config = output / "config.buildinfo"
                config.write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
                if mode == "sourcebuilder":
                    (output / "build.config").write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
                manifest = output / "demo.manifest"
                manifest.write_text("base-files - 1\n", encoding="utf-8")
                profiles = output / "profiles.json"
                profiles.write_text(json.dumps({"profiles": {"demo": {"images": [{
                    "name": image.name, "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "size": image.stat().st_size,
                }]}}}), encoding="utf-8")
                checksums = output / "sha256sums"
                checksums.write_text("upstream checksum list\n", encoding="utf-8")
                capture = work / "capture.json"
                base = [sys.executable, "-B", str(helper)]
                result = subprocess.run(
                    base + ["capture", str(profile), "demo", str(capture),
                            f"custom_files={inputs}"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                if mode == "sourcebuilder":
                    verify = base + ["verify", str(capture), str(profile), f"custom_files={inputs}"]
                    self.assertEqual(subprocess.run(verify, capture_output=True).returncode, 0)
                    probe = inputs / "probe.txt"
                    original = probe.read_bytes()
                    probe.write_bytes(b"changed while fetching")
                    rejected = subprocess.run(verify, capture_output=True)
                    self.assertNotEqual(rejected.returncode, 0, rejected)
                    self.assertIn(b"SOURCE_INPUTS_CHANGED: custom_files", rejected.stderr)
                    self.assertFalse((output / validator.SNAPSHOT).exists())
                    probe.write_bytes(original)
                result = subprocess.run(
                    base + ["finalize", str(capture), str(output), mode, str(config),
                            str(overlay), str(hook), "1" if mode == "sourcebuilder" else "0"],
                    capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                snapshot = json.loads((output / validator.SNAPSHOT).read_text(encoding="utf-8"))
                self.assertEqual(snapshot["mode"], mode)
                self.assertEqual(snapshot["inputs"]["custom_files"], validator.tree_hash(inputs))
                self.assertEqual(snapshot["rootfs_overlay"][0]["path"], "probe.txt")
                self.assertEqual(snapshot["hooks"]["present"], True)
                self.assertEqual(snapshot["hooks"]["executed"], mode == "sourcebuilder")
                results = validator.verify(output, None)
                self.assertTrue(all(ok for _, ok, _ in results), results)
                self.assertTrue((output / ".routerfw-upstream.sha256sums").is_file())

                snapshot_file = output / validator.SNAPSHOT
                snapshot_file.unlink()
                checks = {name: ok for name, ok, _ in validator.verify(output, None)}
                self.assertFalse(checks["build snapshot"])
                validator.finalize(capture, output, mode, config)

                profiles.unlink()
                checks = {name: ok for name, ok, _ in validator.verify(output, None)}
                self.assertFalse(checks["profiles.json"])
                profiles.write_text(json.dumps({"profiles": {"demo": {"images": [{
                    "name": image.name, "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "size": image.stat().st_size,
                }]}}}), encoding="utf-8")
                validator.finalize(capture, output, mode, config)

                manifest = output / "sha256sums"
                lines = manifest.read_text(encoding="utf-8").splitlines()
                lines[0] = "0" * 64 + lines[0][64:]
                manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
                checks = {name: ok for name, ok, _ in validator.verify(output, None)}
                self.assertFalse(checks["SHA256 manifest"])
                validator.finalize(capture, output, mode, config)

                metadata = json.loads(profiles.read_text(encoding="utf-8"))
                metadata["profiles"]["demo"]["images"][0]["sha256"] = "0" * 64
                profiles.write_text(json.dumps(metadata), encoding="utf-8")
                validator.finalize(capture, output, mode, config)
                checks = {name: ok for name, ok, _ in validator.verify(output, None)}
                self.assertTrue(checks["SHA256 manifest"])
                self.assertFalse(checks["profiles.json images"])

                profiles.write_text(json.dumps({"profiles": {"demo": {"images": [{
                    "name": image.name, "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "size": image.stat().st_size,
                }]}}}), encoding="utf-8")
                validator.finalize(capture, output, mode, config)
                image.write_bytes(b"firmwarE")
                checks = {name: ok for name, ok, _ in validator.verify(output, None)}
                self.assertFalse(checks["SHA256 manifest"])
                self.assertFalse(checks["profiles.json images"])

    def test_checks_manifest_profiles_and_image_bytes(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-validate-") as scratch:
            output = Path(scratch) / "artifacts"
            output.mkdir()
            image = output / "demo.bin"
            image.write_bytes(b"firmware")
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            (output / "config.buildinfo").write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
            (output / "profiles.json").write_text(json.dumps({
                "profiles": {"demo": {"images": [{"name": image.name,
                                                       "sha256": digest,
                                                       "size": image.stat().st_size}]}}
            }), encoding="utf-8")
            (output / "demo.manifest").write_text("base-files - 1\n", encoding="utf-8")
            (output / "sha256sums").write_text(
                f"{digest} *{image.name}\n"
                f"{hashlib.sha256((output / 'profiles.json').read_bytes()).hexdigest()} *profiles.json\n"
                f"{hashlib.sha256((output / 'demo.manifest').read_bytes()).hexdigest()} *demo.manifest\n",
                encoding="utf-8",
            )
            profile = Path(scratch) / "profile.conf"
            profile.write_text('PROFILE_NAME="demo"\nTARGET_PROFILE="demo"\n', encoding="utf-8")
            capture = Path(scratch) / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "sourcebuilder", output / "config.buildinfo")
            capture.unlink()
            results = validator.verify(output, None)
            self.assertTrue(all(ok for _, ok, _ in results), results)
            image.write_bytes(b"changed")
            self.assertFalse(all(ok for _, ok, _ in validator.verify(output, None)))

    def test_build_snapshot_records_profile_inputs_and_config(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-snapshot-") as scratch:
            root = Path(scratch)
            profile = root / "profile.conf"
            inputs = root / "overlay"
            output = root / "artifacts"
            capture = root / "capture.json"
            profile.write_text('PROFILE_NAME="demo"\n', encoding="utf-8")
            inputs.mkdir()
            (inputs / "probe.txt").write_text("fixture\n", encoding="utf-8")
            output.mkdir()
            (output / "config.buildinfo").write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
            validator.capture(profile, "demo", [f"custom_files={inputs}"], capture)
            validator.finalize(capture, output, "sourcebuilder", output / "config.buildinfo")
            snapshot = json.loads((output / validator.SNAPSHOT).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["profile_sha256"], hashlib.sha256(profile.read_bytes()).hexdigest())
            self.assertEqual(snapshot["inputs"]["custom_files"], validator.tree_hash(inputs))
            self.assertEqual(snapshot["config_sha256"], hashlib.sha256((output / "config.buildinfo").read_bytes()).hexdigest())
            self.assertIn("*routerfw-build-snapshot.json", (output / "sha256sums").read_text(encoding="utf-8"))

    def test_rejects_unrelated_profile_in_profiles_json(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-wrong-target-") as scratch:
            root = Path(scratch)
            (root / "profiles").mkdir()
            profile = root / "profiles" / "demo.conf"
            profile.write_text('TARGET_PROFILE="expected"\n', encoding="utf-8")
            output = root / "artifacts"
            output.mkdir()
            image = output / "image.bin"
            image.write_bytes(b"firmware")
            (output / "demo.manifest").write_text("base-files - 1\n", encoding="utf-8")
            (output / "profiles.json").write_text(json.dumps({"profiles": {
                "unrelated": {"images": [{"name": "image.bin", "size": 8,
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}
            }}), encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "sourcebuilder", None)
            with mock.patch.object(validator, "ROOT", root):
                checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, "demo")}
            self.assertFalse(checks["profiles.json images"][0], checks)
            self.assertIn("expected", checks["profiles.json images"][1])

    def test_checksum_escaping_requires_gnu_marker_and_known_sequences(self):
        digest = "a" * 64
        parse = validator._checksum_entry
        self.assertEqual(parse(digest + r" *dir\name.bin"), (digest, r"dir\name.bin"))
        self.assertEqual(parse("\\" + digest + r"  part\none\r.bin"), (digest, "part\none\r.bin"))
        for escaped in (r"bad\q.bin", "bad\\"):
            self.assertIsNone(parse("\\" + digest + " *" + escaped))

    def test_gnu_sha256sum_names_are_checked_and_covered_by_exact_name(self):
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch)
            data = b"firmware"
            digest = hashlib.sha256(data).hexdigest()
            name = "part\u2028one.bin"
            (output / name).write_bytes(data)
            manifest = f"{digest} *{name}\n"
            if sys.platform != "win32":
                name = "part\\name\none\r.bin"
                (output / name).write_bytes(data)
                manifest += "\\" + digest + r" *part\\name\none\r.bin" + "\n"
            (output / "sha256sums").write_text(manifest, encoding="utf-8")

            def check():
                return next(row[1:] for row in validator.verify(output, None) if row[0] == "SHA256 manifest")

            ok, detail = check()
            self.assertTrue(ok, detail)
            (output / name).write_bytes(b"changed")
            ok, detail = check()
            self.assertFalse(ok, detail)
            self.assertIn("hash mismatch", detail)

    def test_unlisted_nested_sha256sums_is_not_exempted(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-nested-sha-") as scratch:
            root = Path(scratch)
            profile = root / "profile.conf"
            profile.write_text('PROFILE_NAME="demo"\n', encoding="utf-8")
            output = root / "artifacts"
            output.mkdir()
            image = output / "image.bin"
            image.write_bytes(b"firmware")
            config = output / "config.buildinfo"
            config.write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
            (output / "demo.manifest").write_text("base-files - 1\n", encoding="utf-8")
            (output / "profiles.json").write_text(json.dumps({"profiles": {
                "demo": {"images": [{"name": image.name, "size": image.stat().st_size,
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}
            }}), encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "sourcebuilder", config)
            before = {name: ok for name, ok, _ in validator.verify(output, None)}
            self.assertTrue(before["SHA256 manifest"])
            nested = output / "nested" / "sha256sums"
            nested.parent.mkdir()
            nested.write_text("untracked entry\n", encoding="utf-8")
            after = {name: (ok, detail) for name, ok, detail in validator.verify(output, None)}
            self.assertFalse(after["SHA256 manifest"][0], after)
            self.assertIn("nested/sha256sums", after["SHA256 manifest"][1])

    def test_rejects_malformed_profile_metadata_without_crashing(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-bad-metadata-") as scratch:
            root = Path(scratch)
            output = root / "artifacts"
            output.mkdir()
            (output / "profiles.json").write_text(json.dumps({
                "profiles": {"demo": {"images": ["invalid-image-entry"]}}
            }), encoding="utf-8")
            (output / validator.SNAPSHOT).write_text(json.dumps({
                "profile_id": "demo", "target_profile": "demo"
            }), encoding="utf-8")
            checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, None)}
            self.assertFalse(checks["profiles.json images"][0], checks)
            self.assertIn("malformed", checks["profiles.json images"][1])

    def test_missing_config_hash_is_not_reported_as_verified(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-no-config-") as scratch:
            root = Path(scratch)
            profile = root / "demo.conf"
            profile.write_text('PROFILE_NAME="demo"\n', encoding="utf-8")
            output = root / "artifacts"
            output.mkdir()
            image = output / "image.bin"
            image.write_bytes(b"firmware")
            (output / "demo.manifest").write_text("base-files - 1\n", encoding="utf-8")
            (output / "profiles.json").write_text(json.dumps({"profiles": {
                "demo": {"images": [{"name": image.name, "size": 8,
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}
            }}), encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "imagebuilder", output / "missing-config")
            checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, None)}
            self.assertFalse(checks["build config snapshot"][0], checks)
            self.assertIn("hash missing", checks["build config snapshot"][1])


    def test_source_options_require_bound_full_config_and_match_disabled_export_contract(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-config-options-") as scratch:
            root = Path(scratch)
            (root / "profiles").mkdir()
            profile = root / "profiles" / "demo.conf"
            output = root / "artifacts"
            output.mkdir()
            capture = root / "capture.json"
            short = output / "config.buildinfo"
            full = output / "build.config"
            short.write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
            full.write_text("# CONFIG_CCACHE is not set\n", encoding="utf-8")
            profile.write_text("CONFIG_CCACHE=n\nCONFIG_IB=n\nCONFIG_IB_STANDALONE=n\nCONFIG_SDK=n\n",
                               encoding="utf-8")
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "sourcebuilder", short)
            snapshot_path = output / validator.SNAPSHOT
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            snapshot["build_config_sha256"] = validator.sha256(full)
            snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

            def checks():
                with mock.patch.object(validator, "ROOT", root):
                    return {name: (ok, detail) for name, ok, detail in validator.verify(output, "demo", True)}

            name = "current profile build options"
            self.assertTrue(checks()[name][0])
            for kind, symbol in (("imagebuilder", "CONFIG_IB"), ("sdk", "CONFIG_SDK")):
                archive = output / f"openwrt-{kind}-test.tar.zst"
                archive.write_bytes(b"fixture")
                ok, detail = checks()[name]
                self.assertFalse(ok)
                self.assertIn(symbol, detail)
                archive.unlink()
            with profile.open("a", encoding="utf-8") as file:
                file.write("CONFIG_UNKNOWN=n\n")
            self.assertIn("CONFIG_UNKNOWN", checks()[name][1])
            full.write_text("CONFIG_CCACHE=n\n", encoding="utf-8")
            values = checks()
            self.assertTrue(values["build config snapshot"][0])
            self.assertFalse(values["full Source Builder config snapshot"][0])
            self.assertFalse(values[name][0])
            self.assertIn("undetermined", values[name][1])

    def test_non_object_build_snapshot_fails_without_crashing(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-invalid-snapshot-") as scratch:
            output = Path(scratch) / "artifacts"
            output.mkdir()
            snapshot_file = output / validator.SNAPSHOT
            for value, detail in (([], "snapshot must contain a JSON object"),
                                  ({"mode": []}, "invalid snapshot builder mode"),
                                  ({"inputs": []}, "snapshot inputs must contain a JSON object")):
                with self.subTest(snapshot=value):
                    snapshot_file.write_text(json.dumps(value), encoding="utf-8")
                    checks = {name: (ok, message) for name, ok, message in validator.verify(output, None)}
                    self.assertFalse(checks["build snapshot"][0], checks)
                    self.assertEqual(checks["build snapshot"][1], detail)

    def test_profile_drift_warns_by_default_and_fails_in_strict_mode(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-profile-drift-") as scratch:
            root = Path(scratch)
            profile = root / "profiles" / "demo.conf"
            profile.parent.mkdir()
            profile.write_text('PROFILE_NAME="before"\n', encoding="utf-8")
            output = root / "artifacts"
            output.mkdir()
            config = output / "config.buildinfo"
            config.write_text("CONFIG_CCACHE=y\n", encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "sourcebuilder", config)
            profile.write_text('PROFILE_NAME="after"\n', encoding="utf-8")

            # Подменяем только дерево профилей. Для локализации нужен настоящий
            # корень проекта, даже если этот тест запущен первым в чистом процессе.
            with (mock.patch.object(validator, "ROOT", root),
                  mock.patch.object(sys, "path", [str(SCRIPT.parents[1]), *sys.path])):
                checks = {name: (ok, detail) for name, ok, detail in validator.verify(output, "demo")}
                self.assertTrue(checks["current profile"][0])
                self.assertTrue(checks["current profile"][1].startswith("profile drift:"))
                strict = {name: (ok, detail) for name, ok, detail in
                          validator.verify(output, "demo", strict_profile=True)}
                self.assertFalse(strict["current profile"][0])

                with mock.patch.object(sys, "argv", [str(SCRIPT), str(output), "--profile", "demo", "--json"]):
                    stream = StringIO()
                    with redirect_stdout(stream):
                        validator.main()
                    report = json.loads(stream.getvalue())
                profile_check = next(item for item in report if item["check"] == "current profile")
                self.assertEqual(profile_check["status"], "warning")

                with mock.patch.object(sys, "argv", [str(SCRIPT), str(output), "--profile", "demo", "--strict-profile"]):
                    stream = StringIO()
                    with redirect_stdout(stream):
                        validator.main()
                self.assertIn("FAIL | current profile | profile drift:", stream.getvalue())

    def test_imagebuilder_does_not_compare_sourcebuilder_kernel_options(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "tmp") as scratch:
            root = Path(scratch)
            profile = root / "profiles" / "demo.conf"
            profile.parent.mkdir()
            profile.write_text("SRC_EXTRA_CONFIG='CONFIG_CCACHE=y'\n", encoding="utf-8")
            output = root / "artifacts"
            output.mkdir()
            config = output / "config.buildinfo"
            config.write_text("CONFIG_TARGET_x=y\n", encoding="utf-8")
            capture = root / "capture.json"
            validator.capture(profile, "demo", [], capture)
            validator.finalize(capture, output, "imagebuilder", config)

            with mock.patch.object(validator, "ROOT", root):
                checks = {name: (ok, detail) for name, ok, detail in
                          validator.verify(output, "demo", strict_profile=True)}
            self.assertTrue(checks["current profile build options"][0])
            self.assertIn("not applicable", checks["current profile build options"][1])


if __name__ == "__main__":
    unittest.main()
