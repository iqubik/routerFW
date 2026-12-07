"""Local ImageBuilder cache safety under stale, missing and corrupt copies."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "system" / "ib_builder.sh"


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "Container-side fixture uses POSIX shell")
class LocalImageBuilderCacheTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.source = self.root / "source archive.tar.zst"
        self.source.write_bytes(b"fixture original ImageBuilder")
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.dest = self.cache / f"local-{self.digest}-imagebuilder.tar.zst"
        self.helper = self.root / "local-cache.sh"
        self.helper.write_text(
            SCRIPT.read_text().split("# BEGIN IB LOCAL CACHE HELPERS\n", 1)[1]
            .split("# END IB LOCAL CACHE HELPERS", 1)[0],
            encoding="utf-8",
        )

    def invoke(self, command):
        return subprocess.run(
            ["bash", "-c", 'source "$1"; shift; ' + command, "fixture",
             self.helper, self.source, self.dest, self.digest],
            cwd=self.root, capture_output=True, timeout=10,
        )

    def verify_extract(self):
        result = self.invoke('ib_local_cache_verify "$2" "$3"')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bad_cache_is_replaced_with_verified_source_bytes(self):
        self.dest.write_bytes(b"truncated cached file")
        source_inode = self.source.stat().st_ino
        previous_cache_inode = self.dest.stat().st_ino
        result = self.invoke(
            'if ib_local_cache_verify "$2" "$3"; then exit 90; fi; '
            'ib_local_cache_fill "$1" "$2" "$3"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.verify_extract()
        self.assertEqual(self.dest.read_bytes(), self.source.read_bytes())
        self.assertNotEqual(self.dest.stat().st_ino, previous_cache_inode)
        self.assertEqual(self.source.stat().st_ino, source_inode)
        self.assertEqual(list(self.cache.iterdir()), [self.dest])

    def test_changed_source_never_replaces_cache_with_wrong_bytes(self):
        original = b"previous cache bytes"
        self.dest.write_bytes(original)
        self.source.write_bytes(b"changed after hashing")
        result = self.invoke('ib_local_cache_fill "$1" "$2" "$3"')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.dest.read_bytes(), original)
        self.assertEqual(self.source.read_bytes(), b"changed after hashing")
        self.assertEqual(list(self.cache.iterdir()), [self.dest])

    def test_cache_symlink_is_replaced_without_writing_through_it(self):
        other = self.root / "other file"
        other.write_bytes(b"shared existing data")
        self.dest.symlink_to(other)
        result = self.invoke('ib_local_cache_fill "$1" "$2" "$3"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.verify_extract()
        self.assertFalse(self.dest.is_symlink())
        self.assertEqual(other.read_bytes(), b"shared existing data")

    def test_concurrent_population_publishes_only_verified_copies(self):
        result = self.invoke(
            'ib_local_cache_fill "$1" "$2" "$3" & a=$!; '
            'ib_local_cache_fill "$1" "$2" "$3" & b=$!; '
            'wait "$a" && wait "$b"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.verify_extract()
        self.assertEqual(list(self.cache.iterdir()), [self.dest])
