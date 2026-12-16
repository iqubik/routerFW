#!/usr/bin/env python3
"""Contract tests for representative acceptance planning and preflight."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import json
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

# Имитацию матрицы и staging держим на родной ФС: в WSL тысячи мелких
# операций на /mnt/c займут дольше самого теста. Проверки реальной границы
# проекта (например, write_json) по-прежнему пишут в ROOT / "tmp".
import temp_support
from bash_runner import bash_environment, bash_executable
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import acceptance
import validate_build
from firmware_audit.rootfs_inventory import inventory_sha256


class BuildProvenanceTests(unittest.TestCase):
    def test_batch_launcher_and_source_cache_are_bound_to_producer(self):
        with (tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch,
              mock.patch.object(acceptance.subprocess, "check_output", return_value="a" * 40),
              mock.patch.object(acceptance, "sha256", return_value="b" * 64) as digest,
              redirect_stderr(io.StringIO())):
            root = Path(scratch)
            before = acceptance.routerfw_build_provenance(root)
            for name in ("system/build_queue.ps1", "system/sb_download_cache.py"):
                with self.subTest(name=name):
                    digest.side_effect = lambda path: ("c" if path == root / name else "b") * 64
                    after = acceptance.routerfw_build_provenance(root)
                    self.assertNotEqual(before["producer"], after["producer"])
                    self.assertEqual(before["evaluator"], after["evaluator"])
                    self.assertFalse(acceptance._same_routerfw_identity(before, after))


    def test_audit_dependency_installer_is_bound_to_evaluator(self):
        with (tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch,
              mock.patch.object(acceptance.subprocess, "check_output", return_value="a" * 40),
              mock.patch.object(acceptance, "sha256", return_value="b" * 64) as digest,
              redirect_stderr(io.StringIO())):
            root = Path(scratch)
            before = acceptance.routerfw_build_provenance(root)
            change = root / "scripts/firmware_audit/install-python-deps.sh"
            digest.side_effect = lambda path: ("c" if path == change else "b") * 64
            after = acceptance.routerfw_build_provenance(root)
            self.assertEqual(before["producer"], after["producer"])
            self.assertNotEqual(before["evaluator"], after["evaluator"])
            self.assertFalse(acceptance._same_routerfw_identity(before, after))


class AcceptanceProgressTests(unittest.TestCase):
    def test_slow_phase_heartbeats_on_stderr_in_selected_locale(self):
        for locale in ("RU", "EN", "FA", "ZH"):
            with self.subTest(locale=locale), acceptance.using_locale(locale):
                waiting = acceptance.tr("accept_phase_wait", elapsed=0)
                label = acceptance.tr("accept_phase_git")
                received = threading.Event()

                class Stream(io.StringIO):
                    def write(self, value):
                        if f"{label} | {waiting}" in value:
                            received.set()
                        return super().write(value)

                out, err = io.StringIO(), Stream()
                with (redirect_stdout(out), redirect_stderr(err),
                      mock.patch.object(acceptance, "ACCEPTANCE_HEARTBEAT_SECONDS", 0.01),
                      mock.patch.object(acceptance, "perf_counter", return_value=0)):
                    with acceptance.acceptance_phase(label):
                        self.assertTrue(received.wait(2))
                self.assertEqual(out.getvalue(), "")
                lines = err.getvalue().splitlines()
                self.assertEqual(lines[0], f"[ACCEPTANCE] {label}")
                self.assertEqual(lines[-1], f"[ACCEPTANCE] {label} | "
                                 f"{acceptance.tr('accept_phase_done', elapsed='0.0')}")

    def test_interrupted_phase_does_not_claim_completion(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(KeyboardInterrupt):
            with acceptance.acceptance_phase("git status"):
                raise KeyboardInterrupt
        self.assertEqual(err.getvalue().splitlines(), ["[ACCEPTANCE] git status"])

    def test_preflight_cli_leaves_stdout_as_valid_json(self):
        out, err = io.StringIO(), io.StringIO()
        with (redirect_stdout(out), redirect_stderr(err),
              mock.patch.object(acceptance, "preflight", return_value={"status": "READY"}) as preflight):
            self.assertEqual(acceptance.main(["--lang", "EN", "preflight", "R03", "--offline"]), 0)
        preflight.assert_called_once_with("R03", online=False)
        self.assertEqual(json.loads(out.getvalue()), {"status": "READY"})
        self.assertIn("Preflight for R03.", err.getvalue())


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        # These tests run against scenario fixtures and simulated builders.
        # The host repository inventory is unrelated to their run identity.
        provenance = mock.patch.object(acceptance, "routerfw_build_provenance", return_value={
            "commit": "a" * 40, "dirty": False, "worktree_digest": "b" * 64, "files": {},
        })
        self.addCleanup(provenance.stop)
        provenance.start()

    def test_prebuilt_request_rejects_source_only_and_missing_required_components(self):
        request = {"ROUTERFW_SRC_PREBUILT": "required", "ROUTERFW_SRC_PREBUILT_TOOLCHAIN": "off"}
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            profile = Path(scratch) / "test.conf"
            profile.write_text('SRC_PREBUILT="off"\n', encoding="utf-8")
            for snapshot in (
                {},
                {"acceleration": {"requested": "required", "result": "fallback"}},
                {"acceleration": {"requested": "required", "result": "prepared",
                                  "components": {"llvm_bpf": {"sha256": "a" * 64}}}},
                {"acceleration": {"requested": "required", "result": "prepared",
                                  "components": {"cross_toolchain": {"sha256": "b" * 64}}}},
            ):
                with self.subTest(snapshot=snapshot), self.assertRaises(ValueError):
                    acceptance.verify_prebuilt_request(request, profile, snapshot)
            with self.assertRaises(ValueError):
                acceptance.verify_prebuilt_request(request, profile, {
                    "acceleration": {"requested": "required", "result": "prepared",
                                     "components": {"host_tools": {"image": "fixture"}}}})
            acceptance.verify_prebuilt_request({}, profile, {})

    def test_prebuilt_off_allows_user_toolchains_without_claiming_source_only(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            profile = root / "profile.conf"
            profile.write_text('SRC_PREBUILT="off"\n', encoding="utf-8")
            config = root / "build.config"
            for flag in ("CONFIG_EXTERNAL_TOOLCHAIN", "CONFIG_USE_LLVM_PREBUILT",
                         "CONFIG_BPF_TOOLCHAIN_PREBUILT"):
                config.write_text(f"{flag}=y\n", encoding="utf-8")
                snapshot = {"build_config_sha256": acceptance.sha256(config)}
                with self.subTest(flag=flag):
                    acceptance.verify_prebuilt_request({}, profile, snapshot, config)
                    evidence = acceptance._prebuilt_configuration_evidence(
                        {"ROUTERFW_SRC_PREBUILT": "off"}, profile, snapshot, config)
                    self.assertTrue(evidence["prebuilt_disabled"])
                    self.assertTrue(evidence["compiler_configuration"][{
                        "CONFIG_EXTERNAL_TOOLCHAIN": "external_gcc",
                        "CONFIG_USE_LLVM_PREBUILT": "prebuilt_llvm",
                        "CONFIG_BPF_TOOLCHAIN_PREBUILT": "prebuilt_llvm",
                    }[flag]])
            config.write_text("# CONFIG_EXTERNAL_TOOLCHAIN is not set\n"
                              "# CONFIG_USE_LLVM_PREBUILT is not set\n"
                              "CONFIG_BPF_TOOLCHAIN_BUILD_LLVM=y\n", encoding="utf-8")
            snapshot = {"build_config_sha256": acceptance.sha256(config)}
            acceptance.verify_prebuilt_request({}, profile, snapshot, config)
            with self.assertRaisesRegex(ValueError, "not bound"):
                acceptance.verify_prebuilt_request({}, profile, {"build_config_sha256": "0" * 64}, config)
            evidence = acceptance._prebuilt_configuration_evidence(
                {"ROUTERFW_SRC_PREBUILT": "off"}, profile, snapshot, config)
            self.assertTrue(evidence["prebuilt_disabled"])
            self.assertTrue(evidence["compiler_configuration"]["source_llvm_selected"])
            self.assertFalse(acceptance._prebuilt_configuration_evidence(
                {"ROUTERFW_SRC_PREBUILT": "auto"}, profile, snapshot, config)["prebuilt_disabled"])

    def test_prepared_llvm_is_unverified_and_config_drift_fails(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            profile = root / "test.conf"
            profile.write_text('SRC_PREBUILT="auto"\nSRC_REPO="https://github.com/openwrt/openwrt.git"\n'
                               'SRC_BRANCH="v25.12.6"\nSRC_TARGET="mediatek"\nSRC_SUBTARGET="filogic"\n',
                               encoding="utf-8")
            config = root / "build.config"
            config.write_text("CONFIG_NEED_BPF_TOOLCHAIN=y\nCONFIG_USE_LLVM_PREBUILT=y\n", encoding="utf-8")
            archive = "llvm-bpf-21.1.6.Linux-x86_64.tar.zst"
            state = root / ".routerfw-prebuilt-build"
            sums = state / "release-evidence" / "sha256sums"
            sums.parent.mkdir(parents=True)
            sums.write_text(f"{'a' * 64} *{archive}\n", encoding="utf-8")
            evidence = {
                "source_commit": "b" * 40,
                "release_manifest": {"sha256": acceptance.sha256(sums),
                                     "signer": "gpg:" + acceptance.OPENWRT_RELEASE_FINGERPRINT},
                "components": {"llvm_bpf": {
                    "sha256": "a" * 64, "version": "21.1.6", "release_signature_verified": True,
                    "url": "https://downloads.openwrt.org/releases/25.12.6/targets/mediatek/filogic/" + archive}},
            }
            (state / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
            buildinfo = root / "config.buildinfo"
            buildinfo.write_text("CONFIG_PACKAGE_qosify=y\n", encoding="utf-8")
            source = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8")
            runtime = source.split("<<'PY_ROUTERFW_SNAPSHOT'\n", 1)[1].split("\nPY_ROUTERFW_SNAPSHOT", 1)[0]
            helper = root / "snapshot-runtime.py"
            helper.write_text(runtime, encoding="utf-8")
            capture = root / "capture.json"
            base = [sys.executable, "-B", str(helper)]
            subprocess.run([*base, "capture", str(profile), "test", str(capture)], cwd=root, check=True)
            env = {**os.environ, "ROUTERFW_BUILD_RUN_ID": ""}
            subprocess.run([*base, "finalize", str(capture), str(root), "sourcebuilder", str(buildinfo),
                            "overlay", "hook", "0", "b" * 40, "", "auto", "prepared"],
                           cwd=root, env=env, check=True)
            snapshot = json.loads((root / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(snapshot["config_sha256"], acceptance.sha256(buildinfo))
            self.assertEqual(snapshot["build_config_sha256"], acceptance.sha256(config))
            with self.assertRaisesRegex(ValueError, "sha256sums.asc"):
                acceptance.verify_prebuilt_request({}, profile, snapshot, config)
            # Cryptographic trust has a separate fixture. Exercise the real producer and evaluator here.
            with mock.patch.object(acceptance, "verify_saved_release_manifest") as verify_signature:
                self.assertEqual(acceptance.verify_prebuilt_request({}, profile, snapshot, config), "UNVERIFIED")
                verify_signature.assert_called_once()
                config.write_text("CONFIG_NEED_BPF_TOOLCHAIN=y\nCONFIG_USE_LLVM_BUILD=y\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "not bound"):
                    acceptance.verify_prebuilt_request({}, profile, snapshot, config)
                snapshot["build_config_sha256"] = acceptance.sha256(config)
                with self.assertRaisesRegex(ValueError, "LLVM evidence contradicts"):
                    acceptance.verify_prebuilt_request({}, profile, snapshot, config)

    @unittest.skipUnless(shutil.which("openssl"), "requires OpenSSL Ed25519 verifier")
    def test_saved_usign_signature_uses_catalog_key_and_rejects_changed_bytes(self):
        prefix = b"Ed" + bytes.fromhex("0123456789abcdef")
        key = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        signature = bytes.fromhex(
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            root = Path(scratch)
            (root / "sha256sums").write_bytes(b"r")
            (root / "sha256sums.sig").write_bytes(
                b"untrusted comment: signed by key 0123456789abcdef\n"
                + base64.b64encode(prefix + signature) + b"\n")
            (root / "release.pub").write_bytes(b"untrusted adjacent key")
            with mock.patch.dict(acceptance.IMMORTAL_RELEASE_KEYS,
                                 {"25.12": base64.b64encode(prefix + key).decode("ascii")}):
                args = ("immortalwrt", "v25.12.2", root, "usign:0123456789abcdef")
                acceptance.verify_saved_release_manifest(*args)
                (root / "sha256sums").write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "signature verification failed"):
                    acceptance.verify_saved_release_manifest(*args)

    def test_current_source_gate_requires_current_producer_and_evaluator(self):
        scenario = {"id": "T01", "profile": "fixture", "target": {}, "builder": "sourcebuilder", "source": {}}
        producer = {"routerfw_commit": "a" * 40, "build_inputs_sha256": "b" * 64}
        evaluator = {"routerfw_commit": "a" * 40, "audit_inputs_sha256": "c" * 64}
        identity = {"commit": "a" * 40, "worktree_digest": "d" * 64,
                    "producer": producer, "evaluator": evaluator}
        acceptance.routerfw_build_provenance.return_value = identity
        entry = {"scenario_id": "T01", "status": "PASS", "producer": producer, "evaluator": evaluator,
                 "frontend": "sh", "build_command": "./_Builder.sh src build"}
        report = {"status": "PASS", "frontend": "sh", "routerfw": identity, "routerfw_end": identity,
                  "provenance_finalized": True, "scenarios": [entry]}

        complete = True

        def verify(*args, verified, **kwargs):
            verified.update(historical_recheck=None, actual={
                "profile_revision": "current", "prebuilt_disabled": True, "native_evidence_complete": complete,
            })
            return [], []

        with (mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [scenario]}),
              mock.patch.object(acceptance, "frontend_command", return_value=entry["build_command"]),
              mock.patch.object(acceptance, "_matrix_run_candidates",
                                return_value=[(ROOT / "tmp/run.json", report, entry)]),
              mock.patch.object(acceptance, "_matrix_validate_run", side_effect=verify)):
            self.assertEqual(acceptance.finalize_matrix("sh")["current_source_acceptance"]["status"], "PASS")
            complete = False
            matrix = acceptance.finalize_matrix("sh")
            self.assertEqual(matrix["historical_acceptance"]["status"], "PASS_WITH_VERIFIED_RECHECKS")
            self.assertEqual(matrix["current_source_acceptance"]["status"], "UNVERIFIED")
            complete = True
            report.update(status="IN_PROGRESS", routerfw_end=None, provenance_finalized=False)
            self.assertEqual(acceptance.finalize_matrix("sh")["current_source_acceptance"]["status"], "UNVERIFIED")
            report.update(status="PASS", routerfw_end=identity, provenance_finalized=True)
            mismatched_run_identity = {**identity, "worktree_digest": "e" * 64}
            report.update(routerfw=mismatched_run_identity, routerfw_end=mismatched_run_identity)
            # Scenario producer/evaluator still match the current build, but the
            # enclosing run.json identity is contradictory and cannot qualify.
            self.assertEqual(acceptance.finalize_matrix("sh")["current_source_acceptance"]["status"],
                             "UNVERIFIED")
            report.update(routerfw=identity, routerfw_end=identity)
            entry["producer"] = {**producer, "build_inputs_sha256": "f" * 64}
            matrix = acceptance.finalize_matrix("sh")
            self.assertEqual(matrix["historical_acceptance"]["status"], "PASS_WITH_VERIFIED_RECHECKS")
            self.assertEqual(matrix["current_source_acceptance"]["status"], "UNVERIFIED")
            self.assertEqual(matrix["prebuilt_release_gate"]["status"], "UNVERIFIED")
            entry["producer"] = producer
            entry["reuse_from"] = "previous-run"
            self.assertEqual(acceptance.finalize_matrix("sh")["current_source_acceptance"]["status"], "UNVERIFIED")
            entry.pop("reuse_from")
            run_identity = {**identity, "producer": {**producer, "build_inputs_sha256": "9" * 64}}
            report.update(routerfw=run_identity, routerfw_end=run_identity)
            self.assertEqual(acceptance.finalize_matrix("sh")["current_source_acceptance"]["status"], "UNVERIFIED")
            report.update(routerfw=identity, routerfw_end=identity)
            report.update(status="FAIL", reason="routerFW build inputs changed during acceptance",
                          routerfw_end={**identity, "worktree_digest": "e" * 64},
                          provenance_finalized=False)
            matrix = acceptance.finalize_matrix("sh")
            self.assertEqual(matrix["scenarios"][0]["status"], "UNVERIFIED")
            self.assertEqual(matrix["historical_acceptance"]["status"], "PARTIAL/WAIVER_REQUIRED")

    def test_current_acceptance_gates_separate_sourcebuilder_from_imagebuilder(self):
        scenarios = acceptance.load_scenarios()["scenarios"]
        self.assertEqual(len(scenarios), 11)
        source_ids = {row["id"] for row in scenarios if row["builder"] == "sourcebuilder"}
        imagebuilder_ids = {row["id"] for row in scenarios if row["builder"] == "imagebuilder"}
        self.assertEqual(source_ids, {"R01", "R02", "R05"})
        self.assertEqual(len(imagebuilder_ids), 8)

        producer = {"routerfw_commit": "a" * 40, "build_inputs_sha256": "b" * 64}
        evaluator = {"routerfw_commit": "a" * 40, "audit_inputs_sha256": "c" * 64}
        identity = {"commit": "a" * 40, "worktree_digest": "d" * 64,
                    "producer": producer, "evaluator": evaluator}
        acceptance.routerfw_build_provenance.return_value = identity
        reports = {}
        entries = {}
        paths = {}
        missing_ids = set()
        for scenario in scenarios:
            scenario_id = scenario["id"]
            run_id = "fixture-" + scenario_id.lower()
            command = acceptance.frontend_command("sh", scenario)
            entries[scenario_id] = {
                "scenario_id": scenario_id, "status": "PASS", "frontend": "sh",
                "build_command": command, "producer": producer, "evaluator": evaluator,
                "reuse_from": None,
            }
            reports[scenario_id] = {
                "schema": 1, "type": "acceptance-run", "run_id": run_id,
                "frontend": "sh", "status": "PASS", "routerfw": identity,
                "routerfw_end": identity, "provenance_finalized": True,
                "scenarios": [entries[scenario_id]],
            }
            paths[scenario_id] = ROOT / "artifacts" / "acceptance" / run_id / "run.json"

        def candidates(scenario):
            scenario_id = scenario["id"]
            if scenario_id in missing_ids:
                return []
            return [(paths[scenario_id], reports[scenario_id], entries[scenario_id])]

        def verified(scenario, _path, _report, _entry, verified, **_kwargs):
            historical = ROOT / "tests" / "acceptance" / "fixtures" / "r10-upstream-abi-evidence.json" \
                if scenario["id"] == "R10" else None
            verified.update(historical_recheck=historical, actual={
                "profile_revision": "historical" if historical else "current",
                "prebuilt_disabled": scenario["builder"] == "sourcebuilder", "native_evidence_complete": True,
            })
            return [], []

        with (mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": scenarios}),
              mock.patch.object(acceptance, "_matrix_run_candidates", side_effect=candidates),
              mock.patch.object(acceptance, "_matrix_validate_run", side_effect=verified)):
            matrix = acceptance.finalize_matrix("sh")
            self.assertEqual(matrix["current_source_acceptance"]["status"], "PASS")
            self.assertEqual(matrix["current_imagebuilder_acceptance"]["status"],
                             "PASS_WITH_LEGACY_WAIVER")
            self.assertEqual(matrix["current_representative_acceptance"]["status"],
                             "PASS_WITH_LEGACY_WAIVER")

            missing_id = sorted(imagebuilder_ids)[0]
            missing_ids.add(missing_id)
            partial = acceptance.finalize_matrix("sh")
            self.assertEqual(partial["current_source_acceptance"]["status"], "PASS")
            self.assertEqual(partial["current_imagebuilder_acceptance"]["status"], "PARTIAL")
            self.assertIn(missing_id,
                          partial["current_imagebuilder_acceptance"]["scenarios_without_current_pass"])

            # Успешный прямой Compose остаётся историей, но не закрывает нативный gate.
            missing_ids.clear()
            for scenario_id, report in reports.items():
                report["frontend"] = "compose"
                entries[scenario_id].update(frontend="compose", build_command=["docker", "compose", "run"])
            direct = acceptance.finalize_matrix("compose")
            self.assertEqual(direct["historical_acceptance"]["status"], "PASS_WITH_VERIFIED_RECHECKS")
            self.assertEqual(direct["current_source_acceptance"]["status"], "UNVERIFIED")
            self.assertEqual(direct["current_imagebuilder_acceptance"]["status"], "UNVERIFIED")
            self.assertEqual(direct["current_representative_acceptance"]["legacy_waivers"], [])
            self.assertEqual(set(direct["current_representative_acceptance"]["scenarios_without_current_pass"]),
                             source_ids | imagebuilder_ids)
            self.assertEqual(direct["prebuilt_release_gate"]["status"], "UNVERIFIED")

    def test_provenance_tamper_excludes_historical_run_but_scenario_failure_does_not(self):
        identity = {"commit": "a" * 40, "worktree_digest": "b" * 64,
                    "producer": {"build_inputs_sha256": "c" * 64},
                    "evaluator": {"audit_inputs_sha256": "d" * 64}}
        report = {"status": "FAIL", "routerfw": identity, "routerfw_end": identity,
                  "provenance_finalized": True, "reason": "R02 failed"}
        self.assertFalse(acceptance._run_provenance_compromised(report))
        report["reason"] = "routerFW build inputs changed during acceptance"
        report["routerfw_end"] = {**identity, "worktree_digest": "e" * 64}
        self.assertTrue(acceptance._run_provenance_compromised(report))

    def test_generated_source_compose_passes_all_prebuilt_settings(self):
        request = {"ROUTERFW_SRC_PREBUILT": "required",
                   "ROUTERFW_SRC_PREBUILT_HOST_TOOLS": "auto",
                   "ROUTERFW_SRC_PREBUILT_TOOLCHAIN": "off",
                   "ROUTERFW_SRC_PREBUILT_LLVM": "auto"}
        scenario = acceptance.load_scenarios()["scenarios"][0]
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            run_root = Path(scratch)
            stage = acceptance.stage_scenario(scenario, run_root)
            effective = acceptance.build_prebuilt_request(scenario, {**request, "IGNORED": "true"})
            self.assertEqual(effective, request)
            compose, _ = acceptance.compose_file(scenario, stage, run_root, prebuilt_request=effective)
            text = compose.read_text(encoding="utf-8")
            for name, value in request.items():
                self.assertIn(f'      {name}: "{value}"', text)
            self.assertIn('target: "/routerfw-observer-output"', text)
            self.assertIn('"/routerfw-observer/run_observed_build.sh"', text)
            self.assertIn(acceptance.compiler_observation_id(run_root), text)


    def test_compiler_receipt_requires_run_and_wrapper_exit_match(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as temp:
            reports = Path(temp)
            scratch = reports / "R01"
            evidence = scratch / "compiler-observation"
            evidence.mkdir(parents=True)
            run_id = acceptance.compiler_observation_id(scratch)
            trace = evidence / "processes.tsv"
            trace.write_text("run_id\tutc\tpid\tstart_ticks\tsha256\texecutable\tcommand\n" +
                             f"{run_id}\t2026-01-01T00:00:00Z\t1\t42\t{'a'*64}\t/test/clang-21\tclang\n",
                             encoding="ascii")
            receipt = evidence / "status"
            for run, code in (("wrong", 0), (run_id, 23)):
                receipt.write_text(f"run_id={run}\nbuild_exit_code={code}\nobserver_exit_code=0\n",
                                   encoding="ascii")
                self.assertEqual(acceptance.preserve_compiler_observation(scratch, reports, "R01", 0)["status"],
                                 "UNVERIFIED")
            self.assertFalse((reports / "R01-compiler-processes.tsv").exists())
            receipt.write_text(f"run_id={run_id}\nbuild_exit_code=0\nobserver_exit_code=0\n", encoding="ascii")
            result = acceptance.preserve_compiler_observation(scratch, reports, "R01", 0)
            self.assertEqual(result["status"], "CAPTURED")
            self.assertEqual(result["records"], 1)
            self.assertEqual(result["trace_sha256"], acceptance.sha256(trace))

    def test_sh_acceptance_project_is_set_inside_the_launched_shell(self):
        project = "routerfw-accept-123456789abc-r04"
        bash = bash_executable()
        command = acceptance.frontend_launch_command(
            "sh", [bash, "-c", 'printf "%s\\n" "$ROUTERFW_ACCEPTANCE_PROJECT" "$1"', "_", "quote ' and space"],
            project)
        self.assertEqual(command[0], bash)
        env = bash_environment()
        env.pop("ROUTERFW_ACCEPTANCE_PROJECT", None)
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, check=False, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(result.stdout.splitlines(), [project, "quote ' and space"])

    def test_compose_runtime_rejects_empty_docker_server_version_in_wsl(self):
        success = subprocess.CompletedProcess([], 0, stdout="29.10.1\n", stderr="")
        disconnected = subprocess.CompletedProcess([], 0, stdout="\n", stderr="no daemon")
        environment = {**os.environ, "WSL_DISTRO_NAME": "Debian", "ROUTERFW_RUNTIME": "docker"}
        with mock.patch.object(acceptance, "os", mock.Mock(wraps=os, environ=environment)), \
                mock.patch.object(acceptance.shutil, "which", return_value="docker"), \
                mock.patch.object(acceptance.subprocess, "run",
                                  side_effect=[success, disconnected, success, success]):
            self.assertEqual(acceptance.compose_runtime(), (["docker.exe", "compose"], None))

    def test_prior_ib_log_binds_url_and_pinned_hash_verification(self):
        scenarios = {item["id"]: item for item in acceptance.load_scenarios()["scenarios"]}
        scenario = scenarios["R03"]
        valid = ("[INIT] builder\n" + scenario["imagebuilder_lock"]["url"] + "\n"
                 "[INFO] Image Builder archive SHA256 matches the pinned value.\n")
        self.assertFalse(acceptance.prior_build_source_is_bound(
            scenario, valid))
        cached_log = "[INFO] Using cached SDK\nImage Builder archive SHA256 matches the pinned value.\n"
        snapshot = {"imagebuilder": {"url": scenario["imagebuilder_lock"]["url"],
                                     "archive_sha256": scenario["imagebuilder_lock"]["sha256"]}}
        self.assertTrue(acceptance.prior_build_source_is_bound(scenario, valid, snapshot))
        self.assertTrue(acceptance.prior_build_source_is_bound(scenario, cached_log, snapshot))
        self.assertFalse(acceptance.prior_build_source_is_bound(
            scenario, valid.replace("Image Builder archive SHA256 matches the pinned value.", "download finished"),
            snapshot))
        wrong_url = {"imagebuilder": {**snapshot["imagebuilder"], "url": "https://invalid.example/sdk.tar.xz"}}
        self.assertFalse(acceptance.prior_build_source_is_bound(scenario, valid, wrong_url))
        snapshot["imagebuilder"]["archive_sha256"] = "0" * 64
        self.assertFalse(acceptance.prior_build_source_is_bound(scenario, valid, snapshot))
        self.assertFalse(acceptance.prior_build_source_is_bound(scenario, cached_log, snapshot))

    def test_reuse_requires_the_original_image_set_and_content(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            collection = Path(scratch)
            image = collection / "original.bin"
            image.write_bytes(b"original image")
            entry = {"images": [{"image": image.name, "sha256": acceptance.sha256(image)}]}
            scenario = {"expected_images": ["*.bin"]}
            def verify():
                return acceptance.verify_reused_images(
                    acceptance.select_scenario_images(scenario, collection), entry)
            self.assertEqual(verify(), {image.name: entry["images"][0]["sha256"]})
            extra = collection / "extra.bin"
            extra.write_bytes(b"extra image")
            with self.assertRaisesRegex(ValueError, "image set differs"):
                verify()
            extra.unlink()
            image.write_bytes(b"replacement image")
            (collection / "sha256sums").write_text(f"{acceptance.sha256(image)}  {image.name}\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "SHA256 differs from original run"):
                verify()

    def test_prior_sb_log_binds_pinned_commit(self):
        scenarios = {item["id"]: item for item in acceptance.load_scenarios()["scenarios"]}
        scenario = scenarios["R02"]
        self.assertTrue(acceptance.prior_build_source_is_bound(
            scenario, f"[GIT] Verified selected commit: {scenario['source']['commit']}"))
        self.assertFalse(acceptance.prior_build_source_is_bound(scenario, "[GIT] Verified selected commit: other"))

    def test_resume_reuses_only_scenario_bound_ready_preflight(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R04")
        lock = scenario["external_feed_lock"]
        feed = lock["repositories"][0]
        package = scenario["package_lock"]["packages"][0]
        preflight = {
            "schema": 1, "scenario_id": "R04", "status": "READY", "blockers": [], "failures": [],
            "checks": [{"check": "profile contract", "status": "pass", "detail": {
                "sha256": scenario["profile_sha256"], "pinned_sha256": scenario["profile_sha256"]}},
                       {"check": "external package feed", "status": "pass", "detail": {
                           "source_commit": lock["commit"], "pinned_commit": lock["commit"],
                           "artifacts": [
                               {"kind": kind, "url": url, "sha256": digest, "matches_pin": True}
                               for kind, url, digest in [
                                   ("key", lock["key_url"], lock["key_sha256"]),
                                   ("index", feed["url"] + "/packages.adb", feed["index_sha256"]),
                                   ("package", package["url"], package["sha256"]),
                               ]
                           ]}}],
            "resolved_source": {**scenario["source"], "matches_pin": True},
        }
        self.assertTrue(acceptance.prior_preflight_is_bound(scenario, preflight))
        changed = {**scenario, "external_feed_lock": {**scenario["external_feed_lock"], "commit": "0" * 40}}
        self.assertFalse(acceptance.prior_preflight_is_bound(changed, preflight))
        preflight["checks"][1]["detail"]["artifacts"][1]["sha256"] = "0" * 64
        self.assertFalse(acceptance.prior_preflight_is_bound(scenario, preflight))
        preflight["checks"][1]["detail"]["artifacts"][1]["sha256"] = feed["index_sha256"]
        preflight["checks"][1]["status"] = "fail"
        self.assertFalse(acceptance.prior_preflight_is_bound(scenario, preflight))
        preflight["checks"][1]["status"] = "pass"
        preflight["resolved_source"]["commit"] = "0" * 40
        self.assertFalse(acceptance.prior_preflight_is_bound(scenario, preflight))

    def test_interrupted_sh_run_persists_completed_scenarios_for_resume(self):
        scenarios = {"scenarios": [
            {"id": "R01", "postconditions": []},
            {"id": "R02", "postconditions": []},
        ]}

        def build(scenario, *_args, **_kwargs):
            if scenario["id"] == "R01":
                return {"scenario_id": "R01", "status": "PASS", "phase": "post-build", "images": []}
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            root = Path(scratch)
            with mock.patch.object(acceptance, "ROOT", root), \
                    mock.patch.object(acceptance, "load_scenarios", return_value=scenarios), \
                    mock.patch.object(acceptance, "preflight", return_value={"status": "READY"}), \
                    mock.patch.object(acceptance, "run_build_scenario", side_effect=build):
                with self.assertRaises(KeyboardInterrupt):
                    acceptance.run_acceptance("representative", "interrupted-sh-run", frontend="sh")
                saved = acceptance.load_sh_resume_state("interrupted-sh-run")
                _run_root, progress, report, entries = saved
                self.assertEqual(report["status"], "IN_PROGRESS")
                self.assertEqual(set(entries), {"R01"})
                self.assertEqual(entries["R01"]["status"], "PASS")
                self.assertEqual(progress["active_scenario"], "R02")
                self.assertEqual(progress["completed"], {"R01": "PASS"})

    def test_sh_resume_rejects_non_object_or_malformed_saved_reports(self):
        valid_progress = {"run_id": "resume-fixture", "frontend": "sh", "preflight": {}, "completed": {}}
        valid_report = {"schema": 1, "type": "acceptance-run", "run_id": "resume-fixture",
                        "frontend": "sh", "status": "IN_PROGRESS", "scenarios": []}
        invalid_cases = [
            ("[]", json.dumps(valid_report), "progress must be a JSON object"),
            (json.dumps(valid_progress), "[]", "run report must be a JSON object"),
            (json.dumps(valid_progress), json.dumps({**valid_report, "scenarios": {}}),
             "scenarios must be a JSON array"),
            (json.dumps(valid_progress), json.dumps({**valid_report, "scenarios": [
                {"scenario_id": "R01"}, {"scenario_id": "R01"}]}), "duplicate scenario ID"),
            (json.dumps(valid_progress), json.dumps({**valid_report, "status": "FAIL",
                "reason": "routerFW build inputs changed during acceptance",
                "provenance_finalized": False}), "compromised routerFW provenance"),
        ]
        for progress_text, report_text, message in invalid_cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
                root = Path(scratch)
                run_root = root / "artifacts" / "acceptance" / "resume-fixture"
                run_root.mkdir(parents=True)
                (run_root / "progress.json").write_text(progress_text, encoding="utf-8")
                (run_root / "run.json").write_text(report_text, encoding="utf-8")
                with mock.patch.object(acceptance, "ROOT", root):
                    with self.assertRaisesRegex(ValueError, message):
                        acceptance.load_sh_resume_state("resume-fixture")

    def test_sh_resume_reuses_only_fully_passed_scenarios(self):
        passing = {"frontend": "sh", "status": "PASS", "build_exit_code": 0}
        self.assertTrue(acceptance.sh_resume_entry_completed(passing))
        for changes in ({"status": "FAIL"}, {"status": "IN_PROGRESS"},
                        {"frontend": "bat"}, {"build_exit_code": 1}):
            with self.subTest(changes=changes):
                self.assertFalse(acceptance.sh_resume_entry_completed({**passing, **changes}))

    def test_second_sh_resume_uses_original_collection_and_build_log(self):
        scenario = {"id": "R01", "postconditions": []}
        preflight = {"status": "READY"}
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch, \
                mock.patch.object(acceptance, "ROOT", Path(scratch)), \
                mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [scenario]}), \
                mock.patch.object(acceptance, "prior_preflight_is_bound", side_effect=lambda _, saved: saved == preflight):
            original = acceptance.acceptance_run_dir("original", create=True)
            collection = original / "outputs" / "R01" / "collection"
            collection.mkdir(parents=True)
            acceptance.write_json(original / "run.json", {
                "schema": 1, "type": "acceptance-run", "run_id": "original", "frontend": "sh",
                "status": "PASS", "scenarios": []})
            resumed = acceptance.acceptance_run_dir("resumed", create=True)
            log = resumed / "R01-build.log"
            log.write_text("completed build\n", encoding="utf-8")
            row = {"scenario_id": "R01", "status": "PASS", "build_exit_code": 0, "frontend": "sh",
                   "preflight": preflight, "reuse_from": "original",
                   "build_log_sha256": acceptance.sha256(log),
                   "output_collection": acceptance.relative(collection)}
            acceptance.write_json(resumed / "progress.json", {
                "run_id": "resumed", "frontend": "sh", "preflight": {}, "completed": {"R01": "PASS"}})
            acceptance.write_json(resumed / "run.json", {
                "schema": 1, "type": "acceptance-run", "run_id": "resumed", "frontend": "sh",
                "status": "IN_PROGRESS", "scenarios": [row]})
            with mock.patch.object(acceptance, "run_build_scenario", return_value=dict(row)) as build, \
                    mock.patch.object(acceptance, "preflight") as fresh_preflight:
                report = acceptance.run_acceptance("representative", "second-resume",
                                                   frontend="sh", resume_from="resumed")
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(build.call_args.kwargs["reuse_from"], "original")
            fresh_preflight.assert_not_called()

    def test_sh_resume_snapshot_rejects_non_object(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as scratch:
            collection = Path(scratch)
            (collection / "routerfw-build-snapshot.json").write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "schema 1 JSON object"):
                acceptance.read_sh_resume_snapshot(collection)

    def test_external_feed_requires_build_time_digest_evidence(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R04")
        inputs = acceptance.locked_feed_inputs(scenario)
        lines = [f"builder | [LOCKED APK INPUT] {digest}  {path}" for _, path, digest in inputs]
        self.assertEqual(len(lines), 2)
        self.assertTrue(acceptance.locked_feed_log_matches(scenario, "\n".join(lines)))
        self.assertFalse(acceptance.locked_feed_log_matches(scenario, lines[0]))
        self.assertFalse(acceptance.locked_feed_log_matches(scenario, "\n".join(lines).replace(inputs[-1][2], "0" * 64)))

    def test_retain_output_collection_recovers_readonly_cross_device_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "scratch" / "collection"
            target = root / "artifacts" / "collection"
            source.mkdir(parents=True)
            payload = source / ".routerfw-upstream.sha256sums"
            payload.write_text("firmware  abc123\n", encoding="utf-8")
            payload.chmod(0o444)

            def copied_then_unlink_failed(src, dst):
                shutil.copytree(src, dst)
                raise PermissionError("read-only source")

            with mock.patch.object(acceptance.shutil, "move", side_effect=copied_then_unlink_failed):
                result = acceptance.retain_output_collection(source, target)
            self.assertEqual(result, target)
            self.assertFalse(source.exists())
            self.assertEqual((target / payload.name).read_text(encoding="utf-8"), "firmware  abc123\n")

    def test_matrix_recovers_only_a_unique_retained_sh_collection(self):
        with tempfile.TemporaryDirectory() as temporary:
            run_root = Path(temporary)
            output_root = run_root / "outputs" / "R04"
            collection = output_root / "build-1"
            collection.mkdir(parents=True)
            self.assertEqual(acceptance._matrix_output_collection_path(
                run_root, {}, "R04", "sh"), collection)
            (output_root / "build-2").mkdir()
            self.assertIsNone(acceptance._matrix_output_collection_path(
                run_root, {}, "R04", "sh"))
            self.assertIsNone(acceptance._matrix_output_collection_path(
                run_root, {}, "R04", "compose"))

    def test_sh_matrix_does_not_count_direct_compose_results(self):
        manifest = acceptance.load_scenarios()
        scenario = manifest["scenarios"][0]
        compose_result = (ROOT / "run.json", {"status": "PASS"}, {"status": "PASS"})
        with mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [scenario]}), \
                mock.patch.object(acceptance, "_matrix_run_candidates", return_value=[compose_result]), \
                mock.patch.object(acceptance, "_matrix_validate_run") as validate:
            report = acceptance.finalize_matrix("sh")
        self.assertEqual(report["frontend"], "sh")
        self.assertEqual(report["counts"], {"UNVERIFIED": 1})
        validate.assert_not_called()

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

    def test_bad_r10_candidate_does_not_trigger_a_second_audit_read(self):
        scenario = next(row for row in acceptance.load_scenarios()["scenarios"] if row["id"] == "R10")
        command = acceptance.frontend_command("sh", scenario)
        row = {"status": "UNVERIFIED", "frontend": "sh", "build_command": command,
               "images": [{"audit_report": "deliberately-unreadable.json"}]}
        run = {"frontend": "sh", "status": "UNVERIFIED"}
        candidates = [(ROOT / name / "run.json", run, row) for name in ("broken", "valid")]

        def verify(_scenario, path, *_args, verified):
            if path.parent.name == "broken":
                return ["malformed audit object"], []
            verified.update(collection=path.parent, historical_recheck=None, actual={})
            return [], [{"image": "verified"}]

        with mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [scenario]}), \
                mock.patch.object(acceptance, "_matrix_run_candidates", return_value=candidates), \
                mock.patch.object(acceptance, "_matrix_validate_run", side_effect=verify), \
                mock.patch.object(acceptance, "_r10_upstream_recheck", return_value=ROOT / "evidence.json") as recheck, \
                mock.patch.object(Path, "read_text", side_effect=AssertionError("unexpected evidence reread")):
            matrix = acceptance.finalize_matrix("sh")
        self.assertEqual(matrix["counts"], {"VERIFIED_RECHECK": 1})
        recheck.assert_called_once_with([{"image": "verified"}], ROOT / "valid")

    def test_matrix_reuse_requires_original_report_and_image_hashes(self):
        scenario = next(row for row in acceptance.load_scenarios()["scenarios"] if row["id"] == "R04")
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch, \
                mock.patch.object(acceptance, "ROOT", Path(scratch)):
            owner = acceptance.acceptance_run_dir("origin", create=True)
            collection = owner / "outputs" / "R04" / "collection"
            collection.mkdir(parents=True)
            log = owner / "R04-build.log"
            log.write_text("original", encoding="utf-8")
            row = {"scenario_id": "R04", "frontend": "sh", "build_exit_code": 0,
                   "build_command": acceptance.frontend_command("sh", scenario),
                   "build_log_sha256": acceptance.sha256(log),
                   "output_collection": acceptance.relative(collection),
                   "images": [{"image": "firmware.itb", "sha256": "a" * 64}]}
            with self.assertRaisesRegex(ValueError, "original SH run report is missing"):
                acceptance._matrix_reuse_evidence(scenario, owner, collection, row)
            acceptance.write_json(owner / "run.json", {
                "schema": 1, "type": "acceptance-run", "run_id": owner.name, "frontend": "sh",
                "scenarios": [row]})
            self.assertIsNone(acceptance._matrix_reuse_evidence(scenario, owner, collection, row))
            acceptance.write_json(owner / "run.json", {
                "schema": 1, "type": "acceptance-run", "run_id": owner.name, "frontend": "sh",
                "status": "FAIL", "reason": "routerFW build inputs changed during acceptance",
                "provenance_finalized": False, "scenarios": [row]})
            with self.assertRaisesRegex(ValueError, "compromised routerFW provenance"):
                acceptance._matrix_reuse_evidence(scenario, owner, collection, row)
            acceptance.write_json(owner / "run.json", {
                "schema": 1, "type": "acceptance-run", "run_id": owner.name, "frontend": "sh",
                "scenarios": [row]})
            replaced = {**row, "images": [{"image": "firmware.itb", "sha256": "b" * 64}]}
            with self.assertRaisesRegex(ValueError, "differ from the original run"):
                acceptance._matrix_reuse_evidence(scenario, owner, collection, replaced)

    def test_matrix_historical_recheck_binds_the_original_failing_audit(self):
        scenario = next(row for row in acceptance.load_scenarios()["scenarios"] if row["id"] == "R01")
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch, \
                mock.patch.object(acceptance, "ROOT", Path(scratch)):
            owner = acceptance.acceptance_run_dir("historical", create=True)
            collection = owner / "outputs" / "R01" / "collection"
            collection.mkdir(parents=True)
            log = owner / "R01-build.log"
            log.write_text("original", encoding="utf-8")
            directory = owner / "firmware_audit"
            path = directory / "original.json"
            artifact = {"name": "firmware.itb", "sha256": "a" * 64,
                        "collection": (f"tmp/acceptance/historical/R01/stage/firmware_output/"
                                       f"sourcebuilder/{scenario['profile']}/collection")}
            audit = {"status": "fail", "profile_id": scenario["profile"], "image": "firmware.itb",
                     "image_artifact": artifact}
            entry = {"build_log_sha256": acceptance.sha256(log),
                     "images": [{"image": "firmware.itb", "sha256": "a" * 64}]}
            acceptance.write_json(path, audit)
            self.assertEqual(acceptance._matrix_reuse_evidence(scenario, owner, collection, entry), directory)
            artifact["collection"] += "-other"
            acceptance.write_json(path, audit)
            with self.assertRaisesRegex(ValueError, "do not bind the reused image"):
                acceptance._matrix_reuse_evidence(scenario, owner, collection, entry)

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
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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

    def test_inventory_latest_exact_report_wins_across_directories(self):
        image = {"name": "a.bin", "sha256": "a" * 64, "profile_id": "p", "collection": "output/p"}
        with tempfile.TemporaryDirectory() as work, mock.patch.object(acceptance, "ROOT", Path(work)):
            base = Path(work) / "artifacts"
            old = base / "firmware_audit"
            new = base / "acceptance" / "run" / "firmware_audit"
            old.mkdir(parents=True)
            new.mkdir(parents=True)

            def save(folder, name, hour, status):
                path = folder / f"p-{name}-{hour}0000000000Z.json"
                path.write_text(json.dumps({"image": name, "profile_id": "p", "status": status,
                                            "image_artifact": {"name": name, "sha256": image["sha256"],
                                                               "collection": image["collection"]}}),
                                encoding="utf-8")

            save(new, "a.bin", "20261216T12", "fail")
            save(old, "a.bin", "20261216T10", "pass")
            save(old, "other.bin", "20261216T13", "pass")
            reports, _ = acceptance.audit_inventory()
            self.assertEqual(acceptance.attach_audit_evidence(image, reports)["audit_status"], "fail")
            save(new, "a.bin", "20261216T14", "pass")
            reports, _ = acceptance.audit_inventory()
            self.assertEqual(acceptance.attach_audit_evidence(image, reports)["audit_status"], "pass")

    def test_matrix_counts_every_retained_image_not_just_each_wildcard(self):
        scenario = {"expected_images": ["*sysupgrade.img", "*squashfs*"]}
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            collection = Path(scratch)
            for name in ("ext4-sysupgrade.img", "squashfs-sysupgrade.img", "unrelated.bin"):
                (collection / name).write_bytes(name.encode())
            ext4 = {"image": "ext4-sysupgrade.img", "sha256": "a" * 64}
            squash = {"image": "squashfs-sysupgrade.img", "sha256": "b" * 64}
            files = acceptance._matrix_image_paths(scenario, collection, {"images": [squash, ext4]})
            self.assertEqual(set(files), {ext4["image"], squash["image"]})
            for images in ([squash], [squash, squash], [ext4, squash, squash]):
                with self.subTest(images=images), self.assertRaises(ValueError):
                    acceptance._matrix_image_paths(scenario, collection, {"images": images})
            (collection / "duplicate").mkdir()
            (collection / "duplicate" / ext4["image"]).write_bytes(b"other")
            with self.assertRaises(ValueError):
                acceptance._matrix_image_paths(scenario, collection, {"images": [squash, ext4]})

    def test_native_matrix_distinguishes_legacy_gaps_from_contradictions(self):
        scenario = {"id": "T01", "builder": "sourcebuilder", "profile": "fixture",
                    "source": {"repository": "https://example.invalid/repo", "ref": "v1", "commit": "a" * 40},
                    "profile_sha256": "b" * 64}
        digest = scenario["profile_sha256"]
        preflight = {"schema": 1, "scenario_id": "T01", "status": "READY", "blockers": [], "failures": [],
                     "resolved_source": {**scenario["source"], "matches_pin": True},
                     "checks": [{"check": "profile contract", "status": "pass",
                                 "detail": {"sha256": digest, "pinned_sha256": digest}}]}
        preflight["checks"] += [{"check": name, "status": "pass"}
                                for name in ("source ref", "free disk", "Docker memory", "expected package manager")]
        validation = {"schema": 1, "status": "PASS", "checks": [
            {"name": name, "pass": True} for name in (
                "SHA256 manifest", "profiles.json images", "package manifest", "current profile packages",
                "snapshot profile", "current profile", "current custom_files", "build config snapshot",
                "current profile build options", "current custom_patches", "current src_packages",
                "full Source Builder config snapshot",
            )]}
        run_id = "run-one"
        project = "routerfw-accept-" + hashlib.sha256(run_id.encode()).hexdigest()[:12] + "-t01"
        for frontend in ("bat", "sh"):
            command = acceptance.frontend_command(frontend, scenario)
            entry = {"launch_command": acceptance.frontend_launch_command(frontend, command, project)}

            def check(e=entry, p=preflight, v=validation):
                return acceptance._native_matrix_evidence(scenario, frontend, run_id, e, p, v)

            self.assertTrue(check())
            self.assertFalse(check(e={}))
            self.assertFalse(check(v={**validation, "checks": validation["checks"][:1]}))
            self.assertFalse(check(p={**preflight, "checks": preflight["checks"][:1]}))
            self.assertFalse(check(v={"status": "PASS"}))
            if frontend == "sh":
                legacy = ["bash", "-c", f"export ROUTERFW_ACCEPTANCE_PROJECT={project}; exec bash "
                                        "./_Builder.sh --runtime=docker src build fixture"]
                self.assertFalse(check(e={"launch_command": legacy}))
            with self.assertRaisesRegex(ValueError, "launch command"):
                check(e={"launch_command": ["docker", "compose", "run"]})
            for change in ({"status": "BLOCKED"}, {"blockers": ["busy"]}, {"failures": ["moved ref"]},
                           {"scenario_id": "T02"}, {"checks": [{"status": "fail"}]}):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, "preflight"):
                    check(p={**preflight, **change})
            for rows in ([], [{"pass": False}], [{"pass": "true"}]):
                with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "validation"):
                    check(v={**validation, "checks": rows})

    def test_r10_waiver_does_not_cover_any_other_unverified_audit_check(self):
        rows = [{"check": "module vermagic", "status": "unverified", "ok": False},
                {"check": "hooks", "status": "warning", "ok": True}]
        acceptance._check_audit_verdict("R10", {"results": rows})
        rows.append({"check": "installed packages", "status": "unverified", "ok": False})
        with self.assertRaisesRegex(ValueError, "installed packages"):
            acceptance._check_audit_verdict("R10", {"results": rows})

    def test_matrix_finalizer_binds_saved_run_to_snapshot_config_and_image_bytes(self):
        scenario = {"id": "R02", "profile": "fixture-profile", "builder": "sourcebuilder",
                    "profile_sha256": "e" * 64,
                    "source": {"repository": "https://example.invalid/openwrt.git", "ref": "v1.2.3",
                               "commit": "a" * 40},
                    "target": {"profile": "device", "target": "testtarget", "subtarget": "testsub",
                               "abi": "aarch64_generic"},
                    "expected_images": ["*sysupgrade.bin"],
                    "kernel_config": {"CONFIG_FIXTURE": "y"},
                    "postconditions": [{"type": "rootfs_file", "path": "etc/marker", "sha256": "b" * 64}]}
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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
            tree = {"schema": 1, "entry_count": 1, "entries": [
                {"path": "etc/marker", "type": "file", "sha256": "b" * 64}]}
            tree["rootfs_tree_sha256"] = inventory_sha256(tree["entries"])
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            audit = {"status": "pass", "profile_id": "fixture-profile", "image": "device-sysupgrade.bin",
                     "image_artifact": {"name": "device-sysupgrade.bin", "sha256": digest,
                                        "collection": "tmp/acceptance/run-one/R02/stage/firmware_output/"
                                                     "sourcebuilder/fixture-profile/collection"},
                     "rootfs_tree_sha256": tree["rootfs_tree_sha256"], "installed_software": [],
                     "results": [{"check": "rootfs tree", "status": "pass", "ok": True}]}
            audit_path.write_text(json.dumps(audit), encoding="utf-8")
            (collection / "routerfw-build-snapshot.json").write_text(json.dumps({
                "schema": 1, "profile_id": "fixture-profile", "target_profile": "device",
                "mode": "sourcebuilder", "profile_sha256": effective_profile_hash,
                "source": scenario["source"]}), encoding="utf-8")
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
                self.assertEqual(result["scenarios"][0]["actual"]["profile_revision"], "current")
                # Даже корректный SHA256 нулевого лога не доказывает нативный запуск.
                for frontend in ("bat", "sh"):
                    log = run_root / "R02-build.log"
                    log.write_bytes(b"")
                    native = {**run, "frontend": frontend}
                    row = {**run["scenarios"][0], "frontend": frontend,
                           "build_command": acceptance.frontend_command(frontend, scenario),
                           "build_log": acceptance.relative(log), "build_log_sha256": acceptance.sha256(log)}
                    errors, _ = acceptance._matrix_validate_run(scenario, run_root / "run.json", native, row)
                    self.assertIn("saved log does not prove", " ".join(errors))
                    project = "routerfw-accept-" + hashlib.sha256(run_root.name.encode()).hexdigest()[:12] + "-r02"
                    log.write_text(f"[INIT] {project} {scenario['source']['commit']} exited with code 0\n",
                                   encoding="utf-8")
                    row["build_log_sha256"] = acceptance.sha256(log)
                    verified = {}
                    errors, _ = acceptance._matrix_validate_run(
                        scenario, run_root / "run.json", native, row, verified=verified)
                    self.assertEqual(errors, [])
                    self.assertFalse(verified["actual"]["native_evidence_complete"])
                    for status in ("fail", "unverified", "pass", "warning"):
                        bad = {"check": "installed packages", "status": status, "ok": False}
                        conflict = {**audit, "results": [*audit["results"], bad]}
                        audit_path.write_text(json.dumps(conflict), encoding="utf-8")
                        errors, _ = acceptance._matrix_validate_run(scenario, run_root / "run.json", native, row)
                        self.assertIn("firmware audit verdict contradicts", " ".join(errors))
                    audit_path.write_text(json.dumps(audit), encoding="utf-8")
                    row["launch_command"] = ["docker", "compose", "run"]
                    errors, _ = acceptance._matrix_validate_run(scenario, run_root / "run.json", native, row)
                    self.assertIn("launch command", " ".join(errors))
                scenario["profile_sha256"] = "f" * 64
                scenario["historical_profile_evidence"] = {profile_hash: effective_profile_hash}
                historical = acceptance.finalize_matrix()
                self.assertEqual(historical["historical_profile_scenarios"], ["R02"])
                self.assertEqual(historical["scenarios"][0]["status"], "PASS")
                legacy_entry = {key: value for key, value in run["scenarios"][0].items()
                                if key not in {"effective_profile", "effective_profile_sha256"}}
                errors, _ = acceptance._matrix_validate_run(
                    scenario, run_root / "run.json", run, legacy_entry)
                self.assertEqual(errors, [])
                scenario["historical_profile_evidence"][profile_hash] = "d" * 64
                self.assertEqual(acceptance.finalize_matrix()["scenarios"][0]["status"], "UNVERIFIED")
                errors, _ = acceptance._matrix_validate_run(
                    scenario, run_root / "run.json", run, legacy_entry)
                self.assertIn("build snapshot SHA256 does not match the effective staged profile", errors)
                scenario.pop("historical_profile_evidence")
                self.assertEqual(acceptance.finalize_matrix()["scenarios"][0]["status"], "UNVERIFIED")
                scenario["profile_sha256"] = profile_hash
                snapshot_path = collection / "routerfw-build-snapshot.json"
                snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
                for field in ("repository", "ref", "commit"):
                    with self.subTest(field=field):
                        wrong = {**snapshot, "source": {**snapshot["source"], field: "wrong"}}
                        snapshot_path.write_text(json.dumps(wrong), encoding="utf-8")
                        self.assertEqual(acceptance.finalize_matrix()["scenarios"][0]["status"], "UNVERIFIED")
                snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
                changed_tree = {**tree, "entries": [{**tree["entries"][0], "mode": 0o777}]}
                tree_path.write_text(json.dumps(changed_tree), encoding="utf-8")
                errors, _ = acceptance._matrix_validate_run(
                    scenario, run_root / "run.json", run, run["scenarios"][0])
                self.assertIn("inventory SHA256", " ".join(errors))
                tree_path.write_text(json.dumps(tree), encoding="utf-8")
                audit_path.write_text("[]", encoding="utf-8")
                self.assertEqual(acceptance.finalize_matrix()["scenarios"][0]["status"], "UNVERIFIED")
                audit_path.write_text(json.dumps(audit), encoding="utf-8")
                snapshot_path.write_text("[]", encoding="utf-8")
                errors, _ = acceptance._matrix_validate_run(
                    scenario, run_root / "run.json", run, run["scenarios"][0])
                self.assertIn("schema 1 JSON object", " ".join(errors))
                snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
                outside = {**run["scenarios"][0], "output_collection": str(root.parent)}
                errors, _ = acceptance._matrix_validate_run(scenario, run_root / "run.json", run, outside)
                self.assertIn("invalid retained output collection", " ".join(errors))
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

    def test_acceptance_rejects_missing_duplicate_or_contradictory_evidence(self):
        good = {"check": "rootfs tree", "status": "pass", "ok": True}
        for rows in ([], [good, good], [{"check": "rootfs tree"}],
                     [{**good, "ok": False}], [{**good, "ok": 1}],
                     [{"check": "module vermagic", "status": "unverified"}]):
            with self.subTest(rows=rows):
                report = {"status": "pass", "results": rows}
                self.assertEqual(acceptance.smoke_audit_status(report, 0), "FAIL")
                with self.assertRaises(ValueError):
                    acceptance._check_audit_verdict("R10", report)
        self.assertEqual(acceptance.smoke_audit_status({"status": "pass", "results": [good]}, 0), "PASS")
        acceptance._check_audit_verdict("R10", {"results": [
            good, {"check": "module vermagic", "status": "unverified", "ok": False}]})

    def test_smoke_requires_every_format_and_does_not_treat_sidecars_as_images(self):
        import audit_firmware
        scenarios = {item["id"]: item for item in acceptance.load_scenarios()["scenarios"]}
        image_names = {
            "R06": ("openwrt-radxa_rock-5t-ext4-sysupgrade.img.gz",),
            "R07": ("openwrt-beeline_smartbox-giga-factory.img",
                    "openwrt-beeline_smartbox-giga-sysupgrade.bin"),
            "R08": ("openwrt-s1010-sysupgrade.bin", "openwrt-s1010-factory.manifest"),
        }
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            report_root = root / "reports"
            report_root.mkdir()
            for scenario_id, names in image_names.items():
                scenario = scenarios[scenario_id]
                collection = root / "firmware_output" / scenario["builder"] / scenario["profile"] / "build"
                collection.mkdir(parents=True)
                for name in names:
                    (collection / name).write_bytes(b"fixture")
            called = []

            def audit(collection, image, profile, *, checks, report_dir):
                called.append(image.name)
                rows = [{"check": name, "status": "pass", "ok": True}
                        for name in ("OpenWrt rootfs identity", "rootfs tree", "selected firmware image",
                                     "SHA256 manifest", "profiles.json images")]
                tree = {"schema": 1, "entry_count": 1, "entries": [{"path": "etc", "type": "directory"}]}
                tree["rootfs_tree_sha256"] = inventory_sha256(tree["entries"])
                artifact = {"name": image.name, "size": image.stat().st_size, "sha256": acceptance.sha256(image),
                            "collection": collection.relative_to(root).as_posix()}
                payload = {"schema": 1, "image": image.name, "profile_id": profile, "image_artifact": artifact,
                           "status": "pass", "results": rows, "rootfs_tree_sha256": tree["rootfs_tree_sha256"]}
                (report_dir / f"{len(called)}.json").write_text(json.dumps(payload), encoding="utf-8")
                (report_dir / f"{len(called)}.rootfs-tree.json").write_text(json.dumps(tree), encoding="utf-8")
                return 0

            with (mock.patch.object(acceptance, "ROOT", root),
                  mock.patch.object(acceptance, "acceptance_run_dir", return_value=report_root),
                  mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": list(scenarios.values())}),
                  mock.patch.object(audit_firmware, "run", side_effect=audit)):
                report = acceptance.smoke_run("fixture")
            statuses = {row["scenario_id"]: row for row in report["scenarios"]}
            self.assertEqual(statuses["R06"]["status"], "UNVERIFIED")
            self.assertEqual(statuses["R07"]["status"], "PASS")
            self.assertEqual(statuses["R08"]["status"], "UNVERIFIED")
            self.assertTrue(statuses["R06"]["missing_patterns"])
            self.assertTrue(statuses["R08"]["missing_patterns"])
            self.assertNotIn("openwrt-s1010-factory.manifest", called)
            self.assertEqual(len(called), 4)

    def test_smoke_requires_exact_image_binding_and_the_saved_tree(self):
        with tempfile.TemporaryDirectory() as work:
            image = Path(work) / "firmware.bin"
            image.write_bytes(b"fixture")
            path = Path(work) / "audit.json"
            checks = {name: {"status": "pass"} for name in
                      ("OpenWrt rootfs identity", "rootfs tree", "selected firmware image",
                       "SHA256 manifest", "profiles.json images")}
            artifact = {"name": image.name, "size": 7, "sha256": acceptance.sha256(image), "collection": "c"}
            report = {"image": image.name, "profile_id": "p", "rootfs_tree_sha256": "a" * 64}

            def status():
                return acceptance._smoke_binding_status(report, checks, path, image, "p", "c")

            self.assertEqual(status(), "UNVERIFIED")
            report["image_artifact"] = artifact
            self.assertEqual(status(), "UNVERIFIED")
            for key, wrong in (("sha256", "b" * 64), ("size", 8), ("name", "other.bin"), ("collection", "d")):
                with self.subTest(key=key), mock.patch.dict(artifact, {key: wrong}), self.assertRaises(ValueError):
                    status()
            tree = {"schema": 1, "entry_count": 1, "entries": [{"path": "etc"}], "rootfs_tree_sha256": "a" * 64}
            (Path(work) / "audit.rootfs-tree.json").write_text(json.dumps(tree), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA256"):
                status()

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
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            stage = acceptance.stage_scenario(scenario, Path(scratch))
            marker = stage / "overlay_files/etc/routerfw-acceptance/radxa-marker"
            self.assertEqual(marker.read_bytes(), b"routerFW representative acceptance marker v1\n")
            staged_profile = (stage / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8")
            self.assertIn('IMAGE_PKGS=""', staged_profile.splitlines())
            self.assertIn("podkop", (ROOT / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8"))

    def test_launcher_mutations_do_not_change_frozen_acceptance_inputs(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R06")
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            run_root = Path(scratch) / "run"
            stage = acceptance.stage_scenario(scenario, run_root)
            fixture = stage / "custom_files" / scenario["profile"] / "etc/routerfw-acceptance/radxa-marker"
            original = fixture.read_bytes()
            fixture.parent.mkdir(parents=True, exist_ok=True)
            (fixture.parent / "launcher-generated").write_text("disposable menu state\n", encoding="utf-8")

            acceptance.restore_staged_inputs(stage, run_root, scenario["profile"])

            self.assertEqual(fixture.read_bytes(), original)
            self.assertFalse((fixture.parent / "launcher-generated").exists())

    def _stage_drift_case(self, root, *, drift=None):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R06")
        rel = Path("profiles") / f"{scenario['profile']}.conf"
        source = (ROOT / rel).read_text(encoding="utf-8-sig")
        profile = root / rel
        profile.parent.mkdir(parents=True)
        profile.write_bytes(b"\xef\xbb\xbf" + source.replace("\n", "\r\n").encode())
        item = scenario["fixtures"]["custom_files"][0]
        fixture = root / item["path"]
        fixture.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / item["path"], fixture)
        original_copy = shutil.copyfile

        def copy(src, dest, *args, **kwargs):
            result = original_copy(src, dest, *args, **kwargs)
            if drift == "copy" and Path(src) == fixture:
                Path(dest).write_bytes(b"partial")
            return result

        with mock.patch.object(acceptance, "ROOT", root):
            self.assertEqual(acceptance.profile_sha256(profile), scenario["profile_sha256"])
            self.assertEqual(acceptance.verify_fixture_lock(scenario), [])
            expected = acceptance.effective_profile_sha256(scenario)
            if drift == "profile":
                profile.write_bytes(profile.read_bytes() + b"\r\n# changed after preflight\r\n")
            elif drift == "fixture":
                fixture.write_bytes(fixture.read_bytes() + b"\n")
            with mock.patch.object(shutil, "copyfile", side_effect=copy):
                stage = acceptance.stage_scenario(scenario, root / "run")
            self.assertEqual(acceptance.sha256(stage / rel), expected)
            self.assertEqual(acceptance.sha256(stage / "overlay_files" / item["destination"]), item["sha256"])

    def test_stage_rechecks_normalized_profile_and_retained_fixture(self):
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            self._stage_drift_case(Path(scratch))

    def test_stage_rejects_profile_drift_after_preflight(self):
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            with self.assertRaisesRegex(ValueError, "base profile SHA256"):
                self._stage_drift_case(Path(scratch), drift="profile")

    def test_stage_rejects_fixture_drift_and_partial_copy(self):
        for drift, reason in (("fixture", "fixture SHA256 mismatch"), ("copy", "staged input SHA256")):
            with self.subTest(drift=drift), tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
                with self.assertRaisesRegex(ValueError, reason):
                    self._stage_drift_case(Path(scratch), drift=drift)

    def test_package_lock_stages_and_rechecks_exact_fixture_bytes(self):
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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

        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch, \
                mock.patch.object(acceptance, "download_pinned_file", side_effect=fake_download):
            stage = acceptance.stage_scenario(scenario, Path(scratch))
            acceptance.stage_locked_feed(scenario, stage)
            profile = (stage / "profiles" / f"{scenario['profile']}.conf").read_text(encoding="utf-8")
            self.assertIn("VERIFY_APK_SIGNATURES=1", profile)
            self.assertIn(scenario["external_feed_lock"]["key_sha256"], profile)
            self.assertIn("luci-app-tn-netports", profile)
            self.assertIn("fantastic_luci", profile)
            staged_values = validate_build.profile_values(stage / "profiles" / f"{scenario['profile']}.conf")
            packages, _ = validate_build.profile_packages(staged_values)
            self.assertIn("luci-app-tn-netports", packages)
            self.assertNotIn("${IMAGE_PKGS}", staged_values["IMAGE_PKGS"])
            locked = stage / "locked-apk-feed"
            package = locked / "repo-0/luci-app-tn-netports-2.0.6-r1.apk"
            self.assertEqual(package.read_bytes(), b"pinned external fixture")
            self.assertTrue((locked / "repo-0/packages.adb").is_file())
            self.assertIn(scenario["package_lock"]["packages"][0]["sha256"],
                          (locked / "SHA256SUMS").read_text(encoding="ascii"))
            self.assertFalse(any((stage / "input_packages").iterdir()))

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
                mock.patch.object(acceptance, "docker_memory_bytes", return_value=32 * 1024**3), \
                mock.patch.object(acceptance.shutil, "disk_usage", return_value=mock.Mock(free=32 * 1024**3)):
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
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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
        self.assertLess(builder.index("python3 -B /src_workdir.py sync /input_packages"),
                        builder.index("\nmake defconfig\n"))

    def test_legacy_imagebuilder_uses_legacy_container_image(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"] if item["id"] == "R10")
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
            run_root = Path(scratch) / "R10"
            run_root.mkdir()
            stage = acceptance.stage_scenario(scenario, run_root)
            compose_path, service = acceptance.compose_file(scenario, stage, run_root)
            self.assertEqual(service, "builder-oldwrt")
            self.assertTrue((run_root / "build-context/system/dockerfile.legacy").is_file())
            self.assertIn("system/dockerfile.legacy", compose_path.read_text(encoding="utf-8"))

    def test_generated_compose_mounts_imagebuilder_downloader_read_only(self):
        scenarios = {item["id"]: item for item in acceptance.load_scenarios()["scenarios"]}
        for case in ("R03", "R04", "R06", "R10", "R05"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
                run_root = Path(scratch) / case
                run_root.mkdir()
                stage = acceptance.stage_scenario(scenarios[case], run_root)
                compose, _ = acceptance.compose_file(scenarios[case], stage, run_root)
                config = compose.read_text(encoding="utf-8")
                if case == "R05":
                    self.assertNotIn('target: "/ib_download.py"', config)
                else:
                    source = (ROOT / "system" / "ib_download.py").resolve()
                    self.assertTrue(source.is_file())
                    self.assertIn(f"source: {acceptance._yaml_quote(str(source))}\n"
                                  '        target: "/ib_download.py"\n        read_only: true', config)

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
        # Здесь меняется source ref, а не доступность демона на ПК. Исполняем
        # штатные проверки Compose и памяти до границы внешних команд.
        commands = {
            ("docker", "compose", "version"): "Docker Compose version v2.40.0",
            ("docker", "info", "--format", "{{.ServerVersion}}"): "29.0.0",
            ("docker", "info", "--format", "{{.MemTotal}}"): str(16 * 1024**3),
        }

        def docker(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, stdout=commands[tuple(argv)] + "\n", stderr="")

        with (mock.patch.dict(os.environ, ROUTERFW_RUNTIME="docker"),
              mock.patch.object(acceptance, "resolve_ref", return_value=("a" * 40, None)),
              mock.patch.object(acceptance.shutil, "which", return_value="docker"),
              mock.patch.object(acceptance.subprocess, "run", side_effect=docker) as run):
            result = acceptance.preflight("R01", online=True)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("does not match" in item for item in result["failures"]))
        self.assertFalse(result["resolved_source"]["matches_pin"])
        self.assertEqual([tuple(item.args[0]) for item in run.call_args_list], list(commands))
        memory = next(check for check in result["checks"] if check["check"] == "Docker memory")
        self.assertEqual((memory["status"], memory["free_bytes"]), ("pass", 16 * 1024**3))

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

    def test_preflight_disk_budget_at_exact_boundary_for_both_builders(self):
        for scenario, threshold_gib in (("R05", 50), ("R03", 25)):
            minimum = threshold_gib * 1024**3
            for free, status in ((minimum - 1, "fail"), (minimum, "pass")):
                with self.subTest(scenario=scenario, free=free), mock.patch.object(
                        acceptance.shutil, "disk_usage", return_value=mock.Mock(free=free)):
                    report = acceptance.preflight(scenario, online=False)
                    check = next(c for c in report["checks"] if c["check"] == "free disk")
                    self.assertEqual((check["free_bytes"], check["required_bytes"]), (free, minimum))
                    self.assertEqual(check["status"], status)
                    self.assertEqual("insufficient free disk for the scenario budget" in report["blockers"],
                                     status == "fail")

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
                             {"check": "module vermagic", "status": "pass", "ok": True,
                              "detail": "vermagic={'6.1': 1} module_dirs=['6.1'] build_hash="
                                        + "a" * 32 + " hash_matches_kernel_package=True"}]}
        snapshot = {"hooks": {"present": True, "executed": True}}
        reference = {"R01": [{"status": "pass", "results": [
            {"check": "module vermagic", "status": "pass", "ok": True,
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
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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
            run_json.write_text(json.dumps({
                "schema": 1, "type": "acceptance-run", "run_id": run.name,
                "frontend": "bat", "status": "PASS",
                "scenarios": [{"scenario_id": "R01", "status": "PASS", "frontend": "bat",
                               "build_command": acceptance.frontend_command(
                                   "bat", next(item for item in scenarios if item["id"] == "R01")),
                               "build_exit_code": 0, "images": [{"status": "PASS", "sha256": digest,
                                   "audit_report": audit_path.relative_to(root).as_posix()}]}],
            }), encoding="utf-8")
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
                self.assertEqual(reference["frontend"], "bat")
                original_report = run_json.read_text(encoding="utf-8")
                run_json.write_text(json.dumps({
                    "schema": 1, "type": "acceptance-run", "run_id": run.name,
                    "frontend": "bat", "status": "FAIL",
                    "reason": "routerFW build inputs changed during acceptance",
                    "provenance_finalized": False,
                    "scenarios": [{"scenario_id": "R01", "status": "PASS"}],
                }), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "compromised routerFW provenance"):
                    acceptance.load_reference_report(recheck, "R01")
                run_json.write_text(original_report, encoding="utf-8")
                image.write_bytes(b"changed after audit")
                with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
                    acceptance.load_reference_report(recheck, "R01")

    def test_matrix_r02_accepts_verified_same_frontend_r01_reference(self):
        scenario = {"postconditions": [{"type": "kernel_abi_differs_from", "scenario": "R01"}]}
        run_report = {
            "frontend": "bat", "run_id": "bat-r02-independent",
            "scenarios": [{"scenario_id": "R02", "status": "PASS"}],
            "reference_evidence": [{"scenario_id": "R01",
                                    "report": "artifacts/acceptance/bat-r01/R01-current-recheck.json",
                                    "image_sha256": ["a" * 64]}],
        }
        verified = {"reports": [{"status": "pass", "results": []}],
                    "image_sha256": ["a" * 64], "frontend": "bat"}
        with mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [{"id": "R01"}]}), \
                mock.patch.object(acceptance, "load_reference_report", return_value=verified):
            references, errors = acceptance._matrix_reference_audits(scenario, run_report)
        self.assertEqual(errors, [])
        self.assertEqual(references["R01"], verified["reports"])

    def test_r02_rejects_wrong_reference_before_reserving_run_or_building(self):
        for frontend, other in (("bat", "sh"), ("sh", "bat"), ("bat", "compose"), ("sh", None)):
            reference = {"frontend": other, "reports": [], "path": "reference.json", "image_sha256": []}
            with (self.subTest(frontend=frontend, other=other),
                  mock.patch.object(acceptance, "load_reference_report", return_value=reference),
                  mock.patch.object(acceptance, "acceptance_run_dir") as reserve,
                  mock.patch.object(acceptance, "preflight") as preflight,
                  mock.patch.object(acceptance, "run_build_scenario") as build):
                with self.assertRaisesRegex(ValueError, "reference frontend does not match"):
                    acceptance.run_acceptance("R02", "reject-ref", "reference.json", frontend=frontend)
                reserve.assert_not_called()
                preflight.assert_not_called()
                build.assert_not_called()

    def test_matrix_r02_rejects_reference_from_other_frontend(self):
        scenario = {"postconditions": [{"type": "kernel_abi_differs_from", "scenario": "R01"}]}
        run_report = {
            "frontend": "bat", "run_id": "bat-r02-independent",
            "scenarios": [{"scenario_id": "R02", "status": "PASS"}],
            "reference_evidence": [{"scenario_id": "R01",
                                    "report": "artifacts/acceptance/sh-r01/R01-current-recheck.json",
                                    "image_sha256": ["a" * 64]}],
        }
        verified = {"reports": [{"status": "pass", "results": []}],
                    "image_sha256": ["a" * 64], "frontend": "sh"}
        with mock.patch.object(acceptance, "load_scenarios", return_value={"scenarios": [{"id": "R01"}]}), \
                mock.patch.object(acceptance, "load_reference_report", return_value=verified):
            references, errors = acceptance._matrix_reference_audits(scenario, run_report)
        self.assertEqual(references, {})
        self.assertEqual(len(errors), 1)
        self.assertIn("reference frontend does not match", errors[0])

    def test_r02_variant_reaches_openwrt_kernel_config_without_mutating_profile(self):
        scenarios = acceptance.load_scenarios()["scenarios"]
        scenario = next(item for item in scenarios if item["id"] == "R02")
        with tempfile.TemporaryDirectory(dir=temp_support.TEST_TMP) as scratch:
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
            {"check": "module vermagic", "status": "pass", "ok": True, "detail": old_detail}]}]}
        audit = {"results": [{"check": "module vermagic", "status": "pass", "ok": True,
                              "detail": new_detail}]}
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "PASS")
        reference["R01"].append({"status": "pass", "results": [
            {"check": "module vermagic", "status": "pass", "ok": True, "detail": new_detail}]})
        self.assertEqual(acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]["status"],
                         "UNVERIFIED")
        reference["R01"].pop()
        audit["results"][0]["detail"] = old_detail
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "FAIL")
        audit["results"][0]["detail"] = new_detail.replace("hash_matches_kernel_package=True", "hash_matches_kernel_package=False")
        outcome = acceptance.evaluate_postconditions(scenario, audit, {}, {}, Path("."), reference)[0]
        self.assertEqual(outcome["status"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
