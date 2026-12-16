"""Strict parser for the package manifest emitted by OpenWrt builders."""
from pathlib import Path


def read_package_manifest(path):
    """Return unique package names with versions or reject incomplete metadata."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"invalid manifest: {path.name}")
    packages = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        name, sep, version = line.partition(" - ")
        name, version = name.strip(), version.strip()
        if (not sep or not name or not version
                or len(name.split()) != 1 or len(version.split()) != 1):
            raise ValueError(f"invalid manifest: {path.name}:{number}")
        if name in packages:
            raise ValueError(f"duplicate package in manifest: {path.name}:{number}: {name}")
        packages[name] = version
    if not packages:
        raise ValueError(f"empty manifest: {path.name}")
    return packages
