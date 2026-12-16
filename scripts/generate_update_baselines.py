#!/usr/bin/env python3
"""Regenerate update baselines from payloads embedded in numeric Git release tags.

This is a release-maintainer tool. The installed updater reads flat manifests
and requires neither Git nor Python.
"""
import base64
import hashlib
import re
import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
NUMERIC_TAG = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}\Z")
CALL = re.compile(rb'(?:decode_file|:DECODE_FILE)\s+"([^"]+)"\s+"([0-9a-fA-F]{32})[ \t]*"', re.I)
CHECKSUM_TRAILER = re.compile(rb"(?m)^[ \t]*(?:::|#)?[ \t]*checksum:MD5=([0-9a-fA-F]{32})[ \t]*\r?\n?\Z")


def git(*args):
    return subprocess.run(
        ("git", *args), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False
    )


def safe_name(raw):
    name = raw.decode("ascii").replace("\\", "/")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in name.split("/")):
        raise ValueError(f"invalid payload path: {name!r}")
    return name


def verified_payloads(source, platform, wanted):
    declarations = {safe_name(p): md5.lower() for p, md5 in CALL.findall(source)}
    prefix = b"# " if platform == "sh" else b":: "
    start, end = prefix + b"BEGIN_B64_ ", prefix + b"END_B64_ "
    current, data = None, []
    result = {}
    seen = set()
    for line in source.splitlines():
        if line.startswith(start):
            if current is not None:
                raise ValueError("unclosed payload section")
            current = safe_name(line[len(start):])
            data = []
        elif line.startswith(end):
            if current != safe_name(line[len(end):]) or current in seen:
                raise ValueError("invalid or duplicate payload section")
            seen.add(current)
            if current in wanted:
                body = base64.b64decode(b"".join(data), validate=True)
                expected = declarations.get(current)
                trailer = CHECKSUM_TRAILER.search(body)
                direct_md5 = hashlib.md5(body).hexdigest().encode("ascii")
                # В старых анпакерах ожидаемый MD5 мог относиться к телу до его футера.
                trailer_ok = (
                    trailer and expected == trailer[1].lower()
                    and expected == hashlib.md5(body[:trailer.start()]).hexdigest().encode("ascii")
                )
                if expected == direct_md5 or trailer_ok:
                    result[current] = body
            current = None
        elif current in wanted:
            data.append(line.strip())
    if current is not None:
        raise ValueError("unclosed payload section")
    return result


def manifest_body(raw):
    trailer = re.search(rb"(?m)^# checksum:MD5=([0-9a-fA-F]{32})\r?\n?\Z", raw)
    if trailer is None:
        return raw
    body = raw[:trailer.start()]
    if hashlib.md5(body).hexdigest().encode("ascii") != trailer[1].lower():
        raise ValueError("update metadata checksum mismatch")
    return body


def with_manifest_checksum(body):
    return body + b"# checksum:MD5=" + hashlib.md5(body).hexdigest().encode("ascii")


def main():
    tags = git("tag", "--list", "--sort=version:refname")
    if tags.returncode:
        raise SystemExit("Cannot read Git tags")
    versions = [v for v in tags.stdout.decode("ascii").splitlines() if NUMERIC_TAG.fullmatch(v)]
    for platform in ("bat", "sh"):
        names = ROOT / "system" / f"update_managed.{platform}.txt"
        wanted = set(manifest_body(names.read_bytes()).decode("ascii").splitlines())
        launcher = f"_Builder.{platform}"
        entries = []
        versions_used = []
        for version in versions:
            blob = git("show", f"refs/tags/{version}:_unpacker.{platform}")
            if blob.returncode:
                continue
            try:
                payloads = verified_payloads(blob.stdout, platform, wanted)
            except ValueError as exc:
                print(f"{platform} {version}: skipped: {exc}")
                continue
            if launcher not in payloads:
                continue
            declared_version = re.findall(rb"(?m)^ROUTERFW_VERSION=([a-zA-Z0-9._-]+)\r?$", payloads.get("system/version.env", b""))
            if len(declared_version) > 1:
                continue
            installed_version = declared_version[0].decode("ascii") if declared_version else version
            if not NUMERIC_TAG.fullmatch(installed_version):
                continue
            versions_used.append(installed_version)
            entries += [
                (installed_version, name, hashlib.sha256(body).hexdigest())
                for name, body in sorted(payloads.items())
            ]
        if not entries:
            raise SystemExit(f"No verified {platform} baselines")
        # Несколько реально выпущенных вариантов одной версии сохраняются отдельными SHA-256.
        output = ROOT / "system" / f"update_baseline.{platform}.tsv"
        body = "".join("\t".join(row) + "\n" for row in sorted(set(entries))).encode("ascii")
        output.write_bytes(with_manifest_checksum(body))
        print(f"platform={platform} versions={len(set(versions_used))} fingerprints={len(set(entries))}")


if __name__ == "__main__":
    main()

