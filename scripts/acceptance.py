#!/usr/bin/env python3
# file: scripts/acceptance.py
"""Plan and preflight routerFW representative firmware acceptance runs."""
import argparse
import ast
import base64
import copy
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fnmatch
from functools import lru_cache, partial
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import shlex
import stat
import subprocess
import struct
import sys
import tempfile
import threading
from time import perf_counter, sleep
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from system.lang.operator import add_locale_option, locale_option, text, using_locale

tr = partial(text, domain="audit")

from firmware_audit.rootfs_inventory import validate_inventory
SCENARIOS = ROOT / "tests" / "acceptance" / "representative.json"
IMAGE_SUFFIXES = {".itb", ".bin", ".img", ".gz", ".fip", ".ubi", ".trx", ".chk", ".tar", ".zst", ".squashfs"}
IMAGE_NAME = re.compile(r"(sysupgrade|factory|initramfs|recovery|combined|squashfs|ext4|sdcard|nand|emmc)", re.I)
FINAL_IMAGE_NAME = re.compile(r"(sysupgrade|factory|initramfs|recovery)", re.I)
PROFILE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
POSTCONDITION_TYPES = {"audit_check", "rootfs_file", "installed_package", "hooks_executed",
                       "patch_marker", "kernel_abi_differs_from", "no_custom_inputs"}


def load_scenarios():
    data = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("representative scenario file has an unsupported schema")
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, list):
        raise ValueError("representative scenario file has an unsupported schema")
    ids = [item.get("id") for item in scenarios if isinstance(item, dict)]
    if len(ids) != len(scenarios) or len(ids) != len(set(ids)):
        raise ValueError("scenario IDs must be unique objects")
    for item in scenarios:
        source = item.get("source")
        target = item.get("target")
        if (not isinstance(item.get("id"), str) or not isinstance(source, dict) or
                not isinstance(target, dict) or not isinstance(item.get("expected_images"), list)):
            raise ValueError("each scenario needs an ID, source, target, and expected image list")
        if (not PROFILE_ID.fullmatch(item["id"]) or item.get("builder") not in {"imagebuilder", "sourcebuilder"} or
                not isinstance(source.get("repository"), str) or not source["repository"].startswith("https://") or
                not isinstance(source.get("ref"), str) or not item["expected_images"] or
                any(not isinstance(pattern, str) or Path(pattern).name != pattern for pattern in item["expected_images"])):
            raise ValueError(f"scenario {item['id']} has invalid source, builder, or image patterns")
        if item.get("package_source") is not None and not isinstance(item["package_source"], str):
            raise ValueError(f"scenario {item['id']} has an invalid package source")
        kernel_config = item.get("kernel_config", {})
        if (not isinstance(kernel_config, dict) or any(
                not re.fullmatch(r"CONFIG_KERNEL_[A-Z0-9_]+", str(key)) or
                not isinstance(value, str) or value not in {"y", "m", "n"}
                for key, value in kernel_config.items())):
            raise ValueError(f"scenario {item['id']} has an invalid kernel config variant")
        image_packages = item.get("image_packages")
        if image_packages is not None and (not isinstance(image_packages, list) or any(
                not isinstance(package, str) or not re.fullmatch(r"-?[A-Za-z0-9_.+-]+", package)
                for package in image_packages)):
            raise ValueError(f"scenario {item['id']} has an invalid Image Builder package list")
        commit = source.get("commit")
        if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", str(commit)):
            raise ValueError(f"scenario {item['id']} has an invalid pinned commit")
        profile_hash = item.get("profile_sha256")
        if profile_hash is not None and not re.fullmatch(r"[0-9a-f]{64}", str(profile_hash)):
            raise ValueError(f"scenario {item['id']} has an invalid profile SHA256")
        historical = item.get("historical_profile_evidence", {})
        if not isinstance(historical, dict) or any(
                base == profile_hash or not re.fullmatch(r"[0-9a-f]{64}", base)
                or not isinstance(effective, str) or not re.fullmatch(r"[0-9a-f]{64}", effective)
                for base, effective in historical.items()):
            raise ValueError(f"scenario {item['id']} has invalid historical profile evidence")
        profile_fixture = item.get("profile_fixture")
        if profile_fixture is not None and (
                not isinstance(profile_fixture, dict) or not isinstance(profile_fixture.get("path"), str) or
                not re.fullmatch(r"[0-9a-f]{64}", str(profile_fixture.get("sha256", "")))):
            raise ValueError(f"scenario {item['id']} has an invalid profile fixture lock")
    return data


def profile_values(path):
    return _profile_values_from_text(Path(path).read_text(encoding="utf-8-sig"))


def _profile_values_from_text(text):
    values = {}
    for line in text.splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[match.group(1)] = value
    return values


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_url(url, limit=256 * 1024 * 1024):
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("pinned download URL must use HTTPS")
    digest = hashlib.sha256()
    size = 0
    request = Request(url, headers={"User-Agent": "routerFW-acceptance/1"})
    with urlopen(request, timeout=30) as response:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise ValueError("pinned download exceeds the size limit")
            digest.update(chunk)
    return digest.hexdigest()


def download_pinned_file(url, destination, expected_sha256, limit=256 * 1024 * 1024):
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("pinned download URL must use HTTPS")
    digest = hashlib.sha256()
    size = 0
    request = Request(url, headers={"User-Agent": "routerFW-acceptance/1"})
    try:
        with urlopen(request, timeout=30) as response, destination.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise ValueError("pinned download exceeds the size limit")
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != expected_sha256.lower():
            raise ValueError(f"download SHA256 differs from its pin: {destination.name}")
    except (OSError, ValueError):
        destination.unlink(missing_ok=True)
        raise


def profile_sha256(path):
    text = Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def scenario_profile_path(scenario):
    fixture = scenario.get("profile_fixture")
    if fixture is None:
        return ROOT / "profiles" / f"{scenario['profile']}.conf"
    if not isinstance(fixture, dict) or not isinstance(fixture.get("path"), str):
        raise ValueError("acceptance profile fixture lock is malformed")
    relative_path = Path(fixture["path"].replace("\\", "/"))
    candidate = ROOT / relative_path
    fixture_root = (ROOT / "tests" / "acceptance" / "fixtures" / "profiles").resolve()
    if (relative_path.is_absolute() or ".." in relative_path.parts or candidate.is_symlink()
            or not candidate.resolve().is_relative_to(fixture_root) or not candidate.is_file()
            or not re.fullmatch(r"[0-9a-f]{64}", str(fixture.get("sha256", "")))
            or profile_sha256(candidate) != fixture["sha256"]):
        raise ValueError("acceptance profile fixture is missing, unsafe, or has wrong SHA256")
    return candidate


def file_format(name):
    lower = name.lower()
    for suffix in (".img.gz", ".tar.zst", ".tar.xz", ".bin.gz", ".itb.gz"):
        if lower.endswith(suffix):
            return suffix
    return Path(lower).suffix


def relative(path):
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None


def output_inventory():
    collections, pairs, candidates, finals = [], set(), [], []
    for builder in ("imagebuilder", "sourcebuilder"):
        base = ROOT / "firmware_output" / builder
        if not base.is_dir():
            continue
        for profile in sorted(path for path in base.iterdir() if path.is_dir() and not path.is_symlink()):
            for collection in sorted(path for path in profile.iterdir() if path.is_dir() and not path.is_symlink()):
                pairs.add((builder, profile.name))
                entries = []
                for current, directories, filenames in os.walk(collection, followlinks=False):
                    directories[:] = [name for name in directories if not (Path(current) / name).is_symlink()]
                    for name in sorted(filenames):
                        path = Path(current) / name
                        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
                            continue
                        if not IMAGE_NAME.search(name):
                            continue
                        item = {"path": path.relative_to(ROOT).as_posix(), "name": name,
                                "size": path.stat().st_size, "sha256": sha256(path)}
                        entries.append(item)
                        candidates.append(item)
                        if FINAL_IMAGE_NAME.search(name) and path.suffix.lower() in {
                                ".itb", ".bin", ".img", ".gz", ".ubi", ".trx"}:
                            finals.append(item)
                collections.append({"builder": builder, "profile": profile.name, "id": collection.name,
                                    "path": collection.relative_to(ROOT).as_posix(),
                                    "candidate_files": entries})
    return collections, sorted(pairs), candidates, finals


def audit_inventory():
    root = ROOT / "artifacts" / "firmware_audit"
    rows, status_counts = [], Counter()
    acceptance = ROOT / "artifacts" / "acceptance"
    report_dirs = ([root] if root.is_dir() else [])
    if acceptance.is_dir():
        report_dirs.extend(path for path in acceptance.rglob("firmware_audit") if path.is_dir())
    # Время в имени задаёт audit_firmware.run. Копирование архива или имя
    # каталога приёмки не должно делать старый отчёт новее последней проверки.
    def report_order(path):
        match = re.search(r"-(\d{8}T\d{12}Z)\.json\Z", path.name)
        stamp = match[1] if match else datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return stamp, path.as_posix()

    report_paths = {path for directory in report_dirs for path in directory.glob("*.json")
                    if not path.name.endswith(".rootfs-tree.json") and not path.is_symlink() and path.is_file()}
    for path in sorted(report_paths, key=report_order):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            rows.append({"path": path.relative_to(ROOT).as_posix(), "parse_error": str(error)})
            continue
        if not isinstance(data, dict):
            rows.append({"path": path.relative_to(ROOT).as_posix(), "parse_error": "report is not a JSON object"})
            status_counts["invalid"] += 1
            continue
        status_counts[data.get("status", "unknown")] += 1
        artifact = data.get("image_artifact") if isinstance(data.get("image_artifact"), dict) else {}
        results = data.get("results") if isinstance(data.get("results"), list) else []
        extraction = next((item for item in results if isinstance(item, dict) and
                           item.get("check") == "rootfs extraction"), {})
        identity = next((item for item in results if isinstance(item, dict) and
                         item.get("check") == "OpenWrt rootfs identity"), {})
        installed = next((item for item in results if isinstance(item, dict) and
                          item.get("check") == "installed packages"), {})
        rows.append({"path": path.relative_to(ROOT).as_posix(), "profile_id": data.get("profile_id"),
                     "image": data.get("image"), "status": data.get("status"),
                     "schema": data.get("schema"), "image_sha256": artifact.get("sha256"),
                     "collection": artifact.get("collection"),
                     "extract_status": extraction.get("status", identity.get("status")),
                     "rootfs_recognized": identity.get("status") == "pass",
                     "package_manager": (re.search(r"database=(apk|opkg)", installed.get("detail", "")) or
                                         [None, None])[1],
                     "reason": extraction.get("detail") if extraction.get("status") == "fail" else None})
    return rows, status_counts


def acceptance_run_inventory():
    root = ROOT / "artifacts" / "acceptance"
    runs, rechecks, scenario_counts = [], [], {phase: Counter() for phase in ("preflight", "build", "post-build")}
    if not root.is_dir() or root.is_symlink():
        return runs, rechecks, {phase: {} for phase in scenario_counts}
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.is_symlink():
            continue
        reports = [(directory / "run.json", runs)]
        reports.extend((path, rechecks) for path in sorted(directory.glob("*postcondition-recheck.json")))
        for path, destination in reports:
            filename = path.name
            if not path.is_file() or path.is_symlink():
                continue
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                destination.append({"path": relative(path), "status": "INVALID", "parse_error": str(error)})
                continue
            if not isinstance(report, dict):
                destination.append({"path": relative(path), "status": "INVALID",
                                    "parse_error": "report is not a JSON object"})
                continue
            is_run = filename == "run.json"
            if is_run and report.get("type") != "acceptance-run":
                continue
            item = {"path": relative(path), "run_id": report.get("run_id", directory.name),
                    "status": report.get("status", "UNVERIFIED"),
                    "generated_at": report.get("generated_at"),
                    "duration_ms": report.get("duration_ms")}
            if is_run:
                item["scenarios"] = []
                scenarios = report.get("scenarios")
                if not isinstance(scenarios, list):
                    item["scenario_parse_error"] = "scenarios is not a list"
                else:
                    for scenario in scenarios:
                        if not isinstance(scenario, dict):
                            item.setdefault("scenario_parse_error", "scenario row is not an object")
                            continue
                        status = scenario.get("status", "UNVERIFIED")
                        scenario_id = scenario.get("scenario_id", "unknown")
                        phase = scenario.get("phase", "unknown")
                        scenario_counts.setdefault(phase, Counter())[status] += 1
                        item["scenarios"].append({"scenario_id": scenario_id, "status": status,
                                                  "phase": phase,
                                                  "build_exit_code": scenario.get("build_exit_code"),
                                                  "duration_ms": scenario.get("duration_ms")})
            else:
                item["scenario_id"] = report.get("scenario_id", "unknown")
                item["recheck_status"] = report.get("status", "UNVERIFIED")
            destination.append(item)
    return runs, rechecks, {phase: dict(counts) for phase, counts in scenario_counts.items()}


def acceptance_coverage(scenarios):
    return {
        "scope": "planned representative scenarios, not a claim of completed builds",
        "abi": sorted({item["target"]["abi"] for item in scenarios}),
        "target_subtarget": sorted({f"{item['target']['target']}/{item['target']['subtarget']}"
                                     for item in scenarios}),
        "release_generations": sorted({".".join(item["source"]["ref"].lstrip("v").split(".")[:2])
                                        for item in scenarios}),
        "distributions": sorted({"ImmortalWrt" if "immortalwrt" in item["source"]["repository"]
                                  else "OpenWrt" for item in scenarios}),
        "package_managers": sorted({item["target"]["package_manager"] for item in scenarios}),
        "builders": sorted({item["builder"] for item in scenarios}),
        "out_of_scope_platforms": ["x86", "riscv"],
    }


def attach_audit_evidence(item, reports):
    matched = [report for report in reports if item.get("sha256") and
               isinstance(report.get("image_sha256"), str) and
               report["image_sha256"].lower() == item["sha256"].lower() and
               report.get("profile_id") == item.get("profile_id") and
               report.get("image") == item.get("name") and
               report.get("collection") == item.get("collection")]
    if not matched:
        item.update({"audit_status": "UNVERIFIED", "extract_status": "UNVERIFIED",
                     "rootfs_recognized": False,
                     "reason": "no audit report bound by image name, SHA256, profile, and collection"})
        return item
    # audit_inventory возвращает от старых к новым, без приоритета PASS.
    report = matched[-1]
    item.update({"audit_status": report.get("status", "UNVERIFIED"),
                 "extract_status": report.get("extract_status") or "UNVERIFIED",
                 "rootfs_recognized": report.get("rootfs_recognized", False),
                 "package_manager": report.get("package_manager"),
                 "audit_report": report.get("path"), "reason": report.get("reason")})
    return item


def _audit_rows(audit, *, legacy_smoke=False):
    """Проверить структуру доказательств до интерпретации общего вердикта."""
    expected = {"pass": True, "warning": True, "not_applicable": True,
                "fail": False, "unverified": False}
    rows = audit.get("results") if isinstance(audit, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("firmware audit has no result rows")
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid firmware audit result")
        name, status = row.get("check"), row.get("status")
        if not isinstance(name, str) or not name.strip() or name.strip() in seen:
            raise ValueError(f"invalid or duplicate firmware audit check: {name}")
        seen.add(name.strip())
        # Старые smoke-отчёты иногда опускали ok для явного fail.
        if legacy_smoke and status == "fail" and "ok" not in row:
            continue
        if not isinstance(status, str) or status not in expected or row.get("ok") is not expected[status]:
            raise ValueError(f"firmware audit verdict contradicts check: {name}")
    return rows


def smoke_audit_status(report, exit_code):
    if exit_code == 2:
        return "FAIL"
    try:
        results = _audit_rows(report, legacy_smoke=True)
    except ValueError:
        return "FAIL"
    failures = [item for item in results if isinstance(item, dict) and item.get("status") == "fail"]
    actionable = [item for item in failures if not (
        item.get("check") == "build snapshot" and item.get("detail", "").startswith("missing; available"))]
    if actionable:
        return "FAIL"
    if failures or report.get("status") in {"partial", "warning"} or any(
            isinstance(item, dict) and item.get("status") in {"warning", "unverified"} for item in results):
        return "UNVERIFIED"
    return ("PASS" if exit_code == 0 and report.get("status") == "pass"
            and any(row["status"] == "pass" for row in results) else "FAIL")


def validate_postconditions(items):
    errors = []
    if not isinstance(items, list) or not items:
        return ["machine-readable postconditions are required"]
    for index, item in enumerate(items):
        if not isinstance(item, dict) or item.get("type") not in POSTCONDITION_TYPES:
            errors.append(f"postcondition {index + 1} has an unsupported type")
            continue
        kind = item["type"]
        if kind == "audit_check" and (not isinstance(item.get("name"), str) or not item["name"].strip()):
            errors.append(f"postcondition {index + 1} needs an audit check name")
        elif kind in {"rootfs_file", "patch_marker"}:
            path = item.get("path")
            if (not isinstance(path, str) or not path or "\\" in path or Path(path).is_absolute()
                    or ".." in Path(path).parts):
                errors.append(f"postcondition {index + 1} needs a safe rootfs-relative path")
            digest = item.get("sha256")
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                errors.append(f"postcondition {index + 1} has an invalid SHA256")
        elif kind == "installed_package" and (not isinstance(item.get("name"), str) or not item["name"].strip()):
            errors.append(f"postcondition {index + 1} needs a package name")
        elif kind == "kernel_abi_differs_from" and not PROFILE_ID.fullmatch(str(item.get("scenario", ""))):
            errors.append(f"postcondition {index + 1} needs a reference scenario ID")
    return errors


def evaluate_postconditions(scenario, audit_report, tree_report, snapshot, staged, references):
    audit_report = audit_report if isinstance(audit_report, dict) else {}
    tree_report = tree_report if isinstance(tree_report, dict) else {}
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    references = references if isinstance(references, dict) else {}
    results = audit_report.get("results") if isinstance(audit_report, dict) else None
    results = results if isinstance(results, list) else []
    checks = {item.get("check"): item for item in results if isinstance(item, dict)}
    raw_entries = tree_report.get("entries") if isinstance(tree_report, dict) else None
    entries = {item.get("path"): item for item in raw_entries if isinstance(item, dict)} if isinstance(raw_entries, list) else {}
    outcomes = []
    for condition in scenario.get("postconditions", []):
        kind = condition["type"]
        status, detail = "FAIL", "condition did not match evidence"
        if kind == "audit_check":
            check = checks.get(condition["name"])
            status = "PASS" if check and check.get("ok") is True and check.get("status") == "pass" else "FAIL"
            detail = check.get("detail", "") if check else "audit check is missing"
        elif kind in {"rootfs_file", "patch_marker"}:
            entry = entries.get(condition["path"])
            tree_check = checks.get("rootfs tree", {})
            tree_ok = (tree_check.get("ok") is True and tree_check.get("status") == "pass"
                       and tree_report.get("rootfs_tree_sha256") == audit_report.get("rootfs_tree_sha256"))
            matched = bool(tree_ok and entry and entry.get("type") == "file"
                           and (not condition.get("sha256") or entry.get("sha256") == condition["sha256"]))
            status = "PASS" if matched else "FAIL"
            detail = "rootfs entry and digest match" if matched else "rootfs tree or expected entry/digest differs"
        elif kind == "installed_package":
            packages = audit_report.get("installed_software", [])
            package = next((item for item in packages if isinstance(item, dict)
                            and item.get("name") == condition["name"]), None) if isinstance(packages, list) else None
            matched = bool(package and ("version" not in condition or package.get("version") == condition["version"]))
            package_check = checks.get("installed packages", {})
            status = "PASS" if matched and package_check.get("ok") is True and package_check.get("status") == "pass" else "FAIL"
            detail = package if matched else "package or pinned version is absent"
        elif kind == "hooks_executed":
            hook = snapshot.get("hooks") if isinstance(snapshot, dict) else None
            matched = (isinstance(hook, dict) and hook.get("present") is True and hook.get("executed") is True
                       and checks.get("hooks", {}).get("ok") is True
                       and checks.get("hooks", {}).get("status") == "pass")
            status, detail = (("PASS", "snapshot and audit confirm hook execution") if matched else
                              ("FAIL", "hook execution is not proven by build snapshot and audit"))
        elif kind == "no_custom_inputs":
            labels = (("custom_files", "custom_patches", "src_packages")
                      if scenario["builder"] == "sourcebuilder" else ("custom_files", "custom_packages"))
            try:
                from validate_build import tree_hash
                profile_id = scenario["profile"]
                input_hashes = snapshot.get("inputs") if isinstance(snapshot, dict) else None
                empty = isinstance(input_hashes, dict) and all(
                    input_hashes.get(label) == tree_hash(Path(staged) / label / profile_id)
                    and not any((Path(staged) / label / profile_id).rglob("*")) for label in labels
                )
                overlay = snapshot.get("rootfs_overlay") if isinstance(snapshot, dict) else None
                hook = snapshot.get("hooks") if isinstance(snapshot, dict) else None
                checks_needed = (("custom files", "hooks", "current custom_files", "current custom_patches",
                                  "current src_packages") if scenario["builder"] == "sourcebuilder" else
                                 ("custom files", "hooks", "current custom_files", "current custom_packages"))
                matched = (empty and overlay == [] and isinstance(hook, dict)
                           and hook.get("present") is False and hook.get("executed") is False
                           and all(checks.get(name, {}).get("ok") is True
                                   and checks.get(name, {}).get("status") == "pass" for name in checks_needed))
                status, detail = (("PASS", "all staged inputs and recorded overlays are empty") if matched else
                                  ("FAIL", "staged inputs, build snapshot, or audit show custom content"))
            except (ImportError, OSError, ValueError):
                status, detail = "UNVERIFIED", "could not verify staged input inventories"
        elif kind == "kernel_abi_differs_from":
            current = checks.get("module vermagic")
            refs = references.get(condition["scenario"], [])
            baseline_values = []
            for item in refs:
                rows = [row for row in item.get("results", []) if isinstance(row, dict)
                        and row.get("check") == "module vermagic"] if isinstance(item, dict) else []
                baseline = rows[0] if len(rows) == 1 and item.get("status") == "pass" else {}
                baseline_values.append(_kernel_abi(baseline.get("detail"))
                                       if baseline.get("status") == "pass" and baseline.get("ok") is True
                                       else None)
            current_value = _kernel_abi(current.get("detail")) if current else None
            baseline_value = (baseline_values[0] if baseline_values and all(baseline_values)
                              and len({value["build_hash"] for value in baseline_values}) == 1 else None)
            status = ("PASS" if current_value and baseline_value and
                      current_value["build_hash"] != baseline_value["build_hash"] else
                      "UNVERIFIED" if baseline_value is None or current_value is None else "FAIL")
            detail = (f"current build_hash={current_value['build_hash'] if current_value else None}; "
                      f"{condition['scenario']} build_hash="
                      f"{baseline_value['build_hash'] if baseline_value else None}; "
                      "module release may stay equal because OpenWrt pins KERNELRELEASE")
        outcomes.append({"type": kind, "status": status, "detail": detail})
    return outcomes


def _vermagic_map(detail):
    match = re.search(r"vermagic=(\{.*?\}) module_dirs=", str(detail))
    if not match:
        return None
    try:
        value = ast.literal_eval(match.group(1))
    except (ValueError, SyntaxError):
        return None
    return value if isinstance(value, dict) and value else None


def _kernel_abi(detail):
    if _vermagic_map(detail) is None or "hash_matches_kernel_package=True" not in str(detail):
        return None
    match = re.search(r"\bbuild_hash=([0-9a-f]{32})\b", str(detail))
    return {"build_hash": match.group(1)} if match else None


def build_plan():
    scenarios = load_scenarios()
    acceptance_scenarios = scenarios["scenarios"]
    profiles = []
    for path in sorted((ROOT / "profiles").glob("*.conf")):
        values = profile_values(path)
        profiles.append({"id": path.stem, "source_repo": values.get("SRC_REPO"),
                         "source_ref": values.get("SRC_BRANCH"), "target_profile": values.get("TARGET_PROFILE"),
                         "target": values.get("SRC_TARGET"), "subtarget": values.get("SRC_SUBTARGET"),
                         "abi": values.get("SRC_ARCH")})
    collections, pairs, candidates, finals = output_inventory()
    reports, statuses = audit_inventory()
    acceptance_runs, postcondition_rechecks, acceptance_scenario_statuses = acceptance_run_inventory()
    report_by_hash = {}
    for item in reports:
        digest = item.get("image_sha256")
        if isinstance(digest, str):
            report_by_hash.setdefault(digest.lower(), []).append(item)
    for collection in collections:
        snapshot_path = ROOT / collection["path"] / "routerfw-build-snapshot.json"
        try:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            snapshot_schema = snapshot.get("schema") if isinstance(snapshot, dict) else None
        except (OSError, ValueError):
            snapshot_schema = None
        for image in collection["candidate_files"]:
            image["format"] = file_format(image["name"])
            image["snapshot_schema"] = snapshot_schema
            image["profile_id"] = collection["profile"]
            image["collection"] = collection["path"]
            attach_audit_evidence(image, report_by_hash.get(image["sha256"].lower(), []))
    audit_keys = {(item.get("profile_id"), item.get("image")) for item in reports
                  if item.get("profile_id") and item.get("image")}
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                          text=True, timeout=10, check=False).stdout.strip() or None
    return {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "acceptance_verdict": "not evaluated",
        "repository_head": head,
        "scenario_file": SCENARIOS.relative_to(ROOT).as_posix(),
        "scenarios": acceptance_scenarios,
        "acceptance_coverage": acceptance_coverage(acceptance_scenarios),
        "profile_count": len(profiles), "profiles": profiles,
        "builder_profile_pair_count": len(pairs),
        "builder_profile_pairs": [{"builder": builder, "profile": profile} for builder, profile in pairs],
        "collection_count": len(collections), "collections": collections,
        "candidate_file_count": len(candidates),
        "final_image_file_count": len(finals),
        "final_image_unique_names": len({item["name"] for item in finals}),
        "final_image_unique_sha256": len({item["sha256"] for item in finals}),
        "audit_report_count": len(reports), "audit_report_status_counts": dict(statuses),
        "audit_image_sha_bound_count": sum(bool(item.get("image_sha256")) for item in reports),
        "audit_unbound_count": sum(not item.get("image_sha256") for item in reports),
        "audit_unique_profile_image_names": len(audit_keys), "audit_reports": reports,
        "acceptance_run_count": len(acceptance_runs), "acceptance_runs": acceptance_runs,
        "postcondition_rechecks": postcondition_rechecks,
        "acceptance_scenario_status_counts": acceptance_scenario_statuses,
        "reconciliation": {
            "previous_inventory_claimed_images": 54,
            "previous_summary_rows_reported": 55,
            "local_audit_reports": len(reports),
            "name_based_unique_profile_images": len(audit_keys),
            "status": "unresolved" if any(not r.get("image_sha256") for r in reports) else "reconciled",
            "reason": "Historical audit JSON lacks image SHA256 and collection identity; repeated basenames cannot be deduplicated reliably.",
        },
    }


@lru_cache(maxsize=32)
def resolve_ref(repository, ref):
    if not isinstance(repository, str) or not repository.startswith("https://"):
        return None, "source repository must be an HTTPS URL"
    candidates = [f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}", f"refs/heads/{ref}"]
    result = subprocess.run(["git", "ls-remote", repository, *candidates], cwd=ROOT,
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        return None, result.stderr.strip() or f"git ls-remote exited {result.returncode}"
    hits = {line.split()[1]: line.split()[0] for line in result.stdout.splitlines() if len(line.split()) == 2}
    for candidate in candidates:
        if candidate in hits:
            return hits[candidate], None
    return None, f"ref {ref!r} was not found"


def compose_runtime():
    requested = os.environ.get("ROUTERFW_RUNTIME", "auto").lower()
    choices = {
        "docker": [("docker", ["compose", "version"], ["info", "--format", "{{.ServerVersion}}"])],
        "podman": [("podman", ["compose", "version"], ["info", "--format", "{{.Host.Arch}}"]),
                   ("podman-compose", ["--version"], None)],
        "auto": [("docker", ["compose", "version"], ["info", "--format", "{{.ServerVersion}}"]),
                 ("podman", ["compose", "version"], ["info", "--format", "{{.Host.Arch}}"]),
                 ("podman-compose", ["--version"], None)],
    }
    if requested not in choices:
        return None, f"unsupported ROUTERFW_RUNTIME={requested!r}"
    if os.environ.get("WSL_DISTRO_NAME") and requested in {"auto", "docker"}:
        choices[requested].insert(1, ("docker.exe", ["compose", "version"], ["info", "--format", "{{.ServerVersion}}"]))
    for executable, version_args, info_args in choices[requested]:
        if not shutil.which(executable):
            continue
        try:
            version = subprocess.run([executable, *version_args], cwd=ROOT, capture_output=True,
                                     text=True, timeout=10, check=False)
            if version.returncode:
                continue
            if info_args:
                info = subprocess.run([executable, *info_args], cwd=ROOT, capture_output=True,
                                      text=True, timeout=10, check=False)
                if info.returncode or info.stdout.strip() in {"", "<no value>"}:
                    continue
            return [executable, *version_args[:-1]], None
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None, "no working Docker/Podman Compose runtime and engine is available"


def docker_memory_bytes(executable="docker"):
    try:
        result = subprocess.run([executable, "info", "--format", "{{.MemTotal}}"], cwd=ROOT,
                                capture_output=True, text=True, timeout=10, check=False)
        return int(result.stdout.strip()) if result.returncode == 0 else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def verify_fixture_lock(scenario):
    errors = []
    fixtures = scenario.get("fixtures", {})
    if not isinstance(fixtures, dict):
        return ["fixture lock must be an object"]
    allowed_root = (ROOT / "tests" / "acceptance" / "fixtures").resolve()
    for feature, directory in (("custom_files", "custom_files"), ("custom_patches", "custom_patches"),
                               ("custom_packages", "custom_packages")):
        if not scenario.get("features", {}).get(feature):
            if fixtures.get(directory):
                errors.append(f"{feature} fixtures supplied for a disabled feature")
            continue
        entries = fixtures.get(directory)
        if not isinstance(entries, list) or not entries:
            errors.append(f"{feature} is enabled but its fixture list is absent")
            continue
        for item in entries:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                errors.append(f"{feature} fixture entry is malformed")
                continue
            candidate = ROOT / item["path"]
            source = candidate.resolve()
            if (Path(item["path"]).is_absolute() or candidate.is_symlink() or
                    not source.is_relative_to(allowed_root) or not source.is_file()):
                errors.append(f"{feature} fixture must be a regular file inside tests/acceptance/fixtures")
            elif item.get("sha256") != sha256(source):
                errors.append(f"{feature} fixture SHA256 mismatch: {item['path']}")
    manifests = scenario.get("image_manifests", [])
    if not isinstance(manifests, list):
        errors.append("image-specific manifest lock must be a list")
    else:
        for item in manifests:
            if (not isinstance(item, dict) or not isinstance(item.get("image"), str) or
                    Path(item["image"]).name != item["image"] or not isinstance(item.get("path"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", "")))):
                errors.append("image-specific manifest lock entry is malformed")
                continue
            candidate = ROOT / item["path"]
            source = candidate.resolve()
            if (candidate.is_symlink() or not source.is_relative_to(allowed_root) or not source.is_file()):
                errors.append("image-specific manifest must be a regular file inside tests/acceptance/fixtures")
            elif sha256(source) != item["sha256"]:
                errors.append(f"image-specific manifest SHA256 mismatch: {item['path']}")
    return errors


def image_manifest_for(scenario, image):
    matches = [item for item in scenario.get("image_manifests", [])
               if fnmatch.fnmatchcase(Path(image).name, item["image"])]
    if len(matches) > 1:
        raise ValueError(f"multiple image manifests match {Path(image).name}")
    if not matches:
        return None
    source = ROOT / matches[0]["path"]
    if source.is_symlink() or not source.is_file() or sha256(source) != matches[0]["sha256"]:
        raise ValueError(f"locked image manifest is missing or changed: {matches[0]['path']}")
    return source


def _yaml_quote(value):
    return json.dumps(str(value), ensure_ascii=True)


def effective_profile_text(scenario):
    source_profile = scenario_profile_path(scenario)
    # Проверяем именно прочитанный текст: после общего preflight могли пройти часы.
    # read_text снимает UTF-8 BOM и нормализует CR/LF так же, как profile_sha256.
    original = source_profile.read_text(encoding="utf-8-sig")
    pin = (scenario.get("profile_fixture") or {}).get("sha256") or scenario.get("profile_sha256")
    if pin is not None and hashlib.sha256(original.encode("utf-8")).hexdigest() != pin:
        raise ValueError("base profile SHA256 differs from scenario pin")
    profile_text = original
    kernel_config = scenario.get("kernel_config", {})
    if kernel_config:
        match = re.search(r"(?ms)^SRC_EXTRA_CONFIG='(.*?)'(?=\r?$)", profile_text)
        if not match:
            raise ValueError("kernel config variants require a quoted SRC_EXTRA_CONFIG profile value")
        extra = "\n".join(f"{key}={value}" for key, value in sorted(kernel_config.items()))
        profile_text = profile_text[:match.start(1)] + match.group(1) + "\n" + extra + profile_text[match.end(1):]
    if "image_packages" in scenario:
        profile_text += f"\nIMAGE_PKGS={json.dumps(' '.join(scenario['image_packages']))}\n"
    if scenario.get("verify_apk_signatures"):
        profile_text += "\nVERIFY_APK_SIGNATURES=1\n"
    external_feed = scenario.get("external_feed_lock")
    if isinstance(external_feed, dict):
        repositories = " ".join(
            f"src/gz {feed['name']} {feed['url']}" for feed in external_feed["repositories"])
        profile_text += (
            f"\nCUSTOM_KEYS={json.dumps(external_feed['key_url'])}"
            f"\nCUSTOM_KEY_SHA256={json.dumps(external_feed['key_sha256'])}"
            f"\nCUSTOM_REPOS={json.dumps(repositories)}\n")
        external_packages = [item for item in scenario.get("package_lock", {}).get("packages", [])
                             if isinstance(item, dict) and isinstance(item.get("url"), str)]
        if external_packages:
            package_specs = " ".join(item["name"] for item in external_packages)
            source_values = _profile_values_from_text(original)
            existing_packages = source_values.get("IMAGE_PKGS", source_values.get("PKGS", ""))
            profile_text += f"IMAGE_PKGS={json.dumps((existing_packages + ' ' + package_specs).strip())}\n"
    lock = scenario.get("imagebuilder_lock")
    if isinstance(lock, dict) and re.fullmatch(r"[0-9a-fA-F]{64}", str(lock.get("sha256", ""))):
        profile_text += f"\nIMAGEBUILDER_SHA256=\"{lock['sha256']}\"\n"
        if isinstance(lock.get("path"), str):
            locked_path = lock["path"].replace("\\", "/")
            if (not re.fullmatch(r"firmware_output/[A-Za-z0-9._/-]+", locked_path) or
                    ".." in Path(locked_path).parts):
                raise ValueError("unsafe local Image Builder lock path")
            profile_text = re.sub(r'(?m)^IMAGEBUILDER_URL=.*$',
                                  lambda _: f'IMAGEBUILDER_URL="{locked_path}"', profile_text)
        elif isinstance(lock.get("url"), str):
            if not lock["url"].startswith("https://"):
                raise ValueError("pinned remote Image Builder URL must use HTTPS")
            profile_text = re.sub(r'(?m)^IMAGEBUILDER_URL=.*$',
                                  lambda _: f'IMAGEBUILDER_URL="{lock["url"]}"', profile_text)
    return profile_text


def effective_profile_sha256(scenario):
    return hashlib.sha256(effective_profile_text(scenario).encode("utf-8")).hexdigest()


def stage_scenario(scenario, run_root):
    """Create the only host paths the acceptance container may read or write."""
    profile_id = scenario["profile"]
    stage = run_root / "stage"
    profiles = stage / "profiles"
    output = stage / "firmware_output"
    for directory in (profiles, output, stage / "input_packages", stage / "patches", stage / "overlay_files"):
        directory.mkdir(parents=True, exist_ok=True)
    profile_text = effective_profile_text(scenario)
    profile = profiles / f"{profile_id}.conf"
    profile.write_text(profile_text, encoding="utf-8", newline="\n")
    fixture_errors = verify_fixture_lock(scenario)
    if fixture_errors:
        raise ValueError("; ".join(fixture_errors))
    staged_inputs = [(profile, hashlib.sha256(profile_text.encode("utf-8")).hexdigest())]
    fixtures = scenario.get("fixtures", {})
    for feature, directory in (("custom_files", "overlay_files"), ("custom_patches", "patches"),
                               ("custom_packages", "input_packages")):
        for item in fixtures.get(feature, []):
            source = (ROOT / item["path"]).resolve()
            target_name = item.get("destination") or source.name
            if Path(target_name).is_absolute() or ".." in Path(target_name).parts:
                raise ValueError(f"fixture destination escapes {directory}")
            target = (stage / directory / target_name).resolve()
            if not target.is_relative_to((stage / directory).resolve()):
                raise ValueError(f"fixture destination escapes {directory}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            staged_inputs.append((target, item["sha256"]))
    feed_lock = scenario.get("feed_lock")
    if isinstance(feed_lock, str):
        lock_source = (ROOT / feed_lock).resolve()
        if (ROOT / feed_lock).is_symlink() or not lock_source.is_file() or not lock_source.is_relative_to(ROOT.resolve()):
            raise ValueError("pinned feed lock is missing or unsafe")
        shutil.copyfile(lock_source, stage / "feeds.lock.json")
    elif isinstance(feed_lock, dict):
        (stage / "feeds.lock.json").write_text(json.dumps(feed_lock, indent=2) + "\n", encoding="utf-8")
    package_lock = scenario.get("package_lock")
    if isinstance(package_lock, dict):
        allowed = (ROOT / "tests" / "acceptance" / "fixtures").resolve()
        for package in package_lock.get("packages", []):
            if isinstance(package, dict) and isinstance(package.get("url"), str):
                if not scenario.get("external_feed_lock"):
                    raise ValueError("remote APK requires a locked external repository")
                continue
            candidate = ROOT / package["path"]
            source = candidate.resolve()
            if (candidate.is_symlink() or not source.is_relative_to(allowed) or not source.is_file() or
                    sha256(source).lower() != package["sha256"].lower()):
                raise ValueError(f"locked package fixture is missing or changed: {package['path']}")
            filename = package.get("filename") or source.name
            if Path(filename).name != filename or filename in {".", ".."}:
                raise ValueError("package lock filename must be a plain filename")
            destination = stage / "input_packages" / filename
            shutil.copyfile(source, destination)
            if sha256(destination).lower() != package["sha256"].lower():
                raise ValueError(f"staged package SHA256 differs from lock: {filename}")
    # R03 копирует один APK и как fixture, и из package_lock. Сверяем итоговые байты.
    for path, digest in staged_inputs:
        if sha256(path) != digest:
            raise ValueError(f"staged input SHA256 differs from lock: {path.name}")
    # Validator inputs are frozen under their conventional profile paths.
    for label, source_name in (("custom_files", "overlay_files"), ("custom_patches", "patches"),
                               ("src_packages", "input_packages"), ("custom_packages", "input_packages")):
        shutil.copytree(stage / source_name, stage / label / profile_id, dirs_exist_ok=True)
    # The interactive launcher performs its normal profile initialization before
    # dispatching the CLI command. Freeze those exact staged inputs separately so
    # post-build validation compares against what this matrix supplied, even if
    # the launcher adds its menu defaults to the disposable worktree.
    baseline = run_root / "input-baseline"
    for label in ("custom_files", "custom_patches", "src_packages", "custom_packages"):
        source = stage / label / profile_id
        shutil.copytree(source, baseline / label / profile_id, dirs_exist_ok=True)
    imagebuilder_lock = scenario.get("imagebuilder_lock")
    if isinstance(imagebuilder_lock, dict):
        archive_path = imagebuilder_lock.get("path")
        if isinstance(archive_path, str):
            source = (ROOT / archive_path).resolve()
            target = (output / archive_path.replace("\\", "/").removeprefix("firmware_output/")).resolve()
            if (not target.is_relative_to(output.resolve()) or not source.is_file() or
                    not source.is_relative_to(ROOT.resolve()) or sha256(source) != imagebuilder_lock.get("sha256")):
                raise ValueError("pinned local Image Builder archive is missing or has the wrong SHA256")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    return stage


def restore_staged_inputs(stage, run_root, profile_id):
    """Restore matrix-owned inputs after the host launcher has initialized them."""
    baseline = run_root / "input-baseline"
    for label in ("custom_files", "custom_patches", "src_packages", "custom_packages"):
        source = baseline / label / profile_id
        destination = stage / label / profile_id
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(source, destination)


def locked_feed_inputs(scenario):
    """Map each signed index and APK to a fixed location in the build mount."""
    lock = scenario.get("external_feed_lock")
    if not lock:
        return []
    inputs = []
    repositories = {}
    for feed in lock["repositories"]:
        base = feed["url"].rstrip("/")
        if base in repositories:
            raise ValueError("duplicate locked external repository URL")
        index = f"repo-{len(repositories)}/packages.adb"
        repositories[base] = index
        inputs.append((base + "/packages.adb", index, feed["index_sha256"]))
    for package in scenario["package_lock"]["packages"]:
        base, _, filename = package["url"].rpartition("/")
        if (base not in repositories or filename != package["filename"] or
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*\.apk", filename)):
            raise ValueError("locked APK must belong to a locked external repository")
        inputs.append((package["url"], Path(repositories[base]).with_name(filename).as_posix(),
                       package["sha256"]))
    if len({path for _, path, _ in inputs}) != len(inputs):
        raise ValueError("duplicate locked feed input path")
    return inputs


def stage_locked_feed(scenario, stage):
    inputs = locked_feed_inputs(scenario)
    if not inputs:
        return
    directory = stage / "locked-apk-feed"
    for url, path, digest in inputs:
        destination = directory / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        download_pinned_file(url, destination, digest)
    (directory / "SHA256SUMS").write_text(
        "".join(f"{digest}  {path}\n" for _, path, digest in inputs), encoding="ascii", newline="\n")
    (directory / "PACKAGES").write_text(
        "".join(f"{item['name']}={item['version']}\n" for item in scenario["package_lock"]["packages"]),
        encoding="ascii", newline="\n")


def locked_feed_log_matches(scenario, log_text):
    expected = {f"{digest}  {path}" for _, path, digest in locked_feed_inputs(scenario)}
    actual = {line.partition("[LOCKED APK INPUT] ")[2].strip()
              for line in log_text.splitlines() if "[LOCKED APK INPUT] " in line}
    return expected == actual


PREBUILT_SELECTORS = {
    "ROUTERFW_SRC_PREBUILT_HOST_TOOLS": "host_tools",
    "ROUTERFW_SRC_PREBUILT_TOOLCHAIN": "cross_toolchain",
    "ROUTERFW_SRC_PREBUILT_LLVM": "llvm_bpf",
}
PREBUILT_MODE_ENV = "ROUTERFW_SRC_PREBUILT"

OPENWRT_RELEASE_FINGERPRINT = "8A8BC12F46B836C0F9CDB36F1D53D1877742E911"
# Official ImmortalWrt usign records from the pinned upstream keyring.
IMMORTAL_RELEASE_KEYS = {
    "23.05": "RWRoKXAGS4epF5gGGh7tVQxiJIuZWQ0geStqgCkwRyviQCWXpufBggaP",
    "24.10": "RWQ/2QEfNAtQ3csOLH+4IytQyH3e+wOAn0rLo0iTGG5f7FTw/hfzfwVM",
    "25.12": "RWRGejXBTX+8XLYq8lHqqiiqkeAmXhfP0JxEleqViajPTJ8d/PVqQsDT",
}


def verify_saved_release_manifest(family, ref, directory, signer):
    """Reverify saved bytes with the acceptance trust roots, offline."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("invalid release evidence directory")

    def evidence_file(name, maximum):
        path = directory / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
            raise ValueError(f"invalid release evidence file: {name}")
        return path

    sums = evidence_file("sha256sums", 16 * 1024**2)
    executable = "gpg" if family == "openwrt" else "openssl"
    verifier = shutil.which(executable)
    if not verifier and os.name == "nt":
        git = shutil.which("git")
        if git:
            git_root = Path(git).resolve().parents[1]
            verifier = next((str(path) for directory_name in ("usr", "mingw64")
                             if (path := git_root / directory_name / "bin" / f"{executable}.exe").is_file()), None)
    with tempfile.TemporaryDirectory(prefix="release-verify-", dir=ROOT / "tmp") as scratch:
        work = Path(scratch)
        if family == "openwrt":
            signature = evidence_file("sha256sums.asc", 64 * 1024)
            key = evidence_file("release.asc", 256 * 1024)
            if signer != f"gpg:{OPENWRT_RELEASE_FINGERPRINT}":
                raise ValueError("OpenWrt signer is outside the acceptance trust catalog")
            if not verifier:
                raise ValueError("gpg is required to verify saved OpenWrt release evidence")
            base = [verifier, "--no-options", "--batch", "--homedir", str(work)]
            ring = work / "release.gpg"
            commands = [
                [*base, "--dearmor", "--output", str(ring), str(key)],
                [*base, "--no-default-keyring", "--keyring", str(ring),
                 "--status-fd", "1", "--verify", str(signature), str(sums)],
            ]
        elif family == "immortalwrt":
            signature = evidence_file("sha256sums.sig", 4096)
            record = IMMORTAL_RELEASE_KEYS.get(ref[1:].rsplit(".", 1)[0])
            if not record:
                raise ValueError("ImmortalWrt release is outside the acceptance trust catalog")
            trusted = base64.b64decode(record, validate=True)
            signer_id = trusted[2:10].hex()
            lines = signature.read_bytes().splitlines()
            if (signer != f"usign:{signer_id}" or len(lines) != 2 or
                    lines[0] != f"untrusted comment: signed by key {signer_id}".encode()):
                raise ValueError("unexpected ImmortalWrt signer")
            signed = base64.b64decode(lines[1], validate=True)
            if len(signed) != 74 or signed[:10] != trusted[:10]:
                raise ValueError("invalid ImmortalWrt signature record")
            if not verifier:
                raise ValueError("OpenSSL 3 is required to verify saved ImmortalWrt release evidence")
            key_der, raw = work / "key.der", work / "signature.raw"
            key_der.write_bytes(bytes.fromhex("302a300506032b6570032100") + trusted[10:])
            raw.write_bytes(signed[10:])
            commands = [[verifier, "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey",
                         str(key_der), "-rawin", "-in", str(sums), "-sigfile", str(raw)]]
        else:
            raise ValueError("unsupported release evidence family")
        for command in commands:
            result = subprocess.run(command, capture_output=True, timeout=30, check=False)
            if result.returncode:
                raise ValueError("saved release signature verification failed")
        if family == "openwrt" and not any(
                len(fields := line.split()) >= 12 and fields[:2] == [b"[GNUPG:]", b"VALIDSIG"]
                and fields[-1].decode("ascii") == OPENWRT_RELEASE_FINGERPRINT
                for line in result.stdout.splitlines()):
            raise ValueError("saved signature was not made by the pinned OpenWrt key")


def build_prebuilt_request(scenario, environ=None):
    if scenario["builder"] != "sourcebuilder":
        return {}
    environ = os.environ if environ is None else environ
    return {name: environ[name] for name in (PREBUILT_MODE_ENV, *PREBUILT_SELECTORS)
            if environ.get(name)}


def verify_prebuilt_request(request, effective_profile, snapshot, build_config=None):
    if not isinstance(request, dict) or set(request) - {PREBUILT_MODE_ENV, *PREBUILT_SELECTORS}:
        raise ValueError("invalid saved prebuilt request")
    if not isinstance(snapshot, dict):
        raise ValueError("invalid build snapshot")
    settings = profile_values(effective_profile)
    mode = request.get(PREBUILT_MODE_ENV, settings.get("SRC_PREBUILT", "off"))
    manual = {"host_tools": "SRC_PREBUILT_HOST_IMAGE", "cross_toolchain": "SRC_PREBUILT_TOOLCHAIN_FILE",
              "llvm_bpf": "SRC_PREBUILT_LLVM_FILE"}
    defaults = {component: ("off" if settings.get("SRC_PREBUILT_SOURCE_COMMIT")
                            and not settings.get(pin) else "auto")
                for component, pin in manual.items()}
    selectors = {component: request.get(name, settings.get(name.removeprefix("ROUTERFW_"), defaults[component]))
                 for name, component in PREBUILT_SELECTORS.items()}
    if mode not in ("off", "auto", "required") or any(value not in ("off", "auto")
                                                      for value in selectors.values()):
        raise ValueError("invalid prebuilt mode or component selector")
    acceleration = snapshot.get("acceleration")
    config = profile_values(build_config) if build_config is not None else {}
    if (build_config is not None and snapshot.get("build_config_sha256") is not None
            and snapshot.get("build_config_sha256") != sha256(build_config)):
        raise ValueError("snapshot is not bound to the full build config")
    if mode == "off":
        if acceleration is not None:
            raise ValueError("snapshot reports prebuilt activity for an off request")
        return
    if not isinstance(acceleration, dict) or acceleration.get("requested") != mode:
        raise ValueError("snapshot does not prove the requested prebuilt mode")
    result = acceleration.get("result")
    components = acceleration.get("components", {})
    if (result not in ("prepared", "fallback") or not isinstance(components, dict)
            or set(components) - set(selectors)
            or any(not isinstance(value, dict) or not value for value in components.values())
            or (result == "prepared") != bool(components)
            or (mode == "required" and result != "prepared")
            or any(selectors[component] == "off" for component in components)):
        raise ValueError("snapshot does not prove the requested prebuilt component selection")
    if components:
        source = snapshot.get("source")
        commit = acceleration.get("source_commit")
        if (not isinstance(source, dict) or not re.fullmatch(r"[a-f0-9]{40}", str(commit))
                or source.get("commit") != commit or build_config is None
                or snapshot.get("build_config_sha256") != sha256(build_config)
                or snapshot.get("profile_sha256") != sha256(effective_profile)):
            raise ValueError("prepared components are not bound to the source, profile and build config")
        repo = settings.get("SRC_REPO", "").rstrip("/").removesuffix(".git")
        family = {"https://github.com/openwrt/openwrt": "openwrt",
                  "https://github.com/immortalwrt/immortalwrt": "immortalwrt"}.get(repo)
        ref = settings.get("SRC_BRANCH", "")
        target, subtarget = (settings.get(key, "") for key in ("SRC_TARGET", "SRC_SUBTARGET"))
        if (not family or not re.fullmatch(r"v\d{2}\.\d{2}\.\d+", ref)
                or not all(re.fullmatch(r"[a-z0-9_]+", item) for item in (target, subtarget))):
            raise ValueError("prepared components lack a supported release identity")
        origin = f"https://downloads.{family}.org/releases/{ref[1:]}/targets/{target}/{subtarget}/"
        release = acceleration.get("release_manifest")
        sums = Path(build_config).parent / "routerfw-prebuilt-release" / "sha256sums"
        if (not isinstance(release, dict) or not sums.is_file() or sums.is_symlink()
                or release.get("sha256") != sha256(sums)
                or not re.fullmatch(r"(?:gpg:[A-F0-9]{40}|usign:[a-f0-9]{16})",
                                    str(release.get("signer")))):
            raise ValueError("prepared components lack a bound release checksum index")
        verify_saved_release_manifest(family, ref, sums.parent, release["signer"])
        if acceleration.get("run_id") and Path(build_config).parent.name != "run-" + str(acceleration["run_id"]):
            raise ValueError("prepared components refer to a different build run")
        signed_rows = [line.split() for line in sums.read_text(encoding="utf-8").splitlines()]
        for component, evidence in components.items():
            if component == "host_tools":
                raise ValueError("no host tools producer provenance has been approved")
            url = evidence.get("url")
            if (not isinstance(url, str) or not url.startswith(origin)
                    or not re.fullmatch(r"[a-f0-9]{64}", str(evidence.get("sha256")))
                    or evidence.get("release_signature_verified") is not True):
                raise ValueError(f"{component}: invalid release artifact evidence")
            archive = url[len(origin):]
            rows = [row[0] for row in signed_rows if len(row) == 2 and row[1].lstrip("*") == archive]
            if rows != [evidence["sha256"]]:
                raise ValueError(f"{component}: checksum does not match the saved index")
            if component == "cross_toolchain":
                gcc = str(evidence.get("gcc", ""))
                triple = str(evidence.get("triple", ""))
                revision = str(evidence.get("archive_revision", ""))
                sysroot = str(evidence.get("sysroot", ""))
                prefix = f"{family}-toolchain-{ref[1:]}-{target}-{subtarget}_gcc-"
                if (not re.fullmatch(re.escape(prefix + gcc) + r"_musl(?:_eabi)?\.Linux-x86_64\.tar\.(?:xz|zst)", archive)
                        or not re.fullmatch(r"\d+(?:\.\d+)+", gcc)
                        or not re.fullmatch(r"[a-z0-9_]+-openwrt-linux-musl[a-z0-9]*", triple)
                        or not re.fullmatch(r"r[0-9]+-[a-f0-9]{10,40}", revision)
                        or not sysroot.startswith("/") or ".." in sysroot.split("/")
                        or config.get("CONFIG_EXTERNAL_TOOLCHAIN") != "y"
                        or config.get("CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL") != "y"
                        or config.get("CONFIG_NEED_TOOLCHAIN") == "y"
                        or config.get("CONFIG_EXTERNAL_GCC_VERSION") != gcc
                        or config.get("CONFIG_TOOLCHAIN_PREFIX") != triple + "-"
                        or not config.get("CONFIG_TOOLCHAIN_ROOT", "").startswith("/")):
                    raise ValueError("cross-toolchain evidence contradicts the archive or build config")
            elif (not re.fullmatch(r"llvm-bpf-" + re.escape(str(evidence.get("version", ""))) +
                                    r"\.Linux-x86_64\.tar\.(?:xz|zst)", archive)
                  or not re.fullmatch(r"\d+(?:\.\d+)+", str(evidence.get("version", "")))
                  or config.get("CONFIG_NEED_BPF_TOOLCHAIN") != "y"
                  or config.get("CONFIG_USE_LLVM_PREBUILT") != "y"
                  or config.get("CONFIG_USE_LLVM_BUILD", "n") != "n"):
                raise ValueError("LLVM evidence contradicts the archive or build config")
    if mode == "required":
        required = {name for name in ("host_tools", "cross_toolchain") if selectors[name] == "auto"}
        if selectors["llvm_bpf"] == "auto":
            if (config.get("CONFIG_NEED_BPF_TOOLCHAIN") == "y"
                    and any(config.get(key) == "y" for key in (
                        "CONFIG_BPF_TOOLCHAIN_BUILD_LLVM", "CONFIG_BPF_TOOLCHAIN_PREBUILT"))):
                required.add("llvm_bpf")
        if required - components.keys():
            raise ValueError("snapshot omits required prebuilt components: " +
                             ", ".join(sorted(required - components.keys())))
    if components:
        return "UNVERIFIED"


def compiler_observation_id(run_root):
    return hashlib.sha256(f"{run_root.parent.name}/{run_root.name}".encode("utf-8")).hexdigest()[:32]


def preserve_compiler_observation(scratch, report_root, scenario_id, exit_code):
    evidence = scratch / "compiler-observation"
    if not evidence.is_dir():
        return None
    expected = compiler_observation_id(scratch)
    receipt = evidence / "status"
    trace = evidence / "processes.tsv"
    result = {"status": "UNVERIFIED", "run_id": expected}
    try:
        if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 512:
            return {**result, "reason": "observer wrapper did not publish a complete receipt"}
        lines = receipt.read_text(encoding="ascii").splitlines()
        if (len(lines) != 3 or lines[0] != f"run_id={expected}" or
                not re.fullmatch(r"build_exit_code=(?:0|[1-9][0-9]{0,2})", lines[1]) or
                not re.fullmatch(r"observer_exit_code=(?:0|[1-9][0-9]{0,2})", lines[2])):
            return {**result, "reason": "invalid observer receipt or mismatched run ID"}
        wrapper_exit = int(lines[1].split("=", 1)[1])
        code = int(lines[2].split("=", 1)[1])
        if max(wrapper_exit, code) > 255:
            return {**result, "reason": "invalid exit code in observer receipt"}
        result.update({"wrapper_exit_code": wrapper_exit, "observer_exit_code": code})
        if wrapper_exit != exit_code:
            return {**result, "reason": "wrapper and frontend exit codes differ"}
        if trace.is_symlink() or not trace.is_file() or trace.stat().st_size > 64 * 1024**2:
            return {**result, "reason": "missing or oversized observer trace"}
        with trace.open(encoding="utf-8", errors="surrogateescape") as stream:
            if stream.readline().rstrip("\n") != "run_id\tutc\tpid\tstart_ticks\tsha256\texecutable\tcommand":
                return {**result, "reason": "invalid observer trace header"}
            count = 0
            for line in stream:
                row = line.rstrip("\n").split("\t")
                if (len(row) != 7 or row[0] != expected or not row[2].isascii() or not row[2].isdigit()
                        or not row[3].isascii() or not row[3].isdigit()
                        or not re.fullmatch(r"[a-f0-9]{64}", row[4]) or not row[5].startswith("/")):
                    return {**result, "reason": "invalid observer trace row"}
                count += 1
        target = report_root / f"{scenario_id}-compiler-processes.tsv"
        with trace.open("rb") as source, target.open("xb") as destination:
            shutil.copyfileobj(source, destination)
        result.update({"trace": relative(target), "trace_sha256": sha256(target), "records": count,
                       "status": "CAPTURED" if code == 0 and count else "UNVERIFIED"})
    except (OSError, ValueError) as error:
        result["reason"] = str(error)
    return result


def compose_file(scenario, stage, run_root, docker_cli="docker", *, prebuilt_request=None):
    from audit_firmware import docker_path
    builder, profile_id = scenario["builder"], scenario["profile"]
    values = profile_values(stage / "profiles" / f"{profile_id}.conf")
    release = values.get("SRC_BRANCH", "") if builder == "sourcebuilder" else values.get("IMAGEBUILDER_URL", "")
    legacy = any(token in release for token in ("/17.", "/18.", "/19.", "19.07", "18.06"))
    service = ("builder-src-oldwrt" if legacy else "builder-src-openwrt") if builder == "sourcebuilder" else (
        "builder-oldwrt" if legacy else "builder-openwrt")
    dockerfile = ("system/src.dockerfile.legacy" if legacy else "system/src.dockerfile") if builder == "sourcebuilder" else (
        "system/dockerfile.legacy" if legacy else "system/dockerfile")
    build_context = run_root / "build-context"
    (build_context / "system").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / dockerfile, build_context / dockerfile)
    shutil.copyfile(ROOT / "system" / "openssl.cnf", build_context / "system" / "openssl.cnf")
    output_mount = (stage / "firmware_output" / "sourcebuilder" / profile_id
                    if builder == "sourcebuilder" else stage / "firmware_output")
    output_mount.mkdir(parents=True, exist_ok=True)
    request = build_prebuilt_request(scenario) if prebuilt_request is None else prebuilt_request
    observe = builder == "sourcebuilder" and request.get(
        PREBUILT_MODE_ENV, values.get("SRC_PREBUILT", "off")) in {"auto", "required"}
    observation_id = compiler_observation_id(run_root) if observe else None
    mounts = [
        (stage / "profiles", "/profiles", "ro"),
        (stage / "input_packages", "/input_packages", "ro"),
        (stage / "overlay_files", "/overlay_files", "ro"),
        (output_mount, "/output", "rw"),
        (ROOT / "system" / "openssl.cnf", "/openssl.cnf", "ro"),
        (ROOT / "system" / ("src_builder.sh" if builder == "sourcebuilder" else "ib_builder.sh"),
         "/src_builder.sh" if builder == "sourcebuilder" else "/ib_builder.sh", "ro"),
        (ROOT / "system" / "overlay_permissions.sh", "/overlay_permissions.sh", "ro"),
        (ROOT / "system" / "lang", "/routerfw-lang", "ro"),
    ]
    if builder == "sourcebuilder":
        mounts.insert(2, (stage / "patches", "/patches", "ro"))
        mounts.append((ROOT / "system" / "src_prebuilt.sh", "/src_prebuilt.sh", "ro"))
        mounts.append((ROOT / "system" / "src_workdir.py", "/src_workdir.py", "ro"))
        if observe:
            evidence_dir = run_root / "compiler-observation"
            evidence_dir.mkdir()
            mounts.extend([
                (ROOT / "scripts" / "acceptance", "/routerfw-observer", "ro"),
                (evidence_dir, "/routerfw-observer-output", "rw"),
            ])
        if (stage / "feeds.lock.json").is_file():
            mounts.append((stage / "feeds.lock.json", "/tmp/acceptance-feeds.lock.json", "ro"))
    else:
        mounts.append((ROOT / "system" / "ib_download.py", "/ib_download.py", "ro"))
        if (stage / "locked-apk-feed").is_dir():
            mounts.append((stage / "locked-apk-feed", "/routerfw-locked-apk-feed", "ro"))
    lines = ["services:", f"  {service}:", "    build:", f"      context: {_yaml_quote(docker_path(build_context.resolve(), docker_cli))}",
             f"      dockerfile: {_yaml_quote(dockerfile)}", "    user: \"root\""]
    if builder == "sourcebuilder":
        lines.append("    security_opt:\n      - seccomp:unconfined")
    lines.append("    environment:")
    env = {"CONF_FILE": f"{profile_id}.conf"}
    if builder == "sourcebuilder":
        env.update({"CCACHE_DIR": "/ccache", "ROUTERFW_SRC_PROFILE": "1"})
        env.update(request)
        lock = scenario.get("feed_lock")
        if isinstance(lock, (str, dict)):
            env["ROUTERFW_ACCEPTANCE_FEEDS_LOCK"] = "/tmp/acceptance-feeds.lock.json"
    else:
        env["HOST_OUTPUT_DIR"] = f"firmware_output/imagebuilder/{profile_id}"
    for key, value in sorted(env.items()):
        lines.append(f"      {key}: {_yaml_quote(value)}")
    lines.append("    volumes:")
    for source, target, mode in mounts:
        lines.append(f"      - type: bind\n        source: {_yaml_quote(docker_path(source.resolve(), docker_cli))}\n        target: {_yaml_quote(target)}\n        read_only: {'true' if mode == 'ro' else 'false'}")
    suffix = re.sub(r"[^a-z0-9]", "", run_root.name.lower())[:20]
    if builder == "sourcebuilder":
        lines.extend([f"      - type: volume\n        source: acceptance-work-{suffix}\n        target: /home/build/openwrt",
                      f"      - type: volume\n        source: acceptance-cache-{suffix}\n        target: /ccache"])
    else:
        lines.extend([f"      - type: volume\n        source: acceptance-cache-{suffix}\n        target: /cache",
                      f"      - type: volume\n        source: acceptance-dl-{suffix}\n        target: /builder_workspace/dl"])
    script = "/src_builder.sh" if builder == "sourcebuilder" else "/ib_builder.sh"
    command = ["/bin/bash", script]
    if observe:
        command = ["/bin/bash", "/routerfw-observer/run_observed_build.sh",
                   "/routerfw-observer/observe_compilers.sh", observation_id,
                   "/routerfw-observer-output", "--", *command]
    lines.append("    command: [" + ", ".join(_yaml_quote(arg) for arg in command) + "]")
    lines.append("volumes:")
    for name in ((f"acceptance-work-{suffix}", f"acceptance-cache-{suffix}") if builder == "sourcebuilder"
                 else (f"acceptance-cache-{suffix}", f"acceptance-dl-{suffix}")):
        lines.append(f"  {name}: {{}}")
    path = run_root / "compose.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, service


def external_feed_preflight_matches(scenario, report):
    lock = scenario.get("external_feed_lock")
    if not lock:
        return True
    expected = [("key", lock["key_url"], lock["key_sha256"])]
    expected.extend(("index", row["url"].rstrip("/") + "/packages.adb", row["index_sha256"])
                    for row in lock["repositories"])
    expected.extend(("package", row["url"], row["sha256"])
                    for row in scenario["package_lock"]["packages"])
    try:
        checks = [row for row in report["checks"] if row["check"] == "external package feed"]
        if len(checks) != 1 or checks[0]["status"] != "pass":
            return False
        detail = checks[0]["detail"]
        actual = [(row["kind"], row["url"], row["sha256"]) for row in detail["artifacts"]
                  if row["matches_pin"] is True]
        return (detail["source_commit"] == detail["pinned_commit"] == lock["commit"] and
                len(detail["artifacts"]) == len(expected) and Counter(actual) == Counter(expected))
    except (KeyError, TypeError):
        return False


def preflight(scenario_id, online=True):
    scenarios = load_scenarios()["scenarios"]
    scenario = next((item for item in scenarios if item["id"] == scenario_id), None)
    if scenario is None:
        raise ValueError(f"unknown scenario {scenario_id!r}")
    blockers, failures, checks, resolved = [], [], [], None
    profile_id = scenario.get("profile")
    if not PROFILE_ID.fullmatch(str(profile_id or "")):
        blockers.append("invalid scenario profile identifier")
    try:
        profile_path = scenario_profile_path(scenario)
    except (OSError, ValueError) as error:
        profile_path = None
        blockers.append(str(error))
    values = profile_values(profile_path) if profile_path and profile_path.is_file() else None
    if values is None:
        blockers.append(f"profile {profile_id!r} is not present; an isolated acceptance profile must be defined")
        checks.append({"check": "profile", "status": "fail", "detail": "missing"})
    else:
        profile_fixture = scenario.get("profile_fixture")
        expected_profile_hash = (profile_fixture.get("sha256") if isinstance(profile_fixture, dict)
                                 else scenario.get("profile_sha256"))
        actual_profile_hash = profile_sha256(profile_path) if profile_path.is_file() else None
        if not expected_profile_hash or actual_profile_hash != expected_profile_hash:
            blockers.append("profile content differs from the scenario-pinned copy")
        target = scenario["target"]
        for scenario_key, profile_key in (("target", "SRC_TARGET"), ("subtarget", "SRC_SUBTARGET"),
                                          ("abi", "SRC_ARCH"), ("profile", "TARGET_PROFILE")):
            expected = target.get(scenario_key)
            if expected is not None and values.get(profile_key) != expected:
                blockers.append(f"profile {profile_id}: {profile_key}={values.get(profile_key)!r}, expected {expected!r}")
        checks.append({"check": "profile contract", "status": "pass" if not blockers else "fail",
                       "detail": {"sha256": actual_profile_hash, "pinned_sha256": expected_profile_hash,
                                  "assignments": "compared without sourcing the profile"}})
        source = scenario.get("source", {})
        if scenario.get("builder") == "sourcebuilder":
            if values.get("SRC_REPO") != source.get("repository") or values.get("SRC_BRANCH") != source.get("ref"):
                blockers.append("scenario source repository/ref differs from the current profile")
        else:
            imagebuilder_url = values.get("IMAGEBUILDER_URL", "")
            scenario_imagebuilder = scenario.get("imagebuilder_lock")
            if (isinstance(scenario_imagebuilder, dict) and
                    isinstance(scenario_imagebuilder.get("url"), str) and
                    scenario_imagebuilder["url"].startswith("https://") and
                    re.fullmatch(r"[0-9a-fA-F]{64}", str(scenario_imagebuilder.get("sha256", "")))):
                checks.append({"check": "Image Builder input", "status": "pass",
                               "detail": "staged profile is pinned to the scenario HTTPS URL and SHA256; builder verifies downloaded bytes before extraction"})
            elif not imagebuilder_url:
                blockers.append("Image Builder URL is not configured in the profile")
                checks.append({"check": "Image Builder input", "status": "fail", "detail": "missing URL"})
            elif imagebuilder_url.startswith(("http://", "https://")):
                lock = scenario.get("imagebuilder_lock")
                pinned = (isinstance(lock, dict) and lock.get("url") == imagebuilder_url and
                          re.fullmatch(r"[0-9a-fA-F]{64}", str(lock.get("sha256", ""))))
                checks.append({"check": "Image Builder input", "status": "pass" if pinned else "unverified",
                               "detail": ("HTTPS URL and SHA256 are pinned; builder verifies downloaded bytes before extraction"
                                          if pinned else "remote archive must be pinned to the profile URL and SHA256")})
            else:
                local_archive = (ROOT / imagebuilder_url.replace("\\", "/")).resolve()
                if not local_archive.is_relative_to(ROOT.resolve()) or not local_archive.is_file():
                    blockers.append("local Image Builder archive is missing or escapes the repository")
                    checks.append({"check": "Image Builder input", "status": "fail", "detail": "missing/unsafe"})
                else:
                    checks.append({"check": "Image Builder input", "status": "pass",
                                   "detail": {"path": relative(local_archive), "sha256": sha256(local_archive),
                                              "verification": "matches scenario-pinned SHA256"}})
        if online:
            commit, error = resolve_ref(source.get("repository"), source.get("ref"))
            if commit:
                resolved = {"repository": source["repository"], "ref": source["ref"], "commit": commit}
                pinned = source.get("commit")
                matches = bool(pinned and commit == pinned)
                resolved["matches_pin"] = matches
                checks.append({"check": "source ref", "status": "pass" if matches else "fail",
                               "detail": {"resolved": commit, "pinned": pinned}})
                if not matches:
                    failures.append("resolved source ref does not match the scenario-pinned commit")
            else:
                blockers.append(f"source ref unresolved: {error}")
                checks.append({"check": "source ref", "status": "fail", "detail": error})
        else:
            checks.append({"check": "source ref", "status": "unverified", "detail": "offline preflight"})
        features = scenario.get("features", {})
        fixture_errors = verify_fixture_lock(scenario)
        blockers.extend(fixture_errors)
        if features.get("vermagic_override"):
            blockers.append("vermagic override lacks an immutable expected kernel ABI and post-build comparison")
        if scenario.get("builder") == "imagebuilder" and any(features.get(key) for key in ("hooks", "custom_patches", "vermagic_override", "kernel_config_change")):
            blockers.append("Image Builder does not execute Source Builder hooks or source patches")
        package_source = scenario.get("package_source")
        if package_source and not scenario.get("package_lock"):
            blockers.append(f"{package_source} requires pinned artifact/feed/key evidence in scenario package_lock")
        external_feed = scenario.get("external_feed_lock")
        external_feed_valid = False
        if package_source and any(token in package_source.lower() for token in ("fantastic", "external")):
            try:
                if (not isinstance(external_feed, dict) or external_feed.get("schema") != 1 or
                        not isinstance(external_feed.get("repository"), str) or
                        not external_feed["repository"].startswith("https://") or
                        not isinstance(external_feed.get("ref"), str) or
                        not re.fullmatch(r"[0-9a-f]{40}", str(external_feed.get("commit", ""))) or
                        not isinstance(external_feed.get("key_url"), str) or
                        not external_feed["key_url"].startswith("https://") or
                        not re.fullmatch(r"[0-9a-f]{64}", str(external_feed.get("key_sha256", ""))) or
                        not isinstance(external_feed.get("repositories"), list) or
                        not external_feed["repositories"]):
                    raise ValueError("invalid external feed lock")
                names = []
                for feed in external_feed["repositories"]:
                    if (not isinstance(feed, dict) or not re.fullmatch(r"[A-Za-z0-9_.-]+", str(feed.get("name", ""))) or
                            not isinstance(feed.get("url"), str) or not feed["url"].startswith("https://") or
                            not re.fullmatch(r"[0-9a-f]{64}", str(feed.get("index_sha256", "")))):
                        raise ValueError("invalid external repository pin")
                    names.append(feed["name"])
                if len(names) != len(set(names)):
                    raise ValueError("duplicate external repository name")
                if not scenario.get("verify_apk_signatures"):
                    raise ValueError("external APK feed requires signature verification")
                if scenario.get("builder") != "imagebuilder":
                    raise ValueError("external feed signature wiring is only implemented for Image Builder")
                locked_packages = scenario.get("package_lock")
                if not isinstance(locked_packages, dict) or not isinstance(locked_packages.get("packages"), list):
                    raise ValueError("external feed needs a package lock")
                for package in locked_packages["packages"]:
                    if (not isinstance(package, dict) or not re.fullmatch(
                            r"[A-Za-z0-9][A-Za-z0-9+_.-]*", str(package.get("name", ""))) or
                            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_.~:-]*", str(package.get("version", ""))) or
                            not re.fullmatch(r"[A-Za-z0-9_.-]+", str(package.get("architecture", ""))) or
                            not isinstance(package.get("filename"), str) or
                            not isinstance(package.get("url"), str) or
                            not package["url"].startswith("https://") or
                            not re.fullmatch(r"[0-9a-f]{64}", str(package.get("sha256", ""))) or
                            package["filename"] != package["url"].rsplit("/", 1)[-1]):
                        raise ValueError("invalid external package pin")
                external_feed_valid = True
            except (KeyError, TypeError, ValueError):
                blockers.append("external feed lock is incomplete or unsupported by this builder")
            if not external_feed_valid:
                blockers.append("external feed provenance is not ready for a verified build")
            elif online:
                feed_commit, feed_error = resolve_ref(external_feed["repository"], external_feed["ref"])
                feed_matches = feed_commit == external_feed["commit"]
                if not feed_matches:
                    failures.append("external package source ref does not match its pinned commit")
                try:
                    hashes = [("key", external_feed["key_url"], external_feed["key_sha256"])]
                    hashes.extend(("index", item["url"].rstrip("/") + "/packages.adb", item["index_sha256"])
                                  for item in external_feed["repositories"])
                    hashes.extend(("package", item["url"], item["sha256"])
                                  for item in scenario["package_lock"]["packages"])
                    actual_hashes = []
                    for kind, url, expected_hash in hashes:
                        actual_hash = sha256_url(url)
                        actual_hashes.append({"kind": kind, "url": url, "sha256": actual_hash,
                                              "matches_pin": actual_hash == expected_hash})
                        if actual_hash != expected_hash:
                            failures.append(f"external {kind} SHA256 does not match its scenario pin")
                    checks.append({"check": "external package feed", "status": "pass" if feed_matches and
                                   all(item["matches_pin"] for item in actual_hashes) else "fail",
                                   "detail": {"source_commit": feed_commit, "pinned_commit": external_feed["commit"],
                                              "artifacts": actual_hashes,
                                              "signature": "verified by pinned Image Builder key during package resolution"}})
                except (OSError, TimeoutError, ValueError) as error:
                    blockers.append(f"external feed artifact could not be verified: {error}")
            else:
                checks.append({"check": "external package feed", "status": "unverified",
                               "detail": "offline preflight; feed, key and artifact bytes were not downloaded"})
        if scenario.get("builder") == "sourcebuilder":
            feed_lock = scenario.get("feed_lock")
            if not feed_lock:
                blockers.append("Source Builder feeds are not pinned to immutable revisions in the scenario")
            else:
                lock_data = feed_lock if isinstance(feed_lock, dict) else None
                if isinstance(feed_lock, str):
                    lock_path = Path(feed_lock.replace("\\", "/"))
                    candidate = (ROOT / feed_lock).resolve()
                    if (lock_path.is_absolute() or ".." in lock_path.parts or (ROOT / feed_lock).is_symlink()
                            or not candidate.is_relative_to(ROOT.resolve()) or not candidate.is_file()):
                        blockers.append("pinned Source Builder feed lock file is missing or unsafe")
                    else:
                        try:
                            lock_data = json.loads(candidate.read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            blockers.append("pinned Source Builder feed lock file is malformed")
                if lock_data is not None:
                    try:
                        if (not isinstance(lock_data, dict) or lock_data.get("schema") != 1 or
                                not isinstance(lock_data.get("feeds"), list) or not lock_data["feeds"]):
                            raise ValueError("invalid feeds lock schema")
                        for feed in lock_data["feeds"]:
                            if (not isinstance(feed, dict) or not isinstance(feed.get("name"), str) or
                                    not re.fullmatch(r"[A-Za-z0-9_.-]+", feed["name"]) or
                                    not isinstance(feed.get("url"), str) or not feed["url"].startswith("https://") or
                                    any(char.isspace() for char in feed["url"]) or
                                    not re.fullmatch(r"[0-9a-f]{40}", str(feed.get("commit", "")))):
                                raise ValueError("invalid feed pin")
                        names = [item["name"] for item in lock_data["feeds"]]
                        if len(names) != len(set(names)):
                            raise ValueError("duplicate feed pin")
                    except (KeyError, TypeError, ValueError):
                        blockers.append("pinned Source Builder feed lock is malformed")
        if scenario.get("builder") == "imagebuilder":
            lock = scenario.get("imagebuilder_lock")
            if not isinstance(lock, dict) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(lock.get("sha256", ""))):
                blockers.append("Image Builder archive SHA256 is not pinned in the scenario")
            elif isinstance(lock.get("path"), str):
                archive = (ROOT / lock["path"]).resolve()
                lock_path = Path(lock["path"].replace("\\", "/"))
                if (lock_path.is_absolute() or ".." in lock_path.parts or
                        not lock_path.as_posix().startswith("firmware_output/") or
                        (ROOT / lock["path"]).is_symlink() or
                        not archive.is_relative_to(ROOT.resolve()) or not archive.is_file() or
                        sha256(archive) != lock["sha256"].lower()):
                    blockers.append("pinned local Image Builder archive is missing or has the wrong SHA256")
            elif not isinstance(lock.get("url"), str) or not lock["url"].startswith("https://"):
                blockers.append("Image Builder archive lock needs a local path or HTTPS URL")
        package_lock = scenario.get("package_lock")
        if package_source and package_lock:
            if not isinstance(package_lock, dict) or package_lock.get("schema") != 1 or not isinstance(package_lock.get("packages"), list) or not package_lock["packages"]:
                blockers.append("package lock must contain schema=1 and a non-empty packages array")
            else:
                package_details = []
                for package in package_lock["packages"]:
                    digest = package.get("sha256") if isinstance(package, dict) else None
                    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                        blockers.append("package lock entry needs a SHA256")
                        break
                    if isinstance(package.get("url"), str):
                        if (not package["url"].startswith("https://") or
                                Path(package.get("filename", "")).name != package.get("filename") or
                                not all(isinstance(package.get(key), str) and package[key]
                                        for key in ("name", "version", "architecture", "filename")) or
                                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_.-]*", package["name"]) or
                                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_.~:-]*", package["version"]) or
                                not re.fullmatch(r"[A-Za-z0-9_.-]+", package["architecture"]) or
                                package["url"].rsplit("/", 1)[-1] != package["filename"]):
                            blockers.append("external package lock needs HTTPS URL, filename, version, architecture and SHA256")
                            break
                        if not external_feed_valid:
                            blockers.append("external package lock has no valid pinned feed")
                            break
                        if not any(package["url"].startswith(feed["url"].rstrip("/") + "/")
                                   for feed in external_feed["repositories"]):
                            blockers.append("external package URL is outside its pinned feed")
                            break
                        package_details.append({key: package[key] for key in
                                                ("name", "version", "architecture", "filename", "sha256")})
                        continue
                    if not isinstance(package.get("path"), str):
                        blockers.append("package lock entry needs a fixture path or a pinned HTTPS URL")
                        break
                    fixture = ROOT / package["path"]
                    if (fixture.is_symlink() or not fixture.resolve().is_relative_to(
                            (ROOT / "tests" / "acceptance" / "fixtures").resolve()) or
                            not fixture.is_file() or sha256(fixture) != digest.lower()):
                        blockers.append(f"package lock fixture is missing, unsafe, or has wrong SHA256: {package['path']}")
                        break
                    package_details.append({key: package[key] for key in
                                            ("name", "version", "architecture", "filename", "sha256")
                                            if key in package})
                else:
                    checks.append({"check": "locked package inputs", "status": "pass" if package_details else "fail",
                                   "detail": package_details})
    required_free = 50 * 1024**3 if scenario.get("builder") == "sourcebuilder" else 25 * 1024**3
    free = shutil.disk_usage(ROOT).free
    checks.append({"check": "free disk", "status": "pass" if free >= required_free else "fail",
                   "free_bytes": free, "required_bytes": required_free})
    if free < required_free:
        blockers.append("insufficient free disk for the scenario budget")
    if online:
        compose, runtime_error = compose_runtime()
        if compose is None:
            blockers.append(f"container runtime unavailable: {runtime_error}")
            checks.append({"check": "container runtime", "status": "fail", "detail": runtime_error})
        elif compose[0] not in {"docker", "docker.exe"}:
            blockers.append("firmware audit currently requires Docker; Podman-only acceptance is unsupported")
            checks.append({"check": "container runtime", "status": "fail", "detail": compose[0]})
        else:
            memory = docker_memory_bytes(compose[0])
            required_memory = (16 if scenario.get("builder") == "sourcebuilder" else 8) * 1024**3
            checks.append({"check": "Docker memory", "status": "pass" if memory >= required_memory else "fail",
                           "free_bytes": memory, "required_bytes": required_memory})
            if memory < required_memory:
                blockers.append("Docker engine has insufficient memory for the scenario")
    else:
        checks.append({"check": "container resources", "status": "unverified", "detail": "offline preflight"})
    expected = scenario.get("target", {}).get("package_manager")
    checks.append({"check": "expected package manager", "status": "pass" if expected in {"apk", "opkg"} else "fail",
                   "detail": expected})
    if expected not in {"apk", "opkg"}:
        blockers.append("package manager expectation is not explicit")
    postconditions = scenario.get("postconditions")
    blockers.extend(validate_postconditions(postconditions))
    status = "FAIL" if failures else "BLOCKED" if blockers else (
        "UNVERIFIED" if any(item.get("status") == "unverified" for item in checks) else "READY")
    return {"schema": 1, "scenario_id": scenario_id, "status": status,
            "generated_at": datetime.now(timezone.utc).isoformat(), "resolved_source": resolved,
            "checks": checks, "blockers": blockers, "failures": failures}


def _smoke_binding_status(report, by_name, report_path, image, profile, collection):
    """Связать положительный smoke с точным файлом и сохранённым деревом."""
    required = ("SHA256 manifest", "profiles.json images", "selected firmware image",
                "OpenWrt rootfs identity", "rootfs tree")
    if any(by_name.get(name, {}).get("status") != "pass" for name in required):
        return "UNVERIFIED"
    artifact = report.get("image_artifact")
    if not isinstance(artifact, dict) or not {"name", "size", "sha256", "collection"} <= artifact.keys():
        return "UNVERIFIED"
    if (report.get("profile_id") != profile or report.get("image") != image.name
            or artifact["name"] != image.name or artifact["collection"] != collection
            or type(artifact["size"]) is not int or artifact["size"] != image.stat().st_size
            or artifact["sha256"] != sha256(image)):
        raise ValueError("smoke audit does not match the selected image or profile")
    tree_path = report_path.with_name(report_path.stem + ".rootfs-tree.json")
    if tree_path.is_symlink() or not tree_path.is_file() or not report.get("rootfs_tree_sha256"):
        return "UNVERIFIED"
    validate_inventory(json.loads(tree_path.read_text(encoding="utf-8")), report["rootfs_tree_sha256"])
    return "PASS"


def smoke_run(run_id):
    started = perf_counter()
    report_root = acceptance_run_dir(run_id, create=True)
    audit_dir = report_root / "firmware_audit"
    audit_dir.mkdir()
    import audit_firmware

    scenarios = load_scenarios()["scenarios"]
    selected = {item["id"]: item for item in scenarios}
    results = []
    for scenario_id in ("R06", "R07", "R08"):
        scenario = selected[scenario_id]
        base = ROOT / "firmware_output" / scenario["builder"] / scenario["profile"]
        collections = sorted((path for path in base.iterdir() if path.is_dir()),
                             key=lambda path: path.stat().st_mtime, reverse=True) if base.is_dir() else []
        if not collections:
            results.append({"scenario_id": scenario_id, "status": "UNVERIFIED",
                             "reason": "no existing artifact collection"})
            continue
        collection = collections[0]
        expected = list(scenario["expected_images"])
        if scenario_id == "R07":
            expected.append("*beeline_smartbox-giga*sysupgrade*")
        if scenario_id == "R06":
            expected = ["*radxa_rock-5t*ext4-sysupgrade.img.gz",
                        "*radxa_rock-5t*squashfs-sysupgrade.img.gz"]
        # Маски заводских образов широкие; манифесты и контрольные суммы не образы.
        image_suffixes = (".bin", ".img", ".img.gz", ".itb", ".tar", ".tar.gz", ".trx", ".ubi")
        image_paths = sorted(path for path in collection.iterdir() if path.is_file() and not path.is_symlink()
                             and path.name.lower().endswith(image_suffixes)
                             and any(fnmatch.fnmatchcase(path.name, pattern) for pattern in expected))
        missing_patterns = [pattern for pattern in expected
                            if not any(fnmatch.fnmatchcase(path.name, pattern) for path in image_paths)]
        if not image_paths:
            results.append({"scenario_id": scenario_id, "status": "UNVERIFIED",
                             "collection": collection.relative_to(ROOT).as_posix(),
                             "reason": "no image matches declared smoke patterns",
                             "missing_patterns": missing_patterns})
            continue
        scenario_result = {"scenario_id": scenario_id, "collection": collection.relative_to(ROOT).as_posix(),
                           "images": [], "missing_patterns": missing_patterns}
        for image in image_paths:
            before = set(audit_dir.glob("*.json"))
            try:
                audit_started = perf_counter()
                exit_code = audit_firmware.run(collection, image, scenario["profile"], checks=("tree",),
                                               report_dir=audit_dir)
                audit_duration_ms = round((perf_counter() - audit_started) * 1000)
                reports = [path for path in audit_dir.glob("*.json")
                           if not path.name.endswith(".rootfs-tree.json") and path not in before]
                if len(reports) != 1:
                    raise RuntimeError("audit did not produce exactly one new report")
                report_path = reports[0]
                if report_path.is_symlink():
                    raise ValueError("symlinked smoke audit report")
                report = json.loads(report_path.read_text(encoding="utf-8"))
                rows = _audit_rows(report, legacy_smoke=True)
                by_name = {item["check"]: item for item in rows}
                extraction = by_name.get("rootfs extraction")
                identity = by_name.get("OpenWrt rootfs identity")
                evidence = report.get("image_artifact") if isinstance(report.get("image_artifact"), dict) else {}
                status = smoke_audit_status(report, exit_code)
                if status == "PASS":
                    status = _smoke_binding_status(report, by_name, report_path, image, scenario["profile"],
                                                   scenario_result["collection"])
                scenario_result["images"].append({
                    "image": image.name, "sha256": evidence.get("sha256"), "size": evidence.get("size"),
                    "audit_report": report_path.relative_to(ROOT).as_posix(), "audit_status": report.get("status"),
                    "extraction_status": (extraction or identity or {}).get("status", "missing"),
                    "duration_ms": audit_duration_ms, "status": status,
                })
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                scenario_result["images"].append({"image": image.name, "sha256": sha256(image),
                                                  "size": image.stat().st_size, "status": "FAIL",
                                                  "reason": str(error)})
        image_statuses = [item["status"] for item in scenario_result["images"]]
        scenario_result["status"] = ("FAIL" if "FAIL" in image_statuses else
                                      "UNVERIFIED" if missing_patterns or "UNVERIFIED" in image_statuses else "PASS")
        results.append(scenario_result)
    statuses = [item["status"] for item in results]
    report = {"schema": 1, "run_id": run_id, "type": "existing-image-smoke",
              "generated_at": datetime.now(timezone.utc).isoformat(), "scenarios": results,
              "duration_ms": round((perf_counter() - started) * 1000),
              "status": "FAIL" if "FAIL" in statuses else
                       "UNVERIFIED" if "UNVERIFIED" in statuses else "PASS"}
    write_json(report_root / "smoke.json", report)
    write_summary(report_root / "summary.md", report)
    return report


def read_run_report(run_id):
    run_root = acceptance_run_dir(run_id)
    path = run_root / "run.json"
    if not path.is_file():
        path = run_root / "smoke.json"
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"acceptance report not found for run {run_id!r}")
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("schema") != 1 or report.get("run_id") != run_id:
        raise ValueError("acceptance report has an invalid schema or run ID")
    return report


def _matrix_run_candidates(scenario):
    root = ROOT / "artifacts" / "acceptance"
    rows = []
    if not root.is_dir():
        return rows
    for path in root.rglob("run.json"):
        if path.is_symlink():
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(report, dict) or report.get("type") != "acceptance-run" or report.get("schema") != 1:
            continue
        scenario_rows = report.get("scenarios")
        if not isinstance(scenario_rows, list):
            continue
        entries = [item for item in scenario_rows
                   if isinstance(item, dict) and item.get("scenario_id") == scenario["id"]]
        if len(entries) == 1:
            rows.append((path, report, entries[0]))
    return rows


def _same_routerfw_identity(before, after):
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    commit = before.get("commit")
    digest = before.get("worktree_digest")
    if (not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit)
            or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        return False
    return all(before.get(key) == after.get(key)
               for key in ("commit", "worktree_digest", "producer", "evaluator"))


def _run_provenance_compromised(report):
    if not isinstance(report, dict):
        return True
    if report.get("reason") == "routerFW build inputs changed during acceptance":
        return True
    end = report.get("routerfw_end")
    if end is not None and not _same_routerfw_identity(report.get("routerfw"), end):
        return True
    return report.get("provenance_finalized") is False and report.get("status") != "IN_PROGRESS"


def _run_provenance_finalized(report):
    return (isinstance(report, dict) and report.get("provenance_finalized") is True
            and report.get("status") not in {"IN_PROGRESS", "BLOCKED", "UNVERIFIED"}
            and _same_routerfw_identity(report.get("routerfw"), report.get("routerfw_end")))


def _current_direct_pass(scenario, qualifying, identity):
    for item in qualifying:
        if (item[0] != "PASS" or not _run_provenance_finalized(item[2])
                or item[6]["actual"].get("profile_revision") != "current"):
            continue
        # Прямой Compose не подтверждает пользовательский путь через BAT/SH.
        if (item[2].get("frontend") not in {"bat", "sh"} or
                item[6]["actual"].get("native_evidence_complete") is not True):
            continue
        rows = [row for row in item[2].get("scenarios", ())
                if isinstance(row, dict) and row.get("scenario_id") == scenario["id"]]
        run_identity = item[2].get("routerfw")
        if (len(rows) != 1 or rows[0].get("reuse_from") is not None
                or not isinstance(run_identity, dict)
                or not _same_routerfw_identity(run_identity, identity)
                or rows[0].get("producer") != run_identity.get("producer")
                or rows[0].get("evaluator") != run_identity.get("evaluator")
                or rows[0].get("producer") != identity.get("producer")
                or rows[0].get("evaluator") != identity.get("evaluator")):
            continue
        if scenario.get("builder") == "sourcebuilder" and item[6]["actual"].get("prebuilt_disabled") is not True:
            continue
        return True
    return False


def _matrix_rechecks(scenario, run_path, run_report):
    root = ROOT / "artifacts" / "acceptance"
    matches = []
    for path in root.rglob("*postcondition-recheck.json"):
        if path.is_symlink():
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (not isinstance(report, dict) or report.get("schema") != 1 or
                report.get("type") != "acceptance-postcondition-recheck" or
                report.get("scenario_id") != scenario["id"] or report.get("status") != "PASS" or
                report.get("rechecked_with_current_evaluator") is not True or report.get("build_exit_code") != 0):
            continue
        derived = report.get("derived_from")
        source = (ROOT / derived).resolve() if isinstance(derived, str) else None
        if (source != run_path.resolve() or source.parent != path.parent.resolve() or
                run_report.get("status") != "FAIL" or run_report.get("run_id") != source.parent.name):
            continue
        matches.append((path, report))
    return matches


def frontend_command(frontend, scenario):
    mode = "src" if scenario["builder"] == "sourcebuilder" else "ib"
    launcher = (["cmd.exe", "/d", "/c", "_Builder.bat"] if frontend == "bat"
                else ["bash", "./_Builder.sh"])
    return [*launcher, "--runtime", "docker", mode, "build", scenario["profile"]] if frontend == "bat" else [
        *launcher, "--runtime=docker", mode, "build", scenario["profile"]]


def frontend_launch_command(frontend, command, project):
    """Pass the acceptance project inside Bash, including WSL interop launches."""
    if frontend != "sh":
        return command
    # Windows-to-WSL environment forwarding varies by launcher. Set this in the
    # shell that executes _Builder.sh so it cannot silently use a shared default
    # Compose project when WSLENV is absent or filtered.
    # Keep the caller's Bash selection. The nested invocation uses the Bash
    # that actually started, so neither a WSL alias nor PATH can switch shells.
    arguments = " ".join(shlex.quote(part) for part in command[1:])
    return [command[0], "-c",
            f'export ROUTERFW_ACCEPTANCE_PROJECT={shlex.quote(project)}; exec "$BASH" {arguments}']


def _matrix_reference_audits(scenario, run_report):
    if _run_provenance_compromised(run_report):
        return {}, ["reference evidence is unavailable because its acceptance run has compromised provenance"]
    required = {item["scenario"] for item in scenario.get("postconditions", [])
                if item.get("type") == "kernel_abi_differs_from"}
    evidence = run_report.get("reference_evidence", [])
    evidence = evidence if isinstance(evidence, list) else []
    references = {}
    errors = []
    for scenario_id in required:
        if run_report.get("frontend") in {"sh", "bat"} and scenario_id == "R01":
            baseline = next((item for item in load_scenarios()["scenarios"] if item["id"] == scenario_id), None)
            rows = [item for item in run_report.get("scenarios", [])
                    if isinstance(item, dict) and item.get("scenario_id") == scenario_id
                    and item.get("status") == "PASS" and item.get("frontend") == run_report["frontend"]]
            if baseline is not None and len(rows) == 1:
                try:
                    run_path = acceptance_run_dir(run_report["run_id"]) / "run.json"
                    problems, images = _matrix_validate_run(baseline, run_path, run_report, rows[0])
                    if problems or not images:
                        raise ValueError("same-run baseline failed verification")
                    references[scenario_id] = [
                        json.loads((ROOT / image["audit_report"]).read_text(encoding="utf-8"))
                        for image in images
                    ]
                    continue
                except (OSError, ValueError, TypeError, KeyError) as error:
                    errors.append(f"invalid same-run baseline for {scenario_id}: {error}")
                    continue
        rows = [item for item in evidence if isinstance(item, dict)
                and item.get("scenario_id") == scenario_id]
        if len(rows) != 1 or not isinstance(rows[0].get("report"), str):
            errors.append(f"verified reference evidence is missing or ambiguous for {scenario_id}")
            continue
        relative_path = Path(rows[0]["report"].replace("\\", "/"))
        if relative_path.is_absolute() or ".." in relative_path.parts:
            errors.append(f"reference report path is unsafe for {scenario_id}")
            continue
        try:
            loaded = load_reference_report(ROOT / relative_path, scenario_id)
            if loaded["image_sha256"] != rows[0].get("image_sha256"):
                raise ValueError("reference image hashes do not match run evidence")
            if run_report.get("frontend") in {"sh", "bat"} and loaded.get("frontend") != run_report["frontend"]:
                raise ValueError("reference frontend does not match the current run")
            references[scenario_id] = loaded["reports"]
        except (OSError, ValueError, TypeError, KeyError) as error:
            errors.append(f"verified reference report is invalid for {scenario_id}: {error}")
    return references, errors


def _matrix_postcondition_errors(scenario, evidence, audit, tree, snapshot, run_root,
                                run_report, recheck=False):
    references, errors = _matrix_reference_audits(scenario, run_report)
    try:
        expected = evaluate_postconditions(scenario, audit, tree, snapshot,
                                           run_root / ".matrix-no-custom-inputs", references)
    except (KeyError, TypeError, ValueError):
        return errors + ["scenario postconditions could not be evaluated from saved evidence"]
    supplied = evidence.get("postconditions") if isinstance(evidence, dict) else None
    if not isinstance(supplied, list) or len(supplied) != len(expected):
        return errors + ["saved postcondition results do not cover the complete scenario contract"]
    for actual, computed in zip(supplied, expected):
        if (not isinstance(actual, dict) or actual.get("type") != computed["type"] or
                actual.get("status") != computed["status"] or
                computed["status"] != "PASS"):
            errors.append(f"saved postcondition is missing or does not match current evidence: {computed['type']}")
    return errors


def _matrix_effective_profile(scenario, entry, run_root, historical_hash=None):
    errors = []
    expected = historical_hash or effective_profile_sha256(scenario)
    evidence = ("historical effective profile SHA256 pinned in scenario manifest" if historical_hash
                else "reconstructed from pinned profile and scenario transforms")
    relative_path = entry.get("effective_profile")
    declared_hash = entry.get("effective_profile_sha256")
    if relative_path is not None or declared_hash is not None:
        profile_path = Path(relative_path.replace("\\", "/")) if isinstance(relative_path, str) else None
        candidate = ROOT / profile_path if profile_path else None
        resolved = candidate.resolve() if candidate else None
        if (resolved is None or profile_path.is_absolute() or ".." in profile_path.parts or
                candidate.is_symlink() or not resolved.is_relative_to(run_root.resolve()) or
                not resolved.is_file() or declared_hash != expected or sha256(resolved) != expected):
            errors.append("saved effective staged profile is missing or differs from pinned scenario inputs")
        else:
            evidence = relative(resolved)
    return expected, evidence, errors


def _matrix_output_collection_path(run_root, entry, scenario_id, frontend):
    """Resolve an explicit output link or recover one unambiguous retained SH collection."""
    output = entry.get("output_collection") if isinstance(entry, dict) else None
    if isinstance(output, str) and output:
        return ROOT / output
    if frontend != "sh":
        return None
    output_root = Path(run_root) / "outputs" / scenario_id
    collections = sorted(path for path in output_root.iterdir()
                         if path.is_dir() and not path.is_symlink()) if output_root.is_dir() else []
    return collections[0] if len(collections) == 1 else None


def _matrix_reuse_evidence(scenario, owner, collection, entry):
    scenario_id = scenario["id"]
    path = owner / "run.json"
    expected_hashes = saved_image_hashes(entry)
    original_log = owner / f"{scenario_id}-build.log"
    if original_log.is_symlink() or sha256(original_log) != entry.get("build_log_sha256"):
        raise ValueError("original SH build log does not match the reused log")
    if path.is_symlink():
        raise ValueError("original SH run report is a symlink")
    if path.is_file():
        original = json.loads(path.read_text(encoding="utf-8"))
        if _run_provenance_compromised(original):
            raise ValueError("original SH run has compromised routerFW provenance")
        rows = original.get("scenarios") if isinstance(original, dict) else None
        if (not isinstance(rows, list) or original.get("schema") != 1 or
                original.get("type") != "acceptance-run" or original.get("frontend") != "sh" or
                original.get("run_id") != owner.name):
            raise ValueError("invalid original SH run report")
        matches = [row for row in rows if isinstance(row, dict) and row.get("scenario_id") == scenario_id]
        if len(matches) != 1:
            raise ValueError("original SH run has no unique scenario evidence")
        row = matches[0]
        original_collection = _matrix_output_collection_path(owner, row, scenario_id, "sh")
        if (row.get("frontend") != "sh" or row.get("reuse_from") is not None or
                row.get("build_command") != frontend_command("sh", scenario) or
                row.get("build_exit_code") != 0 or row.get("build_log_sha256") != entry.get("build_log_sha256") or
                original_collection is None or original_collection.is_symlink() or
                original_collection.resolve() != collection):
            raise ValueError("original SH scenario command, collection or log does not match")
        if saved_image_hashes(row) != expected_hashes:
            raise ValueError("reused SH image names or SHA256 differ from the original run")
        return None

    # These pre-checkpoint scenarios retained original failing audits with image
    # identities. Preserve the failures and accept only a separately successful audit.
    if scenario_id not in {"R01", "R03"}:
        raise ValueError("original SH run report is missing")
    staging_collection = (f"tmp/acceptance/{owner.name}/{scenario_id}/stage/firmware_output/"
                          f"{scenario['builder']}/{scenario['profile']}/{collection.name}")
    audit_dir = owner / "firmware_audit"
    if audit_dir.resolve() != audit_dir:
        raise ValueError("original SH audit directory is redirected")
    historical = {}
    for candidate in sorted(audit_dir.glob("*.json")):
        if candidate.is_symlink() or candidate.name.endswith(".rootfs-tree.json"):
            continue
        try:
            audit = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        artifact = audit.get("image_artifact") if isinstance(audit, dict) else None
        if (not isinstance(artifact, dict) or artifact.get("collection") != staging_collection or
                audit.get("status") != "fail" or audit.get("profile_id") != scenario["profile"]):
            continue
        name, digest = artifact.get("name"), artifact.get("sha256")
        if (not isinstance(name, str) or name in historical or name != audit.get("image") or
                not isinstance(digest, str)):
            raise ValueError("ambiguous original SH audit image evidence")
        historical[name] = digest
    if historical != expected_hashes:
        raise ValueError("original SH audits do not bind the reused image set and SHA256")
    return audit_dir


def _prebuilt_configuration_evidence(request, profile_path, snapshot, build_config):
    try:
        profile = profile_values(profile_path)
        saved = request if isinstance(request, dict) else {}
        mode = saved.get(PREBUILT_MODE_ENV, profile.get("SRC_PREBUILT", "off"))
        config = profile_values(build_config)
        build_config_bound = snapshot.get("build_config_sha256") == sha256(build_config)
        return {
            "prebuilt_disabled": (mode == "off" and snapshot.get("acceleration") is None
                                  and build_config_bound),
            "build_config_bound": build_config_bound,
            "compiler_configuration": {
                "external_gcc": config.get("CONFIG_EXTERNAL_TOOLCHAIN") == "y",
                "prebuilt_llvm": (config.get("CONFIG_USE_LLVM_PREBUILT") == "y" or
                                  config.get("CONFIG_BPF_TOOLCHAIN_PREBUILT") == "y"),
                "host_llvm": config.get("CONFIG_BPF_TOOLCHAIN_HOST") == "y",
                "source_llvm_selected": config.get("CONFIG_BPF_TOOLCHAIN_BUILD_LLVM") == "y",
            },
        }
    except (OSError, ValueError, TypeError, AttributeError):
        return {"prebuilt_disabled": False, "build_config_bound": False,
                "compiler_configuration": None}


def _required_validation_names(builder):
    common = {"SHA256 manifest", "profiles.json images", "package manifest", "current profile packages",
              "snapshot profile", "current profile", "current custom_files", "build config snapshot",
              "current profile build options"}
    if builder == "sourcebuilder":
        return common | {"current custom_patches", "current src_packages", "full Source Builder config snapshot"}
    return common | {"current custom_packages"}


def _has_unique_checks(rows, key, required):
    names = [row.get(key) for row in rows]
    return (all(isinstance(name, str) and name for name in names)
            and len(names) == len(set(names)) and required.issubset(names))


def _required_preflight_names(scenario):
    required = {"profile contract", "source ref", "free disk", "Docker memory", "expected package manager"}
    if scenario["builder"] == "imagebuilder":
        required.add("Image Builder input")
    if scenario["id"] in {"R03", "R04"}:
        required.add("locked package inputs")
    if scenario["id"] == "R04":
        required.add("external package feed")
    return required


def _native_matrix_evidence(scenario, frontend, run_id, entry, preflight, validation):
    """Distinguish incomplete historical evidence from contradictory native records."""
    command = frontend_command(frontend, scenario)
    project = f"routerfw-accept-{hashlib.sha256(run_id.encode()).hexdigest()[:12]}-{scenario['id'].lower()}"
    launch = frontend_launch_command(frontend, command, project)
    # Старые SH-отчёты запускали вложенный bash по имени, а не через "$BASH".
    old_sh = ["bash", "-c", f"export ROUTERFW_ACCEPTANCE_PROJECT={project}; exec {shlex.join(command)}"]
    if ("launch_command" in entry and entry["launch_command"] != launch and
            not (frontend == "sh" and entry["launch_command"] == old_sh)):
        raise ValueError("launch command does not match the native builder and acceptance project")
    if (preflight.get("status", "READY") != "READY" or preflight.get("blockers") or preflight.get("failures")
            or preflight.get("scenario_id", scenario["id"]) != scenario["id"]
            or preflight.get("schema", 1) != 1
            or not isinstance(preflight.get("checks"), list)
            or any(not isinstance(row, dict) or row.get("status") != "pass" for row in preflight["checks"])):
        raise ValueError("saved preflight contradicts a successful native run")
    checks = validation.get("checks")
    if (entry.get("validation_failures") or validation.get("schema", 1) != 1 or
            ("checks" in validation and (not isinstance(checks, list) or not checks or any(
                not isinstance(row, dict) or row.get("pass") is not True for row in checks)))):
        raise ValueError("strict validation checks contradict the saved PASS status")
    # Неполные старые отчёты остаются историческими, но не закрывают текущую приёмку.
    return (entry.get("launch_command") == launch and prior_preflight_is_bound(scenario, preflight)
            and _has_unique_checks(preflight["checks"], "check", _required_preflight_names(scenario))
            and validation.get("schema") == 1 and bool(checks)
            and _has_unique_checks(checks, "name", _required_validation_names(scenario["builder"])))


def _matrix_image_paths(scenario, collection, entry):
    # Одна маска может покрывать одновременно ext4 и squashfs. Нужен каждый образ ровно один раз.
    files = select_scenario_images(scenario, collection)
    by_name = {path.name: path for path in files}
    if len(files) != len(by_name) or saved_image_hashes(entry).keys() != by_name.keys():
        raise ValueError("reported image set differs from retained scenario images")
    return by_name


def _check_audit_verdict(scenario_id, audit):
    # Исключение R10 касается только module vermagic, не прочих ошибок прошивки.
    for row in _audit_rows(audit):
        if (scenario_id == "R10" and row["check"] == "module vermagic"
                and row["status"] == "unverified"):
            continue
        if row["status"] not in ("pass", "warning"):
            raise ValueError(f"firmware audit verdict contradicts check: {row['check']}")


def _matrix_validate_run(scenario, run_path, run_report, entry, recheck=None, *, verified=None):
    failures = []
    run_root = run_path.parent
    scenario_id = scenario["id"]
    if _run_provenance_compromised(run_report):
        failures.append("acceptance run has compromised routerFW provenance")
    if run_report.get("run_id") != run_root.name or entry.get("build_exit_code") != 0:
        failures.append("run identity or successful build exit code is missing")
    preflight = entry.get("preflight")
    preflight = preflight if isinstance(preflight, dict) else {}
    preflight_source = preflight.get("resolved_source")
    if not external_feed_preflight_matches(scenario, preflight):
        failures.append("saved preflight does not bind the external feed and package pins")
    preflight_source = preflight_source if isinstance(preflight_source, dict) else {}
    source = scenario["source"]
    if any(preflight_source.get(key) != source.get(key) for key in ("repository", "ref", "commit")) or \
            preflight_source.get("matches_pin") is not True:
        failures.append("preflight source repository/ref/commit does not match scenario pin")
    frontend = run_report.get("frontend", "compose")
    log_text = ""
    native = frontend in {"sh", "bat"}
    if native or scenario.get("external_feed_lock"):
        if native and (entry.get("frontend") != frontend or
                       entry.get("build_command") != frontend_command(frontend, scenario)):
            failures.append("saved command does not match the expected builder CLI")
        build_log_rel = entry.get("build_log")
        build_log_relative = Path(build_log_rel.replace("\\", "/")) if isinstance(build_log_rel, str) else None
        build_log_candidate = ROOT / build_log_relative if build_log_relative else None
        build_log = build_log_candidate.resolve() if build_log_candidate else None
        if (build_log is None or build_log_relative.is_absolute() or ".." in build_log_relative.parts or
                build_log_candidate.is_symlink() or not build_log.is_relative_to(run_root.resolve()) or
                not build_log.is_file() or sha256(build_log) != entry.get("build_log_sha256")):
            failures.append("saved build log is missing or its SHA256 differs")
        else:
            log_text = build_log.read_text(encoding="utf-8", errors="replace")
    if native:
        origin = entry.get("reuse_from") or run_root.name
        run_hash = hashlib.sha256(origin.encode()).hexdigest()[:12] if isinstance(origin, str) else ""
        project = f"routerfw-accept-{run_hash}-{scenario_id.lower()}"
        source_pin = (scenario["source"]["commit"] if scenario["builder"] == "sourcebuilder" else
                      (scenario.get("imagebuilder_lock") or {}).get("sha256"))
        if ("[INIT]" not in log_text or project not in log_text or
                "exited with code 0" not in log_text or not isinstance(source_pin, str) or
                (scenario["builder"] == "sourcebuilder" and source_pin.lower() not in log_text.lower())):
            failures.append("saved log does not prove the successful isolated builder and pinned source")
    if scenario.get("external_feed_lock") and not locked_feed_log_matches(scenario, log_text):
        failures.append("saved build log does not prove use of the locked external APK inputs")
    preflight_checks = preflight.get("checks")
    profile_check = next((item for item in (preflight_checks if isinstance(preflight_checks, list) else [])
                          if isinstance(item, dict) and item.get("check") == "profile contract" and
                          item.get("status") == "pass"), {})
    profile_detail = profile_check.get("detail", {})
    profile_pin = scenario.get("profile_sha256") or (scenario.get("profile_fixture") or {}).get("sha256")
    observed_pin = profile_detail.get("sha256") if isinstance(profile_detail, dict) else None
    historical_hash = None
    if (isinstance(observed_pin, str) and observed_pin == profile_detail.get("pinned_sha256")
            and observed_pin != profile_pin):
        historical_hash = scenario.get("historical_profile_evidence", {}).get(observed_pin)
    if (not isinstance(observed_pin, str) or profile_detail.get("pinned_sha256") != observed_pin or
            (observed_pin != profile_pin and historical_hash is None)):
        failures.append("preflight profile hash does not match scenario pin")
    output_owner = run_root
    reuse_from = entry.get("reuse_from")
    if reuse_from is not None:
        if (run_report.get("frontend") != "sh" or entry.get("frontend") != "sh" or
                not isinstance(reuse_from, str) or
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", reuse_from)):
            failures.append("reused output is not bound to a safe prior SH run")
            return failures, []
    try:
        if reuse_from is not None:
            output_owner = acceptance_run_dir(reuse_from)
        if entry.get("output_collection") is not None:
            output = entry["output_collection"]
            if not isinstance(output, str) or not output:
                raise ValueError("invalid collection path")
            output_relative = Path(output.replace("\\", "/"))
            if output_relative.anchor or ".." in output_relative.parts:
                raise ValueError("collection path must be relative to the repository")
        collection_candidate = _matrix_output_collection_path(run_root, entry, scenario_id, frontend)
        expected_output_root = output_owner.resolve() / "outputs" / scenario_id
        collection = collection_candidate.resolve() if collection_candidate else None
        if (collection is None or collection_candidate.is_symlink() or
                not expected_output_root.is_relative_to(ROOT.resolve()) or
                not collection.is_relative_to(expected_output_root) or
                not collection.is_dir()):
            raise ValueError("retained output collection is missing or outside this scenario run")
        historical_recheck = (_matrix_reuse_evidence(scenario, output_owner, collection, entry)
                              if reuse_from is not None else None)
    except (OSError, ValueError, RuntimeError) as error:
        failures.append(f"invalid retained output collection: {error}")
        return failures, []
    try:
        snapshot_path = collection / "routerfw-build-snapshot.json"
        config_path = collection / "config.buildinfo"
        if snapshot_path.is_symlink() or config_path.is_symlink():
            raise ValueError("snapshot/config symlink is not accepted as evidence")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or snapshot.get("schema") != 1:
            raise ValueError("build snapshot must be a schema 1 JSON object")
        if (snapshot.get("profile_id") != scenario["profile"] or
                snapshot.get("target_profile") != scenario["target"]["profile"] or
                snapshot.get("mode") != scenario["builder"] or
                not re.fullmatch(r"[0-9a-f]{64}", str(snapshot.get("profile_sha256", "")))):
            failures.append("build snapshot profile, target profile, or builder mode mismatch")
        if (frontend in {"sh", "bat"} and scenario["builder"] == "imagebuilder" and
                not prior_build_source_is_bound(scenario, log_text, snapshot)):
            failures.append("saved log/snapshot does not bind the pinned Image Builder archive")
        effective_profile_hash, profile_evidence, profile_errors = _matrix_effective_profile(
            scenario, entry, run_root, historical_hash)
        failures.extend(profile_errors)
        if scenario["builder"] == "sourcebuilder" and "prebuilt_request" in entry and not profile_errors:
            if entry.get("effective_profile") is None:
                raise ValueError("prebuilt request requires saved effective profile evidence")
            if verify_prebuilt_request(entry["prebuilt_request"], ROOT / profile_evidence,
                                       snapshot, collection / "build.config") == "UNVERIFIED":
                raise ValueError("saved run lacks verified consumption of prepared components")
        if snapshot.get("profile_sha256") != effective_profile_hash:
            failures.append("build snapshot SHA256 does not match the effective staged profile")
        actual_source = preflight_source
        if scenario["builder"] == "sourcebuilder":
            actual_source = snapshot.get("source")
            if not isinstance(actual_source, dict) or any(
                    actual_source.get(key) != source.get(key) or actual_source.get(key) != preflight_source.get(key)
                    for key in ("repository", "ref", "commit")):
                failures.append("build snapshot source repository/ref/commit does not match scenario pin and preflight")
        config_hash_bound = snapshot.get("config_sha256") == sha256(config_path)
        if "config_sha256" in snapshot and not config_hash_bound:
            failures.append("saved config.buildinfo does not match the snapshot SHA256")
        config = config_path.read_text(encoding="utf-8", errors="replace")
        target_prefix = f"CONFIG_TARGET_{scenario['target']['target']}"
        subtarget_line = f"{target_prefix}_{scenario['target']['subtarget']}=y"
        device_line = (f"{subtarget_line[:-2]}_DEVICE_{scenario['target']['profile']}=y")
        lines = config.splitlines()
        package_abi = next((line.split("=", 1)[1].strip('"') for line in lines
                            if line.startswith("CONFIG_TARGET_ARCH_PACKAGES=")), None)
        multi_profile = "CONFIG_TARGET_ALL_PROFILES=y" in lines or "CONFIG_TARGET_MULTI_PROFILE=y" in lines
        if (f"{target_prefix}=y" not in lines or subtarget_line not in lines or
                (not multi_profile and device_line not in lines) or
                (package_abi is not None and package_abi != scenario["target"]["abi"])):
            failures.append("config.buildinfo target/subtarget/device/ABI does not match scenario")
    except (OSError, ValueError, TypeError) as error:
        failures.append(f"build snapshot or config.buildinfo is missing or invalid: {error}")
        return failures, []
    native_evidence_complete = None
    validation_path = run_root / f"{scenario_id}-validation.json"
    try:
        if validation_path.is_symlink():
            raise ValueError("validation report symlink is not accepted")
        validation = json.loads(validation_path.read_text(encoding="utf-8"))
        if validation.get("scenario_id") != scenario_id or validation.get("status") != "PASS":
            failures.append("saved strict build validation did not PASS for this scenario")
        elif native:
            native_evidence_complete = _native_matrix_evidence(
                scenario, frontend, run_root.name, entry, preflight, validation) and config_hash_bound
    except (OSError, ValueError, AttributeError) as error:
        failures.append(f"saved strict build validation or native evidence is invalid: {error}")

    reported_images = entry.get("images")
    images = []
    if not isinstance(reported_images, list) or not reported_images:
        failures.append("run has no image evidence")
        return failures, images
    recheck_images = recheck.get("images", []) if recheck else None
    try:
        by_name = _matrix_image_paths(scenario, collection, entry)
    except (OSError, ValueError) as error:
        return failures + [f"invalid retained image set: {error}"], []
    for image in reported_images:
        name, digest = image["image"], image["sha256"]
        recheck_image = None
        if recheck_images is not None:
            tied = [item for item in recheck_images if isinstance(item, dict) and item.get("sha256") == digest]
            if (len(tied) != 1 or tied[0].get("status") != "PASS" or
                    tied[0].get("audit_report") != image.get("audit_report")):
                failures.append(f"recheck does not bind the same passing image/audit: {name}")
                continue
            recheck_image = tied[0]
        if not recheck and image.get("status") != ("UNVERIFIED" if scenario_id == "R10" else "PASS"):
            failures.append(f"saved run image status is not acceptable for {scenario_id}: {name}")
        try:
            if sha256(by_name[name]) != digest:
                failures.append(f"image SHA256 mismatch: {name}")
                continue
        except OSError as error:
            failures.append(f"retained image unreadable: {name}: {error}")
            continue
        audit_rel = image.get("audit_report")
        audit_relative = Path(audit_rel.replace("\\", "/")) if isinstance(audit_rel, str) else None
        audit_candidate = ROOT / audit_relative if audit_relative else None
        audit_path = audit_candidate.resolve() if audit_candidate else None
        if (audit_path is None or audit_relative.is_absolute() or ".." in audit_relative.parts or
                audit_candidate.is_symlink() or not audit_path.is_relative_to(run_root.resolve()) or
                not audit_path.is_file()):
            failures.append(f"audit report missing or outside source run: {name}")
            continue
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            artifact = audit.get("image_artifact", {})
            expected_audit_status = "partial" if scenario_id == "R10" else "pass"
            expected_collection = (f"tmp/acceptance/{run_root.name}/{scenario_id}/stage/firmware_output/"
                                   f"{scenario['builder']}/{scenario['profile']}/{collection.name}")
            if reuse_from is not None:
                expected_collection = relative(collection)
            if (audit.get("profile_id") != scenario["profile"] or audit.get("status") != expected_audit_status or
                    artifact.get("sha256") != digest or artifact.get("name") != name or
                    str(artifact.get("collection", "")).replace("\\", "/") != expected_collection):
                failures.append(f"audit identity/profile/status/SHA256 mismatch: {name}")
                continue
            if audit.get("mode") not in (None, scenario["builder"]):
                raise ValueError("firmware audit builder mode differs from the saved scenario")
            _check_audit_verdict(scenario_id, audit)
            if native:
                evidence_checks = _required_validation_names(scenario["builder"]) | {
                    "OpenWrt rootfs identity", "custom files", "hooks", "installed packages",
                    "module vermagic", "selected firmware image", "rootfs tree", "runtime ELF dependencies",
                }
                native_evidence_complete = bool(native_evidence_complete and audit.get("mode") == scenario["builder"]
                                                and _has_unique_checks(audit.get("results", []), "check",
                                                                       evidence_checks))
            tree_rel = image.get("rootfs_tree")
            tree_relative = Path(tree_rel.replace("\\", "/")) if isinstance(tree_rel, str) else None
            tree_candidate = ROOT / tree_relative if tree_relative else None
            tree_path = tree_candidate.resolve() if tree_candidate else None
            if (tree_path is None or tree_relative.is_absolute() or ".." in tree_relative.parts or
                    tree_candidate.is_symlink() or not tree_path.is_relative_to(run_root.resolve()) or
                    not tree_path.is_file()):
                failures.append(f"rootfs tree report missing or outside source run: {name}")
                continue
            tree = json.loads(tree_path.read_text(encoding="utf-8"))
            validate_inventory(tree, audit.get("rootfs_tree_sha256"))
            if scenario_id == "R10":
                vermagic = [item for item in audit.get("results", []) if isinstance(item, dict) and
                            item.get("check") == "module vermagic"]
                if len(vermagic) != 1 or vermagic[0].get("status") != "unverified":
                    raise ValueError("legacy module vermagic must be explicitly unverified")
            failures.extend(_matrix_postcondition_errors(scenario, recheck_image or image, audit, tree,
                                                         snapshot, run_root, run_report,
                                                         recheck=recheck_image is not None))
            for condition in scenario.get("postconditions", []):
                kind = condition["type"]
                if kind in {"rootfs_file", "patch_marker"}:
                    found = any(item.get("path") == condition["path"] and item.get("type") == "file" and
                                (not condition.get("sha256") or item.get("sha256") == condition["sha256"])
                                for item in tree.get("entries", []) if isinstance(item, dict))
                    if not found:
                        failures.append(f"expected rootfs file absent or mismatched: {condition['path']}")
                elif kind == "installed_package":
                    found = any(item.get("name") == condition["name"] and
                                (not condition.get("version") or item.get("version") == condition["version"])
                                for item in audit.get("installed_software", []) if isinstance(item, dict))
                    if not found:
                        failures.append(f"expected installed package absent or mismatched: {condition['name']}")
                elif kind == "audit_check":
                    found = any(item.get("check") == condition["name"] and item.get("status") == "pass"
                                for item in audit.get("results", []) if isinstance(item, dict))
                    if not found and not (scenario_id == "R10" and condition["name"] == "module vermagic"):
                        failures.append(f"required audit check did not PASS: {condition['name']}")
            images.append({"image": name, "sha256": digest,
                           "effective_profile_sha256": effective_profile_hash,
                           "effective_profile_evidence": profile_evidence,
                           "audit_report": relative(audit_path),
                           "rootfs_tree": relative(tree_path), "status": image.get("status")})
        except (OSError, ValueError, TypeError, AttributeError) as error:
            failures.append(f"audit/rootfs evidence is invalid: {name}: {error}")
    if recheck and (recheck.get("historical_run_status") not in (None, "FAIL") or
                    recheck.get("build_exit_code") != 0):
        failures.append("recheck does not preserve a failed primary run and successful build exit")
    if verified is not None and not failures:
        actual_producer = entry.get("producer")
        if reuse_from is not None:
            try:
                original = json.loads((output_owner / "run.json").read_text(encoding="utf-8"))
                original_rows = [row for row in original["scenarios"] if row.get("scenario_id") == scenario_id]
                actual_producer = original_rows[0].get("producer") if len(original_rows) == 1 else None
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                actual_producer = None
        prebuilt_evidence = _prebuilt_configuration_evidence(
            entry.get("prebuilt_request"), ROOT / profile_evidence, snapshot, collection / "build.config")
        verified.update(collection=collection, historical_recheck=historical_recheck, actual={
            "profile_id": snapshot["profile_id"], "target_profile": snapshot["target_profile"],
            "builder": snapshot["mode"], "source": actual_source,
            "profile_revision": "historical" if historical_hash else "current",
            "base_profile_sha256": observed_pin,
            "native_evidence_complete": native_evidence_complete,
            "prebuilt_disabled": prebuilt_evidence["prebuilt_disabled"],
            "build_config_bound": prebuilt_evidence["build_config_bound"],
            "compiler_configuration": prebuilt_evidence["compiler_configuration"],
            "producer": actual_producer,
            "evaluator": entry.get("evaluator"),
            "image_sha256": [item["sha256"] for item in images],
        })
    return failures, images


def _r10_upstream_recheck(images, collection=None):
    evidence = ROOT / "tests/acceptance/fixtures/r10-upstream-abi-evidence.json"
    # This reviewed comparison applies only to the exact historical images and trees.
    pinned = "f7c88ca98a5f0f3b6e184ee1c40106e7ff0becb21793e1ce8dd17a67516ae05e"
    try:
        if sha256(evidence) != pinned:
            return None
        reference = json.loads(evidence.read_text(encoding="utf-8"))["images"]
        expected = {(item["image"], item["image_sha256"], item["rootfs_tree_file_sha256"])
                    for item in reference}
        actual = {(item["image"], item["sha256"], sha256(ROOT / item["rootfs_tree"]))
                  for item in images}
        if len(images) == len(expected) and actual == expected:
            return evidence
        if collection is None or len(images) != len(reference):
            return None
        # A fresh image may contain different userspace bytes. Require the exact
        # verified embedded kernel and complete set of upstream module payloads.
        by_name = {item["image"]: item for item in reference}
        if {item["image"] for item in images} != set(by_name):
            return None
        for item in images:
            baseline = by_name[item["image"]]
            image = collection / item["image"]
            if sha256(image) != item["sha256"]:
                return None
            with image.open("rb") as stream:
                header = stream.read(512)
                if len(header) != 512:
                    return None
                offset, size = struct.unpack_from(">II", header, 128)
                if offset != 512 or not 0 < size <= image.stat().st_size - offset:
                    return None
                compressed = stream.read(size)
            decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
            length = baseline["kernel_length"]
            kernel = decoder.decompress(compressed, max_length=length + 1)
            if (not decoder.eof or decoder.unused_data or len(kernel) != length or
                    hashlib.sha256(kernel).hexdigest() != baseline["embedded_kernel_sha256"]):
                return None
            tree = json.loads((ROOT / item["rootfs_tree"]).read_text(encoding="utf-8"))
            entries = tree["entries"]
            validate_inventory(tree, tree.get("rootfs_tree_sha256"))
            modules = sorted((row["path"], row.get("sha256")) for row in entries
                             if row["path"].startswith("lib/modules/") and
                             re.search(r"\.ko(?:\.(?:gz|zst|xz))?$", row["path"]))
            known = sorted((row["path"], row["sha256"]) for row in baseline["modules"])
            if modules != known:
                return None
        return evidence
    except (OSError, ValueError, KeyError, TypeError, AttributeError, lzma.LZMAError):
        return None


def finalize_matrix(frontend="compose"):
    scenarios = load_scenarios()["scenarios"]
    rows = []
    current_source_missing = []
    current_imagebuilder_missing = []
    identity = routerfw_build_provenance()
    for scenario in scenarios:
        scenario_id = scenario["id"]
        qualifying, rejected = [], []
        for run_path, run, entry in _matrix_run_candidates(scenario):
            if run.get("frontend", "compose") != frontend:
                continue
            if _run_provenance_compromised(run):
                rejected.append((run.get("generated_at", ""),
                                 "run excluded because routerFW provenance changed or was not finalized"))
                continue
            if frontend in {"sh", "bat"}:
                if (entry.get("frontend") != frontend or
                        entry.get("build_command") != frontend_command(frontend, scenario)):
                    rejected.append((run.get("generated_at", ""), "missing builder CLI execution evidence"))
                    continue
            if frontend == "compose" and scenario_id in {"R01", "R05"} and entry.get("status") != "PASS":
                rechecks = _matrix_rechecks(scenario, run_path, run)
                for recheck_path, recheck in rechecks:
                    verified = {}
                    errors, images = _matrix_validate_run(scenario, run_path, run, entry, recheck,
                                                         verified=verified)
                    if not errors:
                        qualifying.append(("VERIFIED_RECHECK", run_path, run, recheck_path, recheck, images, verified))
                    else:
                        rejected.append((run.get("generated_at", ""), "; ".join(errors)))
            elif (scenario_id == "R10" and entry.get("status") == "UNVERIFIED"
                  and (frontend != "compose" or run.get("status") == "UNVERIFIED")):
                verified = {}
                errors, images = _matrix_validate_run(scenario, run_path, run, entry, verified=verified)
                if not errors:
                    evidence = _r10_upstream_recheck(images, verified["collection"])
                    status = "VERIFIED_RECHECK" if evidence else "UNVERIFIED"
                    qualifying.append((status, run_path, run, evidence, None, images, verified))
                else:
                    rejected.append((run.get("generated_at", ""), "; ".join(errors)))
            elif (frontend != "compose" or run.get("status") == "PASS") and entry.get("status") == "PASS":
                verified = {}
                errors, images = _matrix_validate_run(scenario, run_path, run, entry, verified=verified)
                if not errors:
                    historical = verified["historical_recheck"]
                    status = "VERIFIED_RECHECK" if historical else "PASS"
                    qualifying.append((status, run_path, run, historical, None, images, verified))
                else:
                    rejected.append((run.get("generated_at", ""), "; ".join(errors)))
        latest = max(qualifying, key=lambda item: (
            item[2].get("generated_at", ""), item[1].as_posix()), default=None)
        if not _current_direct_pass(scenario, qualifying, identity):
            if scenario["builder"] == "sourcebuilder":
                current_source_missing.append(scenario_id)
            else:
                current_imagebuilder_missing.append(scenario_id)
        if qualifying:
            selected = sorted(qualifying, key=lambda item: (
                item[0] != "UNVERIFIED", item[6]["actual"].get("profile_revision") != "historical",
                item[2].get("generated_at", ""), item[1].as_posix()))[-1]
            status, reason = selected[0], None
        else:
            selected, status = None, "UNVERIFIED"
            reason = max(rejected, default=("", "no saved report is fully bound to scenario and image bytes"))[1]
        actual = None
        if selected:
            actual = selected[6]["actual"]
            if scenario_id == "R10":
                reason = ("official kernel and 45 upstream module payloads matched for each image"
                          if status == "VERIFIED_RECHECK" else
                          "legacy ABI evidence is missing or does not bind to these images")
            elif selected[6]["historical_recheck"]:
                reason = "original failing audits bind the image hashes to a successful strict recheck"
            elif selected[0] == "VERIFIED_RECHECK":
                reason = "primary run remains FAIL; saved image bytes passed the current strict recheck"
        rows.append({"scenario_id": scenario_id, "expected": {
                        "profile": scenario["profile"], "target": scenario["target"],
                        "builder": scenario["builder"], "source": scenario["source"]},
                     "status": status, "primary_status": (
                         "FAIL" if selected[6]["historical_recheck"] else selected[2].get("status")) if selected else None,
                     "source_run": relative(selected[1]) if selected else None,
                     "latest_eligible_run": ({"path": relative(latest[1]), "status": latest[0]}
                                             if latest else None),
                     "recheck": relative(selected[3]) if selected and selected[3] else None,
                     "evidence_source": relative(selected[3] or selected[1]) if selected else None,
                     "actual": actual, "images": selected[5] if selected else [], "reason": reason})
    statuses = Counter(item["status"] for item in rows)
    source_ids = [item["id"] for item in scenarios if item["builder"] == "sourcebuilder"]
    imagebuilder_ids = [item["id"] for item in scenarios if item["builder"] == "imagebuilder"]

    def gate_status(expected, missing):
        if not expected:
            return "NOT_APPLICABLE"
        return "PASS" if not missing else "UNVERIFIED" if len(missing) == len(expected) else "PARTIAL"

    legacy_recheck = frontend in {"bat", "sh"} and any(
        item["scenario_id"] == "R10" and item["status"] == "VERIFIED_RECHECK"
        and (item["actual"] or {}).get("profile_revision") == "historical" for item in rows)
    waived_imagebuilder_missing = [scenario_id for scenario_id in current_imagebuilder_missing
                                   if not (scenario_id == "R10" and legacy_recheck)]
    current_imagebuilder_status = (
        "PASS_WITH_LEGACY_WAIVER" if not waived_imagebuilder_missing and legacy_recheck else
        gate_status(imagebuilder_ids, waived_imagebuilder_missing))
    current_representative_missing = list(current_source_missing)
    current_representative_missing.extend(waived_imagebuilder_missing)
    current_representative_status = (
        "PARTIAL/WAIVER_REQUIRED" if current_representative_missing else
        "PASS_WITH_LEGACY_WAIVER" if legacy_recheck else "PASS")
    modern = [item for item in rows if item["scenario_id"] != "R10"]
    modern_ok = all(item["status"] in {"PASS", "VERIFIED_RECHECK"} for item in modern)
    historical_ids = [item["scenario_id"] for item in rows
                      if (item["actual"] or {}).get("profile_revision") == "historical"]
    current_missing = [item["scenario_id"] for item in rows
                       if item["status"] not in {"PASS", "VERIFIED_RECHECK"}
                       or item["scenario_id"] in historical_ids]
    historical_verdict = ("PARTIAL/WAIVER_REQUIRED" if not modern_ok or statuses["UNVERIFIED"]
                          else "PASS_WITH_VERIFIED_RECHECKS")
    return {"schema": 1, "type": "acceptance-matrix-finalization", "frontend": frontend,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "acceptance_verdict": historical_verdict,
            "historical_acceptance": {"status": historical_verdict},
            "current_source_acceptance": {
                "status": gate_status(source_ids, current_source_missing),
                "scenarios_without_current_pass": current_source_missing,
            },
            "current_imagebuilder_acceptance": {
                "status": current_imagebuilder_status,
                "scenarios_without_current_pass": waived_imagebuilder_missing,
                "legacy_waivers": ["R10"] if legacy_recheck else [],
            },
            "current_representative_acceptance": {
                "status": current_representative_status,
                "scenarios_without_current_pass": current_representative_missing,
                "legacy_waivers": ["R10"] if legacy_recheck else [],
            },
            "counts": dict(statuses), "historical_profile_scenarios": historical_ids,
            "current_profile_matrix": {"status": "PARTIAL" if current_missing else "PASS",
                                       "scenarios_without_current_pass": current_missing},
            "prebuilt_release_gate": {
                "status": "UNVERIFIED",
                "reason": "representative firmware acceptance does not verify component consumption",
            },
            "modern_supported_matrix": {
                "status": "PASS" if modern_ok else "PARTIAL",
                "direct_pass": sum(item["status"] == "PASS" for item in modern),
                "verified_recheck": sum(item["status"] == "VERIFIED_RECHECK" for item in modern)},
            "full_legacy_matrix": {"status": "PARTIAL/WAIVER_REQUIRED" if statuses["UNVERIFIED"] else "PASS",
                                   "reason": next((row["reason"] for row in rows
                                                   if row["scenario_id"] == "R10"), None)},
            "coverage_exceptions": [
                "R05 all-on Source Builder coverage does not include Fantastic; R04 covers it separately.",
                "Two historical permission-denied ITBs are unidentified and remain unverified.",
                "The RAX multiprofile image has no rootfs evidence and remains unverified.",
                "Legacy builds without build snapshots are inventory only, not acceptance evidence.",
                "R11 profile Fantastic URLs remain a profile warning and were not silently changed."],
            "scenarios": rows}


def cleanup_acceptance_scratch(scratch):
    base = (ROOT / "tmp" / "acceptance").resolve()
    path = Path(scratch).resolve()
    if path == base or not path.is_relative_to(base):
        raise ValueError("acceptance scratch path is outside tmp/acceptance")
    try:
        _remove_readonly_tree(path)
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass
    return not path.exists()


def prior_build_source_is_bound(scenario, log_text, snapshot=None):
    """Require log evidence that binds a saved build to its locked upstream input."""
    source = scenario.get("source", {})
    if scenario.get("builder") == "sourcebuilder":
        commit = source.get("commit")
        return isinstance(commit, str) and commit.lower() in log_text.lower()
    lock = scenario.get("imagebuilder_lock") or {}
    url = lock.get("url")
    pinned_sha256 = lock.get("sha256")
    # New runs emit a stable evidence record regardless of UI language.
    # Retain compatibility with saved English logs from older releases.
    without_color = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", log_text)
    log_confirms_bytes = bool(re.search(
        r"(?m)^(?:[^| \t\r\n]+[ \t]+\|[ \t]*)?"
        r"\[ROUTERFW_EVIDENCE\] IMAGEBUILDER_SHA256_VERIFIED[ \t\r]*$",
        without_color,
    )) or "Image Builder archive SHA256 matches the pinned value." in log_text
    imagebuilder = snapshot.get("imagebuilder") if isinstance(snapshot, dict) else None
    snapshot_binds_input = (isinstance(imagebuilder, dict) and
                            imagebuilder.get("url") == url and
                            imagebuilder.get("archive_sha256") == pinned_sha256)
    return (isinstance(url, str) and isinstance(pinned_sha256, str) and
            log_confirms_bytes and snapshot_binds_input)


def prior_preflight_is_bound(scenario, preflight_report):
    """Accept saved preflight only when it proves this pinned scenario was READY."""
    if (not isinstance(preflight_report, dict) or preflight_report.get("schema") != 1 or
            preflight_report.get("scenario_id") != scenario.get("id") or
            preflight_report.get("status") != "READY" or preflight_report.get("blockers") or
            not external_feed_preflight_matches(scenario, preflight_report) or
            preflight_report.get("failures")):
        return False
    checks = preflight_report.get("checks")
    if not isinstance(checks, list) or not checks or any(
            not isinstance(check, dict) or check.get("status") != "pass" for check in checks):
        return False
    profile = next((check for check in checks if check.get("check") == "profile contract"), None)
    profile_hash = scenario.get("profile_sha256") or (scenario.get("profile_fixture") or {}).get("sha256")
    if (not isinstance(profile, dict) or not isinstance(profile.get("detail"), dict) or
            profile["detail"].get("sha256") != profile_hash or
            profile["detail"].get("pinned_sha256") != profile_hash):
        return False
    source = preflight_report.get("resolved_source")
    expected_source = scenario.get("source", {})
    return (isinstance(source, dict) and source.get("repository") == expected_source.get("repository") and
            source.get("ref") == expected_source.get("ref") and
            source.get("commit") == expected_source.get("commit") and source.get("matches_pin") is True)


def _collection_tree_signature(root):
    """Return a byte-level tree signature, including links, without following them."""
    root = Path(root)
    signature = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            signature[relative] = ("symlink", os.readlink(path))
        elif path.is_dir():
            signature[relative] = ("directory",)
        elif path.is_file():
            signature[relative] = ("file", sha256(path))
        else:
            signature[relative] = ("unsupported",)
    return signature


def _remove_readonly_tree(root):
    """Remove a task-owned scratch tree even when copied source files are read-only."""
    root = Path(root)
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            try:
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
            except OSError:
                pass

    def retry_remove(function, path, error):
        if not Path(path).exists():
            return
        for attempt in range(5):
            try:
                os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                function(path)
                return
            except OSError:
                if attempt == 4:
                    raise error[1]
                sleep(0.1 * (attempt + 1))

    shutil.rmtree(root, onerror=retry_remove)


def retain_output_collection(source, target):
    """Move a verified collection, accepting only an exact copy after cross-device fallback."""
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(source), str(target))
    except OSError:
        # shutil.move may copy successfully and then fail unlinking a read-only
        # source file (common for Docker-produced files on Windows/WSL mounts).
        if not source.is_dir() or not target.is_dir() or _collection_tree_signature(source) != \
                _collection_tree_signature(target):
            raise
        try:
            _remove_readonly_tree(source)
        except OSError:
            # The retained artifact is already proven byte-identical. Let the
            # scratch cleanup retry independently instead of downgrading a
            # successful build/audit because Windows still holds a source file.
            pass
    return target


def select_scenario_images(scenario, collection):
    images = {}
    for pattern in scenario["expected_images"]:
        matches = sorted(path for path in collection.rglob(pattern)
                         if path.is_file() and not path.is_symlink() and
                         fnmatch.fnmatchcase(path.name, pattern))
        if not matches:
            raise ValueError(f"expected image pattern has no match: {pattern}")
        images.update({path.resolve(): path for path in matches})
    return list(images.values())


def saved_image_hashes(entry):
    rows = entry.get("images")
    if not isinstance(rows, list) or not rows:
        raise ValueError("scenario has no saved image evidence")
    saved = {}
    for row in rows:
        name, digest = (row.get("image"), row.get("sha256")) if isinstance(row, dict) else (None, None)
        if (not isinstance(name, str) or not name or Path(name).name != name or name in saved or
                not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("image evidence has an invalid or duplicate filename or SHA256")
        saved[name] = digest
    return saved


def verify_reused_images(images, entry):
    saved = saved_image_hashes(entry)
    if len(images) != len(saved) or {image.name for image in images} != saved.keys():
        raise ValueError("retained SH image set differs from original run")
    for image in images:
        if sha256(image) != saved[image.name]:
            raise ValueError(f"retained SH image SHA256 differs from original run: {image.name}")
    return saved


def run_build_scenario(scenario, report_root, references=None, *, frontend="compose", reuse_from=None):
    from audit_firmware import docker_path

    scenario_id = scenario["id"]
    if frontend == "bat" and os.name != "nt":
        return {"scenario_id": scenario_id, "status": "BLOCKED", "phase": "runtime",
                "reason": "BAT acceptance requires native Windows"}
    compose, runtime_error = compose_runtime()
    if compose is None:
        return {"scenario_id": scenario_id, "status": "BLOCKED", "phase": "runtime",
                "reason": runtime_error}
    if compose[0] not in {"docker", "docker.exe"}:
        return {"scenario_id": scenario_id, "status": "BLOCKED", "phase": "runtime",
                "reason": "firmware audit currently requires the Docker CLI; no build was started"}
    scratch_parent = ROOT / "tmp" / "acceptance" / report_root.name
    scratch_parent.mkdir(parents=True, exist_ok=True)
    scratch = scratch_parent / scenario_id
    scratch.mkdir()
    log_path = report_root / f"{scenario_id}-build.log"
    audit_dir = report_root / "firmware_audit"
    audit_dir.mkdir(exist_ok=True)
    try:
        staged = stage_scenario(scenario, scratch)
        if not reuse_from:
            stage_locked_feed(scenario, staged)
        staged_profile = staged / "profiles" / f"{scenario['profile']}.conf"
        effective_profile = report_root / f"{scenario_id}-effective-profile.conf"
        shutil.copyfile(staged_profile, effective_profile)
        effective_profile_hash = sha256(effective_profile)
        docker_cli = compose[0]
        prebuilt_request = build_prebuilt_request(scenario)
        compose_path, service = compose_file(scenario, staged, scratch, docker_cli,
                                             prebuilt_request=prebuilt_request)
        if frontend in {"sh", "bat"}:
            launcher = f"_Builder.{frontend}"
            shutil.copyfile(ROOT / launcher, staged / launcher)
            shutil.copytree(ROOT / "system", staged / "system", dirs_exist_ok=True)
            name = "docker-compose-src.yaml" if scenario["builder"] == "sourcebuilder" else "docker-compose.yaml"
            target = staged / "system" / name
            shutil.copyfile(compose_path, target)
            compose_path = target
        reuse_collection = None
        reused_images = None
        original_hashes = {}
        if reuse_from:
            if frontend != "sh":
                raise ValueError("only a prior _Builder.sh artifact can be reused")
            source_run, _, _, prior_entries = load_sh_resume_state(reuse_from)
            source_log = source_run / f"{scenario_id}-build.log"
            prior_entry = prior_entries.get(scenario_id)
            if (sh_resume_origin(scenario, source_run, prior_entry) != reuse_from or
                    prior_entry.get("reuse_from") is not None):
                raise ValueError(f"prior {scenario_id} report does not bind the SH log and preflight")
            source_outputs = source_run / "outputs" / scenario_id
            previous_collections = sorted(path for path in source_outputs.iterdir()
                                          if path.is_dir() and not path.is_symlink()) if source_outputs.is_dir() else []
            expected_project = (f"routerfw-accept-{hashlib.sha256(reuse_from.encode()).hexdigest()[:12]}-"
                                f"{scenario_id.lower()}")
            previous_log = source_log.read_text(encoding="utf-8", errors="replace") if source_log.is_file() else ""
            if (len(previous_collections) != 1 or "[INIT]" not in previous_log or
                    expected_project not in previous_log or "exited with code 0" not in previous_log):
                raise ValueError(f"prior {scenario_id} log/artifact does not prove one successful isolated SH build")
            reuse_collection = previous_collections[0]
            snapshot = read_sh_resume_snapshot(reuse_collection)
            if not prior_build_source_is_bound(scenario, previous_log, snapshot):
                raise ValueError(f"prior {scenario_id} log/snapshot does not bind the pinned build source")
            if scenario.get("external_feed_lock") and not locked_feed_log_matches(scenario, previous_log):
                raise ValueError(f"prior {scenario_id} log does not prove use of the locked external APK inputs")
            if (snapshot.get("profile_id") != scenario["profile"] or
                    snapshot.get("target_profile") != scenario["target"]["profile"] or
                    snapshot.get("mode") != scenario["builder"] or
                    snapshot.get("profile_sha256") != effective_profile_hash):
                raise ValueError(f"prior {scenario_id} artifact is not bound to the effective scenario profile")
            reused_images = select_scenario_images(scenario, reuse_collection)
            original_hashes = verify_reused_images(reused_images, prior_entry)
            shutil.copyfile(source_log, log_path)
    except (OSError, ValueError, KeyError, TypeError) as error:
        cleanup_acceptance_scratch(scratch)
        return {"scenario_id": scenario_id, "status": "FAIL", "phase": "staging", "reason": str(error)}
    run_hash = hashlib.sha256(report_root.name.encode("utf-8")).hexdigest()[:12]
    project = f"routerfw-accept-{run_hash}-{scenario_id.lower()}"
    cwd = staged if frontend in {"sh", "bat"} else ROOT
    base = [*compose, "--project-directory", docker_path(cwd, docker_cli),
            "-f", docker_path(compose_path, docker_cli), "-p", project]
    command = [*base, "run", "--build", "--rm", service]
    env = None
    launch_command = command
    if frontend in {"sh", "bat"}:
        command = frontend_command(frontend, scenario)
        launch_command = frontend_launch_command(frontend, command, project)
        env = {**os.environ, "ROUTERFW_ACCEPTANCE_PROJECT": project, "ROUTERFW_NO_CLS": "1"}
        for key in ("ROUTERFW_TEST_MODE", "ROUTERFW_TEST_BUILD_STATUS",
                    "ROUTERFW_TEST_COMPOSE_BASE", "ROUTERFW_TEST_COMPOSE_LOG"):
            env.pop(key, None)
    started = perf_counter()
    exit_code, timed_out = 2, False
    try:
        if reuse_from:
            exit_code = 0
        else:
            with log_path.open("w", buffering=1, encoding="utf-8", errors="replace") as log:
                process = subprocess.Popen(launch_command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding="utf-8", errors="replace", bufsize=1)
                def relay_output():
                    for line in process.stdout:
                        log.write(line)
                        print(f"[{scenario_id}] {line}", end="", flush=True)
                reader = threading.Thread(target=relay_output, daemon=True)
                reader.start()
                try:
                    exit_code = process.wait(timeout=12 * 60 * 60)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    process.kill()
                    exit_code = process.wait()
                reader.join()
    except OSError as error:
        cleanup_acceptance_scratch(scratch)
        return {"scenario_id": scenario_id, "status": "FAIL", "phase": "build",
                "reason": str(error), "build_log": relative(log_path),
                "duration_ms": round((perf_counter() - started) * 1000)}
    duration_ms = round((perf_counter() - started) * 1000)
    package_inputs = []
    locked_paths = {url: path for url, path, _ in locked_feed_inputs(scenario)}
    for package in scenario.get("package_lock", {}).get("packages", []):
        filename = package.get("filename") or Path(package["path"]).name
        staged_package = staged / "input_packages" / filename
        if package.get("url") in locked_paths:
            staged_package = staged / "locked-apk-feed" / locked_paths[package["url"]]
        package_inputs.append({key: package[key] for key in
                               ("name", "version", "architecture", "filename", "sha256") if key in package})
        package_inputs[-1]["staged_sha256"] = (sha256(staged_package) if staged_package.is_file() else
                                              package["sha256"] if reuse_from and package.get("url") in locked_paths
                                              else None)
    result = {"scenario_id": scenario_id, "phase": "post-build" if exit_code == 0 else "build",
              "build_exit_code": exit_code, "duration_ms": duration_ms, "build_log": relative(log_path),
              "frontend": frontend, "build_command": command, "launch_command": launch_command,
              "reuse_from": reuse_from,
              "build_log_sha256": sha256(log_path) if log_path.is_file() else None,
              "effective_profile": relative(effective_profile),
              "effective_profile_sha256": effective_profile_hash,
              "prebuilt_request": prebuilt_request,
              "package_inputs": package_inputs, "images": [], "status": "FAIL"}
    if not reuse_from:
        observed = preserve_compiler_observation(scratch, report_root, scenario_id, exit_code)
        if observed is not None:
            result["compiler_observation"] = observed
    collection = reuse_collection
    try:
        if timed_out:
            result["reason"] = "build exceeded 12-hour acceptance timeout"
            return result
        if exit_code:
            result["reason"] = f"builder exited with {exit_code}"
            return result
        if scenario.get("external_feed_lock") and not locked_feed_log_matches(
                scenario, log_path.read_text(encoding="utf-8", errors="replace")):
            raise ValueError("builder did not prove use of the locked external APK inputs")
        restore_staged_inputs(staged, scratch, scenario["profile"])
        if not reuse_from:
            output_base = (staged / "firmware_output" / "sourcebuilder" / scenario["profile"]
                           if scenario["builder"] == "sourcebuilder"
                           else staged / "firmware_output" / "imagebuilder" / scenario["profile"])
            collections = sorted((path for path in output_base.iterdir()
                                  if path.is_dir() and not path.is_symlink()),
                                 key=lambda path: path.stat().st_mtime_ns, reverse=True) if output_base.is_dir() else []
            if len(collections) != 1:
                result["reason"] = f"expected exactly one isolated output collection, found {len(collections)}"
                return result
            collection = collections[0]
        if reuse_from:
            result["output_collection"] = relative(collection)
        import validate_build
        original_root = validate_build.ROOT
        validate_build.ROOT = staged
        try:
            validation = validate_build.verify(collection, scenario["profile"], strict_profile=True)
        finally:
            validate_build.ROOT = original_root
        def record_validation(checks):
            write_json(report_root / f"{scenario_id}-validation.json", {
                "schema": 1, "scenario_id": scenario_id,
                "checks": [{"name": name, "pass": ok, "detail": detail} for name, ok, detail in checks],
                "status": "PASS" if all(ok for _, ok, _ in checks) else "FAIL"})
            failed_checks = [name for name, ok, _ in checks if not ok]
            result["validation_failures"] = failed_checks
            return failed_checks

        failures = record_validation(validation)
        package_proof = None
        # До распаковки манифест не может доказать виртуальное имя. Позже допустимо
        # уточнить только эту проверку по отчёту того же образа; исключения не смягчаем.
        deferred_packages = any(name == "current profile packages" and not ok
                                and re.fullmatch(r"input drift: missing=\[.+\] excluded-but-present=\[\]", detail)
                                for name, ok, detail in validation)
        expected_files = reused_images if reused_images is not None else select_scenario_images(scenario, collection)
        import audit_firmware
        references = references or {}
        snapshot_path = collection / "routerfw-build-snapshot.json"
        snapshot_data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        prebuilt_status = None
        if scenario["builder"] == "sourcebuilder":
            prebuilt_status = verify_prebuilt_request(
                prebuilt_request, effective_profile, snapshot_data, collection / "build.config")
            if prebuilt_status:
                result["prebuilt_consumption"] = prebuilt_status
        for image in expected_files:
            audit_started = perf_counter()
            old_reports = set(audit_dir.glob("*.json"))
            code = audit_firmware.run(collection, image, scenario["profile"], report_dir=audit_dir,
                                      strict_profile=True, repo_root=staged,
                                      package_manifest=image_manifest_for(scenario, image), docker_cli=docker_cli)
            matches = sorted(audit_dir.glob("*.json"), key=lambda path: path.stat().st_mtime_ns, reverse=True)
            report_path = next((path for path in matches if path not in old_reports and
                                not path.is_symlink() and not path.name.endswith(".rootfs-tree.json") and
                                path.name.startswith(scenario["profile"] + "-" + image.stem + "-")), None)
            audit_report = json.loads(report_path.read_text(encoding="utf-8")) if report_path else {}
            item_status = smoke_audit_status(audit_report, code)
            tree_path = report_path.with_name(report_path.stem + ".rootfs-tree.json") if report_path else None
            tree_report = (json.loads(tree_path.read_text(encoding="utf-8"))
                           if tree_path and tree_path.is_file() and not tree_path.is_symlink() else {})
            postconditions = evaluate_postconditions(
                scenario, audit_report, tree_report, snapshot_data, staged, references)
            failed = any(item["status"] == "FAIL" for item in postconditions)
            unverified = any(item["status"] == "UNVERIFIED" for item in postconditions)
            image_status = ("FAIL" if item_status == "FAIL" or failed else
                            "UNVERIFIED" if item_status == "UNVERIFIED" or unverified else "PASS")
            digest = sha256(image)
            if deferred_packages and package_proof is None and code in (0, 1):
                package_proof = package_check_from_image(
                    audit_report, collection, image, scenario["profile"], digest)
            if reuse_from and digest != original_hashes[image.name]:
                raise ValueError(f"retained SH image changed during audit: {image.name}")
            result["images"].append({"image": image.name, "sha256": digest,
                                     "status": image_status, "audit_status": item_status,
                                     "audit_report": relative(report_path) if report_path else None,
                                     "rootfs_tree": relative(tree_path) if tree_report else None,
                                     "postconditions": postconditions,
                                     "duration_ms": round((perf_counter() - audit_started) * 1000)})
        if package_proof:
            validation = [(name, True, package_proof) if name == "current profile packages"
                          else (name, ok, detail) for name, ok, detail in validation]
            failures = record_validation(validation)
        statuses = [item["status"] for item in result["images"]]
        result["status"] = scenario_status(statuses, failures)
        if result["status"] == "PASS" and prebuilt_status == "UNVERIFIED":
            result["status"] = "UNVERIFIED"
        if result["status"] != "PASS":
            if failures:
                result["reason"] = "build validation failed: " + ", ".join(failures)
            elif prebuilt_status == "UNVERIFIED" and all(status == "PASS" for status in statuses):
                result["reason"] = "prepared components lack verified consumption evidence"
            else:
                result["reason"] = "one or more firmware image audits or scenario postconditions did not PASS"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        result["status"] = "FAIL"
        result["phase"] = "post-build"
        result["reason"] = str(error)
    finally:
        try:
            if not reuse_from:
                subprocess.run([*base, "down", "--volumes", "--remove-orphans"], cwd=cwd,
                               capture_output=True, text=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired):
            result.setdefault("cleanup_warning", "Compose cleanup did not complete; inspect the unique project volumes")
        if not reuse_from and collection is not None and collection.is_dir():
            retained = report_root / "outputs" / scenario_id
            target = retained / collection.name
            try:
                retain_output_collection(collection, target)
                result["output_collection"] = relative(target)
            except OSError as error:
                result["status"] = "FAIL"
                result["phase"] = "post-build"
                result["reason"] = f"could not retain acceptance artifacts: {error}"
        if not cleanup_acceptance_scratch(scratch):
            result.setdefault("cleanup_warning", "acceptance scratch remains under tmp/acceptance")
        if log_path.is_file():
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
            result["phase_times_ms"] = [{"phase": match.group(2), "duration_ms": int(match.group(1))}
                                        for match in re.finditer(r"(?m)^\[TIME\]\s+(\d+)\s+ms\s+\|\s+(.+)$", log_text)]
            result["slowest_phases"] = [{"phase": match.group(2), "duration_ms": int(match.group(1))}
                                         for match in re.finditer(r"(?m)^\[TOP\]\s+(\d+)\s+ms\s+\|\s+(.+)$", log_text)]
            result["cache_deltas"] = re.findall(r"(?m)^\[CACHE DELTA\].+$", log_text)
    return result


def package_check_from_image(report, collection, image, profile_id, digest):
    """Return a positive package proof only from the same persistent artifact and manifest."""
    if (report.get("schema") != 1 or report.get("profile_id") != profile_id
            or report.get("image_kind") != "persistent"):
        return None
    artifact = report.get("image_artifact")
    saved_manifest = report.get("package_manifest")
    if not isinstance(artifact, dict) or not isinstance(saved_manifest, dict):
        return None
    collection_ref = relative(collection)
    if (collection_ref is None or artifact.get("collection") != collection_ref
            or artifact.get("name") != image.name or artifact.get("sha256") != digest
            or artifact.get("size") != image.stat().st_size):
        return None
    manifests = list(collection.glob("*.manifest"))
    if len(manifests) != 1 or manifests[0].is_symlink() or not manifests[0].is_file():
        return None
    if saved_manifest != {"name": manifests[0].name, "sha256": sha256(manifests[0])}:
        return None
    results = report.get("results")
    if not isinstance(results, list):
        return None
    selected = {}
    for name in ("current profile packages", "installed packages", "selected firmware image", "SHA256 manifest"):
        matches = [item for item in results if isinstance(item, dict) and item.get("check") == name]
        if len(matches) != 1 or matches[0].get("status") != "pass" or matches[0].get("ok") is not True:
            return None
        selected[name] = matches[0]
    detail = selected["current profile packages"].get("detail")
    if not isinstance(detail, str) or "; confirmed Provides=" not in detail:
        return None
    return detail


def scenario_status(image_statuses, validation_failures):
    if validation_failures or "FAIL" in image_statuses or not image_statuses:
        return "FAIL"
    return "UNVERIFIED" if "UNVERIFIED" in image_statuses else "PASS"


def acceptance_run_dir(run_id, create=False):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", run_id):
        raise ValueError("run ID must be a safe short token")
    base = (ROOT / "artifacts" / "acceptance").resolve()
    if not base.is_relative_to(ROOT.resolve()):
        raise ValueError("acceptance reports directory must remain inside the repository")
    path = base / run_id
    if path.is_symlink() or not path.resolve().is_relative_to(base):
        raise ValueError("acceptance run path must not escape its reports directory")
    if create:
        path.mkdir(parents=True, exist_ok=False)
    return path


def load_sh_resume_state(run_id):
    """Load a complete or interrupted SH run and reject malformed evidence safely."""
    root = acceptance_run_dir(run_id)
    try:
        progress = json.loads((root / "progress.json").read_text(encoding="utf-8"))
        report = json.loads((root / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot load saved SH run {run_id!r}: {error}") from error
    if not isinstance(progress, dict):
        raise ValueError("saved SH progress must be a JSON object")
    if not isinstance(report, dict):
        raise ValueError("saved SH run report must be a JSON object")
    if (progress.get("frontend") != "sh" or progress.get("run_id") != run_id or
            not isinstance(progress.get("preflight"), dict) or
            not isinstance(progress.get("completed"), dict)):
        raise ValueError("saved SH progress is not bound to the requested run")
    if (report.get("schema") != 1 or report.get("type") != "acceptance-run" or
            report.get("frontend") != "sh" or report.get("run_id") != run_id or
            report.get("status") not in ("IN_PROGRESS", "PASS", "FAIL", "BLOCKED", "UNVERIFIED")):
        raise ValueError("saved SH run report is not bound to the requested run")
    if _run_provenance_compromised(report):
        raise ValueError("saved SH run has compromised routerFW provenance")
    rows = report.get("scenarios")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("saved SH run scenarios must be a JSON array of objects")
    entries = {}
    for row in rows:
        scenario_id = row.get("scenario_id")
        if not isinstance(scenario_id, str) or scenario_id in entries:
            raise ValueError("saved SH run has a missing or duplicate scenario ID")
        entries[scenario_id] = row
    return root, progress, report, entries


def sh_resume_entry_completed(entry):
    """Only reuse a scenario whose SH build and acceptance audit both passed."""
    return (isinstance(entry, dict) and entry.get("frontend") == "sh" and
            entry.get("status") == "PASS" and entry.get("build_exit_code") == 0)


def read_sh_resume_snapshot(collection):
    path = collection / "routerfw-build-snapshot.json"
    if path.is_symlink():
        raise ValueError("saved SH build snapshot must be a regular file")
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(snapshot, dict) or snapshot.get("schema") != 1:
        raise ValueError("saved SH build snapshot must be a schema 1 JSON object")
    return snapshot


def sh_resume_origin(scenario, run_root, entry):
    """Keep the original build owner when a checkpoint is resumed again."""
    if not sh_resume_entry_completed(entry) or not prior_preflight_is_bound(scenario, entry.get("preflight")):
        return None
    scenario_id = scenario["id"]
    log = run_root / f"{scenario_id}-build.log"
    if log.is_symlink() or not log.is_file() or sha256(log) != entry.get("build_log_sha256"):
        return None
    if scenario.get("external_feed_lock") and not locked_feed_log_matches(
            scenario, log.read_text(encoding="utf-8", errors="replace")):
        return None
    origin = entry.get("reuse_from")
    if origin is not None and (not isinstance(origin, str) or origin == run_root.name):
        raise ValueError("invalid original SH run in saved checkpoint")
    owner = acceptance_run_dir(origin) if origin is not None else run_root
    owner_report_path = owner / "run.json"
    if owner_report_path.is_symlink() or not owner_report_path.is_file():
        raise ValueError("saved SH artifact owner report is missing or redirected")
    try:
        owner_report = json.loads(owner_report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("saved SH artifact owner report is invalid") from error
    if (not isinstance(owner_report, dict) or owner_report.get("type") != "acceptance-run"
            or owner_report.get("schema") != 1 or owner_report.get("run_id") != owner.name
            or owner_report.get("frontend") != "sh" or _run_provenance_compromised(owner_report)):
        raise ValueError("saved SH artifact owner has invalid or compromised provenance")
    output_root = owner / "outputs" / scenario_id
    if output_root.resolve() != owner.resolve() / "outputs" / scenario_id:
        raise ValueError("saved SH outputs must remain inside their original scenario directory")
    collections = [path for path in output_root.iterdir()
                   if path.is_dir() and not path.is_symlink()] if output_root.is_dir() else []
    if len(collections) != 1:
        return None
    saved_collection = entry.get("output_collection")
    if saved_collection is not None and saved_collection != relative(collections[0]):
        return None
    return owner.name


def load_reference_report(path, scenario_id):
    path = Path(path)
    resolved = path.resolve()
    accepted_root = (ROOT / "artifacts" / "acceptance").resolve()
    if (path.is_symlink() or not resolved.is_relative_to(accepted_root)
            or not resolved.is_file()):
        raise ValueError("reference report must be a regular file inside artifacts/acceptance")
    report = json.loads(resolved.read_text(encoding="utf-8"))
    if (not isinstance(report, dict) or report.get("schema") != 1
            or report.get("type") != "acceptance-postcondition-recheck"
            or report.get("scenario_id") != scenario_id or report.get("status") != "PASS"
            or report.get("rechecked_with_current_evaluator") is not True
            or report.get("build_exit_code") != 0):
        raise ValueError(f"reference report is not a successful current recheck for {scenario_id}")
    run_root = resolved.parent
    derived_from = report.get("derived_from")
    source_run = (ROOT / derived_from).resolve() if isinstance(derived_from, str) else None
    if (source_run is None or source_run != run_root / "run.json"
            or not source_run.is_file() or source_run.is_symlink()):
        raise ValueError("reference recheck does not point to its saved acceptance run")
    source_report = json.loads(source_run.read_text(encoding="utf-8"))
    if _run_provenance_compromised(source_report):
        raise ValueError("reference recheck source run has compromised routerFW provenance")
    source_rows = [item for item in source_report.get("scenarios", [])
                   if isinstance(item, dict) and item.get("scenario_id") == scenario_id
                   and item.get("status") == "PASS"] if isinstance(source_report, dict) else []
    if (not isinstance(source_report, dict) or source_report.get("schema") != 1
            or source_report.get("type") != "acceptance-run" or source_report.get("status") != "PASS"
            or source_report.get("run_id") != run_root.name or len(source_rows) != 1):
        raise ValueError("reference recheck is not backed by one successful saved scenario run")
    scenario = next((item for item in load_scenarios()["scenarios"] if item["id"] == scenario_id), None)
    if not scenario:
        raise ValueError(f"unknown reference scenario {scenario_id}")
    images = report.get("images")
    if not isinstance(images, list) or not images:
        raise ValueError("reference recheck has no verified images")
    frontend = source_report.get("frontend")
    if frontend in {"bat", "sh"}:
        row = source_rows[0]
        if (row.get("frontend") != frontend or row.get("build_exit_code") != 0
                or row.get("build_command") != frontend_command(frontend, scenario)):
            raise ValueError("reference run frontend or native build command does not match")

        def image_pairs(values):
            if not isinstance(values, list) or not values:
                raise ValueError("reference original run lacks passing image records")
            pairs = set()
            for item in values:
                if (not isinstance(item, dict) or item.get("status") != "PASS"
                        or not isinstance(item.get("sha256"), str)
                        or not isinstance(item.get("audit_report"), str)):
                    raise ValueError("reference original run lacks passing image records")
                pair = (item["sha256"], item["audit_report"].replace(chr(92), "/"))
                if pair in pairs:
                    raise ValueError("reference repeats an image/audit pair")
                pairs.add(pair)
            return pairs
        if image_pairs(row.get("images")) != image_pairs(images):
            raise ValueError("reference recheck does not bind the same passing images and audits")
    audits = []
    digests = []
    outputs = run_root / "outputs" / scenario_id
    for image in images:
        if not isinstance(image, dict) or image.get("status") != "PASS":
            raise ValueError("every reference image must pass its current postconditions")
        audit_path = (ROOT / image["audit_report"]).resolve() if isinstance(image.get("audit_report"), str) else None
        if (audit_path is None or not audit_path.is_relative_to(run_root.resolve())
                or audit_path.is_symlink() or not audit_path.is_file()):
            raise ValueError("reference audit report is missing or escapes its acceptance run")
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if not isinstance(audit, dict):
            raise ValueError("reference audit report is not an object")
        if audit.get("mode") not in (None, scenario["builder"]):
            raise ValueError("reference audit builder mode does not match the scenario")
        _check_audit_verdict(scenario_id, audit)
        evidence = audit.get("image_artifact")
        digest = image.get("sha256")
        if (audit.get("status") != "pass" or audit.get("profile_id") != scenario["profile"]
                or not isinstance(evidence, dict) or evidence.get("sha256") != digest
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("reference audit status, profile, or image digest does not match recheck")
        image_name = audit.get("image")
        if not isinstance(image_name, str) or Path(image_name).name != image_name:
            raise ValueError("reference audit has an invalid image name")
        matching = [candidate for candidate in outputs.rglob(image_name)
                    if candidate.is_file() and not candidate.is_symlink() and sha256(candidate) == digest]
        if len(matching) != 1:
            raise ValueError("reference image bytes are missing or ambiguous in the saved run")
        vermagic = next((item for item in audit.get("results", [])
                         if isinstance(item, dict) and item.get("check") == "module vermagic"
                         and item.get("status") == "pass" and item.get("ok") is True), None)
        if not vermagic or _kernel_abi(vermagic.get("detail")) is None:
            raise ValueError("reference audit does not contain verified kernel ABI evidence")
        audits.append(audit)
        digests.append(digest)
    return {"reports": audits, "path": relative(resolved), "image_sha256": digests,
            "frontend": source_report.get("frontend")}


ACCEPTANCE_HEARTBEAT_SECONDS = 10


def acceptance_progress(message):
    print(f"[ACCEPTANCE] {message}", file=sys.stderr, flush=True)


@contextmanager
def acceptance_phase(label):
    """Report a synchronous phase without contaminating its JSON/stdout."""
    acceptance_progress(label)
    started = perf_counter()
    stopped = threading.Event()
    # Resolve the selected locale on the calling thread.
    waiting = tr("accept_phase_wait", elapsed="{elapsed}")

    def heartbeat():
        while not stopped.wait(ACCEPTANCE_HEARTBEAT_SECONDS):
            acceptance_progress(f"{label} | {waiting.format(elapsed=int(perf_counter() - started))}")

    worker = threading.Thread(target=heartbeat, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()
        worker.join()
    acceptance_progress(f"{label} | {tr('accept_phase_done', elapsed=f'{perf_counter() - started:.1f}')}")


def routerfw_build_provenance(root=None):
    root = Path(__file__).resolve().parents[1] if root is None else root
    build_inputs = (
        "_Builder.bat", "_Builder.sh", ".gitattributes", "system/version.env",
        "system/build_queue.ps1", "system/sb_download_cache.py",
        "system/docker-compose.yaml", "system/docker-compose-src.yaml",
        "system/podman-compose.yaml", "system/podman-compose-src.yaml",
        "system/dockerfile", "system/dockerfile.legacy", "system/src.dockerfile",
        "system/src.dockerfile.legacy", "system/openssl.cnf",
        "system/ib_builder.sh", "system/ib_download.py", "system/src_builder.sh", "system/src_prebuilt.sh", "system/src_workdir.py",
        "system/overlay_permissions.sh", "system/lang/helper.sh",
        "system/lang/build.en.env", "system/lang/build.ru.env",
        "system/lang/build.fa.env", "system/lang/build.zh.env",
    )
    audit_inputs = (
        "scripts/acceptance.py", "scripts/acceptance/observe_compilers.sh",
        "scripts/acceptance/run_observed_build.sh",
        "scripts/audit_firmware.py", "scripts/validate_build.py",
        "scripts/firmware_audit/install-python-deps.sh",
        "system/lang/operator.py",
        "system/lang/cli.en.env", "system/lang/cli.ru.env",
        "system/lang/cli.fa.env", "system/lang/cli.zh.env",
        "system/lang/audit.en.env", "system/lang/audit.ru.env",
        "system/lang/audit.fa.env", "system/lang/audit.zh.env",
        "tests/acceptance/representative.json",
    ) + tuple(sorted(path.relative_to(root).as_posix()
                     for path in (root / "scripts/firmware_audit").rglob("*")
                     if path.is_file() and (path.suffix == ".py" or path.name == "Dockerfile")))
    hashes = {name: sha256(root / name) for name in (*build_inputs, *audit_inputs)}
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    with acceptance_phase(tr("accept_phase_git")):
        status = subprocess.check_output(
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=normal", "-z"], cwd=root)
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()

    def scoped_digest(names):
        return hashlib.sha256(json.dumps({name: hashes[name] for name in names}, sort_keys=True).encode()).hexdigest()

    return {"commit": commit, "dirty": bool(status), "worktree_digest": digest,
            "producer": {"routerfw_commit": commit, "build_inputs_sha256": scoped_digest(build_inputs)},
            "evaluator": {"routerfw_commit": commit, "audit_inputs_sha256": scoped_digest(audit_inputs)},
            "digest_scope": "declared build and evaluation inputs", "files": hashes}


def run_acceptance(scenario_id, run_id, reference_report=None, *, frontend="compose", resume_from=None):
    started = perf_counter()
    scenarios = load_scenarios()["scenarios"]
    selected = scenarios if scenario_id == "representative" else [
        item for item in scenarios if item["id"] == scenario_id]
    if not selected:
        raise ValueError(f"unknown scenario {scenario_id!r}")
    if resume_from and (frontend != "sh" or resume_from == run_id):
        raise ValueError("--resume-from is only supported for a different SH run")
    reusable_scenarios = {}
    prior_entries = {}
    if resume_from:
        prior_root, _, _, prior_entries = load_sh_resume_state(resume_from)
        for scenario in selected:
            scenario_key = scenario["id"]
            origin = sh_resume_origin(scenario, prior_root, prior_entries.get(scenario_key))
            if origin is not None:
                reusable_scenarios[scenario_key] = origin
    references = {}
    reference_evidence = []
    if reference_report:
        required = {condition.get("scenario") for condition in selected[0].get("postconditions", [])
                    if condition.get("type") == "kernel_abi_differs_from"}
        if len(required) != 1:
            raise ValueError("--reference-report requires exactly one vermagic reference scenario")
        reference_id = next(iter(required))
        loaded = load_reference_report(reference_report, reference_id)
        # Такую смесь фронтендов отвергнет matrix-report; не занимаем run_id и не начинаем сборку.
        if frontend in {"sh", "bat"} and loaded.get("frontend") != frontend:
            raise ValueError("reference frontend does not match the current run")
        references[reference_id] = loaded["reports"]
        reference_evidence.append({"scenario_id": reference_id, "report": loaded["path"],
                                  "image_sha256": loaded["image_sha256"]})
    root = acceptance_run_dir(run_id, create=True)
    launcher = {"bat": "_Builder.bat", "sh": "_Builder.sh", "compose": "docker compose"}[frontend]
    acceptance_progress(tr("accept_progress_start", run=run_id, scenario=scenario_id, launcher=launcher))
    acceptance_progress(tr("accept_phase_inputs_start"))
    routerfw = routerfw_build_provenance()
    preflights = {}
    for scenario in selected:
        scenario_key = scenario["id"]
        saved = prior_entries.get(scenario_key, {}).get("preflight") if scenario_key in reusable_scenarios else None
        if prior_preflight_is_bound(scenario, saved):
            # A resume re-audits the immutable build inputs already accepted at
            # build time; mutable remote feeds are not silently re-resolved.
            preflights[scenario_key] = copy.deepcopy(saved)
        else:
            with acceptance_phase(tr("accept_phase_preflight", scenario=scenario_key)):
                preflights[scenario_key] = preflight(scenario_key, online=True)
        acceptance_progress(f"{scenario_key}: {preflights[scenario_key]['status']}")
    results = []
    def save_sh_progress(active=None, state="IN_PROGRESS"):
        if frontend == "sh":
            write_json(root / "progress.json", {
                "run_id": run_id, "frontend": frontend, "active_scenario": active,
                "state": state,
                "preflight": {key: item["status"] for key, item in preflights.items()},
                "completed": {item["scenario_id"]: item["status"] for item in results},
            })

    def save_sh_checkpoint(active=None):
        if frontend != "sh":
            return
        checkpoint = {
            "schema": 1, "type": "acceptance-run", "run_id": run_id, "frontend": frontend,
            "routerfw": routerfw,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "routerfw_end": None, "provenance_finalized": False,
            "scenarios": copy.deepcopy(results), "reference_evidence": copy.deepcopy(reference_evidence),
            "duration_ms": round((perf_counter() - started) * 1000), "status": "IN_PROGRESS",
        }
        write_json(root / "run.json", checkpoint)
        write_summary(root / "summary.md", checkpoint)
        save_sh_progress(active, "IN_PROGRESS")
    # A representative run is all-or-nothing at preflight: never start R01 while
    # later scenarios are known to be missing their immutable inputs.
    blocked_series = scenario_id == "representative" and any(item["status"] != "READY" for item in preflights.values())
    if scenario_id != "representative":
        required = set(selected[0].get("requires_scenarios", []))
        blocked_series = not required.issubset(references)
    if frontend == "sh":
        # Persist an empty checkpoint before the first build. If the host or
        # process stops mid-build, resume can still identify this SH run and
        # will rebuild the active scenario because it has no completed entry.
        save_sh_checkpoint(selected[0]["id"] if selected else None)
    for scenario in selected:
        save_sh_progress(scenario["id"])
        check = preflights[scenario["id"]]
        if check["status"] == "READY" and not blocked_series:
            missing_reference = [item["scenario"] for item in scenario.get("postconditions", [])
                                 if item.get("type") == "kernel_abi_differs_from"
                                 and item.get("scenario") not in references]
            if missing_reference:
                result = {"scenario_id": scenario["id"], "status": "BLOCKED", "phase": "dependency",
                          "reason": "requires successful reference scenario(s): " + ", ".join(missing_reference)}
                if frontend == "compose":
                    blocked_series = True
                results.append(result)
                save_sh_checkpoint()
                continue
            if scenario["id"] not in reusable_scenarios:
                acceptance_progress(tr("accept_phase_build", scenario=scenario["id"], launcher=launcher))
            if frontend in {"sh", "bat"}:
                result = run_build_scenario(scenario, root, references, frontend=frontend,
                                           reuse_from=reusable_scenarios.get(scenario["id"]))
            else:
                result = run_build_scenario(scenario, root, references)
            origin = reusable_scenarios.get(scenario["id"])
            if origin:
                # Legacy saved runs may have no producer identity.
                prior = prior_entries[scenario["id"]]
                result["producer"] = prior.get("producer")
            else:
                result["producer"] = routerfw.get("producer")
            result["evaluator"] = routerfw.get("evaluator")
            result["preflight"] = check
            results.append(result)
            save_sh_checkpoint()
            if result["status"] == "PASS":
                references[scenario["id"]] = [
                    json.loads((ROOT / image["audit_report"]).read_text(encoding="utf-8"))
                    for image in result.get("images", []) if image.get("audit_report")
                ]
            elif frontend == "compose":
                blocked_series = True
        else:
            status = check["status"] if check["status"] != "READY" else "BLOCKED"
            if check["status"] != "READY":
                reason = {"FAIL": "preflight verification failed",
                          "BLOCKED": "preflight blockers prevent an isolated build",
                          "UNVERIFIED": "preflight evidence is incomplete"}.get(status, "")
            elif scenario_id != "representative" and scenario.get("requires_scenarios"):
                reason = "scenario dependencies require a representative sequence: " + ", ".join(
                    scenario["requires_scenarios"])
            elif scenario_id == "representative" and any(
                    item["status"] != "READY" for item in preflights.values()):
                reason = "another representative scenario failed preflight; no builds were started"
            else:
                reason = "a preceding acceptance scenario did not PASS; remaining builds were stopped"
            results.append({"scenario_id": scenario["id"], "status": status, "phase": "preflight",
                            "preflight": check, "reason": reason})
            save_sh_checkpoint()
    statuses = [item["status"] for item in results]
    acceptance_progress(tr("accept_phase_inputs_end"))
    final_identity = routerfw_build_provenance()
    provenance_finalized = _same_routerfw_identity(routerfw, final_identity)
    report = {"schema": 1, "type": "acceptance-run", "run_id": run_id, "frontend": frontend,
              "routerfw": routerfw,
              "routerfw_end": final_identity, "provenance_finalized": provenance_finalized,
              "generated_at": datetime.now(timezone.utc).isoformat(), "scenarios": results,
              "reference_evidence": reference_evidence,
              "duration_ms": round((perf_counter() - started) * 1000),
              "status": "FAIL" if "FAIL" in statuses else
                       "BLOCKED" if "BLOCKED" in statuses else
                       "UNVERIFIED" if "UNVERIFIED" in statuses else "PASS"}
    if not provenance_finalized:
        report["status"] = "FAIL"
        report["reason"] = "routerFW build inputs changed during acceptance"
    write_json(root / "run.json", report)
    write_summary(root / "summary.md", report)
    save_sh_progress(state="COMPLETE")
    return report


def write_json(path, value):
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    resolved = path.resolve()
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError("output path must remain inside the repository")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    temp = resolved.with_name(resolved.name + f".{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(resolved)
    finally:
        temp.unlink(missing_ok=True)
    return resolved


def write_summary(path, report):
    lines = [f"# Acceptance {report['run_id']}", "", f"Status: **{report['status']}**",
             f"Duration: {report.get('duration_ms', 0)} ms", ""]
    for scenario in report.get("scenarios", []):
        lines.append(f"## {scenario.get('scenario_id', 'unknown')}: {scenario.get('status', 'unknown')}")
        if scenario.get("reason"):
            lines.extend(("", scenario["reason"]))
        if scenario.get("build_log"):
            lines.append(f"Build log: `{scenario['build_log']}`")
        for phase in scenario.get("phase_times_ms", []):
            lines.append(f"- {phase['duration_ms']} ms | {phase['phase']}")
        for phase in scenario.get("slowest_phases", []):
            lines.append(f"- TOP {phase['duration_ms']} ms | {phase['phase']}")
        for delta in scenario.get("cache_deltas", []):
            lines.append(f"- {delta}")
        if scenario.get("output_collection"):
            lines.append(f"Output collection: `{scenario['output_collection']}`")
        for image in scenario.get("images", []):
            lines.append(f"- {image.get('status', 'unknown')} | {image.get('image', '')} | "
                         f"{image.get('duration_ms', 0)} ms | SHA256 {image.get('sha256', 'unavailable')}")
        lines.append("")
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError("summary output path must remain inside the repository")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    temp = resolved.with_name(resolved.name + f".{os.getpid()}.tmp")
    try:
        temp.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        temp.replace(resolved)
    finally:
        temp.unlink(missing_ok=True)
    return resolved


def interactive_args():
    from audit_firmware import choose

    actions = {
        tr("exit"): None,
        tr("accept_matrix"): "matrix-report",
        tr("accept_plan"): "plan",
        tr("accept_preflight"): "preflight",
        tr("accept_smoke"): "smoke",
        tr("accept_report"): "report",
        tr("accept_run"): "run",
    }
    command = actions[choose(tr("accept_pick_action"), list(actions))]
    if command is None:
        return None
    argv = [command]
    if command in {"preflight", "run"}:
        scenarios = {f"{entry['id']}  {entry['profile']}": entry["id"]
                     for entry in load_scenarios()["scenarios"]}
        argv.append(scenarios[choose(tr("accept_pick_scenario"), list(scenarios))])
    if command == "preflight" and choose(tr("accept_pick_connectivity"), [tr("accept_offline"), tr("accept_online")]) == tr("accept_offline"):
        argv.append("--offline")
    if command == "report":
        runs = sorted(path.parent.name for path in (ROOT / "artifacts/acceptance").glob("*/run.json"))
        argv.append(choose(tr("accept_pick_report"), runs))
    if command in {"run", "smoke"}:
        title = tr("accept_confirm_run", scenario=argv[1]) if command == "run" else tr("accept_confirm_smoke")
        if choose(title, [tr("cancel"), tr("start")]) == tr("cancel"):
            return None
    if command == "run":
        reference = input(tr("accept_reference_path") + " ").strip()
        if reference:
            argv.extend(["--reference-report", reference])
    return argv


def main(argv=None):
    with using_locale(locale_option(argv)):
        return _main(argv)


def _main(argv):
    parser = argparse.ArgumentParser(description=tr("accept_desc"))
    add_locale_option(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan_parser = subparsers.add_parser("plan", help=tr("accept_plan"))
    plan_parser.add_argument("--output", type=Path, default=Path("artifacts/acceptance/coverage_plan.json"))
    preflight_parser = subparsers.add_parser("preflight", help=tr("accept_preflight"))
    preflight_parser.add_argument("scenario", help=tr("accept_help_scenario"))
    preflight_parser.add_argument("--offline", action="store_true", help=tr("accept_help_offline"))
    preflight_parser.add_argument("--output", type=Path)
    smoke_parser = subparsers.add_parser("smoke", help=tr("accept_smoke"))
    smoke_parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("smoke-%Y%m%dT%H%M%SZ"))
    run_parser = subparsers.add_parser("run", help=tr("accept_run"))
    run_parser.add_argument("scenario", help=tr("accept_help_run_scenario"))
    run_parser.add_argument("--frontend", choices=("compose", "sh", "bat"), default="compose",
                            help=tr("accept_help_frontend"))
    run_parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ"))
    run_parser.add_argument("--output", type=Path)
    run_parser.add_argument("--reference-report", type=Path,
                            help=tr("accept_help_reference"))
    run_parser.add_argument("--resume-from",
                            help=tr("accept_help_resume"))
    report_parser = subparsers.add_parser("report", help=tr("accept_report"))
    report_parser.add_argument("run_id")
    matrix_parser = subparsers.add_parser("matrix-report", help=tr("accept_matrix"))
    matrix_parser.add_argument("--frontend", choices=("compose", "sh", "bat"), default="compose")
    matrix_parser.add_argument("--output", type=Path)
    if argv is None and len(sys.argv) == 1 and sys.stdin.isatty():
        try:
            argv = interactive_args()
        except (EOFError, KeyboardInterrupt):
            return 130
        except (OSError, ValueError) as error:
            parser.exit(2, f"ERROR | acceptance | {error}\n")
        if argv is None:
            return 0
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            result = build_plan()
            path = write_json(args.output, result)
            print(json.dumps({"inventory_status": "COMPLETE", "acceptance_verdict": "not evaluated",
                              "output": relative(path), "collections": result["collection_count"],
                              "builder_profile_pairs": result["builder_profile_pair_count"],
                              "audit_reports": result["audit_report_count"]}, indent=2))
            return 0
        if args.command == "matrix-report":
            result = finalize_matrix(args.frontend)
            default_report = ("final-matrix.json" if args.frontend == "compose"
                              else f"final-matrix-{args.frontend}.json")
            path = write_json(args.output or ROOT / "artifacts" / "acceptance" / default_report, result)
            summary = ["# Representative acceptance matrix", "",
                       f"Historical acceptance: **{result['historical_acceptance']['status']}**",
                       f"Current source acceptance: **{result['current_source_acceptance']['status']}**",
                       f"Current Image Builder acceptance: **{result['current_imagebuilder_acceptance']['status']}**",
                       f"Current representative acceptance: **{result['current_representative_acceptance']['status']}**",
                       f"Prebuilt release gate: **{result['prebuilt_release_gate']['status']}**",
                       f"Current profile revisions: **{result['current_profile_matrix']['status']}**",
                       f"Modern matrix: **{result['modern_supported_matrix']['status']}** "
                       f"({result['modern_supported_matrix']['direct_pass']} PASS, "
                       f"{result['modern_supported_matrix']['verified_recheck']} VERIFIED_RECHECK)",
                       f"Full legacy matrix: **{result['full_legacy_matrix']['status']}**", ""]
            for item in result["scenarios"]:
                summary.append(f"- {item['scenario_id']}: {item['status']} — "
                               f"{item['source_run'] or item['reason']}")
                if (item["actual"] or {}).get("profile_revision") == "historical":
                    summary.append("  - Verified against a pinned historical profile revision.")
                latest = item["latest_eligible_run"]
                if latest and latest["path"] != item["source_run"]:
                    summary.append(f"  - Newer eligible run: {latest['status']} — {latest['path']}")
            summary.extend(["", "## Coverage exceptions", ""])
            summary.extend(f"- {item}" for item in result["coverage_exceptions"])
            summary_path = path.with_suffix(".md")
            summary_path.write_text("\n".join(summary) + "\n", encoding="utf-8")
            print(json.dumps({"acceptance_verdict": result["acceptance_verdict"],
                              **{key: result[key] for key in ("historical_acceptance",
                                 "current_source_acceptance", "current_imagebuilder_acceptance",
                                 "current_representative_acceptance", "prebuilt_release_gate")},
                              "output": relative(path), "summary": relative(summary_path),
                              "counts": result["counts"]}, indent=2, sort_keys=True))
            return 0
        if args.command == "preflight":
            with acceptance_phase(tr("accept_phase_preflight", scenario=args.scenario)):
                result = preflight(args.scenario, online=not args.offline)
            if args.output:
                path = write_json(args.output, result)
                result["output"] = relative(path)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["status"] == "READY" else 1
        if args.command == "smoke":
            result = smoke_run(args.run_id)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["status"] == "PASS" else 1
        if args.command == "report":
            result = read_run_report(args.run_id)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result.get("status") == "PASS" else 1
        if args.command == "run":
            result = run_acceptance(args.scenario, args.run_id, args.reference_report,
                                    frontend=args.frontend, resume_from=args.resume_from)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["status"] == "PASS" else 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(2, f"ERROR | acceptance | {error}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
