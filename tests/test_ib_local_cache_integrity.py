"""Local ImageBuilder cache safety under stale, missing and corrupt copies."""

import hashlib
import io
import tarfile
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


    def recovery_fixture(self, command, *, shared=True, kind="xz"):
        workspace = self.root / "work"
        workspace.mkdir()
        (workspace / "dl").mkdir()
        (workspace / "dl/sentinel").write_text("keep")
        archive = self.root / f"healthy.tar.{kind}"
        raw = archive if kind == "xz" else self.root / "healthy.tar"
        with tarfile.open(raw, "w:xz" if kind == "xz" else "w") as tar:
            info = tarfile.TarInfo("sdk/file-after-recovery")
            info.size = 3
            tar.addfile(info, io.BytesIO(b"yes"))
        if kind == "zst":
            subprocess.run(["zstd", "-q", str(raw), "-o", str(archive)], check=True, timeout=10)
        good = archive.read_bytes()
        digest = hashlib.sha256(good).hexdigest()
        filename = f"openwrt-imagebuilder-24.10.5-ath79-generic.Linux-x86_64.tar.{kind}"
        destination = self.cache / f"remote-{digest}-{filename}"
        destination.write_bytes(good[:-1] + bytes([good[-1] ^ 1]) if kind == "zst" else b"broken")
        shared_root = self.root / "shared/v1"
        shared_root.mkdir(parents=True)
        source = shared_root / f"{digest}.archive"
        source.write_bytes(good)
        extract = self.root / "extract.sh"
        extract.write_text(
            self.helper.read_text(encoding="utf-8") +
            SCRIPT.read_text().split("# BEGIN IB EXTRACT RECOVERY HELPERS\n", 1)[1]
            .split("# END IB EXTRACT RECOVERY HELPERS", 1)[0], encoding="utf-8",
        )
        return workspace, destination, source, [
            "bash", "-c", 'source "$1"; shift; ' + command,
            "fixture", extract, destination, filename, shared_root if shared else "",
            ROOT / "system/ib_download.py",
        ]

    def run_recovery(self, *, inject="", shared=True, kind="xz"):
        command = r'''CACHE_FILE=$1
ARCHIVE_NAME=$2
IB_SHARED_CACHE=$3
LOCAL_PATH=
IMAGEBUILDER_URL=https://downloads.openwrt.org/releases/24.10.5/targets/ath79/generic/$ARCHIVE_NAME
warn() { printf '%s\n' "$*"; }
hui() { printf '%s\n' "$*"; }
''' + inject + '\nib_unpack_with_recovery "$4"'
        workspace, destination, source, args = self.recovery_fixture(command, shared=shared, kind=kind)
        process = subprocess.run(args, cwd=workspace, capture_output=True, timeout=15)
        return process, workspace, destination, source

    def test_remote_extract_restores_real_xz_and_preserves_packages(self):
        process, workspace, destination, source = self.run_recovery(inject=r'''
tar() {
    if [ ! -e dl/attempted ]; then
        : > dl/attempted
        : > partial-stale-file
    fi
    command tar "$@"
}
''')
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn(b"project_cache_restored", process.stderr)
        self.assertEqual((workspace / "file-after-recovery").read_bytes(), b"yes")
        self.assertEqual((workspace / "dl/sentinel").read_text(), "keep")
        self.assertFalse((workspace / "partial-stale-file").exists())
        self.assertEqual(destination.read_bytes(), source.read_bytes())

    def test_archive_cannot_trigger_more_than_one_retry(self):
        process, workspace, destination, source = self.run_recovery(inject=r'''
tar() {
    printf 'attempt\n' >> dl/tar-count
    printf 'Decoding error (36): checksum mismatch\n' >&2
    return 2
}
''')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual((workspace / "dl/tar-count").read_text().splitlines(), ["attempt", "attempt"])
        self.assertEqual(process.stderr.count(b"project_cache_restored"), 1)
        self.assertEqual(destination.read_bytes(), source.read_bytes())

    def test_workspace_write_failure_does_not_replace_archive(self):
        process, _, destination, _ = self.run_recovery(inject=r'''
tar() { printf 'tar: file: Cannot write: No space left on device\n' >&2; return 2; }
''')
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"No space left", process.stderr)
        self.assertNotIn(b"project_cache_restored", process.stderr)
        self.assertEqual(destination.read_bytes(), b"broken")

    def test_isolated_build_does_not_consume_shared_archive(self):
        process, _, destination, _ = self.run_recovery(shared=False)
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b"project_cache_restored", process.stderr)
        self.assertNotIn(b"Ib_ArchiveRecovery", process.stdout)
        self.assertEqual(destination.read_bytes(), b"broken")


    def test_local_extract_restores_profile_copy_from_original(self):
        process, workspace, destination, source = self.run_recovery(shared=False, inject=r'''
LOCAL_PATH=../healthy.tar.xz
LOCAL_SHA256=$(ib_local_archive_sha256 "$LOCAL_PATH")
''')
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual((workspace / "file-after-recovery").read_bytes(), b"yes")
        self.assertEqual(destination.read_bytes(), source.read_bytes())

    @unittest.skipUnless(shutil.which("zstd"), "requires zstd")
    def test_remote_extract_restores_real_zst(self):
        process, workspace, destination, source = self.run_recovery(kind="zst")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn(b"project_cache_restored", process.stderr)
        self.assertEqual((workspace / "file-after-recovery").read_bytes(), b"yes")
        self.assertEqual(destination.read_bytes(), source.read_bytes())
