"""Offline concurrency and integrity tests for the SB source archive cache."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "system/sb_download_cache.py"


class CacheWiringTests(unittest.TestCase):
    def test_both_packs_and_services_include_the_optional_cache(self):
        for path in ("_packer.bat", "_packer.sh"):
            self.assertIn('"system/sb_download_cache.py"', (ROOT / path).read_text(encoding="utf-8-sig"))
        compose = (ROOT / "system/docker-compose-src.yaml").read_text(encoding="utf-8")
        self.assertEqual(compose.count("./sb_download_cache.py:/sb_download_cache.py"), 2)
        self.assertEqual(compose.count("../firmware_output/.sb-download-cache:/sb-download-cache"), 2)
        self.assertEqual(compose.count("ROUTERFW_SB_SHARED_DL=${ROUTERFW_SB_SHARED_DL:-0}"), 2)
        self.assertEqual(compose.count("src-dl-cache:/home/build/openwrt/dl"), 2)
        wrapper = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        self.assertIn("printf 'ROUTERFW_SB_SHARED_DL=", wrapper)
        src = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8")
        control = src.split("source_download_cache_enable() {", 1)[1].split("local original=", 1)[0]
        self.assertIn("ROUTERFW_BUILD_RUN_ID", control)
        self.assertIn("ROUTERFW_ACCEPTANCE_FEEDS_LOCK", control)


@unittest.skipIf(os.name == "nt", "uses Linux flock and native downloader fixtures")
class DownloadCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shared = self.root / "shared"
        self.shared.mkdir()
        self.log = self.root / "network"
        self.slow = self.root / "upstream"
        self.slow.write_text(
            "#!" + sys.executable + "\n" +
            """import os, sys, time
from pathlib import Path
folder, name, digest, body = sys.argv[1:]
with open(os.environ["NETWORK_LOG"], "a", encoding="utf-8") as file:
    print(name + " " + digest, file=file)
time.sleep(0.35)
Path(folder, name).write_bytes(body.encode())
sys.exit(int(os.environ.get("DOWNLOAD_EXIT", "0")))
""", encoding="utf-8",
        )
        self.slow.chmod(0o700)

    def invoke(self, project, body, digest=None, *, status=0, asynchronous=False, shared=None):
        dl = self.root / project
        dl.mkdir(exist_ok=True)
        digest = hashlib.sha256(body.encode()).hexdigest() if digest is None else digest
        args = [sys.executable, "-B", str(CACHE), str(self.slow), str(dl), "same-name.tar.xz", digest, body]
        env = {**os.environ, "ROUTERFW_SB_CACHE_ROOT": str(self.shared if shared is None else shared),
               "ROUTERFW_SB_DL_DIR": str(dl), "NETWORK_LOG": str(self.log), "DOWNLOAD_EXIT": str(status)}
        if asynchronous:
            p = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(lambda: p.poll() is not None or p.kill())
            return p
        return subprocess.run(args, env=env, capture_output=True, text=True, timeout=10)

    def calls(self):
        return self.log.read_text().splitlines()

    def test_concurrent_profiles_download_identical_sha_once(self):
        first = self.invoke("a", "payload", asynchronous=True)
        second = self.invoke("b", "payload", asynchronous=True)
        output = [proc.communicate(timeout=10) for proc in (first, second)]
        self.assertEqual((first.returncode, second.returncode), (0, 0), output)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("shared_cache_hit", "".join(out for out, _ in output))
        for name in ("a", "b"):
            self.assertEqual((self.root / name / "same-name.tar.xz").read_text(), "payload")

    def test_same_filename_different_hash_keeps_both_archives(self):
        for project, body in (("a", "first"), ("b", "second"), ("c", "first")):
            result = self.invoke(project, body)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((self.root / project / "same-name.tar.xz").read_text(), body)
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(len(list(self.shared.glob("*.archive"))), 2)

    def test_corrupted_blob_is_not_returned_and_gets_replaced(self):
        digest = hashlib.sha256(b"valid").hexdigest()
        archive = self.shared / (digest + ".archive")
        archive.write_bytes(b"corrupt")
        result = self.invoke("a", "valid", digest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(archive.read_bytes(), b"valid")
        self.assertEqual(len(self.calls()), 1)
        self.assertNotIn("shared_cache_hit", result.stdout)

    def test_skip_wrong_hash_and_failed_download_never_publish(self):
        for name, digest, expected_status in (("nohash", "skip", 0), ("wrong", "0" * 64, 0),
                                              ("failed", None, 7)):
            result = self.invoke(name, "payload", digest, status=expected_status)
            self.assertEqual(result.returncode, expected_status)
        self.assertFalse(list(self.shared.glob("*.archive")))
        self.assertEqual(len(self.calls()), 3)

    def test_unavailable_store_keeps_native_download(self):
        missing = self.root / "absent"
        result = self.invoke("local", "payload", shared=missing)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertFalse(missing.exists())
