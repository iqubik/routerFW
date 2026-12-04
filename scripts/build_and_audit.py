#!/usr/bin/env python3
# file: scripts/build_and_audit.py
"""Build one profile and audit the new firmware collection."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import audit_firmware


def require_docker():
    candidates = ("docker", "docker.exe") if os.environ.get("WSL_DISTRO_NAME") else ("docker",)
    failures = []
    for candidate in candidates:
        try:
            result = subprocess.run([candidate, "info", "--format", "{{.ServerVersion}}"],
                                    check=True, capture_output=True, text=True, timeout=15)
            if result.stdout.strip() not in {"", "<no value>"}:
                return candidate
            failures.append(f"{candidate}: {result.stderr.strip() or 'server version unavailable'}")
        except (OSError, subprocess.SubprocessError) as error:
            detail = getattr(error, "stderr", None) or str(error)
            failures.append(f"{candidate}: {detail.strip()}")
    raise ValueError("Docker is required for firmware audit: " + "\n".join(failures))


def build_and_audit(mode, profile, image, *, interactive=False):
    root = audit_firmware.ROOT
    if not re.fullmatch(r"[A-Za-z0-9._-]+", profile) or ".." in profile:
        raise ValueError("Provide the profile filename stem")
    if not (root / "profiles" / f"{profile}.conf").is_file():
        raise ValueError(f"Unknown profile: {profile}")
    docker_cli = require_docker()
    output = root / "firmware_output" / {"ib": "imagebuilder", "src": "sourcebuilder"}[mode] / profile
    run_id = uuid4().hex
    collection = output / f"run-{run_id}"
    launcher = (["cmd.exe", "/d", "/c", "_Builder.bat"] if os.name == "nt"
                else ["bash", "./_Builder.sh"])
    result = subprocess.run([*launcher, mode, "build", profile], cwd=root,
                            env={**os.environ, "ROUTERFW_BUILD_RUN_ID": run_id})
    if result.returncode:
        return result.returncode
    if collection.is_symlink() or not (collection / "routerfw-build-snapshot.json").is_file():
        raise ValueError(f"Build did not publish its collection: {collection}")
    if image:
        selected = collection / image
    else:
        candidates = audit_firmware.image_candidates(collection, prefer_sysupgrade=not interactive)
        if interactive and len(candidates) > 1:
            names = [path.name for path in candidates]
            selected = collection / audit_firmware.choose("Образ для аудита", names)
        elif len(candidates) == 1:
            selected = candidates[0]
        else:
            names = ", ".join(path.name for path in candidates) or "none"
            raise ValueError(f"Specify --image for collection {collection}. Candidates: {names}")
    return audit_firmware.run(collection, selected, profile, docker_cli=docker_cli)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="Requires a running Docker daemon for the audit.")
    parser.add_argument("mode", choices=("ib", "src"))
    parser.add_argument("profile", help="profile filename stem")
    parser.add_argument("--image", type=Path, help="image filename within the new collection")
    interactive = len(sys.argv) == 1 and sys.stdin.isatty()
    try:
        if interactive:
            action = audit_firmware.choose("Сборка и аудит", ["Выход", "Image Builder", "Source Builder"])
            if action == "Выход":
                return 0
            profile = audit_firmware.choose("Профиль для сборки", audit_firmware.profile_ids())
            mode = "ib" if action == "Image Builder" else "src"
            print(f"Будет запущена сборка {mode.upper()} профиля {profile}.")
            if audit_firmware.choose("Запустить сборку?", ["Отмена", "Запустить"]) == "Отмена":
                return 0
            args = parser.parse_args([mode, profile])
        else:
            args = parser.parse_args()
    except (EOFError, KeyboardInterrupt):
        return 130
    except ValueError as error:
        parser.exit(2, f"ERROR | build and audit | {error}\n")
    if args.image and (args.image.name != str(args.image) or args.image.name in {".", ".."}):
        parser.error("--image must be a filename")
    try:
        return build_and_audit(args.mode, args.profile, args.image, interactive=interactive)
    except (EOFError, KeyboardInterrupt):
        return 130
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(2, f"ERROR | build and audit | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
