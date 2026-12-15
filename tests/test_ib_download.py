"""Remote archive policy runs with disposable caches, not a live firmware build."""
import contextlib
import errno
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if os.name == "posix":
    sys.path.insert(0, str(ROOT / "system"))
    try:
        import ib_download as dl
    finally:
        sys.path.pop(0)

NAME = "openwrt-imagebuilder-25.12.0-mediatek-filogic.Linux-x86_64.tar.zst"
OFFICIAL = "https://downloads.openwrt.org/releases/25.12.0/targets/mediatek/filogic/" + NAME
MIRROR = OFFICIAL.replace("downloads.openwrt.org", "archive.openwrt.org")
IW_NAME = "immortalwrt-imagebuilder-24.10.5-mediatek-filogic.Linux-x86_64.tar.zst"
IW_PATH = "/releases/24.10.5/targets/mediatek/filogic/" + IW_NAME
IW_ORIGIN = "https://downloads.immortalwrt.org"
IW_MIRROR = "https://mirror.nju.edu.cn/immortalwrt"
BODY = b"routerFW-controlled-file" * 2048
HASH = hashlib.sha256(BODY).hexdigest()


class BuildWiring(unittest.TestCase):
    def test_both_services_and_packers_include_the_helper(self):
        compose = (ROOT / "system/docker-compose.yaml").read_text(encoding="utf-8-sig")
        self.assertEqual(compose.count("./ib_download.py:/ib_download.py"), 2)
        for script in ("_packer.bat", "_packer.sh"):
            self.assertEqual((ROOT / script).read_text(encoding="utf-8-sig").count('"system/ib_download.py"'), 1)
        for locale in ("en", "ru", "fa", "zh"):
            catalog = (ROOT / f"system/lang/build.{locale}.env").read_text(encoding="utf-8-sig")
            self.assertIn("Ib_DlSlow=", catalog)
            self.assertIn("Ib_DlManifest=", catalog)


@unittest.skipUnless(os.name == "posix", "helper runs in the Linux container")
class ArchiveCache(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.project = self.root / "project"
        self.other = self.root / "other"
        self.shared = self.root / ".ib-archive-cache/v1"
        self.project.mkdir()
        self.other.mkdir()
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_recovery_replaces_only_the_profile_copy_without_network(self):
        self.shared.mkdir(parents=True)
        shared = self.shared / (HASH + ".archive")
        original = self.project / ("remote-" + HASH + "-" + NAME)
        shared.write_bytes(BODY)
        original.write_bytes(b"corrupt")
        before = shared.stat()
        with patch.object(dl, "transfer", side_effect=AssertionError("network not allowed")):
            dl.restore_project_archive(OFFICIAL, self.project, self.shared, original, "")
        self.assertEqual(original.read_bytes(), BODY)
        self.assertEqual(shared.read_bytes(), BODY)
        self.assertEqual((shared.stat().st_ino, shared.stat().st_mtime_ns),
                         (before.st_ino, before.st_mtime_ns))
        self.assertEqual(list(self.project.iterdir()), [original])

    def test_recovery_rejects_bad_shared_bytes_and_untrusted_identity(self):
        self.shared.mkdir(parents=True)
        shared = self.shared / (HASH + ".archive")
        original = self.project / ("remote-" + HASH + "-" + NAME)
        original.write_bytes(b"initial")
        shared.write_bytes(b"wrong shared data")
        for url, root, destination, pin, reason in (
            (OFFICIAL, self.shared, original, "", "shared_copy_sha256_mismatch"),
            (OFFICIAL, None, original, "", "shared_recovery_unavailable"),
            (OFFICIAL, self.shared, self.other / original.name, HASH, "invalid_recovery_destination"),
            ("https://example.invalid/" + NAME, self.shared, original, "", "unverified_recovery_identity"),
        ):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(dl.DownloadError, reason):
                    dl.restore_project_archive(url, self.project, root, destination, pin)
        self.assertEqual(original.read_bytes(), b"initial")
        self.assertEqual(list(self.project.iterdir()), [original])

    def test_slow_primary_tries_official_fallback_with_fresh_partial(self):
        calls = []

        def fake(url, target, **kw):
            calls.append((url, kw["speed"], target.stat().st_size))
            target.write_bytes(b"partial" if url == OFFICIAL else BODY)
            return "slow" if url == OFFICIAL else "ok"

        with patch.object(dl, "transfer", side_effect=fake):
            result = dl.get_archive(OFFICIAL, self.project, self.shared, HASH)
        self.assertEqual(calls, [(OFFICIAL, 256 * 1024, 0), (MIRROR, 0, 0)])
        self.assertEqual(result.read_bytes(), BODY)
        self.assertFalse(list(self.shared.glob("*.part")))

    def test_bad_primary_and_mirror_never_publish_or_reuse_corruption(self):
        def fake(_url, target, **_kw):
            target.write_bytes(b"bad")
            return "ok"

        with patch.object(dl, "transfer", side_effect=fake):
            with self.assertRaisesRegex(dl.DownloadError, "sources_exhausted"):
                dl.get_archive(OFFICIAL, self.project, self.shared, HASH)
        self.assertFalse(list(self.project.iterdir()))
        self.assertFalse(list(self.shared.glob("*.archive")))

    def test_official_unpinned_checks_manifest_then_reuses_warm_project_offline(self):
        calls = []

        def fake(url, target, **kw):
            calls.append(url)
            target.write_bytes((HASH + " *" + NAME + "\n").encode() if kw.get("manifest") else BODY)
            return "ok"

        with patch.object(dl, "transfer", side_effect=fake):
            result = dl.get_archive(OFFICIAL, self.project, self.shared)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].endswith("/sha256sums"))
        self.assertEqual(calls[1], OFFICIAL)
        with patch.object(dl, "transfer", side_effect=AssertionError("warm cache did network IO")):
            self.assertEqual(dl.get_archive(OFFICIAL, self.project, self.shared), result)

    def test_a_missing_official_manifest_does_not_fetch_unverified_archive(self):
        with patch.object(dl, "transfer", return_value="wget_8") as transfers:
            with self.assertRaisesRegex(dl.DownloadError, "manifest_unavailable"):
                dl.get_archive(OFFICIAL, self.project, self.shared)
        self.assertEqual(transfers.call_count, 2)
        self.assertTrue(all(call.kwargs["manifest"] for call in transfers.call_args_list))
        self.assertFalse(self.shared.exists())

    def test_same_digest_across_projects_downloads_once_even_when_concurrent(self):
        def fake(_url, target, **_kw):
            time.sleep(.15)
            target.write_bytes(BODY)
            return "ok"

        barrier = threading.Barrier(2)
        def run(cache):
            barrier.wait(timeout=5)
            return dl.get_archive(OFFICIAL, cache, self.shared, HASH)

        with patch.object(dl, "transfer", side_effect=fake) as transfers, patch.object(dl, "POLL_SECONDS", .02):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, [self.project, self.other]))
            self.assertEqual(transfers.call_count, 1)
        self.assertEqual([p.read_bytes() for p in results], [BODY, BODY])

    def test_unpinned_custom_urls_are_isolated_and_not_cut_off_for_low_speed(self):
        def fake(url, target, **kw):
            self.assertEqual(kw["speed"], 0)
            target.write_bytes(url.encode())
            return "ok"

        first = "https://one.invalid/" + NAME
        second = "https://two.invalid/" + NAME
        with patch.object(dl, "transfer", side_effect=fake):
            a = dl.get_archive(first, self.project, self.shared)
            b = dl.get_archive(second, self.project, self.shared)
            with self.assertRaisesRegex(dl.DownloadError, "IMAGEBUILDER_MIRROR_URL"):
                dl.get_archive(first, self.project, self.shared, mirror=second)
        self.assertNotEqual(a, b)
        self.assertEqual(a.read_text(), first)
        self.assertEqual(b.read_text(), second)
        self.assertFalse(self.shared.exists())

    def test_unsupported_shared_lock_falls_back_to_project_cache(self):
        def fake(_url, target, **_kw):
            target.write_bytes(BODY)
            return "ok"

        with patch.object(dl.fcntl, "flock", side_effect=OSError(95, "unsupported")), \
                patch.object(dl, "transfer", side_effect=fake) as transfers:
            result = dl.get_archive(OFFICIAL, self.project, self.shared, HASH)
        self.assertEqual(transfers.call_count, 1)
        self.assertEqual(result.parent, self.project)
        self.assertEqual(result.read_bytes(), BODY)

    def test_project_write_failure_does_not_refetch_a_verified_shared_archive(self):
        self.shared.mkdir(parents=True)
        shared = self.shared / (HASH + ".archive")
        shared.write_bytes(BODY)
        actual_open = Path.open

        def open_path(path, mode="r", *args, **kwargs):
            if path.parent == self.project and mode == "wb":
                raise OSError(errno.ENOSPC, "disk full")
            return actual_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", open_path), \
                patch.object(dl, "transfer", return_value="wget_8") as transfers:
            with self.assertRaises(OSError) as exc:
                dl.get_archive(OFFICIAL, self.project, self.shared, HASH)
        self.assertEqual(exc.exception.errno, errno.ENOSPC)
        transfers.assert_not_called()
        self.assertEqual(shared.read_bytes(), BODY)
        self.assertFalse(list(self.project.iterdir()))

    def test_shared_read_failure_falls_back_to_verified_project_download(self):
        self.shared.mkdir(parents=True)
        shared = self.shared / (HASH + ".archive")
        shared.write_bytes(BODY)

        def fake(_url, target, **_kw):
            target.write_bytes(BODY)
            return "ok"

        with patch.object(dl, "copy_verified", side_effect=dl.SharedArchiveReadError(errno.ENOENT, "gone")), \
                patch.object(dl, "transfer", side_effect=fake) as transfers:
            result = dl.get_archive(OFFICIAL, self.project, self.shared, HASH)
        transfers.assert_called_once()
        self.assertEqual(result.parent, self.project)
        self.assertEqual(result.read_bytes(), BODY)

    def test_explicit_default_ports_keep_official_manifest_policy(self):
        for scheme, port in (("https", "443"), ("http", "80")):
            url = OFFICIAL.replace("https:", scheme + ":").replace(".org/", ".org:" + port + "/")
            with self.subTest(url=url):
                self.assertEqual(dl.download_plan(url), dl.download_plan(OFFICIAL))
                with patch.object(dl, "transfer", return_value="wget_8") as transfers:
                    with self.assertRaisesRegex(dl.DownloadError, "manifest_unavailable"):
                        dl.get_archive(url, self.project, self.shared)
                self.assertEqual(transfers.call_count, 2)
                self.assertTrue(all(call.kwargs["manifest"] for call in transfers.call_args_list))
        self.assertFalse(dl.download_plan(OFFICIAL.replace(".org/", ".org:8443/"))[0])
        self.assertFalse(dl.download_plan(OFFICIAL.replace(".org/", ".org:80/"))[0])

    def test_manifest_digest_requires_exact_filename_and_single_entry(self):
        good = HASH + " *" + NAME + "\n"
        self.assertEqual(dl.manifest_hash(good, NAME), HASH)
        self.assertEqual(dl.manifest_hash(HASH + "  " + NAME, NAME), HASH)
        self.assertIsNone(dl.manifest_hash(HASH + " **" + NAME, NAME))
        self.assertIsNone(dl.manifest_hash(good + good, NAME))
        self.assertIsNone(dl.manifest_hash(good, NAME[:-1]))
        urls, authorities, moving = dl.download_plan(OFFICIAL + "?download=1")
        self.assertEqual(urls, [OFFICIAL + "?download=1", MIRROR])
        self.assertEqual(authorities, [OFFICIAL, MIRROR])
        self.assertFalse(moving)
        self.assertFalse(dl.download_plan(OFFICIAL.replace("openwrt.org", "openwrt.org.invalid"))[0])

    def test_immortalwrt_plan_is_version_neutral_and_keeps_selected_origin(self):
        for version in ("24.10.4", "24.10.5", "25.12.2", "26.01.3-rc1"):
            with self.subTest(version=version):
                path = IW_PATH.replace("24.10.5", version)
                for root in (IW_ORIGIN, IW_MIRROR, "https://immortalwrt.kyarucloud.moe",
                             "https://mirrors.sjtug.sjtu.edu.cn/immortalwrt"):
                    candidates, authorities, moving = dl.download_plan(root + path + "?token=private")
                    self.assertEqual(candidates[0], root + path + "?token=private")
                    self.assertEqual(len(candidates), len(set(candidates)))
                    self.assertIn(IW_ORIGIN + path, [x.split("?")[0] for x in candidates])
                    self.assertEqual(authorities, [IW_ORIGIN + path])
                    self.assertFalse(moving)
                    self.assertTrue(all("token=" not in x for x in candidates[1:]))
        self.assertFalse(dl.download_plan(IW_MIRROR + IW_PATH.replace("immortalwrt-imagebuilder", "openwrt-imagebuilder"))[0])
        self.assertFalse(dl.download_plan(IW_ORIGIN.replace("://", "://untrusted@") + IW_PATH)[0])

    def test_immortalwrt_uses_verified_mirror_after_slow_origin(self):
        calls = []

        def fake(url, target, **kw):
            calls.append(url)
            if kw.get("manifest"):
                self.assertEqual(url, IW_ORIGIN + IW_PATH.rsplit("/", 1)[0] + "/sha256sums")
                target.write_bytes((HASH + " *" + IW_NAME + "\n").encode())
                return "ok"
            if url == IW_ORIGIN + IW_PATH:
                target.write_bytes(b"partial")
                return "slow"
            self.assertEqual(url, IW_MIRROR + IW_PATH)
            self.assertEqual(target.stat().st_size, 0)
            target.write_bytes(BODY)
            return "ok"

        with patch.object(dl, "transfer", side_effect=fake):
            result = dl.get_archive(IW_ORIGIN + IW_PATH, self.project, self.shared)
        self.assertEqual(calls[1:], [IW_ORIGIN + IW_PATH, IW_MIRROR + IW_PATH])
        self.assertEqual(result.read_bytes(), BODY)

    def test_third_party_mirror_never_becomes_checksum_authority(self):
        with patch.object(dl, "transfer", return_value="wget_8") as transfers:
            with self.assertRaisesRegex(dl.DownloadError, "manifest_unavailable"):
                dl.get_archive(IW_MIRROR + IW_PATH, self.project, self.shared)
        transfers.assert_called_once()
        self.assertTrue(transfers.call_args.args[0].startswith(IW_ORIGIN + "/"))
        self.assertTrue(transfers.call_args.kwargs["manifest"])

    def test_moving_alias_refreshes_manifest_and_does_not_reuse_stale_bytes(self):
        url = IW_ORIGIN + "/snapshots/targets/mediatek/filogic/" + IW_NAME.replace("-24.10.5", "")
        for payload in (BODY, BODY + b"next"):
            digest = hashlib.sha256(payload).hexdigest()

            def fake(_url, target, **kw):
                name = url.rsplit("/", 1)[1]
                target.write_bytes((digest + " *" + name + "\n").encode() if kw.get("manifest") else payload)
                return "ok"

            with patch.object(dl, "transfer", side_effect=fake) as transfers:
                result = dl.get_archive(url, self.project, self.shared)
            self.assertEqual(transfers.call_count, 2)
            self.assertEqual(result.read_bytes(), payload)
        self.assertFalse(list(self.project.glob("verified-*.sha256")))


@unittest.skipUnless(os.name == "posix" and shutil.which("wget"), "GNU Wget on Linux required")
class RealWget(unittest.TestCase):
    def serve(self, respond):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                respond(self)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:{}/{}".format(server.server_port, NAME)

    def test_http_interruption_uses_range_and_reassembles(self):
        seen = []

        def respond(handler):
            header = handler.headers.get("Range")
            seen.append(header)
            first_half = len(BODY) // 2
            if header:
                offset = int(header.split("=")[1].split("-")[0])
                handler.send_response(206)
                handler.send_header("Content-Range", "bytes {}-{}/{}".format(offset, len(BODY) - 1, len(BODY)))
                payload = BODY[offset:]
            else:
                handler.send_response(200)
                payload = BODY
            handler.send_header("Content-Length", str(len(payload)))
            handler.end_headers()
            handler.wfile.write(payload if header else payload[:first_half])
            if not header:
                handler.connection.shutdown(socket.SHUT_WR)

        url = self.serve(respond)
        with tempfile.TemporaryDirectory() as work:
            part = Path(work) / "download.part"
            part.touch()
            with patch.object(dl, "POLL_SECONDS", .05):
                self.assertEqual(dl.transfer(url, part, limit=8), "ok")
            self.assertEqual(part.read_bytes(), BODY)
        self.assertEqual(seen, [None, "bytes={}-".format(len(BODY) // 2)])

    def test_low_speed_watchdog_stops_the_process(self):
        def respond(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "65536")
            handler.end_headers()
            handler.wfile.write(b"x")
            time.sleep(1)

        url = self.serve(respond)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "slow.part"
            path.touch()
            with patch.object(dl, "POLL_SECONDS", .03):
                self.assertEqual(dl.transfer(url, path, limit=2, speed=1024, window=.2), "slow")
            self.assertLess(path.stat().st_size, 65536)
