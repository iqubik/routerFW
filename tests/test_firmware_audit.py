#!/usr/bin/env python3
# file: tests/test_firmware_audit.py
"""Safe, isolated regression tests for firmware rootfs auditing helpers."""
import hashlib
import json
import io
import gzip
import lzma
import struct
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zlib

import temp_support
from bash_runner import bash_environment, bash_executable
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "firmware_audit"))

from firmware_audit import check_custom_files, check_hooks, check_packages, check_vermagic, check_runtime
from firmware_audit import extract_rootfs, snapshot_rootfs
from firmware_audit.rootfs_inventory import inventory_sha256
import audit_firmware
import build_and_audit


class FirmwareAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="routerfw-audit-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_build_audit_uses_only_new_collection_and_propagates_audit_failure(self):
        profiles = self.root / "profiles"
        profiles.mkdir()
        (profiles / "my-router.conf").touch()
        output = self.root / "firmware_output/imagebuilder/my-router"
        (output / "old").mkdir(parents=True)
        def build(*args, **kwargs):
            (output / "concurrent-build").mkdir(exist_ok=True)
            return mock.Mock(returncode=0)

        def publish(*args, **kwargs):
            collection = output / ("run-" + kwargs["env"]["ROUTERFW_BUILD_RUN_ID"])
            collection.mkdir()
            (collection / "routerfw-build-snapshot.json").write_text("{}", encoding="utf-8")
            (collection / "router-sysupgrade.bin").touch()
            return mock.Mock(returncode=0)

        with mock.patch.object(audit_firmware, "ROOT", self.root), \
                mock.patch.object(build_and_audit, "require_docker", return_value="docker"), \
                mock.patch.object(build_and_audit.subprocess, "run", side_effect=build) as launcher, \
                mock.patch.object(audit_firmware, "run", return_value=1) as audit:
            with self.assertRaisesRegex(ValueError, "did not publish"):
                build_and_audit.build_and_audit("ib", "my-router", None)
            audit.assert_not_called()
            launcher.side_effect = publish
            self.assertEqual(build_and_audit.build_and_audit("ib", "my-router", None), 1)
            collection = output / ("run-" + launcher.call_args.kwargs["env"]["ROUTERFW_BUILD_RUN_ID"])
            audit.assert_called_once_with(collection, collection / "router-sysupgrade.bin", "my-router",
                                          docker_cli="docker")

    def test_build_audit_checks_docker_before_launching_builder(self):
        (self.root / "profiles").mkdir()
        (self.root / "profiles/my-router.conf").touch()
        with mock.patch.dict(build_and_audit.os.environ, {"WSL_DISTRO_NAME": ""}), \
                mock.patch.object(audit_firmware, "ROOT", self.root), \
                mock.patch.object(build_and_audit.subprocess, "run", side_effect=FileNotFoundError) as launch:
            with self.assertRaisesRegex(ValueError, "Docker is required"):
                build_and_audit.build_and_audit("ib", "my-router", None)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0][:2], ["docker", "info"])

    def test_image_selection_includes_rockchip_disk_images(self):
        image = self.root / "rockchip-ext4-sysupgrade.img.gz"
        image.touch()
        (self.root / "rockchip-sysupgrade.manifest").touch()
        self.assertEqual(audit_firmware.image_candidates(self.root), [image])

    def test_build_audit_falls_back_to_windows_docker_in_wsl(self):
        with mock.patch.dict(build_and_audit.os.environ, {"WSL_DISTRO_NAME": "Debian"}), \
                mock.patch.object(build_and_audit.subprocess, "run",
                                  side_effect=[mock.Mock(stdout="", stderr="no daemon"),
                                               mock.Mock(stdout="29.10.1")]) as launch:
            self.assertEqual(build_and_audit.require_docker(), "docker.exe")
            self.assertEqual([call.args[0][0] for call in launch.call_args_list], ["docker", "docker.exe"])

    def test_windows_docker_mounts_use_windows_paths_in_wsl(self):
        source = Path("/mnt/c/build inputs")
        with mock.patch.object(audit_firmware.sys, "platform", "linux"), \
                mock.patch.object(audit_firmware.subprocess, "check_output",
                                  return_value="C:\\build inputs\r\n") as translate:
            self.assertEqual(audit_firmware.docker_path(source, "docker.exe"), "C:\\build inputs")
            translate.assert_called_once_with(["wslpath", "-w", str(source)], text=True)
            self.assertEqual(audit_firmware.docker_path(source, "docker"), str(source))

    def test_windows_compose_bridge_passes_audit_run_id(self):
        source = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        function = source.split("\nwrite_compose_env_file() {\n", 1)[1].split("\n}\n", 1)[0]
        run_id = "1" * 32
        command = "write_compose_env_file() {\n" + function + "\n}\n"
        command += 'ROUTERFW_BUILD_RUN_ID="$1" write_compose_env_file compose.env && cat compose.env'
        result = build_and_audit.subprocess.run(
            [bash_executable(), "-c", command, "test", run_id],
            cwd=self.root, env=bash_environment(), capture_output=True, text=True, check=True,
        )
        self.assertIn(f"ROUTERFW_BUILD_RUN_ID={run_id}", result.stdout.splitlines())

    def test_non_interactive_audit_requires_an_unambiguous_image(self):
        for name in ("first-squashfs-sysupgrade.bin", "second-squashfs-sysupgrade.bin"):
            (self.root / name).touch()
        args = ["audit_firmware.py", str(self.root), "--non-interactive"]
        with mock.patch.object(sys, "argv", args), mock.patch.object(audit_firmware, "choose") as choose, mock.patch.object(audit_firmware, "run") as run:
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(audit_firmware.main(), 2)
            choose.assert_not_called()
            run.assert_not_called()
            args.extend(["--image", "first-squashfs-sysupgrade.bin"])
            run.return_value = 1
            self.assertEqual(audit_firmware.main(), 1)
            run.assert_called_once()
            run.reset_mock()
            args[1] = str(self.root / "second-squashfs-sysupgrade.bin")
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(audit_firmware.main(), 2)
            run.assert_not_called()

    def test_rootfs_snapshot_is_stable_and_records_files_and_links(self):
        root = self.root / "rootfs"
        (root / "etc").mkdir(parents=True)
        (root / "etc/config").write_text("router\n", encoding="utf-8")
        try:
            (root / "etc/link").symlink_to("config")
            has_link = True
        except OSError:
            has_link = False
        one = snapshot_rootfs.snapshot(root, self.root / "one.json")
        two = snapshot_rootfs.snapshot(root, self.root / "two.json")
        self.assertEqual(one["rootfs_tree_sha256"], two["rootfs_tree_sha256"])
        self.assertEqual({item["type"] for item in one["entries"]},
                         {"directory", "file", "symlink"} if has_link else {"directory", "file"})
        if has_link:
            self.assertEqual(next(item for item in one["entries"] if item["path"] == "etc/link")["target"], "config")

    def test_rootfs_snapshot_rejects_an_empty_extraction(self):
        empty = self.root / "empty-rootfs"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "empty directory"):
            snapshot_rootfs.snapshot(empty, self.root / "empty.json")

    def test_saved_prebuilt_rootfs_inventories_detect_runtime_permission_regression(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        outcomes = {}
        for scenario in ("b0", "b1"):
            inventory = json.loads((fixtures / f"{scenario}-rootfs-tree.json").read_text(encoding="utf-8"))
            elf_evidence = json.loads((fixtures / f"{scenario}-elf-evidence.json").read_text(encoding="utf-8"))
            self.assertEqual(inventory["rootfs_tree_sha256"], elf_evidence["rootfs_tree_sha256"])
            outcomes[scenario] = check_runtime.audit_inventory(inventory, elf_evidence["elfs"])
        self.assertTrue(outcomes["b0"]["ok"], outcomes["b0"])
        self.assertFalse(outcomes["b1"]["ok"])
        self.assertIn("/lib/libc.so mode 0700", outcomes["b1"]["detail"])
        self.assertIn("/lib/libgcc_s.so.1 mode 0600", outcomes["b1"]["detail"])

    def test_runtime_evaluator_rejects_non_searchable_library_directory(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        inventory = json.loads((fixtures / "b0-rootfs-tree.json").read_text(encoding="utf-8"))
        elf_evidence = json.loads((fixtures / "b0-elf-evidence.json").read_text(encoding="utf-8"))
        next(entry for entry in inventory["entries"] if entry["path"] == "lib")["mode"] = 0o700
        inventory["rootfs_tree_sha256"] = inventory_sha256(inventory["entries"])
        result = check_runtime.audit_inventory(inventory, elf_evidence["elfs"])
        self.assertFalse(result["ok"])
        self.assertIn("directory /lib lacks other-search permission", result["detail"])

    def test_runtime_evaluator_checks_intermediate_directories_before_symlink_resolution(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        inventory = json.loads((fixtures / "b0-rootfs-tree.json").read_text(encoding="utf-8"))
        elf_evidence = json.loads((fixtures / "b0-elf-evidence.json").read_text(encoding="utf-8"))
        inventory["entries"].append({"path": "private", "type": "directory", "mode": 0o700,
                                     "uid": 0, "gid": 0})
        inventory["entries"].append({"path": "private/alias", "type": "symlink", "mode": 0o777,
                                     "uid": 0, "gid": 0, "target": "/lib"})
        inventory["entry_count"] = len(inventory["entries"])
        elf_evidence["elfs"][0]["interpreter"] = "/private/alias/ld-musl-aarch64.so.1"
        inventory["rootfs_tree_sha256"] = inventory_sha256(inventory["entries"])
        result = check_runtime.audit_inventory(inventory, elf_evidence["elfs"])
        self.assertFalse(result["ok"])
        self.assertIn("directory /private lacks other-search permission", result["detail"])

    def test_runtime_evaluator_allows_root_only_dynamic_elf(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        inventory = json.loads((fixtures / "b0-rootfs-tree.json").read_text(encoding="utf-8"))
        elf_evidence = json.loads((fixtures / "b0-elf-evidence.json").read_text(encoding="utf-8"))
        executable = next(entry for entry in inventory["entries"]
                          if entry["path"] == "usr/sbin/wpad")
        executable["mode"] = 0o700
        inventory["rootfs_tree_sha256"] = inventory_sha256(inventory["entries"])
        result = check_runtime.audit_inventory(inventory, elf_evidence["elfs"])
        self.assertTrue(result["ok"], result)

    def test_runtime_evaluator_reports_static_only_rootfs_as_not_applicable(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        inventory = json.loads((fixtures / "b0-rootfs-tree.json").read_text(encoding="utf-8"))
        result = check_runtime.audit_inventory(inventory, [{"path": "bin/static-tool",
                                                             "interpreter": None, "needed": [],
                                                             "search_paths": []}])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "not_applicable")
        self.assertEqual(result["evidence"]["loader_check"], "not_applicable")

    def test_runtime_evaluator_resolves_symlinks_inside_the_firmware_root(self):
        fixtures = ROOT / "tests/acceptance/fixtures/prebuilt-runtime"
        inventory = json.loads((fixtures / "b0-rootfs-tree.json").read_text(encoding="utf-8"))
        elf_evidence = json.loads((fixtures / "b0-elf-evidence.json").read_text(encoding="utf-8"))
        loader = next(entry for entry in inventory["entries"]
                      if entry["path"] == "lib/ld-musl-aarch64.so.1")
        loader["target"] = "../../outside/ld-musl-aarch64.so.1"
        inventory["rootfs_tree_sha256"] = inventory_sha256(inventory["entries"])
        result = check_runtime.audit_inventory(inventory, elf_evidence["elfs"])
        self.assertFalse(result["ok"])
        self.assertIn("interpreter /lib/ld-musl-aarch64.so.1", result["detail"])
        self.assertIn("escaping path", result["detail"])

    def test_external_gcc_package_database_list_and_rootfs_agree(self):
        rootfs = self.root / "rootfs"
        database = rootfs / "lib/apk/db/installed"
        package_list = rootfs / "lib/apk/packages/libgcc1.list"
        runtime = rootfs / "lib/libgcc_s.so.1"
        database.parent.mkdir(parents=True)
        package_list.parent.mkdir(parents=True)
        runtime.parent.mkdir(parents=True, exist_ok=True)
        database.write_text("P:libgcc1\nV:14.3.0-r5\n\n", encoding="utf-8")
        package_list.write_text("./lib/libgcc_s.so.1\n", encoding="utf-8")
        runtime.write_bytes(b"runtime")
        inventory = snapshot_rootfs.snapshot(rootfs, self.root / "runtime-inventory.json")
        result = check_runtime.audit_external_toolchain_package(rootfs, inventory)
        self.assertTrue(result["ok"], result)

        other_runtime = rootfs / "lib/other.so"
        other_runtime.write_bytes(b"other")
        inventory = snapshot_rootfs.snapshot(rootfs, self.root / "runtime-inventory-with-other.so.json")
        package_list.write_text("./lib/other.so\n", encoding="utf-8")
        result = check_runtime.audit_external_toolchain_package(rootfs, inventory)
        self.assertFalse(result["ok"])
        self.assertIn("versioned libgcc runtime is absent", result["detail"])
        package_list.write_text("./lib/libgcc_s.so.1\n./lib/missing.so\n", encoding="utf-8")
        result = check_runtime.audit_external_toolchain_package(rootfs, inventory)
        self.assertFalse(result["ok"])
        self.assertIn("references missing rootfs entries", result["detail"])
        other_runtime.unlink()
        package_list.write_text("./lib/libgcc_s.so.1\n", encoding="utf-8")
        inventory = snapshot_rootfs.snapshot(rootfs, self.root / "runtime-inventory-with-runtime.json")

        database.write_text("P:other-package\nV:1\n\n", encoding="utf-8")
        result = check_runtime.audit_external_toolchain_package(rootfs, inventory)
        self.assertFalse(result["ok"])
        self.assertIn("libgcc1 APK database entry", result["detail"])
        database.write_text("P:libgcc1\nV:14.3.0-r5\n\n", encoding="utf-8")

        linker_script = rootfs / "lib/libgcc_s.so"
        linker_script.write_text("GROUP ( libgcc_s.so.1 -lgcc )\n", encoding="ascii")
        package_list.write_text("./lib/libgcc_s.so\n./lib/libgcc_s.so.1\n", encoding="utf-8")
        inventory = snapshot_rootfs.snapshot(rootfs, self.root / "runtime-inventory-with-script.json")
        result = check_runtime.audit_external_toolchain_package(rootfs, inventory)
        self.assertFalse(result["ok"])
        self.assertIn("linker script was packaged", result["detail"])

    def test_external_gcc_package_contract_is_not_applied_to_opkg(self):
        inventory = {"entries": []}
        with mock.patch.object(check_runtime, "installed_packages", return_value=({}, "opkg")):
            result = check_runtime.audit_external_toolchain_package(self.root / "rootfs", inventory)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "not_applicable")

    def test_custom_overlay_content_is_verified_against_rootfs(self):
        rootfs, custom = self.root / "rootfs", self.root / "custom_files/profile"
        (rootfs / "etc").mkdir(parents=True)
        custom.mkdir(parents=True)
        (rootfs / "etc/router").write_text("ok\n", encoding="utf-8")
        hook = custom / "hooks.sh"
        hook.write_text("#!/bin/sh\n", encoding="utf-8")
        from firmware_audit.common import sha256
        snapshot = {"rootfs_overlay": [{"path": "etc/router", "type": "file", "sha256": sha256(rootfs / "etc/router")}],
                    "hooks": {"sha256": sha256(hook)}}
        self.assertTrue(check_custom_files.audit(rootfs, snapshot, self.root / "custom_files", "profile")["ok"])
        (rootfs / "etc/router").write_text("corrupt\n", encoding="utf-8")
        self.assertFalse(check_custom_files.audit(rootfs, snapshot, self.root / "custom_files", "profile")["ok"])

    def test_legacy_overlay_fallback_ignores_host_permission_bits(self):
        rootfs, custom = self.root / "rootfs", self.root / "custom_files/profile"
        (rootfs / "etc").mkdir(parents=True)
        custom.mkdir(parents=True)
        (rootfs / "etc/router").write_text("payload\n", encoding="utf-8")
        (custom / "etc").mkdir()
        (custom / "etc/router").write_text("payload\n", encoding="utf-8")
        from firmware_audit.common import tree_hash
        legacy = {"mode": "imagebuilder", "inputs": {"custom_files": tree_hash(custom)}}
        result = check_custom_files.audit(rootfs, legacy, self.root / "custom_files", "profile")
        self.assertTrue(result["ok"], result)

    def test_hook_audit_distinguishes_executed_and_unexecuted_modes(self):
        hook = {"present": True, "sha256": "a" * 64}
        ib = check_hooks.audit({"hooks": {**hook, "executed": False}}, "imagebuilder")
        sb = check_hooks.audit({"hooks": {**hook, "executed": True}}, "sourcebuilder")
        old = check_hooks.audit({}, "sourcebuilder")
        malformed = check_hooks.audit({"inputs": []}, "sourcebuilder")
        self.assertEqual(ib["status"], "warning")
        self.assertTrue(sb["ok"])
        self.assertEqual(old["status"], "unverified")
        self.assertEqual(malformed["status"], "unverified")

    def test_imagebuilder_executed_hook_is_not_just_a_warning(self):
        from firmware_audit.run_audit import audit_status
        hook = {"present": True, "executed": True, "sha256": "a" * 64}
        result = check_hooks.audit({"hooks": hook}, "imagebuilder")
        self.assertEqual(result["status"], "fail")
        self.assertEqual(audit_status([result]), "fail")

    def test_package_audit_rejects_conflicting_versions_in_each_input(self):
        rootfs = self.root / "rootfs"
        manifest = self.root / "image.manifest"
        for name, row in (("lib/apk/db/installed", "P:base-files\nV:{}\n\n"),
                          ("usr/lib/opkg/status", "Package: base-files\nVersion: {}\nStatus: install ok installed\n\n")):
            db = rootfs / name
            db.parent.mkdir(parents=True)
            with self.subTest(database=name):
                db.write_text(row.format(1) + row.format(2), encoding="utf-8")
                manifest.write_text("base-files - 2\n", encoding="utf-8")
                self.assertEqual(check_packages.audit(rootfs, manifest)["status"], "fail")
                db.write_text(row.format(2), encoding="utf-8")
                self.assertTrue(check_packages.audit(rootfs, manifest)["ok"])
                manifest.write_text("base-files - 1\nbase-files - 2\n", encoding="utf-8")
                self.assertEqual(check_packages.audit(rootfs, manifest)["status"], "fail")
            db.unlink()

    def test_partial_vermagic_is_unverified_unless_a_mismatch_is_proven(self):
        rootfs = self.root / "rootfs"
        directory = rootfs / "lib/modules/6.12.1"
        directory.mkdir(parents=True)
        for name in ("known.ko", "missing.ko"):
            (directory / name).write_bytes(b"fixture")
        metadata = self.root / "profiles.json"
        digest = "a" * 32
        for release, status in (("6.12.1", "unverified"), ("6.12.2", "fail")):
            def command(args):
                return f"{release} SMP\n" if args[-1].endswith("known.ko") else ""

            for legacy in (False, True):
                info = {} if legacy else {"linux_kernel": {"version": "6.12.1", "vermagic": digest}}
                metadata.write_text(json.dumps(info), encoding="utf-8")
                db = rootfs / ("usr/lib/opkg/status" if legacy else "lib/apk/db/installed")
                db.parent.mkdir(parents=True, exist_ok=True)
                record = (f"Package: kernel\nVersion: 6.12.1-1-{digest}\n" if legacy else
                          f"P:kernel\nV:6.12.1~{digest}\n")
                db.write_text(record, encoding="utf-8")
                with self.subTest(legacy=legacy, release=release), mock.patch.object(
                        check_vermagic, "command", side_effect=command):
                    result = check_vermagic.audit(rootfs, metadata)
                    self.assertEqual(result["status"], status, result)
                    self.assertFalse(result["ok"])
                db.unlink()

    def test_package_audit_compares_rootfs_database_to_build_manifest(self):
        rootfs = self.root / "rootfs"
        db = rootfs / "lib/apk/db/installed"
        db.parent.mkdir(parents=True)
        db.write_text("P:base-files\nV:1\n\nP:dropbear\nV:2\n", encoding="utf-8")
        manifest = self.root / "image.manifest"
        manifest.write_text("base-files - 1\ndropbear - 2\n", encoding="utf-8")
        self.assertTrue(check_packages.audit(rootfs, manifest)["ok"])
        for broken in ("base-files\ndropbear - 2\n", "base-files - \ndropbear - 2\n",
                       "base-files - 1\nbase-files - 1\ndropbear - 2\n"):
            with self.subTest(broken=broken):
                manifest.write_text(broken, encoding="utf-8")
                self.assertFalse(check_packages.audit(rootfs, manifest)["ok"])
        manifest.write_text("base-files - 1\ndropbear - 2\n", encoding="utf-8-sig")
        self.assertTrue(check_packages.audit(rootfs, manifest)["ok"])
        manifest.write_text("base-files - 9\ndropbear - 2\n", encoding="utf-8")
        self.assertFalse(check_packages.audit(rootfs, manifest)["ok"])
        manifest.write_text("base-files - 1\nmissing - 2\n", encoding="utf-8")
        self.assertFalse(check_packages.audit(rootfs, manifest)["ok"])
        db.write_text("P:base-files\n\nP:dropbear\nV:2\n", encoding="utf-8")
        manifest.write_text("base-files - 1\ndropbear - 2\n", encoding="utf-8")
        self.assertFalse(check_packages.audit(rootfs, manifest)["ok"])

    def test_vermagic_matches_module_release_and_kernel_package_hash(self):
        rootfs = self.root / "rootfs"
        module = rootfs / "lib/modules/6.12.1/example.ko"
        module.parent.mkdir(parents=True)
        module.write_bytes(b"not an ELF in this unit fixture")
        db = rootfs / "lib/apk/db/installed"
        db.parent.mkdir(parents=True)
        db.write_text("P:kernel\nV:6.12.1~abc123\n", encoding="utf-8")
        metadata = self.root / "profiles.json"
        metadata.write_text(json.dumps({"linux_kernel": {"version": "6.12.1", "vermagic": "abc123"}}), encoding="utf-8")
        with mock.patch.object(check_vermagic, "command", return_value="6.12.1 SMP mod_unload\n"):
            self.assertTrue(check_vermagic.audit(rootfs, metadata)["ok"])
        with mock.patch.object(check_vermagic, "command", return_value="6.12.2 SMP mod_unload\n"):
            self.assertFalse(check_vermagic.audit(rootfs, metadata)["ok"])
        metadata.write_text("{}", encoding="utf-8")
        with mock.patch.object(check_vermagic, "command", return_value="6.12.1 SMP mod_unload\n"):
            result = check_vermagic.audit(rootfs, metadata)
        self.assertEqual(result["status"], "unverified")

    def test_legacy_vermagic_uses_exact_kernel_package_release_when_metadata_is_absent(self):
        rootfs = self.root / "legacy-rootfs"
        module = rootfs / "lib/modules/5.10.221/example.ko"
        module.parent.mkdir(parents=True)
        module.write_bytes(b"fixture")
        db = rootfs / "usr/lib/opkg/status"
        db.parent.mkdir(parents=True)
        kernel_hash = "5aa967142081587883116e5128cc138c"
        db.write_text(f"Package: kernel\nVersion: 5.10.221-1-{kernel_hash}\n", encoding="utf-8")
        metadata = self.root / "legacy-profiles.json"
        metadata.write_text("{}", encoding="utf-8")
        with mock.patch.object(check_vermagic, "command", return_value="5.10.221 SMP mod_unload mips\n"):
            result = check_vermagic.audit(rootfs, metadata)
        self.assertTrue(result["ok"], result)
        self.assertIn("profiles_json_kernel_metadata=unavailable", result["detail"])
        with mock.patch.object(check_vermagic, "command", return_value="5.10.222 SMP mod_unload mips\n"):
            self.assertFalse(check_vermagic.audit(rootfs, metadata)["ok"])

    def test_vermagic_reads_legacy_mips_modinfo_section_when_modinfo_is_empty(self):
        rootfs = self.root / "readelf-rootfs"
        module = rootfs / "lib/modules/4.14.275/example.ko"
        module.parent.mkdir(parents=True)
        module.write_bytes(b"fixture")
        db = rootfs / "usr/lib/opkg/status"
        db.parent.mkdir(parents=True)
        kernel_hash = "4ef8e0e6aa9131bd383750a46edb4287"
        db.write_text(f"Package: kernel\nVersion: 4.14.275-1-{kernel_hash}\n", encoding="utf-8")
        metadata = self.root / "readelf-profiles.json"
        metadata.write_text("{}", encoding="utf-8")

        def fake_command(args):
            if args[0] == "modinfo":
                return ""
            if args[0] == "readelf":
                return "String dump of section '.modinfo':\n  [    0] vermagic=4.14.275 mod_unload MIPS32_R2 32BIT\n"
            raise AssertionError(args)

        with mock.patch.object(check_vermagic, "command", side_effect=fake_command):
            result = check_vermagic.audit(rootfs, metadata)
        self.assertTrue(result["ok"], result)
        self.assertIn("vermagic={'4.14.275 mod_unload MIPS32_R2 32BIT': 1}", result["detail"])

    def test_missing_vermagic_metadata_is_unverified_not_a_false_mismatch(self):
        rootfs = self.root / "no-vermagic-rootfs"
        module = rootfs / "lib/modules/4.14.275/example.ko"
        module.parent.mkdir(parents=True)
        module.write_bytes(b"fixture")
        metadata = self.root / "no-vermagic-profiles.json"
        metadata.write_text("{}", encoding="utf-8")

        def fake_command(args):
            return "" if args[0] == "modinfo" else "String dump of section '.modinfo':\\n"

        with mock.patch.object(check_vermagic, "command", side_effect=fake_command):
            result = check_vermagic.audit(rootfs, metadata)
        self.assertEqual(result["status"], "unverified")
        self.assertIn("module-to-kernel ABI compatibility cannot be verified", result["detail"])

    def test_fit_extraction_selects_squashfs_payload_and_uses_dumpimage(self):
        image = self.root / "firmware.itb"
        image.write_bytes(b"\xd0\x0d\xfe\xedFIT image")
        destination = self.root / "extract"

        def fake_command(args):
            if args[0] == "dumpimage" and "-l" in args:
                return " Image 0 (kernel)\n  Type: Kernel Image\n Image 1 (rootfs)\n  Type: Filesystem Image\n"
            if args[0] == "unsquashfs":
                rootfs = Path(args[args.index("-d") + 1])
                (rootfs / "etc").mkdir(parents=True, exist_ok=True)
                (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
                return ""
            raise AssertionError(args)

        def fake_run(args, **kwargs):
            if "-p" in args:
                position = args[args.index("-p") + 1]
                if position == "1":
                    Path(args[args.index("-o") + 1]).write_bytes(b"hsqs" + b"0" * 16)
                return mock.Mock(returncode=0, stderr="", stdout="")
            raise AssertionError(args)

        with mock.patch.object(extract_rootfs, "command", side_effect=fake_command), \
             mock.patch.object(extract_rootfs.subprocess, "run", side_effect=fake_run):
            result = extract_rootfs.extract(image, destination)
        self.assertTrue((result / "etc/openwrt_release").is_file())
        self.assertEqual(extract_rootfs.squashfs_magic(destination / "extract-work/fit-0/fit-1.bin"), 0)

    def test_fit_skips_payload_that_does_not_contain_openwrt_rootfs(self):
        image = self.root / "firmware.itb"
        image.write_bytes(b"\xd0\x0d\xfe\xedFIT image")

        def fake_command(args):
            if args[0] == "dumpimage" and "-l" in args:
                return " Image 0 (kernel)\n Image 1 (payload)\n"
            if args[0] == "unsquashfs":
                rootfs = Path(args[args.index("-d") + 1])
                if "fit-1" in args[-1]:
                    (rootfs / "etc").mkdir(parents=True, exist_ok=True)
                    (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
                return ""
            raise AssertionError(args)

        def fake_run(args, **kwargs):
            if "-p" in args:
                Path(args[args.index("-o") + 1]).write_bytes(b"hsqs" + b"0" * 16)
                return mock.Mock(returncode=0, stderr="", stdout="")
            raise AssertionError(args)

        with mock.patch.object(extract_rootfs, "command", side_effect=fake_command), \
             mock.patch.object(extract_rootfs.subprocess, "run", side_effect=fake_run):
            result = extract_rootfs.extract(image, self.root / "fit-verify")
        self.assertTrue((result / "etc/openwrt_release").is_file())

    def test_squashfs_extraction_rejects_empty_output(self):
        image = self.root / "empty.squashfs"
        image.write_bytes(b"hsqs" + b"0" * 16)
        with mock.patch.object(extract_rootfs, "command", return_value=""):
            with self.assertRaisesRegex(ValueError, "No recognizable OpenWrt rootfs"):
                extract_rootfs.extract(image, self.root / "empty-extract")

    def test_raw_image_with_embedded_squashfs_uses_verified_offset(self):
        image = self.root / "firmware.bin"
        image.write_bytes(b"HEADhsqs" + b"0" * 16)
        destination = self.root / "extract-offset"

        def fake_command(args):
            if args[0] == "dumpimage":
                raise RuntimeError("not FIT")
            self.assertEqual(args[args.index("-offset") + 1], "4")
            rootfs = Path(args[args.index("-d") + 1])
            (rootfs / "etc").mkdir(parents=True, exist_ok=True)
            (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
            return ""

        with mock.patch.object(extract_rootfs, "command", side_effect=fake_command):
            result = extract_rootfs.extract(image, destination)
        self.assertTrue((result / "etc/openwrt_release").is_file())

    def test_tar_rootfs_and_gzipped_tar_are_extracted_recursively(self):
        source = self.root / "source"
        (source / "etc").mkdir(parents=True)
        (source / "etc/openwrt_release").write_text("DISTRIB_RELEASE='test'\n", encoding="utf-8")
        (source / "etc/probe").write_text("rootfs\n", encoding="utf-8")
        archive = self.root / "rootfs.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(source, arcname=".")
        result = extract_rootfs.extract(archive, self.root / "tar-extract")
        self.assertEqual((result / "etc/probe").read_text(encoding="utf-8"), "rootfs\n")

    def test_tar_path_traversal_is_rejected_before_extraction(self):
        archive_path = self.root / "unsafe.tar"
        with tarfile.open(archive_path, "w") as archive:
            member = tarfile.TarInfo("../../outside")
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
        with self.assertRaisesRegex(ValueError, "Unsafe tar member"):
            extract_rootfs.extract(archive_path, self.root / "unsafe-extract")

    def test_tar_symlink_chain_cannot_escape_root(self):
        archive_path = self.root / "unsafe-links.tar"
        with tarfile.open(archive_path, "w") as archive:
            first = tarfile.TarInfo("rootfs/a")
            first.type = tarfile.SYMTYPE
            first.linkname = "b"
            archive.addfile(first)
            second = tarfile.TarInfo("rootfs/b")
            second.type = tarfile.SYMTYPE
            second.linkname = "../../outside"
            archive.addfile(second)
            payload = tarfile.TarInfo("rootfs/a/escape")
            payload.size = 1
            archive.addfile(payload, io.BytesIO(b"x"))
        with self.assertRaisesRegex(ValueError, "Unsafe tar link"):
            extract_rootfs.extract(archive_path, self.root / "unsafe-links-extract")
        self.assertFalse((self.root / "outside").exists())

    def test_wrapped_ext4_is_sliced_before_read_only_extraction(self):
        image = self.root / "rootfs.img"
        offset = 4096
        payload = bytearray(offset + 4096)
        struct.pack_into("<II", payload, offset + 1024, 4, 4)
        struct.pack_into("<I", payload, offset + 1024 + 24, 0)
        struct.pack_into("<II", payload, offset + 1024 + 32, 4, 4)
        struct.pack_into("<H", payload, offset + 1024 + 88, 128)
        payload[offset + 1080:offset + 1082] = b"\x53\xef"
        image.write_bytes(payload)

        def fake_run(args):
            self.assertEqual(args[0], "debugfs")
            source = Path(args[-1])
            self.assertEqual(source.read_bytes()[:4], b"\0\0\0\0")
            self.assertEqual(source.stat().st_size, 4096)
            rootfs = Path(args[args.index("-R") + 1].split(" ", 2)[2])
            (rootfs / "etc").mkdir(parents=True, exist_ok=True)
            (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
            return ""

        with mock.patch.object(extract_rootfs, "_run", side_effect=fake_run):
            result = extract_rootfs.extract(image, self.root / "ext4-extract")
        self.assertTrue(result.is_dir())

    def test_unknown_format_fails_explicitly(self):
        image = self.root / "unknown.bin"
        image.write_bytes(b"not an OpenWrt image")
        with self.assertRaisesRegex(ValueError, "No recognizable OpenWrt rootfs"):
            extract_rootfs.extract(image, self.root / "unknown-extract")

    def test_compressed_rootfs_respects_decompressed_size_limit(self):
        image = self.root / "large.cpio.gz"
        image.write_bytes(gzip.compress(b"x" * 128))
        with mock.patch.object(extract_rootfs, "MAX_DECOMPRESSED_BYTES", 64):
            with self.assertRaisesRegex(ValueError, "Decompressed data exceeds 64 bytes"):
                extract_rootfs.extract(image, self.root / "limited-extract")

    def test_truncated_gzip_image_fails_without_rootfs(self):
        image = self.root / "truncated.img.gz"
        image.write_bytes(gzip.compress(b"payload")[:-4])
        with self.assertRaises((EOFError, gzip.BadGzipFile)):
            extract_rootfs.extract(image, self.root / "truncated-extract")
        self.assertFalse((self.root / "truncated-extract" / "rootfs" / "etc" / "openwrt_release").exists())

    def test_gzip_image_with_verified_fwtool_metadata_extracts_payload(self):
        source = self.root / "source"
        (source / "etc").mkdir(parents=True)
        (source / "etc/openwrt_release").write_text("DISTRIB_ID=OpenWrt\n", encoding="utf-8")
        archive = self.root / "payload.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(source, arcname=".")
        compressed = archive.read_bytes()
        metadata = json.dumps({"metadata_version": "1.1", "supported_devices": ["test,device"]}).encode()
        record = b"\0" * 8 + metadata
        crc = zlib.crc32(compressed + record) ^ 0xFFFFFFFF
        trailer = struct.pack(">IIB3sI", 0x46577830, crc, 1, b"\0\0\0", len(record) + 16)
        image = self.root / "firmware.img.gz"
        image.write_bytes(compressed + record + trailer)
        self.assertEqual(extract_rootfs._fwtool_data_end(image), len(compressed))
        result = extract_rootfs.extract(image, self.root / "fwtool-extract")
        self.assertTrue((result / "etc/openwrt_release").is_file())

    def test_sercomm_factory_wrapper_is_decrypted_and_verified(self):
        rootfs = self.root / "payload-rootfs"
        (rootfs / "etc").mkdir(parents=True)
        (rootfs / "etc/openwrt_release").write_text("DISTRIB_ID=OpenWrt\n", encoding="utf-8")
        archive_path = self.root / "rootfs.tar"
        with tarfile.open(archive_path, "w") as archive:
            archive.add(rootfs / "etc/openwrt_release", arcname="etc/openwrt_release")
        compressed = gzip.compress(archive_path.read_bytes())
        payload = b"\0" * 0x80 + hashlib.sha256(compressed).digest() + compressed
        header = bytearray(160)
        header[32:36] = b"1001"
        header[128:128 + len(str(len(payload)))] = str(len(payload)).encode("ascii")
        image = self.root / "sercomm-factory.img"
        image.write_bytes(header + b"\0" * (((len(payload) + 15) & ~15)))

        def decrypt(args):
            expected_key = (hashlib.md5(header[96:128] + header[32:64]).digest()
                            + hashlib.md5(header[128:160] + header[32:64]).digest()).hex()
            self.assertEqual(args[args.index("-K") + 1], expected_key)
            Path(args[args.index("-out") + 1]).write_bytes(payload)

        with mock.patch.object(extract_rootfs, "_run", side_effect=decrypt):
            extracted = extract_rootfs.extract(image, self.root / "sercomm-extract")
        self.assertTrue((extracted / "etc/openwrt_release").is_file())

    def test_sercomm_cpj_factory_reports_verified_but_unsupported_nested_uimage(self):
        compressed_kernel = lzma.compress(b"kernel payload", format=lzma.FORMAT_ALONE)
        uimage = bytearray(struct.pack(
            ">7I4B32s", 0x27051956, 0, 0, len(compressed_kernel), 0, 0,
            zlib.crc32(compressed_kernel), 5, 5, 2, 3, b"MIPS OpenWrt Linux\0".ljust(32, b"\0")
        ))
        struct.pack_into(">I", uimage, 4, zlib.crc32(uimage))
        uimage += compressed_kernel
        kernel_part = bytes(uimage[:len(uimage) // 2])
        rootfs_part = bytes(uimage[len(uimage) // 2:])

        def cpj_kernel_header(kernel_offset, rootfs_offset):
            header = bytearray(b"\xff" * 256)
            struct.pack_into("<I", header, 0x0c, 0xffffff02)
            struct.pack_into("<I", header, 0x1c, 0)
            struct.pack_into("<I", header, 0x34, 0)
            struct.pack_into("<I", header, 0x10, kernel_offset)
            struct.pack_into("<I", header, 0x28, rootfs_offset)
            struct.pack_into("<I", header, 0x14, len(kernel_part))
            struct.pack_into("<I", header, 0x18, zlib.crc32(kernel_part))
            struct.pack_into("<I", header, 0x2c, len(rootfs_part))
            struct.pack_into("<I", header, 0x30, zlib.crc32(rootfs_part))
            struct.pack_into("<I", header, 8, zlib.crc32(header))
            struct.pack_into("<I", header, 0, 0x726553)
            return bytes(header)

        def cpj_part(name, data):
            return struct.pack("32s32s32s32s32s", name.encode(), str(len(data)).encode(),
                                b"1001", b"", b"") + data

        kernel2 = cpj_kernel_header(0x800100, 0xa00000) + kernel_part
        kernel1 = cpj_kernel_header(0x70100, 0x270000) + kernel_part
        image_data = (cpj_part("kernel2", kernel2) + cpj_part("rootfs2", rootfs_part)
                      + cpj_part("kernel", kernel1) + cpj_part("rootfs", rootfs_part))
        compressed = gzip.compress(image_data)
        payload = b"\0" * 0x80 + hashlib.sha256(compressed).digest() + compressed
        header = bytearray(160)
        header[32:36] = b"1001"
        header[128:128 + len(str(len(payload)))] = str(len(payload)).encode("ascii")
        image = self.root / "sercomm-cpj-factory.img"
        image.write_bytes(header + b"\0" * (((len(payload) + 15) & ~15)))

        def decrypt(args):
            Path(args[args.index("-out") + 1]).write_bytes(payload)

        with mock.patch.object(extract_rootfs, "_run", side_effect=decrypt):
            with self.assertRaisesRegex(ValueError, "Sercomm CPJ wrapper, partition checksums and reconstructed uImage verified.*rootfs extraction failed"):
                extract_rootfs.extract(image, self.root / "sercomm-cpj-extract")

    def test_legacy_mips_lzma_uimage_checks_crcs_and_expands(self):
        payload = lzma.compress(b"kernel payload", format=lzma.FORMAT_ALONE)
        header = bytearray(struct.pack(
            ">7I4B32s", 0x27051956, 0, 0, len(payload), 0, 0,
            zlib.crc32(payload), 5, 5, 2, 3, b"MIPS OpenWrt Linux\0".ljust(32, b"\0")
        ))
        struct.pack_into(">I", header, 4, zlib.crc32(header))
        image = self.root / "mips-lzma.uImage"
        image.write_bytes(header + payload)
        scratch = self.root / "uimage-scratch"
        scratch.mkdir()

        expanded = extract_rootfs._expand_mips_lzma_uimage(image, scratch, 0)
        self.assertEqual(expanded.read_bytes(), b"kernel payload")

        embedded = lzma.compress(b"embedded initramfs", format=lzma.FORMAT_ALONE)
        embedded = embedded[:5] + b"\xff" * 8 + embedded[13:]
        kernel = self.root / "kernel-with-initramfs.bin"
        kernel.write_bytes(b"kernel data" + embedded)
        streams = list(extract_rootfs._embedded_lzma_streams(kernel, scratch, 2))
        self.assertEqual([item.read_bytes() for item in streams], [b"embedded initramfs"])

        damaged = bytearray(header + payload)
        damaged[-1] ^= 1
        image.write_bytes(damaged)
        with self.assertRaisesRegex(ValueError, "uImage data CRC"):
            extract_rootfs._expand_mips_lzma_uimage(image, scratch, 1)

    def test_mips_uimage_extraction_checks_trailing_squashfs(self):
        image = self.root / "mips-sysupgrade.bin"
        image.write_bytes(struct.pack(">I", 0x27051956) + b"\\0" * 60 + b"squashfs payload")
        scratch = self.root / "uimage-scratch"
        scratch.mkdir()
        expanded = self.root / "expanded-kernel.bin"
        expanded.write_bytes(b"kernel only")
        rootfs = self.root / "rootfs"
        (rootfs / "etc").mkdir(parents=True)
        (rootfs / "etc/openwrt_release").write_text("DISTRIB_ID='OpenWrt'\n", encoding="utf-8")
        with (mock.patch.object(extract_rootfs, "_expand_mips_lzma_uimage", return_value=expanded),
              mock.patch.object(extract_rootfs, "_embedded_lzma_streams", return_value=[]),
              mock.patch.object(extract_rootfs, "_extract_squashfs", side_effect=[None, rootfs])):
            result = extract_rootfs._extract(image, self.root / "destination", scratch)
        self.assertEqual(result, rootfs)

    def test_ext4_magic_false_positive_is_skipped(self):
        image = self.root / "false-ext4.img"
        payload = bytearray(8192)
        payload[1080:1082] = b"\x53\xef"
        image.write_bytes(payload)
        self.assertEqual(list(extract_rootfs._ext4_offsets(image)), [])

    def test_malformed_profile_metadata_falls_back_to_image_discovery(self):
        collection = self.root / "collection"
        collection.mkdir()
        image = collection / "firmware-sysupgrade.itb"
        image.write_bytes(b"fixture")
        for profiles in ([], {"demo": []}, {"demo": {"images": {}}}):
            (collection / "profiles.json").write_text(json.dumps({"profiles": profiles}), encoding="utf-8")
            self.assertEqual(audit_firmware.image_candidates(collection, "demo"), [image])

    def test_user_summary_explains_profile_drift_and_check_counts(self):
        with audit_firmware.using_locale("RU"):
            summary = audit_firmware.audit_summary({
                "status": "pass", "profile_id": "demo", "mode": "sourcebuilder", "image": "router.itb",
                "results": [
                    {"check": "custom files", "ok": True, "status": "pass", "detail": "expected=2 missing=[]"},
                    {"check": "current profile", "ok": True, "status": "warning", "detail": "profile drift: changed since build"},
                    {"check": "rootfs tree", "ok": True, "status": "pass", "detail": "1265 entries; sha256=abc"},
                ],
            })
        self.assertIn("Результат: ПРОЙДЕН С ЗАМЕЧАНИЕМ", summary)
        self.assertIn("Проверено: 3; успешно: 2; замечаний: 1; ошибок: 0", summary)
        self.assertTrue(any("профиль менялся после сборки; артефакты сверены со снимком на момент сборки" in line
                            for line in summary))

    def test_unverified_checks_do_not_hide_failures_or_count_twice(self):
        from firmware_audit.run_audit import audit_status
        results = [
            {"check": "snapshot", "ok": False, "status": "fail", "detail": "missing"},
            {"check": "selected image", "ok": False, "status": "unverified", "detail": "legacy"},
        ]
        self.assertEqual(audit_status(results), "fail")
        with audit_firmware.using_locale("RU"):
            summary = audit_firmware.audit_summary({"status": "fail", "results": results})
        self.assertIn("замечаний: 1; ошибок: 1", summary[1])
        self.assertEqual(audit_status([results[1]]), "partial")

    def test_erofs_jffs2_and_ubi_formats_route_to_their_extractors(self):
        source = self.root / "ubi-source"
        (source / "etc").mkdir(parents=True)
        (source / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
        archive = self.root / "ubi-rootfs.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(source, arcname=".")
        cases = (("erofs", 1024, b"\xe2\xe1\xf5\xe0", "fsck.erofs"),
                 ("jffs2", 0, b"\x85\x19", "jefferson"),
                 ("ubi", 0, b"UBI#", "ubireader_extract_files"))
        for name, offset, signature, tool in cases:
            with self.subTest(format=name):
                image = self.root / f"{name}.img"
                image.write_bytes(b"\0" * offset + signature + b"payload")

                def fake_run(args):
                    self.assertIn(args[0], (tool, "ubireader_extract_images"))
                    if args[0] == "ubireader_extract_files":
                        return ""
                    if args[0] == "ubireader_extract_images":
                        rootfs = Path(args[args.index("-o") + 1])
                        volume = rootfs / "volumes/rootfs"
                        volume.parent.mkdir(parents=True)
                        volume.write_bytes(archive.read_bytes())
                    elif tool == "jefferson":
                        rootfs = Path(args[args.index("-d") + 1])
                        (rootfs / "etc").mkdir(parents=True)
                        (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
                    elif tool == "fsck.erofs":
                        rootfs = Path(args[1].split("=", 1)[1])
                        (rootfs / "etc").mkdir(parents=True)
                        (rootfs / "etc/openwrt_release").write_text("test\n", encoding="utf-8")
                    return ""

                with mock.patch.object(extract_rootfs, "_run", side_effect=fake_run):
                    result = extract_rootfs.extract(image, self.root / f"{name}-extract")
                self.assertTrue(result.is_dir())

    def test_builders_capture_overlay_and_hook_provenance(self):
        for name in ("ib_builder.sh", "src_builder.sh"):
            text = (ROOT / "system" / name).read_text(encoding="utf-8")
            self.assertIn('"rootfs_overlay": overlay_inventory(overlay)', text)
            self.assertIn('"hooks": {"present": hook_file.is_file()', text)
        sb = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8")
        self.assertIn('HOOKS_EXECUTED=1', sb)
        self.assertIn('files /overlay_files/hooks.sh "$HOOKS_EXECUTED"', sb)


if __name__ == "__main__":
    unittest.main()
