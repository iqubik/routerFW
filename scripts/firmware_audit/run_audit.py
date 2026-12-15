#!/usr/bin/env python3
# file: scripts/firmware_audit/run_audit.py
"""Run all selected checks inside the disposable firmware-audit container."""
import argparse
import json
import re
from pathlib import Path
import tempfile
import sys
import tarfile

sys.dont_write_bytecode = True

from check_custom_files import audit as check_custom_files
from check_hooks import audit as check_hooks
from check_packages import audit as check_packages, installed_packages, installed_providers
from check_vermagic import audit as check_vermagic
from check_runtime import audit as check_runtime, audit_external_toolchain_package
from common import load_json, paint, sha256
from extract_rootfs import extract, _root_candidate
from snapshot_rootfs import snapshot


def audit_selected_image(image, metadata, snapshot_data, profile_id, repo):
    if (isinstance(snapshot_data, dict) and snapshot_data.get("profile_id")
            and snapshot_data.get("profile_id") != profile_id):
        return {"check": "selected firmware image", "ok": False, "status": "unverified",
                "detail": "build snapshot profile identity differs"}
    snapshot_data = snapshot_data if isinstance(snapshot_data, dict) else {}
    target_id = snapshot_data.get("target_profile")
    if not isinstance(target_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", target_id):
        profile = Path(repo) / "profiles" / (profile_id + ".conf")
        if (snapshot_data.get("profile_id") == profile_id and profile.is_file()
                and sha256(profile) == snapshot_data.get("profile_sha256")):
            from validate_build import profile_values
            target_id = profile_values(profile).get("TARGET_PROFILE")
        if not isinstance(target_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", target_id):
            from validate_build import image_target_profile
            target_id = image_target_profile(metadata, image)
            inferred = target_id is not None
        else:
            inferred = False
    else:
        inferred = False
    if not isinstance(target_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", target_id):
        return {"check": "selected firmware image", "ok": False, "status": "unverified",
                "detail": "build-time TARGET_PROFILE is unknown; rebuild to enable exact binding"}
    profiles = metadata.get("profiles") if isinstance(metadata, dict) else None
    selected = profiles.get(target_id) if isinstance(profiles, dict) else None
    images = selected.get("images") if isinstance(selected, dict) else None
    if not isinstance(images, list):
        return {"check": "selected firmware image", "ok": False, "status": "fail",
                "detail": f"build-time device {target_id!r} is absent/invalid in profiles.json"}
    matches = [entry for entry in images if isinstance(entry, dict)
               and entry.get("name") == Path(image).name]
    size_matches = (len(matches) == 1 and
                    ("size" not in matches[0] or
                     (type(matches[0].get("size")) is int
                      and Path(image).stat().st_size == matches[0]["size"])))
    hash_matches = (len(matches) == 1 and isinstance(matches[0].get("sha256"), str)
                    and Path(image).is_file()
                    and sha256(image).lower() == matches[0]["sha256"].lower())
    ok = size_matches and hash_matches
    return {"check": "selected firmware image", "ok": bool(ok),
            "status": "pass" if ok else "fail",
            "detail": f"{'uniquely inferred from profiles.json' if inferred else 'bound to build-time device'} {target_id!r}; "
                      + ("SHA256 and declared size match" if ok else "image missing, duplicated, or hash/size differs")}


def _image_metadata_entries(metadata):
    profiles = metadata.get("profiles") if isinstance(metadata, dict) else None
    if not isinstance(profiles, dict):
        return
    for target in profiles.values():
        images = target.get("images") if isinstance(target, dict) else None
        if not isinstance(images, list):
            continue
        for entry in images:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                yield target, entry


def audit_image_kind(image, metadata, selected_result):
    # Имя само по себе не доказывает тип; требуется успешная привязка
    # профиля, имени и хеша, а в метаданных не должно быть двусмысленности.
    if selected_result.get("status") != "pass":
        return "persistent"
    entries = [entry for _, entry in _image_metadata_entries(metadata)
               if entry["name"] == Path(image).name]
    if len(entries) != 1:
        return "persistent"
    kind = entries[0].get("type")
    is_rescue = (isinstance(kind, str)
                 and re.fullmatch(r"initramfs(?:[-.][A-Za-z0-9._-]+)?", kind, re.IGNORECASE)
                 and re.search(r"(?:^|-)initramfs(?:[-.]|$)", Path(image).name, re.IGNORECASE))
    return "rescue-initramfs" if is_rescue else "persistent"


def select_package_manifest(artifact_dir, image, kind, explicit=None, metadata=None):
    if explicit is not None:
        return explicit
    artifact_dir, image = Path(artifact_dir), Path(image)
    # Не угадываем цель по одному совпадающему префиксу: полное имя
    # образа и имя без последнего расширения должны указывать ровно на один файл.
    exact_names = {image.name + ".manifest", image.stem + ".manifest"}
    manifests = sorted(path for path in artifact_dir.glob("*.manifest")
                       if path.is_file() and not path.is_symlink())
    exact = [path for path in manifests if path.name in exact_names]
    if exact or kind == "rescue-initramfs":
        return exact[0] if len(exact) == 1 else None
    entries = list(_image_metadata_entries(metadata))
    target_prefixes = {target.get("image_prefix") for target, entry in entries
                       if entry["name"] == image.name and isinstance(target.get("image_prefix"), str)}
    target = [path for path in manifests if path.stem in target_prefixes]
    if target:
        return target[0] if len(target) == 1 else None
    image_specific = {name for _, entry in entries
                      for name in (entry["name"] + ".manifest", Path(entry["name"]).stem + ".manifest")}
    other_targets = {target.get("image_prefix") for target, _ in entries
                     if isinstance(target.get("image_prefix"), str)} - target_prefixes
    generic = [path for path in manifests if path.name not in image_specific and path.stem not in other_targets]
    return generic[0] if len(generic) == 1 else None


def _unverified(name, reason):
    return {"check": name, "ok": False, "status": "unverified", "detail": reason}


def audit_rootfs_identity(rootfs):
    ok = _root_candidate(rootfs)
    return {"check": "OpenWrt rootfs identity", "ok": bool(ok),
            "status": "pass" if ok else "unverified",
            "detail": "recognized OpenWrt rootfs marker" if ok else
                      "no recognizable OpenWrt rootfs marker inside extracted content"}


def audit_status(results):
    if any(item.get("status") == "fail" for item in results):
        return "fail"
    if any(item.get("status") == "unverified" for item in results):
        return "partial"
    return "pass"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--package-manifest", type=Path,
                        help="image-specific package manifest supplied by a locked acceptance fixture")
    parser.add_argument("--collection", help="repository-relative source collection for report provenance")
    parser.add_argument("--strict-profile", action="store_true")
    parser.add_argument("--color", action="store_true", help="emit ANSI colors for an interactive host terminal")
    parser.add_argument("--checks", nargs="+",
                        choices=("custom-files", "hooks", "packages", "vermagic", "tree", "runtime"),
                        required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--tree-report", type=Path, required=True)
    args = parser.parse_args()
    try:
        image_evidence = {"name": args.image.name, "size": args.image.stat().st_size,
                          "sha256": sha256(args.image), "collection": args.collection}
        sys.path.insert(0, str(args.repo / "scripts"))
        from validate_build import verify

        with tempfile.TemporaryDirectory(prefix="routerfw-rootfs-", dir="/work") as scratch:
            snapshot_data = load_json(args.artifact_dir / "routerfw-build-snapshot.json", {})
            if not isinstance(snapshot_data, dict):
                snapshot_data = {}
            metadata = load_json(args.artifact_dir / "profiles.json", {})
            selected_result = audit_selected_image(args.image, metadata, snapshot_data,
                                                   args.profile_id, args.repo)
            kind = audit_image_kind(args.image, metadata, selected_result)
            rescue = kind == "rescue-initramfs"
            manifest = select_package_manifest(args.artifact_dir, args.image, kind,
                                               args.package_manifest, metadata)

            def verify_results(rootfs=None):
                providers = (installed_providers(rootfs, manifest)
                             if rootfs is not None and not rescue and manifest is not None else None)
                collection_checks = verify(args.artifact_dir, args.profile_id,
                                           args.strict_profile, args.image,
                                           provided_packages=providers,
                                           package_manifest=manifest, manifest_resolved=True)
                items = [{"check": name,
                         "ok": ok,
                         "status": "warning" if name.startswith("current ") and ok and "drift:" in detail else
                                   "pass" if ok else "fail",
                         "detail": detail}
                        for name, ok, detail in collection_checks
                        if not rescue or name not in ("package manifest", "current profile packages")]
                if rescue:
                    items.append({"check": "current profile packages", "ok": True, "status": "not_applicable",
                                  "detail": "persistent package selection does not apply to rescue"})
                    if manifest is None:
                        items.append(_unverified("package manifest", "no exact rescue package manifest"))
                    else:
                        nonempty = (manifest.is_file() and any(
                            line.strip() for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines()))
                        items.append({"check": "package manifest", "ok": nonempty,
                                      "status": "pass" if nonempty else "fail",
                                      "detail": f"{manifest.name}: image-specific rescue manifest"
                                                if nonempty else "rescue package manifest is missing or empty"})
                return items

            try:
                rootfs = extract(args.image, Path(scratch) / "extract")
            except (OSError, EOFError, ValueError, RuntimeError, tarfile.TarError) as error:
                results = verify_results()
                results.append({"check": "rootfs extraction", "ok": False, "status": "fail",
                                "detail": str(error)})
                results.append({"check": "OpenWrt rootfs identity", "ok": False, "status": "unverified",
                                "detail": "rootfs extraction did not complete"})
                checks = {"custom-files": "custom files", "hooks": "hooks",
                          "packages": "installed packages", "vermagic": "module vermagic",
                          "tree": "rootfs tree", "runtime": "runtime ELF dependencies",
                          "external-toolchain-package": "external GCC runtime package"}
                results.extend({"check": checks[name], "ok": False, "status": "unverified",
                                "detail": "not checked because rootfs extraction failed"}
                               for name in args.checks)
                results.append(selected_result)
                report = {"schema": 1, "image": args.image.name, "image_artifact": image_evidence,
                          "profile_id": args.profile_id,
                          "mode": snapshot_data.get("mode"), "image_kind": kind, "results": results,
                          "package_database": "not checked", "installed_software": [],
                          "status": audit_status(results), "rootfs_tree_sha256": None}
                args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                for item in results:
                    status = item["status"].upper()
                    color = {"PASS": "green", "FAIL": "red"}.get(status, "yellow")
                    print(f"{paint(status, color, args.color)} | {paint(item['check'], 'cyan', args.color)} | {item['detail']}")
                return 1
            results = verify_results(rootfs)
            results.append(audit_rootfs_identity(rootfs))
            if rescue:
                results.append(_unverified("rescue image contract", "no rescue-specific overlay contract; "
                                           "only standalone image checks are assessed"))
            if "custom-files" in args.checks:
                if rescue:
                    results.append(_unverified("custom files", "no rescue-specific overlay baseline; "
                                               "persistent firmware overlay was not used"))
                else:
                    results.append(check_custom_files(rootfs, snapshot_data,
                                                      args.repo / "custom_files", args.profile_id))
            if "hooks" in args.checks:
                if rescue:
                    results.append(_unverified("hooks", "persistent firmware hook evidence does not apply to rescue"))
                else:
                    results.append(check_hooks(snapshot_data, snapshot_data.get("mode", "sourcebuilder"),
                                               args.repo / "custom_files" / args.profile_id / "hooks.sh",
                                               args.strict_profile))
            if "packages" in args.checks:
                if manifest is None and rescue:
                    results.append(_unverified("installed packages", "no image-specific rescue package manifest; "
                                               "persistent firmware manifest was not used"))
                elif manifest is None:
                    results.append({"check": "installed packages", "ok": False, "status": "fail",
                                    "detail": "artifact collection has no unambiguous package manifest"})
                else:
                    results.append(check_packages(rootfs, manifest))
                packages, package_db = installed_packages(rootfs)
            else:
                packages, package_db = {}, "not checked"
                manifest = None
            if "vermagic" in args.checks:
                results.append(check_vermagic(rootfs, args.artifact_dir / "profiles.json"))
            results.append(selected_result)
            tree_result = None
            if "tree" in args.checks or "runtime" in args.checks:
                if not _root_candidate(rootfs):
                    if "tree" in args.checks:
                        results.append({"check": "rootfs tree", "ok": False, "status": "unverified",
                                        "detail": "extracted content has no recognizable OpenWrt rootfs marker"})
                    if "runtime" in args.checks:
                        results.append({"check": "runtime ELF dependencies", "ok": False, "status": "unverified",
                                        "detail": "runtime checks require a recognized OpenWrt rootfs"})
                else:
                    inventory_path = args.tree_report if "tree" in args.checks else Path(scratch) / "runtime-rootfs-tree.json"
                    tree_result = snapshot(rootfs, inventory_path)
                    if "tree" in args.checks:
                        results.append({"check": "rootfs tree", "ok": True, "status": "pass",
                                        "detail": f"{tree_result['entry_count']} entries; sha256={tree_result['rootfs_tree_sha256']}"})
                    if "runtime" in args.checks:
                        results.append(check_runtime(rootfs, tree_result))
                        components = snapshot_data.get("acceleration", {}).get("components", {})
                        if isinstance(components, dict) and isinstance(components.get("cross_toolchain"), dict):
                            results.append(audit_external_toolchain_package(rootfs, tree_result))
            report = {"schema": 1, "image": args.image.name, "image_artifact": image_evidence,
                      "profile_id": args.profile_id,
                      "mode": snapshot_data.get("mode"), "image_kind": kind, "results": results,
                      "package_database": package_db,
                      "package_manifest": ({"name": manifest.name, "sha256": sha256(manifest)}
                                           if manifest is not None and manifest.is_file() else None),
                      "installed_software": [{"name": name, "version": version}
                                             for name, version in sorted(packages.items())],
                      "status": audit_status(results),
                      "rootfs_tree_sha256": tree_result["rootfs_tree_sha256"] if tree_result else None}
            args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            for item in results:
                status = item["status"].upper()
                color = {"PASS": "green", "FAIL": "red"}.get(status, "yellow")
                print(f"{paint(status, color, args.color)} | {paint(item['check'], 'cyan', args.color)} | {item['detail']}")
            return 0 if report["status"] == "pass" else 1
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"{paint('ERROR', 'red', args.color)} | firmware audit | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
