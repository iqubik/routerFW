#!/usr/bin/env python3
"""3ZT negative security/identity regressions; included in both CI Python suites."""
import base64
from contextlib import redirect_stdout
from io import StringIO
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

import temp_support
from bash_runner import bash_environment, bash_executable

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "firmware_audit"))

from firmware_audit import check_custom_files, check_hooks, check_vermagic, extract_rootfs, run_audit
from firmware_audit.common import sha256
import audit_firmware
import validate_build


class ZTRegressions(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="routerfw-3zt-")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def _link(self, source, link, directory=False):
        try:
            link.symlink_to(source, target_is_directory=directory)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"symlink unavailable on this runner: {error}")

    def test_overlay_rejects_file_symlink_outside_extracted_rootfs(self):
        rootfs = self.root / "rootfs"
        (rootfs / "etc").mkdir(parents=True)
        outside = self.root / "outside"
        outside.write_bytes(b"secret")
        self._link(outside, rootfs / "etc/expected")
        snap = {"rootfs_overlay": [{"path": "etc/expected", "type": "file", "sha256": sha256(outside)}]}
        result = check_custom_files.audit(rootfs, snap, self.root / "custom_files", "demo")
        self.assertFalse(result["ok"], result)

    def test_overlay_rejects_parent_symlink_outside_extracted_rootfs(self):
        rootfs = self.root / "rootfs"
        rootfs.mkdir()
        outside_dir = self.root / "outside"
        outside_dir.mkdir()
        (outside_dir / "expected").write_bytes(b"secret")
        self._link(outside_dir, rootfs / "etc", directory=True)
        snap = {"rootfs_overlay": [{"path": "etc/expected", "type": "file", "sha256": sha256(outside_dir / "expected")}]}
        self.assertFalse(check_custom_files.audit(rootfs, snap, self.root / "custom_files", "demo")["ok"])

    def test_overlay_accepts_expected_symlink_type_without_dereferencing(self):
        rootfs = self.root / "rootfs"
        (rootfs / "etc").mkdir(parents=True)
        self._link("../usr/file", rootfs / "etc/link")
        snap = {"rootfs_overlay": [{"path": "etc/link", "type": "symlink", "target": "../usr/file"}]}
        self.assertTrue(check_custom_files.audit(rootfs, snap, self.root / "custom_files", "demo")["ok"])

    def test_legacy_overlay_symlink_cannot_silently_pass_without_inventory(self):
        rootfs = self.root / "rootfs"
        rootfs.mkdir()
        custom = self.root / "custom_files/demo"
        custom.mkdir(parents=True)
        self._link("../does-not-exist", custom / "missing-link")
        from firmware_audit.common import tree_hash
        snap = {"mode": "imagebuilder", "inputs": {"custom_files": tree_hash(custom)}}
        result = check_custom_files.audit(rootfs, snap, self.root / "custom_files", "demo")
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["status"], "unverified")

    def test_overlay_malformed_path_never_triggers_unhandled_exception(self):
        rootfs = self.root / "rootfs"
        rootfs.mkdir()
        for rel in (".", "../escape", "/etc/passwd", "etc\\passwd", ""):
            with self.subTest(rel=rel):
                result = check_custom_files.audit(rootfs, {"rootfs_overlay": [{"path": rel, "type": "file"}]},
                                                  self.root / "custom_files", "demo")
                self.assertFalse(result["ok"], result)

    def _vermagic(self, content):
        rootfs = self.root / "rootfs"
        module = rootfs / "lib/modules/6.12.1/demo.ko"
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_bytes(b"fixture")
        db = rootfs / "lib/apk/db/installed"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_text(content, encoding="utf-8")
        profiles = self.root / "profiles.json"
        profiles.write_text(json.dumps({"linux_kernel": {"version": "6.12.1", "vermagic": "abc123"}}), encoding="utf-8")
        with mock.patch.object(check_vermagic, "command", return_value="6.12.1 SMP mod_unload\n"):
            return check_vermagic.audit(rootfs, profiles)

    def test_vermagic_requires_exact_kernel_package(self):
        self.assertFalse(self._vermagic("P:kernel-extra\nV:6.12.1~abc123\n")["ok"])
        self.assertFalse(self._vermagic("P:kernel-mod\nV:6.12.1~abc123\n")["ok"])
        self.assertTrue(self._vermagic("P:kernel\nV:6.12.1~abc123-r1\n")["ok"])

    def test_vermagic_hash_must_belong_to_kernel_version_field(self):
        self.assertFalse(self._vermagic("P:kernel\nV:6.12.1~wrong\nD:abc123\n")["ok"])
        self.assertFalse(self._vermagic("P:kernel\nV:6.12.1~abc1234-r1\n")["ok"])
        self.assertFalse(self._vermagic("P:kernel\nV:6.12.1~abc123\n\nP:kernel\nV:6.12.1~abc123\n")["ok"])

    def test_selected_firmware_is_bound_to_build_time_target(self):
        image_a = self.root / "a.itb"
        image_b = self.root / "b.itb"
        image_a.write_bytes(b"a")
        image_b.write_bytes(b"b")
        meta = {"profiles": {
            "deviceA": {"images": [{"name": "a.itb", "size": 1, "sha256": sha256(image_a)}]},
            "deviceB": {"images": [{"name": "b.itb", "size": 1, "sha256": sha256(image_b)}]},
        }}
        snap = {"profile_id": "profileA", "target_profile": "deviceA"}
        accepted = run_audit.audit_selected_image(image_a, meta, snap, "profileA", self.root)
        rejected = run_audit.audit_selected_image(image_b, meta, snap, "profileA", self.root)
        self.assertTrue(accepted["ok"], accepted)
        inferred = run_audit.audit_selected_image(image_a, meta, {}, "profileA", self.root)
        self.assertTrue(inferred["ok"], inferred)
        self.assertIn("uniquely inferred", inferred["detail"])
        self.assertFalse(rejected["ok"], rejected)
        self.assertFalse(run_audit.audit_selected_image(image_a, meta, snap, "profileB", self.root)["ok"])

    def test_legacy_snapshot_requires_matching_profile_hash_to_bind_image(self):
        profile_dir = self.root / "profiles"
        profile_dir.mkdir()
        profile = profile_dir / "demo.conf"
        profile.write_text('TARGET_PROFILE="deviceA"\n', encoding="utf-8")
        image = self.root / "image.itb"
        image.write_bytes(b"a")
        meta = {"profiles": {"deviceA": {"images": [{"name": image.name, "sha256": sha256(image)}]}}}
        snap = {"profile_id": "demo", "profile_sha256": sha256(profile)}
        self.assertTrue(run_audit.audit_selected_image(image, meta, snap, "demo", self.root)["ok"])
        profile.write_text('TARGET_PROFILE="deviceB"\n', encoding="utf-8")
        result = run_audit.audit_selected_image(image, meta, snap, "demo", self.root)
        self.assertTrue(result["ok"], result)
        self.assertIn("uniquely inferred", result["detail"])
        meta["profiles"]["deviceB"] = meta["profiles"]["deviceA"]
        ambiguous = run_audit.audit_selected_image(image, meta, snap, "demo", self.root)
        self.assertFalse(ambiguous["ok"], ambiguous)
        self.assertEqual(ambiguous["status"], "unverified")

    def test_extraction_failure_writes_machine_readable_report(self):
        image = self.root / "broken.itb"
        image.write_bytes(b"truncated")
        report = self.root / "report.json"
        argv = ["run_audit.py", "--image", str(image), "--artifact-dir", str(self.root),
                "--repo", str(ROOT), "--profile-id", "demo", "--checks", "tree",
                "--report", str(report), "--tree-report", str(self.root / "tree.json")]
        output = StringIO()
        scratch = mock.MagicMock()
        scratch.__enter__.return_value = str(self.root / "work")
        with mock.patch.object(sys, "argv", argv), \
             mock.patch.object(validate_build, "verify", return_value=[]), \
             mock.patch.object(run_audit.tempfile, "TemporaryDirectory", return_value=scratch), \
             mock.patch.object(run_audit, "extract", side_effect=ValueError("truncated FIT payload")), \
             redirect_stdout(output):
            self.assertEqual(run_audit.main(), 1)
        self.assertTrue(report.is_file(), output.getvalue())
        result = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["image_artifact"], {
            "name": "broken.itb", "size": 9,
            "sha256": hashlib.sha256(b"truncated").hexdigest(),
            "collection": None,
        })
        checks = {item["check"]: item for item in result["results"]}
        self.assertEqual(checks["rootfs extraction"]["detail"], "truncated FIT payload")
        self.assertEqual(checks["rootfs tree"]["status"], "unverified")

    def test_arbitrary_tar_must_not_be_treated_as_openwrt_rootfs(self):
        archive = self.root / "unrelated.tar"
        payload = self.root / "README.txt"
        payload.write_text("not OpenWrt", encoding="utf-8")
        with tarfile.open(archive, "w") as tar:
            tar.add(payload, arcname="README.txt")
        with self.assertRaisesRegex(ValueError, "no recognizable OpenWrt rootfs"):
            extract_rootfs.extract(archive, self.root / "extracted")

    def test_all_audit_modes_require_recognized_openwrt_rootfs(self):
        rootfs = self.root / "rootfs"
        rootfs.mkdir()
        missing = run_audit.audit_rootfs_identity(rootfs)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["status"], "unverified")
        (rootfs / "etc").mkdir()
        (rootfs / "etc/openwrt_release").write_text("DISTRIB_ID=OpenWrt\n", encoding="utf-8")
        self.assertTrue(run_audit.audit_rootfs_identity(rootfs)["ok"])

    def test_rootfs_marker_cannot_be_link_to_outside_file(self):
        rootfs = self.root / "rootfs"
        (rootfs / "etc").mkdir(parents=True)
        outside = self.root / "outside.txt"
        outside.write_text("DISTRIB_ID=OpenWrt", encoding="utf-8")
        self._link(outside, rootfs / "etc/openwrt_release")
        self.assertFalse(extract_rootfs._root_candidate(rootfs))
        (rootfs / "etc/openwrt_release").unlink()
        (rootfs / "etc/openwrt_release").write_text("DISTRIB_ID=OpenWrt", encoding="utf-8")
        self.assertTrue(extract_rootfs._root_candidate(rootfs))

    def test_interactive_strict_profile_is_forwarded(self):
        with mock.patch.object(audit_firmware, "interactive", return_value=(self.root, Path("firmware.itb"), "demo", ("tree",))), \
             mock.patch.object(audit_firmware, "run", return_value=0) as run, \
             mock.patch.object(sys, "argv", ["audit_firmware.py", "--strict-profile"]):
            self.assertEqual(audit_firmware.main(), 0)
        self.assertTrue(run.call_args.args[-1])

    def test_embedded_build_snapshots_record_build_time_target(self):
        for builder in ("ib_builder.sh", "src_builder.sh"):
            with self.subTest(builder=builder):
                source = (ROOT / "system" / builder).read_text(encoding="utf-8")
                match = re.search(r"(?ms)^snapshot_runtime\(\) \{\npython3 -B - \"\$@\" <<'PY_ROUTERFW_SNAPSHOT'\n(.*?)\nPY_ROUTERFW_SNAPSHOT", source)
                self.assertIsNotNone(match, builder)
                helper = self.root / "embedded.py"
                helper.write_text(match.group(1) + "\n", encoding="utf-8")
                profile = self.root / "embedded-profile.conf"
                capture = self.root / "capture.json"
                env = os.environ.copy()
                env.pop("ROUTERFW_CAPTURE_TARGET_PROFILE", None)
                for assignments, effective, expected in (
                        ('TARGET_PROFILE="deviceA"\n', None, "deviceA"),
                        ('TARGET_PROFILE="deviceA"\nexport TARGET_PROFILE="deviceB"\n', None, "deviceB"),
                        ('TARGET_PROFILE="deviceA"\nTARGET_PROFILE="$MODEL"\n', None, None),
                        ('TARGET_PROFILE="deviceA"\nTARGET_PROFILE="$MODEL"\n', "deviceB", "deviceB")):
                    with self.subTest(assignments=assignments, effective=effective):
                        profile.write_bytes(assignments.encode())
                        child_env = env.copy()
                        if effective is not None:
                            child_env["ROUTERFW_CAPTURE_TARGET_PROFILE"] = effective
                        completed = subprocess.run([sys.executable, "-B", str(helper), "capture",
                                                    str(profile), "demo", str(capture)],
                                                   env=child_env, capture_output=True, text=True, timeout=15)
                        self.assertEqual(completed.returncode, 0, completed.stderr)
                        snapshot = json.loads(capture.read_text(encoding="utf-8"))
                        self.assertEqual(snapshot.get("target_profile"), expected)
                        self.assertEqual(snapshot["profile_sha256"], hashlib.sha256(assignments.encode()).hexdigest())
                self.assertTrue('ROUTERFW_CAPTURE_TARGET_PROFILE="${TARGET_PROFILE:-}" snapshot_runtime capture' in source, builder)

    def test_docker_audit_mounts_only_required_ro_inputs(self):
        collection = self.root / "collection"
        collection.mkdir()
        image = collection / "sysupgrade.itb"
        image.write_bytes(b"firmware")
        (self.root / "custom_files" / "demo").mkdir(parents=True)
        def docker_run(command, **_kwargs):
            report_mount = next(item for item in command if "target=/reports" in item)
            host_reports = Path(re.search(r"source=(.*),target=/reports", report_mount).group(1))
            report = host_reports / Path(command[command.index("--report") + 1]).name
            report.write_text(json.dumps({"status": "pass", "results": [],
                                          "rootfs_tree_sha256": None}), encoding="utf-8")
            return mock.Mock(returncode=0)
        output = StringIO()
        with mock.patch.object(audit_firmware, "ROOT", self.root), \
             mock.patch.object(audit_firmware, "ensure_docker_image"), \
             mock.patch.object(audit_firmware.subprocess, "run", side_effect=docker_run) as run, \
             redirect_stdout(output):
            self.assertEqual(audit_firmware.run(collection, image, "demo", ("tree",), self.root / "reports", True), 0)
        self.assertNotIn("Слепок rootfs:", output.getvalue())
        docker = run.call_args.args[0]
        self.assertIn("--network", docker)
        self.assertIn("none", docker)
        self.assertIn("--read-only", docker)
        self.assertIn("--strict-profile", docker)
        self.assertNotIn("--user", docker)
        self.assertIn("DAC_OVERRIDE", docker)
        self.assertIn("MKNOD", docker)
        mounts = [docker[i + 1] for i, item in enumerate(docker[:-1]) if item == "--mount"]
        self.assertTrue(any("target=/repo/scripts/validate_build.py,readonly" in item for item in mounts))
        self.assertTrue(any("target=/repo/profiles,readonly" in item for item in mounts))
        self.assertTrue(any("target=/repo/custom_files/demo,readonly" in item for item in mounts))
        self.assertFalse(any("target=/repo,readonly" in item for item in mounts))

    def test_vermagic_rejects_module_symlink_outside_rootfs(self):
        rootfs = self.root / "rootfs"
        module = rootfs / "lib/modules/6.12.1/demo.ko"
        module.parent.mkdir(parents=True)
        outside = self.root / "outside.ko"
        outside.write_bytes(b"not firmware")
        self._link(outside, module)
        metadata = self.root / "profiles.json"
        metadata.write_text(json.dumps({"linux_kernel": {"version": "6.12.1", "vermagic": "abc123"}}))
        result = check_vermagic.audit(rootfs, metadata)
        self.assertFalse(result["ok"], result)

    def test_package_db_symlink_cannot_leave_rootfs(self):
        from firmware_audit import check_packages
        rootfs = self.root / "rootfs"
        db = rootfs / "lib/apk/db/installed"
        db.parent.mkdir(parents=True)
        external = self.root / "external-db"
        external.write_text("P:base-files\nV:1\n", encoding="utf-8")
        self._link(external, db)
        packages, source = check_packages.installed_packages(rootfs)
        self.assertEqual(source, "missing")
        self.assertEqual(packages, {})

    def test_current_input_drift_warns_but_strict_mode_fails(self):
        repo = self.root / "repo"
        (repo / "profiles").mkdir(parents=True)
        custom = repo / "custom_files/demo"
        custom.mkdir(parents=True)
        (custom / "probe.txt").write_text("before", encoding="utf-8")
        profile = repo / "profiles/demo.conf"
        profile.write_text('TARGET_PROFILE="deviceA"\nIMAGE_PKGS="base-files"\nCONFIG_FOO=y\n', encoding="utf-8")
        output = self.root / "collection"
        output.mkdir()
        image = output / "image.bin"
        image.write_bytes(b"demo")
        config = output / "config.buildinfo"
        config.write_text("CONFIG_FOO=y\n", encoding="utf-8")
        (output / "image.manifest").write_text("base-files - 1\n", encoding="utf-8")
        (output / "profiles.json").write_text(json.dumps({"profiles": {
            "deviceA": {"images": [{"name": image.name, "size": 4, "sha256": sha256(image)}]}}}), encoding="utf-8")
        capture = self.root / "capture.json"
        validate_build.capture(profile, "demo", [f"custom_files={custom}"], capture)
        validate_build.finalize(capture, output, "imagebuilder", config)
        profile.write_text('TARGET_PROFILE="deviceA"\nIMAGE_PKGS="new-package"\nCONFIG_BAR=y\n', encoding="utf-8")
        (custom / "probe.txt").write_text("after", encoding="utf-8")
        with mock.patch.object(validate_build, "ROOT", repo):
            loose = validate_build.verify(output, "demo")
            strict = validate_build.verify(output, "demo", strict_profile=True)
        loose_checks = {name: (ok, detail) for name, ok, detail in loose}
        strict_checks = {name: (ok, detail) for name, ok, detail in strict}
        for key in ("current custom_files", "current profile", "current profile packages",
                    "current profile build options"):
            self.assertTrue(loose_checks[key][0], (key, loose_checks[key]))
            self.assertFalse(strict_checks[key][0], (key, strict_checks[key]))
        self.assertTrue(all(ok for _, ok, _ in loose), loose)
        self.assertFalse(all(ok for _, ok, _ in strict), strict)

    def test_current_hook_drift_warns_without_strict(self):
        hook = self.root / "hooks.sh"
        hook.write_text("new hook", encoding="utf-8")
        snap = {"hooks": {"present": True, "executed": True, "sha256": "a" * 64}}
        loose = check_hooks.audit(snap, "sourcebuilder", hook)
        strict = check_hooks.audit(snap, "sourcebuilder", hook, strict_profile=True)
        self.assertTrue(loose["ok"], loose)
        self.assertEqual(loose["status"], "warning")
        self.assertFalse(strict["ok"], strict)

    @staticmethod
    def _run_bash_program(script):
        # Win32 -> Git Bash/WSL: avoid transporting multiline Bash source in
        # a process argv element; decode ASCII-safe base64 inside real Bash.
        encoded = base64.b64encode(script.encode("utf-8")).decode("ascii")
        return subprocess.run(
            [bash_executable(), "-c", 'printf %s ' + encoded + ' | base64 -d | "$BASH"'],
            capture_output=True, text=True, cwd=ROOT, env=bash_environment(), timeout=20)

    def test_sb_timer_is_milliseconds_on_success_and_failure(self):
        # bash_runner's legacy test class clears this cache only in tearDown;
        # avoid leaking selection state across test modules under parallel CI.
        self.addCleanup(bash_executable.cache_clear)
        source = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8")
        initial = re.search(r"(?m)^BUILD_START_MS=.*$", source)
        now_fn = re.search(r"(?ms)^source_now_ms\(\) \{.*?^\}", source)
        failure = re.search(r"(?ms)^source_profile_exit\(\) \{.*?^\}", source)
        self.assertTrue(all((initial, now_fn, failure)))
        common = (initial.group() + "\n" + now_fn.group() + "\n" +
                  'SOURCE_PHASE_ROWS=()\nsource_print_slowest_phases() { :; }\n' +
                  'BUILD_CAPTURE="/nonexistent/routerfw3zt-capture"\n')
        good = common + 'sleep 0.03\nEND=$(source_now_ms)\necho "DURATION=$((END - BUILD_START_MS))"\n'
        result = self._run_bash_program(good)
        self.assertEqual(result.returncode, 0, result.stderr)
        milliseconds = int(re.search(r"DURATION=(-?\d+)", result.stdout).group(1))
        self.assertGreaterEqual(milliseconds, 0)
        self.assertLess(milliseconds, 10000)
        failed = (common + failure.group() + "\n" +
                  'set -e\ntrap source_profile_exit EXIT\nsleep 0.03\nfalse\n')
        result = self._run_bash_program(failed)
        self.assertNotEqual(result.returncode, 0)
        times = re.findall(r"\[TIME\] (-?\d+) ms \| SB build total \\(failed\\)", result.stdout)
        # Literal marker from the original error path must be emitted, with plausible time.
        self.assertIn("SB build total (failed)", result.stdout)
        duration = int(re.search(r"\[TIME\] (-?\d+) ms", result.stdout).group(1))
        self.assertGreaterEqual(duration, 0)
        self.assertLess(duration, 10000)


if __name__ == "__main__":
    unittest.main()
