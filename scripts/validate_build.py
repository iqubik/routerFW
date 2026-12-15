#!/usr/bin/env python3
"""Read-only firmware artifact checks and build-input snapshot support."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = "routerfw-build-snapshot.json"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_hash(path):
    digest = hashlib.sha256()
    if not path.exists():
        return digest.hexdigest()
    for item in sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix()):
        rel = item.relative_to(path).as_posix()
        if item.is_symlink():
            record = f"L\0{rel}\0{os.readlink(item)}\0"
            digest.update(record.encode())
        elif item.is_file():
            digest.update(f"F\0{rel}\0{sha256(item)}\0".encode())
        elif item.is_dir():
            digest.update(f"D\0{rel}\0".encode())
    return digest.hexdigest()


def profile_values(path, *, package_mode=None):
    """Read only simple profile assignments; never source/evaluate profile text."""
    values: dict[str, str] = {}
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    logical_lines = []
    pending = ""
    for line in lines:
        current = pending + line
        if current.rstrip().endswith("\\"):
            pending = current.rstrip()[:-1] + " "
            continue
        logical_lines.append(current)
        pending = ""
    if pending:
        logical_lines.append(pending)

    def package_reference(match):
        # В профиле подстановки используют только уже заданные значения.
        # IB явно сбрасывает эти переменные перед чтением профиля.
        key = match[1] or match[2]
        if key in values:
            return values[key]
        if package_mode == "imagebuilder" and key in {"IMAGE_PKGS", "PKGS", "SRC_PACKAGES"}:
            return ""
        return match[0]

    for line in logical_lines:
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not match:
            continue
        key, value = match.groups()
        value = value.strip()
        literal = value.startswith("'")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if package_mode in ("imagebuilder", "sourcebuilder") and not literal:
            value = re.sub(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))",
                           package_reference, value)
        values[key] = value
    return values


def image_target_profile(metadata, image):
    profiles = metadata.get("profiles") if isinstance(metadata, dict) else None
    image = Path(image)
    if not isinstance(profiles, dict) or not image.is_file():
        return None
    size, digest = image.stat().st_size, sha256(image).lower()
    matches = set()
    for target_id, profile in profiles.items():
        images = profile.get("images") if isinstance(profile, dict) else None
        if not isinstance(images, list):
            continue
        if any(isinstance(item, dict) and item.get("name") == image.name
               and ("size" not in item or (type(item.get("size")) is int and item["size"] == size))
               and isinstance(item.get("sha256"), str) and item["sha256"].lower() == digest
               for item in images):
            matches.add(target_id)
    return next(iter(matches)) if len(matches) == 1 else None


def profile_packages(values, mode=None):
    if mode == "imagebuilder":
        raw = values.get("IMAGE_PKGS") or values.get("PKGS", "")
    elif mode == "sourcebuilder":
        raw = values.get("SRC_PACKAGES", "")
    else:
        # У старых снимков нет mode. Сохраняем прежний разбор для них.
        raw = values.get("SRC_PACKAGES", values.get("IMAGE_PKGS", values.get("PKGS", "")))
        for _ in range(4):
            raw = re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?",
                         lambda match: values.get(match.group(1), match.group(0)), raw)
    words = raw.split()
    excluded = {word[1:] for word in words if word.startswith("-") and len(word) > 1}
    return ({word for word in words if not word.startswith("-")} - excluded, excluded)


def capture(profile, profile_id, inputs, destination):
    input_hashes = {}
    for value in inputs:
        label, raw_path = value.split("=", 1)
        input_hashes[label] = tree_hash(Path(raw_path))
    snapshot = {
        "schema": 1,
        "profile_id": profile_id,
        "profile_sha256": sha256(profile),
        "inputs": input_hashes,
    }
    target_profile = profile_values(profile).get("TARGET_PROFILE", "").strip("\"'")
    if re.fullmatch(r"[A-Za-z0-9._-]+", target_profile):
        snapshot["target_profile"] = target_profile
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def overlay_inventory(path):
    if not path:
        return None
    root = Path(path)
    entries = []
    if root.is_dir():
        for item in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            if item.is_symlink():
                entries.append({"path": item.relative_to(root).as_posix(), "type": "symlink",
                                "target": os.readlink(item), "mode": item.lstat().st_mode & 0o777})
            elif item.is_file():
                entries.append({"path": item.relative_to(root).as_posix(), "type": "file",
                                "sha256": sha256(item), "size": item.stat().st_size,
                                "mode": item.stat().st_mode & 0o777})
    return entries


def finalize(capture_file, output, mode, config, overlay=None, hook=None, hooks_executed=False):
    snapshot = json.loads(capture_file.read_text(encoding="utf-8"))
    snapshot.update({"mode": mode, "config_sha256": sha256(config) if config and config.is_file() else None})
    if overlay:
        snapshot["rootfs_overlay"] = overlay_inventory(overlay)
    if hook:
        hook = Path(hook)
        snapshot["hooks"] = {"present": hook.is_file(), "sha256": sha256(hook) if hook.is_file() else None,
                             "executed": bool(hooks_executed)}
    (output / SNAPSHOT).write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums = output / "sha256sums"
    upstream = output / ".routerfw-upstream.sha256sums"
    if checksums.is_file() and not upstream.exists():
        checksums.replace(upstream)
    entries = [path for path in output.rglob("*")
               if path.is_file() and path != checksums]
    checksums.write_text("".join(
        f"{sha256(path)} *{path.relative_to(output).as_posix()}\n"
        for path in sorted(entries, key=lambda item: item.relative_to(output).as_posix())
    ), encoding="utf-8")


def kconfig_options(text):
    """Distinguish explicitly disabled Kconfig symbols from unknown symbols."""
    options = {}
    for line in text.splitlines():
        enabled = re.fullmatch(r"\s*(CONFIG_[A-Za-z0-9_.+-]+)=(.*)", line)
        disabled = re.fullmatch(r"\s*# (CONFIG_[A-Za-z0-9_.+-]+) is not set\s*", line)
        if enabled:
            options[enabled[1]] = enabled[2]
        elif disabled:
            options[disabled[1]] = "n"
    return options


def profile_kconfig_options(text, mode):
    """Parse literal Kconfig blocks without evaluating shell expressions."""
    assignment = r"(?m)^[ \t]*(?:export[ \t]+)?SRC_EXTRA_CONFIG="
    block = re.compile(assignment + r"""('(?:[^']|'\\'')*'|"(?:[^"\\]|\\.)*"|[^\s'"#]*)[ \t]*(?:#.*)?$""")
    remainder = block.sub("", text)
    # Отдельные CONFIG_* — прежний формат; вне блока '#' является комментарием shell.
    options = kconfig_options("\n".join(line for line in remainder.splitlines()
                                         if line.lstrip().startswith("CONFIG_")))
    if mode == "imagebuilder":
        return options
    if re.search(assignment, remainder):
        raise ValueError("unsupported SRC_EXTRA_CONFIG assignment")
    matches = list(block.finditer(text))
    if matches:
        raw = matches[-1][1]
        if raw.startswith("'"):
            # Menuconfig сохраняет апостроф как POSIX-стык двух одинарных кавычек.
            raw = raw[1:-1].replace(r"'\''", "'")
        elif raw.startswith('"'):
            raw = raw[1:-1].replace(r'\"', '"')
        # Source Builder передаёт этот блок в printf %b, включая первую строку.
        if "$" in raw and not matches[-1][1].startswith("'"):
            raise ValueError("dynamic SRC_EXTRA_CONFIG cannot be verified without shell evaluation")
        options.update(kconfig_options(raw.replace(r"\n", "\n").replace(r"\r", "")))
    return options


def config_export_differences(expected, actual, output, mode):
    """Allow only explicitly understood absent symbols, with artifact evidence."""
    differences = {key for key, value in expected.items() if actual.get(key) != value}
    if mode != "sourcebuilder":
        return sorted(differences)
    names = [p.name.lower() for p in output.rglob("*")
             if p.is_file() and re.search(r"\.tar(?:\.(?:gz|bz2|xz|zst|lzma))?$|\.tgz$", p.name, re.I)]
    for key, kind in (("CONFIG_IB", "imagebuilder"), ("CONFIG_IB_STANDALONE", "imagebuilder"),
                      ("CONFIG_SDK", "sdk")):
        if expected.get(key) != "n":
            continue
        present = any(re.search(rf"(?:^|[-_]){kind}(?:[-_.]|$)", name) for name in names)
        if present and key != "CONFIG_IB_STANDALONE":
            differences.add(key)
        elif not present and key not in actual:
            differences.discard(key)
    return sorted(differences)


def matches_config_hash(path, expected):
    return (isinstance(expected, str) and re.fullmatch(r"[0-9a-fA-F]{64}", expected)
            is not None and path.is_file() and sha256(path).lower() == expected.lower())


def _checksum_entry(line):
    # GNU sha256sum ставит обратную косую перед хешем, если экранировал имя.
    # В старых снимках без такого префикса имя уже записано буквально.
    match = re.fullmatch(r"(\\?)([0-9a-fA-F]{64}) [ *](.+)", line)
    if not match:
        return None
    escaped, digest, name = match.groups()
    if escaped:
        if not re.fullmatch(r"(?:[^\\]|\\[\\nr])+", name):
            return None
        escapes = {"\\": "\\", "n": "\n", "r": "\r"}
        name = re.sub(r"\\([\\nr])", lambda m: escapes[m[1]], name)
        # В GNU-манифесте это часть имени, не разделитель каталогов Windows.
        if os.name == "nt" and "\\" in name:
            return None
    return digest, name


def verify(output, profile_id, strict_profile=False, selected_image=None, *,
           package_manifest=None, provided_packages=None, manifest_resolved=False, metadata_only=False):
    checks = []
    def add(name, ok, detail):
        checks.append((name, ok, detail))

    sums = output / "sha256sums"
    if not sums.is_file():
        add("sha256sums", False, "missing checksum manifest")
    else:
        errors = []
        covered = set()
        # Разделитель записи — LF, а не любой Unicode-разрыв внутри имени.
        lines = sums.read_text(encoding="utf-8", errors="replace").split("\n")
        if not lines[-1]:
            lines.pop()
        for line in lines:
            entry = _checksum_entry(line)
            if entry is None:
                errors.append("malformed checksum entry")
                continue
            expected, name = entry
            target = (output / name).resolve()
            if output.resolve() not in target.parents or not target.is_file():
                errors.append(f"missing/unsafe: {name}")
            elif sha256(target).lower() != expected.lower():
                errors.append(f"hash mismatch: {name}")
            else:
                covered.add(Path(name).as_posix())
        actual = {path.relative_to(output).as_posix() for path in output.rglob("*")
                  if path.is_file() and path != sums}
        absent = sorted(actual - covered)
        if absent:
            errors.append(f"not covered: {', '.join(absent)}")
        add("SHA256 manifest", not errors, "; ".join(errors) if errors else "all entries match")

    snapshot_file = output / SNAPSHOT
    snapshot_error = None
    try:
        snapshot_data = json.loads(snapshot_file.read_text(encoding="utf-8")) if snapshot_file.is_file() else {}
        if not isinstance(snapshot_data, dict):
            raise ValueError("snapshot must contain a JSON object")
    except (OSError, ValueError) as error:
        snapshot_error = str(error)
        snapshot_data = {}
    build_mode = snapshot_data.get("mode")
    profiles_json = output / "profiles.json"
    selected = None
    if profiles_json.is_file():
        try:
            metadata = json.loads(profiles_json.read_text(encoding="utf-8"))
            profile = ROOT / "profiles" / f"{profile_id}.conf" if profile_id else None
            target_id = snapshot_data.get("target_profile")
            if profile_id and snapshot_data.get("profile_id") != profile_id:
                target_id = None
            if (not isinstance(target_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", target_id)):
                target_id = None
            if (not target_id and profile_id and profile and profile.is_file()
                    and snapshot_data.get("profile_sha256") == sha256(profile)):
                target_id = profile_values(profile).get("TARGET_PROFILE")
            available = metadata.get("profiles") if isinstance(metadata, dict) else None
            if not isinstance(available, dict):
                raise ValueError("profiles.json must contain a profiles object")
            if not target_id and selected_image is not None:
                target_id = image_target_profile(metadata, selected_image)
            # An explicit profile must never silently validate an unrelated entry.
            if profile_id:
                selected = target_id if target_id in available else None
            else:
                selected = target_id if target_id in available else None
            if selected is None:
                expected = target_id or profile_id or "an image profile"
                add("profiles.json images", False,
                    f"profile {expected!r} is absent; available={sorted(available)}")
            else:
                target = available[selected]
                if not isinstance(target, dict):
                    raise ValueError(f"profiles.json profile {selected!r} must be an object")
                images = target.get("images", [])
                if not isinstance(images, list):
                    raise ValueError(f"profiles.json images for {selected!r} must be an array")
                errors = []
                for image in images:
                    if not isinstance(image, dict):
                        errors.append("malformed image metadata")
                        continue
                    name = image.get("name")
                    if not isinstance(name, str) or not name or Path(name).name != name:
                        errors.append(f"unsafe image name: {name!r}")
                        continue
                    path = output / name
                    if not path.is_file():
                        errors.append(f"missing image: {name}")
                    elif (("size" in image and (type(image.get("size")) is not int
                                                    or path.stat().st_size != image["size"]))
                          or sha256(path) != image.get("sha256")):
                        errors.append(f"size/hash differs: {name}")
                add("profiles.json images", bool(images) and not errors,
                    "; ".join(errors) if errors else f"{selected}: {len(images)} images present and match")
        except (ValueError, OSError, TypeError, AttributeError) as error:
            add("profiles.json", False, str(error))
    else:
        add("profiles.json", False, "missing")

    manifests = ([Path(package_manifest)] if package_manifest is not None else
                 [] if manifest_resolved else sorted(output.glob("*.manifest")))
    def read_quick_manifest(path):
        # Формат экспорта: непустые имена и версии, разделённые " - ".
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"invalid manifest: {path.name}")
        lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        for line in lines:
            name, sep, version = line.partition(" - ")
            if not sep or not name.strip() or not version.strip():
                raise ValueError(f"invalid manifest: {path.name}")
        if not lines:
            raise ValueError(f"empty manifest: {path.name}")
        return lines

    quick_manifest_lines = {}
    if metadata_only:
        for path in manifests:
            try:
                quick_manifest_lines[path] = read_quick_manifest(path)
            except (OSError, ValueError):
                quick_manifest_lines[path] = None

    if len(manifests) > 1:
        # Без выбора образа нельзя проверить, какому rootfs принадлежит манифест.
        # Но реально пустой или недоступный манифест не скрываем за UNVERIFIED.
        if metadata_only:
            invalid = [path.name for path in manifests if quick_manifest_lines[path] is None]
            if invalid:
                add("package manifest", False, f"invalid or empty manifests: {invalid}")
            else:
                add("package manifest", None, ", ".join(path.name for path in manifests))
        else:
            add("package manifest", False, "multiple package manifests; exact image manifest required")
    elif manifests and metadata_only and quick_manifest_lines[manifests[0]] is None:
        add("package manifest", False, f"invalid or empty manifest: {manifests[0].name}")
    elif manifests and manifests[0].is_file():
        manifest_lines = (quick_manifest_lines[manifests[0]] if metadata_only else
                          [line for line in manifests[0].read_text(encoding="utf-8", errors="replace").splitlines()
                           if line.strip()])
        entries = len(manifest_lines)
        add("package manifest", entries > 0, f"{manifests[0].name}: {entries} package entries")
        if profile_id:
            profile_file = ROOT / "profiles" / f"{profile_id}.conf"
            installed = {line.partition(" - ")[0].strip() for line in manifest_lines}
            values = profile_values(profile_file, package_mode=build_mode) if profile_file.is_file() else {}
            expected, excluded = profile_packages(values, build_mode)
            aliases = {"libgcc": ("libgcc1",), "libustream-mbedtls": ("libustream-mbedtls20201210",),
                       "libustream-openssl": ("libustream-openssl20201210",),
                       "libustream-wolfssl": ("libustream-wolfssl20201210",),
                       "dnsmasq": ("dnsmasq-full",),
                       "nftables": ("nftables-json",)}
            resolved = {name for name in expected if name in installed or any(alias in installed for alias in aliases.get(name, ()))}
            # Алиас из rootfs принимаем только для реально выбранного пакета в манифесте.
            # Проверка исключений не меняется: запрещённый пакет остаётся нарушением.
            verified_provides = {name: sorted(set(providers) & installed)
                                 for name, providers in (provided_packages or {}).items()
                                 if name in expected - resolved and set(providers) & installed}
            resolved.update(verified_provides)
            proof = (f"; confirmed Provides={verified_provides}" if verified_provides else "")
            missing, unexpected = expected - resolved, excluded & installed
            # Манифест перечисляет имена установленных пакетов, но не их Provides.
            # Без rootfs подтверждаем исключения независимо от неизвестных алиасов.
            if metadata_only and missing:
                if unexpected:
                    add("current profile packages", False,
                        f"input drift: excluded-but-present={sorted(unexpected)}")
                add("current profile packages", None, ", ".join(sorted(missing)))
            else:
                add("current profile packages", (not missing and not unexpected) or not strict_profile,
                    (f"input drift: missing={sorted(missing)} excluded-but-present={sorted(unexpected)}"
                     if missing or unexpected
                     else f"all {len(expected)} currently requested packages present; exclusions absent") + proof)
    else:
        add("package manifest", False, "no *.manifest file")

    trusted_build_config = False
    if not snapshot_file.is_file():
        add("build snapshot", False, "missing; available on builds made with this validator")
    else:
        try:
            if snapshot_error is not None:
                raise ValueError(snapshot_error)
            snapshot = snapshot_data
            if "mode" in snapshot and build_mode not in ("imagebuilder", "sourcebuilder"):
                raise ValueError("invalid snapshot builder mode")
            inputs = snapshot.get("inputs", {})
            if not isinstance(inputs, dict):
                raise ValueError("snapshot inputs must contain a JSON object")
            add("snapshot profile", profile_id is None or snapshot.get("profile_id") == profile_id,
                f"built with {snapshot.get('profile_id')}")
            if profile_id:
                profile = ROOT / "profiles" / f"{profile_id}.conf"
                current_hash = sha256(profile) if profile.is_file() else "missing"
                profile_matches = snapshot.get("profile_sha256") == current_hash
                add("current profile", profile_matches or not strict_profile,
                    "matches build-time profile" if profile_matches else "profile drift: changed since build")
                for label in ("custom_files", "custom_patches", "src_packages", "custom_packages"):
                    if label not in inputs:
                        continue
                    current_tree = tree_hash(ROOT / label / profile_id)
                    matches = inputs[label] == current_tree
                    add(f"current {label}", matches or not strict_profile,
                        "matches build-time inputs" if matches else "input drift: changed since build")
            config_name = "config.buildinfo" if (output / "config.buildinfo").is_file() else "build.config"
            config = output / config_name
            expected = snapshot.get("config_sha256")
            config_ok = matches_config_hash(config, expected)
            add("build config snapshot", config_ok,
                f"{config_name}: " + ("matches" if config_ok else "hash missing or config differs"))
            if build_mode == "sourcebuilder":
                full_config = output / "build.config"
                # Historical snapshots may have hashed build.config directly as config_sha256.
                full_hash = snapshot.get("build_config_sha256", expected)
                trusted_build_config = matches_config_hash(full_config, full_hash)
                if "build_config_sha256" in snapshot or full_config.is_file():
                    add("full Source Builder config snapshot", trusted_build_config,
                        "build.config: " + ("matches" if trusted_build_config else "hash missing or config differs"))
        except (ValueError, OSError) as error:
            add("build snapshot", False, str(error))
    if profile_id:
        profile = ROOT / "profiles" / f"{profile_id}.conf"
        config = output / ("build.config" if build_mode == "sourcebuilder" else
                           ("config.buildinfo" if (output / "config.buildinfo").is_file() else "build.config"))
        if profile.is_file() and build_mode == "sourcebuilder" and not trusted_build_config:
            add("current profile build options", not strict_profile,
                "undetermined: no snapshot-verified full build.config")
        elif profile.is_file() and config.is_file():
            profile_text = profile.read_text(encoding="utf-8-sig")
            try:
                expected_options = profile_kconfig_options(profile_text, build_mode)
            except ValueError as error:
                add("current profile build options", not strict_profile, f"input drift: undetermined: {error}")
            else:
                actual_options = kconfig_options(config.read_text(encoding="utf-8", errors="replace"))
                differences = config_export_differences(expected_options, actual_options, output, build_mode)
                detail = ("not applicable: SRC_EXTRA_CONFIG is used by Source Builder"
                          if build_mode == "imagebuilder" and not expected_options else
                          "all currently declared CONFIG options match" if not differences else
                          f"input drift: missing/different: {', '.join(differences)}")
                add("current profile build options", not differences or not strict_profile, detail)
    return checks


def outputs():
    paths = []
    for mode in ("imagebuilder", "sourcebuilder"):
        base = ROOT / "firmware_output" / mode
        if base.is_dir():
            paths.extend(p for p in base.glob("*/*") if p.is_dir())
    return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)


def _operator():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from system.lang import operator
    return operator


def _tr(key):
    return _operator().text(key, domain="audit")


def menu():
    def pick(prompt, items, default):
        raw = input(prompt + " ").strip()
        if not raw:
            return default
        index = int(raw)
        if not 1 <= index <= len(items):
            raise ValueError(_tr("bad_choice"))
        return items[index - 1]

    choices = outputs()
    if not choices:
        raise ValueError(_tr("validate_no_output"))
    for index, path in enumerate(choices, 1):
        print(f"{index:2}. {path.relative_to(ROOT)}")
    output = pick(_tr("validate_pick_output"), choices, choices[0])
    profiles = sorted((ROOT / "profiles").glob("*.conf"))
    for index, path in enumerate(profiles, 1):
        print(f"{index:2}. {path.stem}")
    profile = pick(_tr("validate_pick_profile"), profiles, None)
    action = input(_tr("validate_pick_action") + " ").strip()
    if action not in {"", "1", "2"}:
        raise ValueError(_tr("bad_choice"))
    return output, profile.stem if profile else None, action == "2"


def main():
    if len(sys.argv) > 1 and sys.argv[1] in {"capture", "finalize"}:
        command = sys.argv.pop(1)
        internal = argparse.ArgumentParser()
        if command == "capture":
            internal.add_argument("--profile", type=Path, required=True)
            internal.add_argument("--profile-id", required=True)
            internal.add_argument("--input", action="append", default=[])
            internal.add_argument("--file", type=Path, required=True)
            args = internal.parse_args()
            capture(args.profile, args.profile_id, args.input, args.file)
        else:
            internal.add_argument("--file", type=Path, required=True)
            internal.add_argument("--output", type=Path, required=True)
            internal.add_argument("--mode", required=True)
            internal.add_argument("--config", type=Path)
            internal.add_argument("--overlay", type=Path)
            internal.add_argument("--hook", type=Path)
            internal.add_argument("--hooks-executed", action="store_true")
            args = internal.parse_args()
            finalize(args.file, args.output, args.mode, args.config,
                     args.overlay, args.hook, args.hooks_executed)
        return 0

    operator = _operator()
    with operator.using_locale(operator.locale_option(None)):
        return _main(operator)


def _main(operator):
    parser = argparse.ArgumentParser(description=_tr("validate_desc"))
    operator.add_locale_option(parser)
    parser.add_argument("output", nargs="?", type=Path, help=_tr("validate_help_output"))
    parser.add_argument("--profile", help=_tr("audit_help_profile"))
    parser.add_argument("--strict-profile", action="store_true",
                        help=_tr("audit_help_strict"))
    parser.add_argument("--rootfs-audit", action="store_true",
                        help=_tr("validate_help_rootfs"))
    parser.add_argument("--json", action="store_true", help=_tr("validate_help_json"))
    args = parser.parse_args()
    try:
        if args.output is None:
            output, profile_id, menu_rootfs_audit = menu()
            args.rootfs_audit = args.rootfs_audit or menu_rootfs_audit
        else:
            output, profile_id = args.output, args.profile
            if not output.is_absolute():
                output = ROOT / output
        if args.rootfs_audit:
            command = [sys.executable, "-B", str(ROOT / "scripts" / "audit_firmware.py"),
                       str(output.resolve())]
            if args.lang:
                command += ["--lang", args.lang]
            if profile_id:
                command += ["--profile", profile_id]
            if args.strict_profile:
                command.append("--strict-profile")
            return subprocess.run(command).returncode
        results = verify(output.resolve(), profile_id, args.strict_profile)
        if args.json:
            print(json.dumps([{"check": n, "ok": ok,
                               "status": ("warning" if n.startswith("current ") and ok and "drift:" in d
                                          else "pass" if ok else "fail"),
                               "detail": d} for n, ok, d in results], indent=2))
        else:
            for name, ok, detail in results:
                status = ("WARN" if name.startswith("current ") and ok and "drift:" in detail
                          else "PASS" if ok else "FAIL")
                print(f"{status} | {name} | {detail}")
        return 0 if all(ok for _, ok, _ in results) else 1
    except (EOFError, KeyboardInterrupt):
        return 130
    except (OSError, ValueError, IndexError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
