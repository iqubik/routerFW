#!/usr/bin/env python3
"""Contract tests for representative acceptance planning and preflight."""
import json
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import temp_support
from bash_runner import bash_environment, bash_executable
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import acceptance
import validate_build


class AcceptanceTests(unittest.TestCase):
    def test_r10_recheck_binds_both_images_and_rootfs_trees(self):
        evidence = ROOT / "tests/acceptance/fixtures/r10-upstream-abi-evidence.json"
        records = json.loads(evidence.read_text(encoding="utf-8"))["images"]
        images = [{"image": row["image"], "sha256": row["image_sha256"],
                   "rootfs_tree": row["rootfs_tree"]} for row in records]
        tree_hashes = {row["rootfs_tree"]: row["rootfs_tree_file_sha256"] for row in records}
        real_sha256 = acceptance.sha256

        def fake_tree_sha256(path):
            return tree_hashes[path.name] if path.name in tree_hashes else real_sha256(path)

        with mock.patch.object(acceptance, "sha256", side_effect=fake_tree_sha256):
            self.assertEqual(acceptance._r10_upstream_recheck(images), evidence)
            self.assertIsNone(acceptance._r10_upstream_recheck(images[:1]))
            tree_hashes[images[0]["rootfs_tree"]] = "0" * 64
            self.assertIsNone(acceptance._r10_upstream_recheck(images))
            tree_hashes[images[0]["rootfs_tree"]] = records[0]["rootfs_tree_file_sha256"]
            images[0]["sha256"] = "0" * 64
            self.assertIsNone(acceptance._r10_upstream_recheck(images))

    def test_imagebuilder_phase_timer_emits_acceptance_markers(self):
        source = (ROOT / "system" / "ib_builder.sh").read_text(encoding="utf-8")
        match = re.search(r"(?ms)^# BEGIN IB BUILD PROFILE HELPERS\n(.*?)^# END IB BUILD PROFILE HELPERS$", source)
        self.assertIsNotNone(match)
        script = (match.group(1) + "\nIB_PHASE_ROWS=(); IB_ACTIVE_PHASE=''; IB_PHASE_START_MS=''\n"
                  "ib_phase_start 'fixture phase'; sleep 0.02; ib_phase_finish; ib_print_slowest_phases\n")
        bash_executable.cache_clear()
        try:
            completed = subprocess.run([bash_executable(), "-c", script], capture_output=True, text=True,
                                       env=bash_environment(), cwd=ROOT)
        finally:
            bash_executable.cache_clear()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertRegex(completed.stdout, r"(?m)^\[TIME\] [1-9]\d* ms \| fixture phase$")
        self.assertRegex(completed.stdout, r"(?m)^\[TOP\] [1-9]\d* ms \| fixture phase$")
        failed_script = (match.group(1) + "\nBUILD_CAPTURE=/nonexistent/routerfw-ib-timer-fixture\n"
                         "BUILD_START_MS=$(ib_now_ms); IB_PHASE_ROWS=(); IB_ACTIVE_PHASE=''; IB_PHASE_START_MS=''\n"
                         "trap ib_profile_exit EXIT; ib_phase_start 'fixture phase'; sleep 0.02; exit 7\n")
        bash_executable.cache_clear()
        try:
            failed = subprocess.run([bash_executable(), "-c", failed_script], capture_output=True, text=True,
                                    env=bash_environment(), cwd=ROOT)
        finally:
            bash_executable.cache_clear()
        self.assertEqual(failed.returncode, 7, failed.stderr)
        self.assertRegex(failed.stdout, r"(?m)^\[TIME\] [1-9]\d* ms \| fixture phase \(failed\)$")
        self.assertRegex(failed.stdout, r"(?m)^\[TIME\] [1-9]\d* ms \| IB build total \(failed\)$")

    def test_representative_matrix_has_eleven_unique_scenarios(self):
        data = acceptance.load_scenarios()
        self.assertEqual(data["name"], "representative")
        self.assertEqual([item["id"] for item in data["scenarios"]],
                         [f"R{number:02}" for number in range(1, 12)])
        for item in data["scenarios"]:
            self.assertIn(item["builder"], {"imagebuilder", "sourcebuilder"})
            self.assertIn(item["target"]["package_manager"], {"apk", "opkg"})
            self.assertTrue(item["expected_images"])
            self.assertIn("abi", item["target"])
            self.assertRegex(item["source"]["commit"], r"^[0-9a-f]{40}$")
            self.assertEqual(acceptance.validate_postconditions(item.get("postconditions")), [])
            if item.get("profile") and (ROOT / "profiles" / f"{item['profile']}.conf").is_file():
                self.assertEqual(item["profile_sha256"], acceptance.profile_sha256(
                    ROOT / "profiles" / f"{item['profile']}.conf"))
            if item.get("profile_fixture"):
                self.assertEqual(item["profile_fixture"]["sha256"], acceptance.profile_sha256(
                    ROOT / item["profile_fixture"]["path"]))

    def test_coverage_plan_reports_declared_dimensions_and_out_of_scope(self):
        coverage = acceptance.acceptance_coverage(acceptance.load_scenarios()["scenarios"])
        self.assertEqual(len(coverage["abi"]), 4)
        self.assertEqual(len(coverage["target_subtarget"]), 6)
        self.assertEqual(len(coverage["release_generations"]), 5)
        self.assertEqual(coverage["distributions"], ["ImmortalWrt", "OpenWrt"])
        self.assertEqual(coverage["package_managers"], ["apk", "opkg"])
        self.assertEqual(coverage["builders"], ["imagebuilder", "sourcebuilder"])
        self.assertEqual(coverage["out_of_scope_platforms"], ["x86", "riscv"])

    def test_coverage_plan_preserves_run_failures_and_separate_rechecks(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            reports = root / "artifacts" / "acceptance" / "run-one"
            reports.mkdir(parents=True)
            (reports / "run.json").write_text(json.dumps({
                "type": "acceptance-run", "run_id": "run-one", "status": "FAIL",
                "scenarios": [{"scenario_id": "R05", "status": "FAIL", "phase": "post-build",
                               "build_exit_code": 0},
                              {"scenario_id": "R01", "status": "BLOCKED", "phase": "preflight"}],
            }), encoding="utf-8")
            (reports / "postcondition-recheck.json").write_text(json.dumps({
                "scenario_id": "R05", "status": "PASS",
            }), encoding="utf-8")
            (reports / "r01-postcondition-recheck.json").write_text(json.dumps({
                "scenario_id": "R01", "status": "PASS",
            }), encoding="utf-8")
            with mock.patch.object(acceptance, "ROOT", root):
                runs, rechecks, counts = acceptance.acceptance_run_inventory()
            self.assertEqual(runs[0]["status"], "FAIL")
            self.assertEqual(runs[0]["scenarios"][0], {"scenario_id": "R05", "status": "FAIL",
                                                        "phase": "post-build", "build_exit_code": 0,
                                                        "duration_ms": None})
            self.assertEqual(sorted(item["scenario_id"] for item in rechecks), ["R01", "R05"])
            self.assertTrue(all(item["recheck_status"] == "PASS" for item in rechecks))
            self.assertEqual(counts, {"preflight": {"BLOCKED": 1}, "build": {}, "post-build": {"FAIL": 1}})

    def test_image_audits_do_not_turn_failed_build_validation_into_pass(self):
        self.assertEqual(acceptance.scenario_status(["PASS"], []), "PASS")
        self.assertEqual(acceptance.scenario_status(["PASS"], ["current profile packages"]), "FAIL")
        self.assertEqual(acceptance.scenario_status(["UNVERIFIED"], []), "UNVERIFIED")
        self.assertEqual(acceptance.scenario_status([], []), "FAIL")

    def test_inventory_audit_evidence_requires_exact_image_digest(self):
        image = {"sha256": "a" * 64, "profile_id": "router-a", "collection": "firmware_output/a/1"}
        reports = [{"image_sha256": "b" * 64, "status": "pass", "rootfs_recognized": True}]
        acceptance.attach_audit_evidence(image, reports)
        self.assertEqual(image["audit_status"], "UNVERIFIED")
        self.assertFalse(image["rootfs_recognized"])
        image = {"sha256": "a" * 64, "profile_id": "router-a", "collection": "firmware_output/a/1"}
        reports = [
            {"path": "wrong-profile.json", "image_sha256": "a" * 64,
             "profile_id": "router-b", "collection": "firmware_output/a/1",
             "status": "pass", "rootfs_recognized": True},
            {"path": "wrong-collection.json", "image_sha256": "a" * 64,
             "profile_id": "router-a", "collection": "firmware_output/a/2",
             "status": "pass", "rootfs_recognized": True},
            {"path": "matched-fail.json", "image_sha256": "a" * 64,
             "profile_id": "router-a", "collection": "firmware_output/a/1",
             "status": "fail", "rootfs_recognized": True},
            {"path": "matched-pass.json", "image_sha256": "a" * 64,
             "profile_id": "router-a", "collection": "firmware_output/a/1",
             "status": "pass", "rootfs_recognized": True},
        ]
        acceptance.attach_audit_evidence(image, reports)
        self.assertEqual(image["audit_status"], "pass")
        self.assertEqual(image["audit_report"], "matched-pass.json")
        image = {"sha256": "a" * 64, "profile_id": "router-a", "collection": "firmware_output/a/1"}
        acceptance.attach_audit_evidence(image, [
            {"image_sha256": "a" * 64, "profile_id": "router-a", "collection": "firmware_output/a/1",
             "status": "fail", "extract_status": "fail",
             "rootfs_recognized": False, "reason": "unknown format"}])
        self.assertEqual(image["audit_status"], "fail")
        self.assertEqual(image["reason"], "unknown format")

    def test_matrix_finalizer_binds_saved_run_to_snapshot_config_and_image_bytes(self):
        scenario = {"id": "R02", "profile": "fixture-profile", "builder": "imagebuilder",
                    "profile_sha256": "e" * 64,
                    "source": {"repository": "https://example.invalid/openwrt.git", "ref": "v1.2.3",
                               "commit": "a" * 40},
                    "target": {"profile": "device", "target": "testtarget", "subtarget": "testsub",
                               "abi": "aarch64_generic"},
                    "expected_images": ["*sysupgrade.bin"],
                    "kernel_config": {"CONFIG_FIXTURE": "y"},
                    "postconditions": [{"type": "rootfs_file", "path": "etc/marker", "sha256": "b" * 64}]}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            source_profile = root / "profiles" / "fixture-profile.conf"
            source_profile.parent.mkdir(parents=True)
            profile_bytes = b"SRC_TARGET='testtarget'\nSRC_EXTRA_CONFIG='CONFIG_BASE=y'\n"
            source_profile.write_bytes(profile_bytes)
            profile_hash = hashlib.sha256(profile_bytes).hexdigest()
            scenario["profile_sha256"] = profile_hash
            with mock.patch.object(acceptance, "ROOT", root):
                effective_profile_bytes = acceptance.effective_profile_text(scenario).encode("utf-8")
            effective_profile_hash = hashlib.sha256(effective_profile_bytes).hexdigest()
            self.assertNotEqual(profile_hash, effective_profile_hash)
            run_root = root / "artifacts/acceptance/run-one"
            collection = run_root / "outputs/R02/collection"
            audit_path = run_root / "firmware_audit/audit.json"
            tree_path = run_root / "firmware_audit/tree.json"
            effective_profile = run_root / "R02-effective-profile.conf"
            collection.mkdir(parents=True)
            audit_path.parent.mkdir()
            effective_profile.write_bytes(effective_profile_bytes)
            image_bytes = b"firmware image bytes"
            (collection / "device-sysupgrade.bin").write_bytes(image_bytes)
            digest = hashlib.sha256(image_bytes).hexdigest()
            tree = {"schema": 1, "rootfs_tree_sha256": "c" * 64, "entries": [
                {"path": "etc/marker", "type": "file", "sha256": "b" * 64}]}
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            audit = {"status": "pass", "profile_id": "fixture-profile", "image": "device-sysupgrade.bin",
                     "image_artifact": {"name": "device-sysupgrade.bin", "sha256": digest,
                                        "collection": "tmp/acceptance/run-one/R02/stage/firmware_output/"
                                                     "imagebuilder/fixture-profile/collection"},
                     "rootfs_tree_sha256": "c" * 64, "installed_software": [],
                     "results": [{"check": "rootfs tree", "status": "pass", "ok": True}]}
            audit_path.write_text(json.dumps(audit), encoding="utf-8")
            (collection / "routerfw-build-snapshot.json").write_text(json.dumps({
                "schema": 1, "profile_id": "fixture-profile", "target_profile": "device",
                "mode": "imagebuilder", "profile_sha256": effective_profile_hash}), encoding="utf-8")
            (collection / "config.buildinfo").write_text("\n".join((
                "CONFIG_TARGET_testtarget=y", "CONFIG_TARGET_testtarget_testsub=y",
                "CONFIG_TARGET_testtarget_testsub_DEVICE_device=y",
                'CONFIG_TARGET_ARCH_PACKAGES="aarch64_generic"')) + "\n", encoding="utf-8")
            (run_root / "R02-validation.json").write_text(json.dumps({
                "scenario_id": "R02", "status": "PASS"}), encoding="utf-8")
            run = {"schema": 1, "type": "acceptance-run", "run_id": "run-one", "status": "PASS",
                   "scenarios": [{"scenario_id": "R02", "status": "PASS", "build_exit_code": 0,
                                  "output_collection": collection.relative_to(root).as_posix(),
                                  "effective_profile": effective_profile.relative_to(root).as_posix(),
                                  "effective_profile_sha256": effective_profile_hash,
                                  "preflight": {"resolved_source": {**scenario["source"], "matches_pin": True},
                                                "checks": [{"check": "profile contract", "status": "pass",
                                                            "detail": {"sha256": profile_hash,
                                                                       "pinned_sha256": profile_hash}}]},
                                  "images": [{"image": "device-sysupgrade.bin", "sha256": digest,
                                              "status": "PASS", "audit_report": audit_path.relative_to(root).as_posix(),
                                              "rootfs_tree": tree_path.relative_to(root).as_posix(),
                                              "postconditions": [{"type": "rootfs_file", "status": "PASS"}]}]}]}
            (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
            with mock.patch.object(acceptance, "ROOT", root), \
                    mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [scenario]}):
                result = acceptance.finalize_matrix()
                self.assertEqual(result["scenarios"][0]["status"], "PASS")
                self.assertEqual(result["scenarios"][0]["images"][0]["effective_profile_sha256"],
                                 effective_profile_hash)
                snapshot = json.loads((collection / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
                snapshot["profile_sha256"] = "d" * 64
                (collection / "routerfw-build-snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
                result = acceptance.finalize_matrix()
                self.assertEqual(result["scenarios"][0]["status"], "UNVERIFIED")
                snapshot["profile_sha256"] = effective_profile_hash
                (collection / "routerfw-build-snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
                effective_profile.write_bytes(b"different but valid profile text\n")
                result = acceptance.finalize_matrix()
                self.assertEqual(result["scenarios"][0]["status"], "UNVERIFIED")
                effective_profile.write_bytes(effective_profile_bytes)
                run["scenarios"][0]["images"][0]["postconditions"] = []
                (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
                result = acceptance.finalize_matrix()
                self.assertEqual(result["scenarios"][0]["status"], "UNVERIFIED")
                run["scenarios"][0]["images"][0]["postconditions"] = [
                    {"type": "rootfs_file", "status": "FAIL"}]
                (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
                result = acceptance.finalize_matrix()
                self.assertEqual(result["scenarios"][0]["status"], "UNVERIFIED")
                run["scenarios"][0]["images"][0]["postconditions"] = [
                    {"type": "rootfs_file", "status": "PASS"}]
                (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
                snapshot = json.loads((collection / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
                snapshot["profile_id"] = "wrong-profile"
                (collection / "routerfw-build-snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
                result = acceptance.finalize_matrix()
            self.assertEqual(result["scenarios"][0]["status"], "UNVERIFIED")

    def test_image_format_does_not_parse_release_version_as_extension(self):
        self.assertEqual(acceptance.file_format(
            "openwrt-23.05.6-custom-rostelecom_s1010-initramfs-factory.img"), ".img")
        self.assertEqual(acceptance.file_format("openwrt-25.12.2-router-ext4-sysupgrade.img.gz"), ".img.gz")

    def test_profile_pin_ignores_platform_line_endings_and_bom(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            windows = Path(scratch) / "windows.conf"
            linux = Path(scratch) / "linux.conf"
            windows.write_bytes(b"\xef\xbb\xbfA=1\r\n")
            linux.write_bytes(b"A=1\n")
            self.assertEqual(acceptance.profile_sha256(windows), acceptance.profile_sha256(linux))

    def test_acceptance_scratch_cleanup_removes_only_empty_run_parent(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            base = root / "tmp/acceptance"
            run = base / "run-one"
            target = run / "R01"
            target.mkdir(parents=True)
            neighbor = base / "run-two"
            neighbor.mkdir()
            keep = neighbor / "keep.txt"
            keep.write_text("preserve", encoding="utf-8")
            with mock.patch.object(acceptance, "ROOT", root):
                acceptance.cleanup_acceptance_scratch(target)
                with self.assertRaisesRegex(ValueError, "outside tmp/acceptance"):
                    acceptance.cleanup_acceptance_scratch(root / "important")
            self.assertFalse(run.exists())
            self.assertEqual(keep.read_text(encoding="utf-8"), "preserve")

    def test_smoke_does_not_hide_extraction_or_integrity_failures(self):
        historical = {"status": "fail", "results": [
            {"check": "build snapshot", "status": "fail", "detail": "missing; available on old builds"}]}
        self.assertEqual(acceptance.smoke_audit_status(historical, 1), "UNVERIFIED")
        for check in ("rootfs extraction", "SHA256 manifest"):
            report = {"status": "fail", "results": [{"check": check, "status": "fail", "detail": "bad"}]}
            self.assertEqual(acceptance.smoke_audit_status(report, 1), "FAIL")

    def test_isolated_profile_fixture_is_locked_and_used_in_preflight(self):
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)):
            result = acceptance.preflight("R05", online=False)
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertTrue(any(item["check"] == "profile contract" and item["status"] == "pass"
                            for item in result["checks"]))
        self.assertFalse(any("profile 'acceptance_iw_25122_filogic' is not present" in item
                             for item in result["blockers"]))
        self.assertEqual(result["blockers"], [])
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R05")
        self.assertEqual(len(scenario["feed_lock"]["feeds"]), 5)
        self.assertFalse(scenario["features"]["vermagic_override"])
        self.assertNotIn("package_source", scenario)
        damaged = dict(scenario)
        damaged["profile_fixture"] = dict(scenario["profile_fixture"], sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "wrong SHA256"):
            acceptance.scenario_profile_path(damaged)
        damaged["profile_fixture"] = dict(
            scenario["profile_fixture"], path="tests/acceptance/fixtures/profiles/../../../../AGENTS.md")
        with self.assertRaisesRegex(ValueError, "unsafe"):
            acceptance.scenario_profile_path(damaged)

    def test_staged_compose_uses_private_volumes_and_only_scratch_output(self):
        scenario = acceptance.load_scenarios()["scenarios"][0]
        scenario["feed_lock"] = {"schema": 1, "feeds": [
            {"name": "packages", "url": "https://example.invalid/packages.git", "commit": "a" * 40}]}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            run_root = Path(scratch) / "R01"
            run_root.mkdir()
            stage = acceptance.stage_scenario(scenario, run_root)
            compose_path, service = acceptance.compose_file(scenario, stage, run_root)
            config = compose_path.read_text(encoding="utf-8")
            self.assertEqual(service, "builder-src-openwrt")
            output_mount = str(stage / "firmware_output" / "sourcebuilder" / scenario["profile"])
            self.assertIn(output_mount.replace("\\", "\\\\"), config)
            self.assertIn("acceptance-work-r01", config)
            self.assertIn("acceptance-cache-r01", config)
            self.assertIn("seccomp:unconfined", config)
            self.assertIn("ROUTERFW_ACCEPTANCE_FEEDS_LOCK", config)
            self.assertTrue((stage / "feeds.lock.json").is_file())
            self.assertNotIn("../firmware_output", config)
            self.assertIn(str((run_root / "build-context").resolve()).replace("\\", "\\\\"), config)
            self.assertTrue((run_root / "build-context/system/src.dockerfile").is_file())

    def test_staging_copies_locked_custom_file_fixture(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R06")
        self.assertEqual(acceptance.verify_fixture_lock(scenario), [])
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            stage = acceptance.stage_scenario(scenario, Path(scratch))
            marker = stage / "overlay_files/etc/routerfw-acceptance/radxa-marker"
            self.assertEqual(marker.read_bytes(), b"routerFW representative acceptance marker v1\n")
            staged_profile = (stage / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8")
            self.assertIn('IMAGE_PKGS=""', staged_profile.splitlines())
            self.assertIn("podkop", (ROOT / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8"))

    def test_package_lock_stages_and_rechecks_exact_fixture_bytes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            fixture = root / "tests/acceptance/fixtures/custom_packages/demo.apk"
            fixture.parent.mkdir(parents=True)
            fixture.write_bytes(b"pinned package bytes")
            digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
            (root / "profiles").mkdir()
            (root / "profiles/demo.conf").write_text("PROFILE_NAME=demo\n", encoding="utf-8")
            scenario = {"profile": "demo", "package_lock": {"packages": [{
                "path": "tests/acceptance/fixtures/custom_packages/demo.apk",
                "filename": "demo-1.apk", "sha256": digest,
            }]}}
            with mock.patch.object(acceptance, "ROOT", root):
                stage = acceptance.stage_scenario(scenario, root / "run")
                staged_package = stage / "input_packages/demo-1.apk"
                self.assertEqual(hashlib.sha256(staged_package.read_bytes()).hexdigest(), digest)
                fixture.write_bytes(b"changed after lock")
                with self.assertRaisesRegex(ValueError, "locked package fixture"):
                    acceptance.stage_scenario(scenario, root / "retry")

    def test_staged_profile_opts_into_apk_signature_verification(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R04")
        def fake_download(_url, destination, _digest):
            destination.write_bytes(b"pinned external fixture")

        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch, \
                mock.patch.object(acceptance, "download_pinned_file", side_effect=fake_download):
            stage = acceptance.stage_scenario(scenario, Path(scratch))
            profile = (stage / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8")
            self.assertIn("VERIFY_APK_SIGNATURES=1", profile)
            self.assertIn(scenario["external_feed_lock"]["key_sha256"], profile)
            self.assertIn("luci-app-tn-netports", profile)
            self.assertIn("fantastic_luci", profile)
            staged_values = validate_build.profile_values(stage / "profiles" / f"{scenario['profile']}.conf")
            packages, _ = validate_build.profile_packages(staged_values)
            self.assertIn("luci-app-tn-netports", packages)
            self.assertNotIn("${IMAGE_PKGS}", staged_values["IMAGE_PKGS"])
            package = stage / "input_packages/luci-app-tn-netports-2.0.6-r1.apk"
            self.assertEqual(package.read_bytes(), b"pinned external fixture")

    def test_external_feed_preflight_pins_source_key_index_and_package_bytes(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R04")
        expected_hashes = {
            scenario["external_feed_lock"]["key_url"]: scenario["external_feed_lock"]["key_sha256"],
            scenario["external_feed_lock"]["repositories"][0]["url"].rstrip("/") + "/packages.adb":
                scenario["external_feed_lock"]["repositories"][0]["index_sha256"],
            scenario["package_lock"]["packages"][0]["url"]: scenario["package_lock"]["packages"][0]["sha256"],
        }

        def resolve(repository, ref):
            if repository == scenario["source"]["repository"]:
                return scenario["source"]["commit"], None
            return scenario["external_feed_lock"]["commit"], None

        with mock.patch.object(acceptance, "resolve_ref", side_effect=resolve), \
                mock.patch.object(acceptance, "sha256_url", side_effect=lambda url: expected_hashes[url]), \
                mock.patch.object(acceptance, "compose_runtime", return_value=(["docker", "compose"], None)), \
                mock.patch.object(acceptance, "docker_memory_bytes", return_value=32 * 1024**3):
            result = acceptance.preflight("R04", online=True)
        self.assertEqual(result["status"], "READY", result["blockers"] + result["failures"])
        feed_check = next(item for item in result["checks"] if item["check"] == "external package feed")
        self.assertEqual(feed_check["status"], "pass")

    def test_sha256_url_streams_https_bytes_and_enforces_size_limit(self):
        class Response:
            def __init__(self, chunks):
                self.chunks = iter(chunks)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _size):
                return next(self.chunks, b"")

        with mock.patch.object(acceptance, "urlopen", return_value=Response([b"fixture"])) as open_url:
            self.assertEqual(acceptance.sha256_url("https://example.invalid/fixture"),
                             hashlib.sha256(b"fixture").hexdigest())
            open_url.assert_called_once()
        with mock.patch.object(acceptance, "urlopen", return_value=Response([b"oversize"])):
            with self.assertRaisesRegex(ValueError, "size limit"):
                acceptance.sha256_url("https://example.invalid/fixture", limit=3)

    def test_download_pinned_file_rechecks_and_removes_wrong_bytes(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload
                self.read_done = False

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _size):
                if self.read_done:
                    return b""
                self.read_done = True
                return self.payload

        payload = b"verified payload"
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            target = Path(scratch) / "package.apk"
            with mock.patch.object(acceptance, "urlopen", return_value=Response(payload)):
                acceptance.download_pinned_file("https://example.invalid/package.apk", target,
                                                 hashlib.sha256(payload).hexdigest())
            self.assertEqual(target.read_bytes(), payload)
            with mock.patch.object(acceptance, "urlopen", return_value=Response(payload)):
                with self.assertRaisesRegex(ValueError, "differs from its pin"):
                    acceptance.download_pinned_file("https://example.invalid/package.apk", target, "0" * 64)
            self.assertFalse(target.exists())

    def test_image_specific_manifest_is_locked_to_factory_only(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R08")
        self.assertEqual(acceptance.verify_fixture_lock(scenario), [])
        factory = acceptance.image_manifest_for(
            scenario, "openwrt-23.05.6-custom-ramips-mt7620-rostelecom_s1010-initramfs-factory.img")
        sysupgrade = acceptance.image_manifest_for(
            scenario, "openwrt-23.05.6-custom-ramips-mt7620-rostelecom_s1010-squashfs-sysupgrade.bin")
        self.assertEqual(factory.name, "r08-initramfs-factory.manifest")
        self.assertIsNone(sysupgrade)

    def test_all_on_fixture_stages_hook_and_source_overlay_markers(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R05")
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            (root / "profiles").mkdir()
            profile_fixture = ROOT / scenario["profile_fixture"]["path"]
            staged_fixture = root / scenario["profile_fixture"]["path"]
            staged_fixture.parent.mkdir(parents=True)
            shutil.copyfile(profile_fixture, staged_fixture)
            for entries in scenario["fixtures"].values():
                for entry in entries:
                    source = ROOT / entry["path"]
                    target = root / entry["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
            with mock.patch.object(acceptance, "ROOT", root):
                errors = acceptance.verify_fixture_lock(scenario)
                stage = acceptance.stage_scenario(scenario, root / "run")
            self.assertEqual(errors, [])
            self.assertEqual((stage / "overlay_files/hooks.sh").read_bytes(),
                             (ROOT / "tests/acceptance/fixtures/custom_files/hooks.sh").read_bytes())
            marker = stage / "patches/package/base-files/files/etc/routerfw-acceptance/patch-marker"
            self.assertEqual(marker.read_bytes(), b"routerFW acceptance source overlay v1\n")
            package = stage / "input_packages/routerfw-acceptance-marker/Makefile"
            package_makefile = package.read_text(encoding="utf-8")
            self.assertIn("BuildPackage,routerfw-acceptance-marker", package_makefile)
            self.assertIn("Build/Compile := :", package_makefile)
            self.assertEqual((stage / "input_packages/routerfw-acceptance-marker/files/marker.txt").read_bytes(),
                             b"routerFW acceptance source package v1\n")
            scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R05")
            hook_marker = next(item for item in scenario["postconditions"]
                               if item.get("path") == "etc/routerfw-acceptance/hook-marker")
            self.assertEqual(hook_marker["sha256"], hashlib.sha256(
                b"routerFW acceptance hook v1\n").hexdigest())

    def test_sourcebuilder_stages_custom_packages_before_kconfig_defconfig(self):
        builder = (ROOT / "system" / "src_builder.sh").read_text(encoding="utf-8")
        self.assertLess(builder.index("cp -rf /input_packages/* package/"),
                        builder.index("\nmake defconfig\n"))

    def test_legacy_imagebuilder_uses_legacy_container_image(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R10")
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            run_root = Path(scratch) / "R10"
            run_root.mkdir()
            stage = acceptance.stage_scenario(scenario, run_root)
            compose_path, service = acceptance.compose_file(scenario, stage, run_root)
            self.assertEqual(service, "builder-oldwrt")
            self.assertTrue((run_root / "build-context/system/dockerfile.legacy").is_file())
            self.assertIn("system/dockerfile.legacy", compose_path.read_text(encoding="utf-8"))

    def test_profile_preflight_is_read_only_and_records_resolved_source(self):
        scenario = acceptance.load_scenarios()["scenarios"][0]
        pinned = scenario["source"]["commit"]
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)), \
                mock.patch.object(acceptance, "resolve_ref", return_value=(pinned, None)):
            with mock.patch.object(acceptance, "compose_runtime", return_value=(["docker", "compose"], None)), \
                    mock.patch.object(acceptance, "docker_memory_bytes", return_value=16 * 1024**3):
                result = acceptance.preflight("R01", online=True)
        self.assertEqual(result["resolved_source"]["commit"], pinned)
        self.assertTrue(result["resolved_source"]["matches_pin"])
        self.assertFalse((ROOT / "profiles" / "acceptance_R01.conf").exists())

    def test_remote_imagebuilder_is_ready_only_with_matching_url_and_sha256_pin(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R06")
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)), \
                mock.patch.object(acceptance, "resolve_ref", return_value=(scenario["source"]["commit"], None)), \
                mock.patch.object(acceptance, "compose_runtime", return_value=(["docker", "compose"], None)), \
                mock.patch.object(acceptance, "docker_memory_bytes", return_value=16 * 1024**3):
            result = acceptance.preflight("R06", online=True)
        archive_check = next(item for item in result["checks"] if item["check"] == "Image Builder input")
        self.assertEqual(result["status"], "READY")
        self.assertEqual(archive_check["status"], "pass")
        self.assertIn("builder verifies downloaded bytes", archive_check["detail"])

    def test_preflight_blocks_insufficient_docker_memory(self):
        scenario = acceptance.load_scenarios()["scenarios"][0]
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)), \
                mock.patch.object(acceptance, "resolve_ref", return_value=(scenario["source"]["commit"], None)), \
                mock.patch.object(acceptance, "compose_runtime", return_value=(["docker", "compose"], None)), \
                mock.patch.object(acceptance, "docker_memory_bytes", return_value=8 * 1024**3):
            result = acceptance.preflight("R01", online=True)
        self.assertTrue(any("insufficient memory" in item for item in result["blockers"]))
        memory_check = next(item for item in result["checks"] if item["check"] == "Docker memory")
        self.assertEqual(memory_check["status"], "fail")

    def test_preflight_rejects_source_ref_that_moved_after_pin(self):
        with mock.patch.object(acceptance, "resolve_ref", return_value=("a" * 40, None)):
            result = acceptance.preflight("R01", online=True)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("does not match" in item for item in result["failures"]))

    def test_scenario_loader_rejects_non_object_json(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            malformed = Path(scratch) / "scenarios.json"
            malformed.write_text("[]", encoding="utf-8")
            with mock.patch.object(acceptance, "SCENARIOS", malformed):
                with self.assertRaisesRegex(ValueError, "unsupported schema"):
                    acceptance.load_scenarios()

    def test_ref_resolution_uses_git_remote_read_only(self):
        fake = mock.Mock(returncode=0, stdout=f"{'a' * 40}\trefs/tags/v1^{{}}\n", stderr="")
        with mock.patch.object(acceptance.subprocess, "run", return_value=fake) as run:
            commit, error = acceptance.resolve_ref("https://example.invalid/project.git", "v1")
        self.assertEqual(commit, "a" * 40)
        self.assertIsNone(error)
        self.assertEqual(run.call_args.args[0][0:2], ["git", "ls-remote"])

    def test_output_path_cannot_escape_repository(self):
        with self.assertRaisesRegex(ValueError, "inside the repository"):
            acceptance.write_json(Path("../outside.json"), {"ok": True})

    def test_output_json_is_atomic_and_parseable(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            target = Path(scratch) / "result.json"
            acceptance.write_json(target, {"status": "UNVERIFIED"})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"status": "UNVERIFIED"})
            self.assertEqual(list(Path(scratch).iterdir()), [target])

    def test_offline_preflight_is_unverified_not_ready(self):
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)):
            result = acceptance.preflight("R01", online=False)
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertTrue(any(item["check"] == "source ref" and item["status"] == "unverified"
                            for item in result["checks"]))
        self.assertEqual(result["blockers"], [])

    def test_preflight_accepts_inline_immutable_feed_lock(self):
        scenarios = acceptance.load_scenarios()
        scenarios["scenarios"][0]["feed_lock"] = {"schema": 1, "feeds": [
            {"name": "packages", "url": "https://example.invalid/packages.git", "commit": "b" * 40}]}
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=200 * 1024**3)), \
                mock.patch.object(acceptance, "load_scenarios", return_value=scenarios):
            result = acceptance.preflight("R01", online=False)
        self.assertFalse(any("Source Builder feeds" in item or "feed lock" in item
                             for item in result["blockers"]))

    def test_preflight_reports_insufficient_disk_as_a_distinct_blocker(self):
        with mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=0)):
            result = acceptance.preflight("R01", online=False)
        self.assertIn("insufficient free disk for the scenario budget", result["blockers"])
        disk_check = next(item for item in result["checks"] if item["check"] == "free disk")
        self.assertEqual(disk_check["status"], "fail")

    def test_postconditions_require_passed_audit_evidence_and_exact_values(self):
        scenario = {"postconditions": [
            {"type": "rootfs_file", "path": "etc/marker", "sha256": "a" * 64},
            {"type": "installed_package", "name": "demo", "version": "1.2-r0"},
            {"type": "audit_check", "name": "module vermagic"},
        ]}
        tree = {"rootfs_tree_sha256": "b" * 64,
                "entries": [{"path": "etc/marker", "type": "file", "sha256": "a" * 64}]}
        audit = {"rootfs_tree_sha256": "b" * 64,
                 "installed_software": [{"name": "demo", "version": "1.2-r0"}],
                 "results": [{"check": "rootfs tree", "status": "pass", "ok": True},
                             {"check": "installed packages", "status": "pass", "ok": True},
                             {"check": "module vermagic", "status": "pass", "ok": True}]}
        outcomes = acceptance.evaluate_postconditions(scenario, audit, tree, {}, Path("."), {})
        self.assertEqual([item["status"] for item in outcomes], ["PASS", "PASS", "PASS"])
        audit["results"][0]["status"] = "unverified"
        outcomes = acceptance.evaluate_postconditions(scenario, audit, tree, {}, Path("."), {})
        self.assertEqual(outcomes[0]["status"], "FAIL")
        audit["installed_software"][0]["version"] = "1.2-r1"
        outcomes = acceptance.evaluate_postconditions(scenario, audit, tree, {}, Path("."), {})
        self.assertEqual(outcomes[1]["status"], "FAIL")

    def test_hook_and_vermagic_postconditions_need_recorded_evidence(self):
        scenario = {"postconditions": [{"type": "hooks_executed"},
                                       {"type": "kernel_abi_differs_from", "scenario": "R01"}]}
        audit = {"results": [{"check": "hooks", "status": "pass", "ok": True},
                             {"check": "module vermagic", "status": "pass",
                              "detail": "vermagic={'6.1': 1} module_dirs=['6.1'] build_hash="
                                        + "a" * 32 + " hash_matches_kernel_package=True"}]}
        snapshot = {"hooks": {"present": True, "executed": True}}
        reference = {"R01": [{"status": "pass", "results": [
            {"check": "module vermagic", "status": "pass",
             "detail": "vermagic={'6.1': 1} module_dirs=['6.1'] build_hash="
                       + "a" * 32 + " hash_matches_kernel_package=True"}]}]}
        outcomes = acceptance.evaluate_postconditions(scenario, audit, {}, snapshot, Path("."), reference)
        self.assertEqual([item["status"] for item in outcomes], ["PASS", "FAIL"])
        audit["results"][1]["detail"] = ("vermagic={'6.1': 1} module_dirs=['6.1'] build_hash="
                                           + "b" * 32 + " hash_matches_kernel_package=True")
        outcomes = acceptance.evaluate_postconditions(scenario, audit, {}, snapshot, Path("."), reference)
        self.assertEqual(outcomes[1]["status"], "PASS")
        self.assertEqual(acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), {})[0]["status"],
                         "FAIL")

    def test_sourcebuilder_no_custom_inputs_uses_only_sourcebuilder_snapshot_inputs(self):
        import validate_build
        scenario = {"builder": "sourcebuilder", "profile": "fixture",
                    "postconditions": [{"type": "no_custom_inputs"}]}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            staged = Path(scratch)
            labels = ("custom_files", "custom_patches", "src_packages")
            inputs = {}
            for label in (*labels, "custom_packages"):
                (staged / label / "fixture").mkdir(parents=True)
                if label in labels:
                    inputs[label] = validate_build.tree_hash(staged / label / "fixture")
            names = ("custom files", "hooks", "current custom_files", "current custom_patches",
                     "current src_packages")
            audit = {"results": [{"check": name, "status": "pass", "ok": True} for name in names]}
            snapshot = {"inputs": inputs, "rootfs_overlay": [],
                        "hooks": {"present": False, "executed": False}}
            outcomes = acceptance.evaluate_postconditions(scenario, audit, {}, snapshot, staged, {})
        self.assertEqual(outcomes[0]["status"], "PASS")

    def test_ready_preflight_runs_isolated_executor_and_records_result(self):
        scenarios = acceptance.load_scenarios()
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            expected = {"scenario_id": "R01", "status": "PASS", "phase": "post-build",
                        "duration_ms": 12, "images": [{"image": "firmware.itb", "audit_status": "PASS"}]}
            with mock.patch.object(acceptance, "ROOT", Path(scratch)), \
                    mock.patch.object(acceptance, "load_scenarios", return_value=scenarios), \
                    mock.patch.object(acceptance, "preflight", return_value={"status": "READY"}), \
                    mock.patch.object(acceptance, "run_build_scenario", return_value=expected) as run_build:
                report = acceptance.run_acceptance("R01", "blocked-run")
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["scenarios"][0]["phase"], "post-build")
            run_build.assert_called_once()
            self.assertTrue((Path(scratch) / "artifacts/acceptance/blocked-run/run.json").is_file())
            self.assertTrue((Path(scratch) / "artifacts/acceptance/blocked-run/summary.md").is_file())

    def test_representative_preflights_every_scenario_before_any_build(self):
        scenarios = acceptance.load_scenarios()
        checks = {item["id"]: {"status": "READY"} for item in scenarios["scenarios"]}
        checks["R11"] = {"status": "BLOCKED", "blockers": ["missing immutable input"]}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            with mock.patch.object(acceptance, "ROOT", Path(scratch)), \
                    mock.patch.object(acceptance, "load_scenarios", return_value=scenarios), \
                    mock.patch.object(acceptance, "preflight", side_effect=lambda scenario_id, online: checks[scenario_id]) as preflight, \
                    mock.patch.object(acceptance, "run_build_scenario") as run_build:
                report = acceptance.run_acceptance("representative", "blocked-series")
            self.assertEqual(report["status"], "BLOCKED")
            self.assertEqual(preflight.call_count, 11)
            run_build.assert_not_called()

    def test_representative_stops_after_first_non_pass_build(self):
        scenarios = acceptance.load_scenarios()
        checks = {item["id"]: {"status": "READY"} for item in scenarios["scenarios"]}
        first = {"scenario_id": "R01", "status": "FAIL", "phase": "post-build"}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            with mock.patch.object(acceptance, "ROOT", Path(scratch)), \
                    mock.patch.object(acceptance, "load_scenarios", return_value=scenarios), \
                    mock.patch.object(acceptance, "preflight", side_effect=lambda scenario_id, online: checks[scenario_id]), \
                    mock.patch.object(acceptance, "run_build_scenario", return_value=first) as run_build:
                report = acceptance.run_acceptance("representative", "fail-fast")
            self.assertEqual(report["status"], "FAIL")
            run_build.assert_called_once()
            self.assertEqual([item["status"] for item in report["scenarios"]],
                             ["FAIL"] + ["BLOCKED"] * 10)

    def test_report_rejects_non_object_json(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            report_dir = root / "artifacts/acceptance/bad-report"
            report_dir.mkdir(parents=True)
            (report_dir / "run.json").write_text("[]", encoding="utf-8")
            with mock.patch.object(acceptance, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "invalid schema"):
                    acceptance.read_run_report("bad-report")

    def test_verified_recheck_can_supply_r01_reference_and_checks_saved_image_bytes(self):
        scenarios = acceptance.load_scenarios()["scenarios"]
        profile = next(item["profile"] for item in scenarios if item["id"] == "R01")
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            run = root / "artifacts/acceptance/reference-run"
            output = run / "outputs/R01/collection"
            audits = run / "firmware_audit"
            output.mkdir(parents=True)
            audits.mkdir()
            image_bytes = b"verified R01 image"
            image = output / "firmware.itb"
            image.write_bytes(image_bytes)
            digest = hashlib.sha256(image_bytes).hexdigest()
            audit = {
                "status": "pass", "profile_id": profile, "image": image.name,
                "image_artifact": {"sha256": digest},
                "results": [{"check": "module vermagic", "status": "pass", "ok": True,
                             "detail": "vermagic={'6.1': 1} module_dirs=['6.1'] build_hash="
                                       + "a" * 32 + " hash_matches_kernel_package=True"}],
            }
            audit_path = audits / "firmware.json"
            audit_path.write_text(json.dumps(audit), encoding="utf-8")
            run_json = run / "run.json"
            run_json.write_text("{}", encoding="utf-8")
            recheck = run / "r01-postcondition-recheck.json"
            recheck.write_text(json.dumps({
                "schema": 1, "type": "acceptance-postcondition-recheck", "scenario_id": "R01",
                "status": "PASS", "rechecked_with_current_evaluator": True, "build_exit_code": 0,
                "derived_from": run_json.relative_to(root).as_posix(),
                "images": [{"status": "PASS", "sha256": digest,
                            "audit_report": audit_path.relative_to(root).as_posix()}],
            }), encoding="utf-8")
            with mock.patch.object(acceptance, "ROOT", root):
                reference = acceptance.load_reference_report(recheck, "R01")
                self.assertEqual(reference["image_sha256"], [digest])
                image.write_bytes(b"changed after audit")
                with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
                    acceptance.load_reference_report(recheck, "R01")

    def test_r02_variant_reaches_openwrt_kernel_config_without_mutating_profile(self):
        scenarios = acceptance.load_scenarios()["scenarios"]
        scenario = next(item for item in scenarios if item["id"] == "R02")
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            source_profile = ROOT / "profiles" / f"{scenario['profile']}.conf"
            original = source_profile.read_bytes()
            stage = acceptance.stage_scenario(scenario, root)
            profile = stage / "profiles" / f"{scenario['profile']}.conf"
            staged_text = profile.read_text(encoding="utf-8")
            self.assertIn("CONFIG_KERNEL_TASKSTATS=y", staged_text)
            self.assertEqual(source_profile.read_bytes(), original)

    def test_scenario_rejects_unsafe_kernel_config_variant(self):
        scenarios = acceptance.load_scenarios()
        scenarios["scenarios"][1]["kernel_config"] = {"CONFIG_TARGET_PROFILE": "y"}
        with mock.patch.object(acceptance, "SCENARIOS") as path:
            path.read_text.return_value = json.dumps(scenarios)
            with self.assertRaisesRegex(ValueError, "invalid kernel config variant"):
                acceptance.load_scenarios()

    def test_kernel_abi_postcondition_compares_verified_build_hash(self):
        scenario = {"postconditions": [{"type": "kernel_abi_differs_from", "scenario": "R01"}]}
        old_detail = "vermagic={'6.12 SMP': 61} module_dirs=['6.12'] build_hash=" + "a" * 32 + " hash_matches_kernel_package=True"
        new_detail = "vermagic={'6.12 SMP': 61} module_dirs=['6.12'] build_hash=" + "b" * 32 + " hash_matches_kernel_package=True"
        reference = {"R01": [{"status": "pass", "results": [
            {"check": "module vermagic", "status": "pass", "detail": old_detail}]}]}
        audit = {"results": [{"check": "module vermagic", "status": "pass", "ok": True,
                              "detail": new_detail}]}
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "PASS")
        audit["results"][0]["detail"] = old_detail
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "FAIL")
        audit["results"][0]["detail"] = new_detail.replace("hash_matches_kernel_package=True", "hash_matches_kernel_package=False")
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
