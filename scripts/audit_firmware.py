#!/usr/bin/env python3
# file: scripts/audit_firmware.py
"""Inspect one firmware image by extracting its rootfs in a disposable Docker container."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from functools import partial
from system.lang.operator import add_locale_option, locale_option, text, using_locale

tr = partial(text, domain="audit")
AUDIT_DIR = Path(__file__).resolve().parent / "firmware_audit"
sys.path.insert(0, str(AUDIT_DIR))
from common import color_enabled, paint

IMAGE_TAG = "routerfw-firmware-audit:local"
CHECKS = ("custom-files", "hooks", "packages", "vermagic", "tree", "runtime")
CHECK_LABELS = {
    "SHA256 manifest": "check_sha256",
    "profiles.json images": "check_profiles_json",
    "package manifest": "check_manifest",
    "profile packages": "check_profile_packages",
    "snapshot profile": "check_snapshot_profile",
    "current profile": "check_current_profile",
    "current custom_files": "check_current_custom",
    "current custom_patches": "check_current_patches",
    "current src_packages": "check_current_sources",
    "build config snapshot": "check_build_config",
    "profile build options": "check_profile_options",
    "custom files": "check_image_custom",
    "hooks": "check_hooks",
    "installed packages": "check_image_packages",
    "module vermagic": "check_vermagic",
    "selected firmware image": "check_image_integrity",
    "rootfs tree": "check_rootfs",
    "runtime ELF dependencies": "check_runtime",
    "external GCC runtime package": "check_gcc",
}


def check_label(check):
    return tr(CHECK_LABELS[check]) if check in CHECK_LABELS else check or tr("summary_check")


def audit_summary(report):
    results = report.get("results", [])
    passed = [item for item in results if item.get("ok") and item.get("status") == "pass"]
    warnings = [item for item in results if item.get("status") in ("warning", "unverified")]
    failures = [item for item in results if item.get("status") == "fail"
                or (not item.get("ok") and item.get("status") not in ("warning", "unverified"))]
    status = report.get("status")
    if status == "fail" or failures:
        outcome = tr("summary_fail")
    elif status == "partial":
        outcome = tr("summary_partial")
    elif warnings:
        outcome = tr("summary_warnings")
    else:
        outcome = tr("summary_pass")
    lines = [
        tr("summary_outcome", outcome=outcome),
        tr("summary_counts", total=len(results), passed=len(passed), warnings=len(warnings), failures=len(failures)),
        tr("summary_profile", profile=report.get("profile_id", tr("not_set"))),
        tr("summary_mode", mode={"sourcebuilder": "Source Builder", "imagebuilder": "Image Builder"}.get(
            report.get("mode"), tr("not_set"))),
        tr("summary_image", image=report.get("image", tr("not_set"))),
    ]
    tree = next((item for item in results if item.get("check") == "rootfs tree"), None)
    if tree:
        count = re.search(r"(\d+) entries", tree.get("detail", ""))
        if count:
            lines.append(tr("summary_rootfs", count=f"{int(count.group(1)):,}".replace(",", " ")))
    if warnings:
        lines.append(tr("summary_warning_title"))
        for item in warnings:
            label = check_label(item.get("check"))
            detail = item.get("detail", "")
            if item.get("check") == "current profile" and detail.startswith("profile drift:"):
                detail = tr("summary_profile_drift")
            elif item.get("status") == "unverified":
                detail = tr("summary_unverified", detail=detail)
            lines.append(f"  • {label}: {detail}")
    if failures:
        lines.append(tr("summary_failure_title"))
        for item in failures:
            label = check_label(item.get("check"))
            lines.append(f"  • {label}: {item.get('detail', '')}")
    return lines


def display_path(path):
    path = Path(path).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def collections():
    result = []
    for mode in ("imagebuilder", "sourcebuilder"):
        root = ROOT / "firmware_output" / mode
        if root.is_dir():
            result.extend(path for path in root.glob("*/*") if path.is_dir())
    return sorted(result, key=lambda path: path.stat().st_mtime, reverse=True)


def profile_ids():
    return sorted(path.stem for path in (ROOT / "profiles").glob("*.conf"))


def choose(title, choices, default=None):
    if not choices:
        raise ValueError(tr("choose_no_options", title=title))
    if default is None:
        default = choices[0]
    colors = color_enabled()
    print(paint(title, "cyan", colors))
    for index, value in enumerate(choices, 1):
        suffix = tr("default") if value == default else ""
        print(f"{paint(f'{index:2}.', 'blue', colors)} {paint(value, 'green' if value == default else 'cyan', colors)}{suffix}")
    prompt = tr("choose_number" if default in choices else "choose_number_required")
    raw = input(paint(prompt, "yellow", colors) + " ").strip()
    if not raw and default in choices:
        return default
    try:
        index = int(raw)
        if 1 <= index <= len(choices):
            return choices[index - 1]
    except (ValueError, IndexError):
        pass
    raise ValueError(tr("bad_choice"))


def image_candidates(collection, profile_id=None, *, prefer_sysupgrade=True):
    collection = Path(collection)
    metadata_path = collection / "profiles.json"
    preferred = []
    if metadata_path.is_file():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            profiles = metadata.get("profiles", {}) if isinstance(metadata, dict) else {}
            profile = profile_id
            if not profile:
                snapshot = json.loads((collection / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
                profile = ((snapshot.get("target_profile") or snapshot.get("profile_id"))
                           if isinstance(snapshot, dict) else None)
            profile_data = profiles.get(profile) if isinstance(profiles, dict) and profile else None
            images = profile_data.get("images") if isinstance(profile_data, dict) else None
            if isinstance(images, list):
                preferred = [item.get("name") for item in images
                             if isinstance(item, dict) and isinstance(item.get("name"), str)]
        except (OSError, ValueError, TypeError, AttributeError):
            preferred = []
    candidates = {collection / name for name in preferred
                  if Path(name).name == name and (collection / name).is_file()
                  and not (collection / name).is_symlink()}
    if not candidates:
        candidates = {path for path in collection.iterdir()
                      if path.is_file() and not path.is_symlink()
                      and "sysupgrade" in path.name.lower()
                      and path.name.lower().endswith((".itb", ".bin", ".img", ".img.gz",
                                                     ".tar", ".tar.gz", ".trx", ".ubi"))}
    upgrades = {path for path in candidates if prefer_sysupgrade and "sysupgrade" in path.name.lower()}
    return sorted(upgrades or candidates)


def select_checks():
    items = [tr(key) for key in ("audit_full", "audit_custom", "audit_packages", "audit_vermagic",
                                 "audit_tree", "audit_runtime")]
    selected = choose(tr("audit_choose_checks"), items, items[0])
    return {
        items[0]: CHECKS,
        items[1]: ("custom-files", "hooks", "tree"),
        items[2]: ("packages", "tree"),
        items[3]: ("vermagic", "tree"),
        items[4]: ("tree",),
        items[5]: ("runtime", "tree"),
    }[selected]


def interactive():
    available = collections()
    labels = [path.relative_to(ROOT).as_posix() for path in available]
    collection = ROOT / choose(tr("audit_choose_collection"), labels)
    profiles = profile_ids()
    build_snapshot = collection / "routerfw-build-snapshot.json"
    try:
        snapshot = json.loads(build_snapshot.read_text(encoding="utf-8"))
        preferred_profile = snapshot.get("profile_id") if isinstance(snapshot, dict) else None
    except (OSError, ValueError):
        preferred_profile = None
    profile = choose(tr("audit_choose_profile"), profiles, preferred_profile) if profiles else None
    candidates = image_candidates(collection, profile)
    if not candidates:
        raise ValueError(tr("audit_no_image"))
    image = Path(choose(tr("audit_choose_image"), [item.name for item in candidates], candidates[0].name))
    checks = select_checks()
    return collection, image, profile, checks


def docker_path(path, docker_cli):
    if docker_cli == "docker.exe" and sys.platform == "linux":
        return subprocess.check_output(["wslpath", "-w", str(path)], text=True).rstrip("\r\n")
    return str(path)


def ensure_docker_image(docker_cli="docker"):
    print(paint("[DOCKER]", "blue") + " " + tr("audit_docker_check"))
    command = [docker_cli, "build", "--quiet", "--tag", IMAGE_TAG,
               "--file", docker_path(AUDIT_DIR / "Dockerfile", docker_cli), docker_path(AUDIT_DIR, docker_cli)]
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, command, result.stdout, result.stderr)
    print(paint("[DOCKER] " + tr("audit_docker_ready"), "blue"))


def run(collection, image, profile_id=None, checks=CHECKS, report_dir=None, strict_profile=False,
        repo_root=None, package_manifest=None, *, docker_cli="docker"):
    collection, image = Path(collection).resolve(), Path(image).resolve()
    if image.parent != collection or not image.is_file():
        raise ValueError(tr("audit_invalid_image"))
    if not profile_id:
        snapshot = json.loads((collection / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
        profile_id = snapshot.get("profile_id") if isinstance(snapshot, dict) else None
    if not isinstance(profile_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", profile_id) or ".." in profile_id:
        raise ValueError(tr("audit_invalid_profile"))
    audit_root = Path(repo_root).resolve() if repo_root else ROOT
    if repo_root and (not audit_root.is_relative_to(ROOT.resolve()) or
                      not (audit_root / "profiles" / f"{profile_id}.conf").is_file()):
        raise ValueError("Acceptance audit root must be inside the repository and contain the frozen profile")
    report_dir = Path(report_dir) if report_dir else ROOT / "artifacts" / "firmware_audit"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{profile_id}-{image.stem}-{stamp}")
    container_name = f"routerfw-audit-{os.getpid()}-{stamp}"
    report_name, tree_name = f"{stem}.json", f"{stem}.rootfs-tree.json"
    ensure_docker_image(docker_cli)
    mounts = [
        (ROOT / "scripts" / "validate_build.py", "/repo/scripts/validate_build.py"),
        (audit_root / "profiles", "/repo/profiles"),
    ]
    if package_manifest is not None:
        package_manifest = Path(package_manifest)
        allowed = (ROOT / "tests" / "acceptance" / "fixtures").resolve()
        if (package_manifest.is_symlink() or not package_manifest.is_file() or
                not package_manifest.resolve().is_relative_to(allowed)):
            raise ValueError("Package manifest fixture must be a regular file inside acceptance fixtures")
        mounts.append((package_manifest, "/manifest/package.manifest"))
    for label in ("custom_files", "custom_patches", "src_packages", "custom_packages"):
        source = audit_root / label / profile_id
        if source.is_dir():
            mounts.append((source, f"/repo/{label}/{profile_id}"))
    for source, _ in mounts:
        if not source.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError(f"Audit input escapes repository: {source}")
    command = [docker_cli, "run", "--rm", "--name", container_name, "--read-only", "--network", "none",
               "--memory=4g", "--memory-swap=4g", "--cpus=2", "--pids-limit=128",
               "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
               "--cap-add", "DAC_OVERRIDE", "--cap-add", "MKNOD", "--tmpfs",
               "/work:rw,nosuid,nodev,size=2g,mode=1777",
               "--tmpfs", "/tmp:rw,nosuid,nodev,size=16m,mode=1777",
               *[value for source, target in mounts
                 for value in ("--mount", f"type=bind,source={docker_path(source.resolve(), docker_cli)},target={target},readonly")],
               "--mount", f"type=bind,source={docker_path(collection, docker_cli)},target=/input,readonly",
               "--mount", f"type=bind,source={docker_path(report_dir.resolve(), docker_cli)},target=/reports",
               IMAGE_TAG, "--image", f"/input/{image.name}", "--artifact-dir", "/input",
               "--repo", "/repo", "--profile-id", profile_id,
               "--checks", *checks, "--report", f"/reports/{report_name}",
               "--tree-report", f"/reports/{tree_name}"]
    if package_manifest is not None:
        command.extend(("--package-manifest", "/manifest/package.manifest"))
    try:
        collection_ref = collection.relative_to(ROOT).as_posix()
    except ValueError:
        collection_ref = None
    if collection_ref:
        command.extend(("--collection", collection_ref))
    if color_enabled():
        command.append("--color")
    if strict_profile:
        command.append("--strict-profile")
    try:
        result = subprocess.run(command, text=True, errors="replace", timeout=900)
    except subprocess.TimeoutExpired:
        subprocess.run([docker_cli, "rm", "--force", container_name],
                       capture_output=True, text=True, errors="replace")
        raise
    report_path = report_dir.resolve() / report_name
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(paint(tr("audit_report_failed"), "red"))
        return result.returncode or 2
    print("\n" + paint(tr("audit_report_title"), "cyan"))
    section_color = None
    for index, line in enumerate(audit_summary(report)):
        color = None
        if index == 0:
            failed = tr("summary_outcome", outcome=tr("summary_fail"))
            passed = tr("summary_outcome", outcome=tr("summary_pass"))
            color = "red" if line == failed else "green" if line == passed else "yellow"
        elif line == tr("summary_warning_title"):
            section_color, color = "yellow", "yellow"
        elif line == tr("summary_failure_title"):
            section_color, color = "red", "red"
        elif line.startswith("  •"):
            color = section_color
        print(paint(line, color) if color else line)
    print(f"{paint(tr('audit_report_path'), 'green')} {paint(display_path(report_path), 'cyan')}")
    if "tree" in checks and report.get("rootfs_tree_sha256"):
        print(f"{paint(tr('audit_tree_path'), 'green')} {paint(display_path(report_dir.resolve() / tree_name), 'cyan')}")
    return result.returncode


def main(argv=None):
    with using_locale(locale_option(argv)):
        return _main(argv)


def _main(argv):
    parser = argparse.ArgumentParser(description=tr("audit_desc"))
    add_locale_option(parser)
    parser.add_argument("collection", nargs="?", type=Path, help=tr("audit_help_collection"))
    parser.add_argument("--image", type=Path, help=tr("audit_help_image"))
    parser.add_argument("--non-interactive", action="store_true",
                        help=tr("audit_help_noninteractive"))
    parser.add_argument("--profile", help=tr("audit_help_profile"))
    parser.add_argument("--strict-profile", action="store_true",
                        help=tr("audit_help_strict"))
    parser.add_argument("--checks", nargs="+", choices=CHECKS, default=None, help=tr("audit_help_checks"))
    parser.add_argument("--report-dir", type=Path, help=tr("audit_help_report"))
    args = parser.parse_args(argv)
    if args.non_interactive and args.collection is None:
        parser.error(tr("audit_requires_collection"))
    try:
        if args.collection is None:
            collection, image, profile, checks = interactive()
            return run(collection, collection / image, profile, checks, args.report_dir, args.strict_profile)
        source = args.collection if args.collection.is_absolute() else ROOT / args.collection
        if source.is_file():
            if args.image:
                raise ValueError(tr("audit_either_image"))
            image, collection = source.resolve(), source.resolve().parent
        else:
            collection = source.resolve()
            profile = args.profile
            candidates = image_candidates(collection, profile)
            if args.image:
                image = args.image if args.image.is_absolute() else collection / args.image
            elif len(candidates) == 1:
                image = candidates[0]
            elif candidates and not args.non_interactive:
                image = collection / choose(tr("audit_choose_image"), [item.name for item in candidates], candidates[0].name)
            else:
                raise ValueError(tr("audit_ambiguous_image"))
        return run(collection, image, args.profile, args.checks or CHECKS, args.report_dir, args.strict_profile)
    except (EOFError, KeyboardInterrupt):
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        enabled = color_enabled(sys.stderr)
        print(f"{paint('ERROR', 'red', enabled)} | firmware audit | {error}", file=sys.stderr)
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr.rstrip(), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
