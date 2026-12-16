"""Black-box release gate using a one-file fixture, never the project unpackers."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

import temp_support

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
EXT = "bat" if WINDOWS else "sh"
PACKER = f"_packer.{EXT}"
UNPACKER = f"_unpacker.{EXT}"
COMMAND = ["cmd", "/d", "/c"] if WINDOWS else ["bash"]


class PackerPublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="pack fixture ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        lang = self.work / "system/lang"
        lang.mkdir(parents=True)
        self.helper = lang / ("helper.ps1" if WINDOWS else "helper.sh")
        shutil.copyfile(ROOT / "system/lang" / self.helper.name, self.helper)
        (lang.parent / "version.env").write_bytes(b"ROUTERFW_VERSION=fixture-mark\n")
        for loc in ("ru", "en", "fa", "zh"):
            name = f"release.{loc}.env"
            shutil.copyfile(ROOT / "system/lang" / name, lang / name)
        self.worker = self.work / "system/packer_worker.ps1"
        text = (ROOT / PACKER).read_text(encoding="utf-8")
        if WINDOWS:
            shutil.copyfile(ROOT / "system/packer_worker.ps1", self.worker)
            start = text.index("call :ADD_FILE ")
            end = text.rindex("call :ADD_FILE ")
            text = text[:start] + 'call :ADD_FILE "sample.txt"' + text[text.index("\n", end):]
        else:
            start = text.index("FILES=(")
            text = text[:start] + "FILES=(sample.txt)" + text[text.index("\n)", start) + 2:]
        self.packer = self.work / PACKER
        self.packer.write_text(text, encoding="utf-8")
        (self.work / f"_Builder.{EXT}").write_text("echo called > check-all-called\n")
        self.sample = self.work / "sample.txt"
        # A one-line body must not become a scalar ending in a whitespace character.
        self.body = b"hello \t\n"
        self.original = self.body + b"# checksum:MD5=" + b"0" * 32
        self.sample.write_bytes(self.original)
        self.previous = self.work / UNPACKER
        self.previous.write_bytes(b"previous")
        self.env = {**os.environ, "SYS_LANG": "EN", "TERM": "xterm",
                    "TMPDIR": temp.name, "TEMP": temp.name, "TMP": temp.name}
        self.env.pop("ROUTERFW_TEST_MODE", None)
        self.env.pop("ROUTERFW_REPAIR", None)

    def invoke(self, script, directory, answer=None, *, repair=False):
        env = self.env.copy()
        if answer is None:
            env["ROUTERFW_TEST_MODE"] = "1"
        if repair:
            env["ROUTERFW_REPAIR"] = "1"
        return subprocess.run(COMMAND + [script], cwd=directory, env=env, input=answer or b"",
                              capture_output=True, timeout=40)

    def assert_previous_kept(self):
        self.assertEqual(self.previous.read_bytes(), b"previous")
        self.assertEqual(self.sample.read_bytes(), self.original)
        self.assertFalse((self.work / "check-all-called").exists())
        self.assertFalse(list(self.work.glob("routerFW_*")))
        self.assertFalse(list((self.work / "tmp").glob("routerfw-packer-*")))

    def test_cancel_does_not_invoke_check_all(self):
        result = self.invoke(PACKER, self.work, b"N\n")
        self.assertEqual(result.returncode, 0, result)
        # The real native UI helper must load before the confirmation prompt.
        self.assertIn(b"Builder fixture-mark [EN]", result.stdout)
        self.assertIn(b"OpenWrt Packer", result.stdout)
        self.assert_previous_kept()

    def test_helper_load_failure_cannot_publish(self):
        # A present but broken helper must not be packed as a successful release.
        self.helper.write_bytes(b"throw 'fixture error'\n" if WINDOWS else b"return 13\n")
        result = self.invoke(PACKER, self.work)
        self.assertNotEqual(result.returncode, 0, result)
        self.assert_previous_kept()

    def test_archive_roundtrip_normalizes_only_the_copy(self):
        # A first install gets a profile; subsequent releases and even repair
        # mode must not overwrite it once the personal flag exists.
        profile = Path("profiles/demo.conf")
        (self.work / profile).parent.mkdir()
        (self.work / profile).write_bytes(b"fixture profile\n")
        license_bytes = b"fixture legal notice\r\n\r\n"
        for name in ("LICENSE", "LICENSE.en"):
            (self.work / name).write_bytes(license_bytes)
        (self.work / "sample.sh").write_bytes(b"#!/bin/bash\nexit 0\n")
        source = self.packer.read_text(encoding="utf-8")
        if WINDOWS:
            before = 'call :ADD_FILE "sample.txt"'
            after = before + "".join(
                f'\ncall :ADD_FILE "{name}"'
                for name in ("profiles/demo.conf", "LICENSE", "LICENSE.en", "sample.sh")
            )
        else:
            before = "FILES=(sample.txt)"
            after = "FILES=(sample.txt profiles/demo.conf LICENSE LICENSE.en sample.sh)"
        self.assertIn(before, source)
        self.packer.write_text(source.replace(before, after, 1), encoding="utf-8")
        result = self.invoke(PACKER, self.work, b"Y\n")
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(self.sample.read_bytes(), self.original)
        self.assertFalse((self.work / "check-all-called").exists())
        [archive] = self.work.glob("routerFW_*")
        destination = self.work / "restore"
        destination.mkdir()
        if WINDOWS:
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.namelist(), [UNPACKER])
                z.extract(UNPACKER, destination)
        else:
            with tarfile.open(archive, "r:gz") as t:
                self.assertEqual(t.getnames(), [UNPACKER])
                self.assertTrue(t.getmember(UNPACKER).isfile())
                t.extract(UNPACKER, destination)
        result = self.invoke(UNPACKER, destination)
        self.assertEqual(result.returncode, 0, result)
        digest = hashlib.md5(self.body).hexdigest().encode()
        installed = self.body + b"# checksum:MD5=" + digest
        sample = destination / "sample.txt"
        self.assertEqual(sample.read_bytes(), installed)
        for name in ("LICENSE", "LICENSE.en"):
            self.assertEqual((destination / name).read_bytes(), license_bytes)
        if not WINDOWS:
            self.assertEqual(sample.stat().st_mode & 0o777, 0o644)
            self.assertEqual((destination / "sample.sh").stat().st_mode & 0o777, 0o755)
        self.assertTrue((destination / "profiles/personal.flag").is_file())
        self.assertTrue((destination / profile).read_bytes().startswith(b"fixture profile"))
        (destination / profile).write_bytes(b"local profile")
        sample.write_bytes(b"local file")
        result = self.invoke(UNPACKER, destination)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sample.read_bytes(), b"local file")
        self.assertFalse((destination / "sample.txt.routerfw.bak").exists())
        result = self.invoke(UNPACKER, destination, repair=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((destination / profile).read_bytes(), b"local profile")
        self.assertEqual(sample.read_bytes(), installed)
        self.assertEqual((destination / "sample.txt.routerfw.bak").read_bytes(), b"local file")

    def test_archive_failure_does_not_replace_unpacker(self):
        text = self.packer.read_text(encoding="utf-8")
        if WINDOWS:
            anchor = "$zip=[IO.Compression.ZipFile]::Open"
            self.assertIn(anchor, text)
            text = text.replace(anchor, "exit 21; " + anchor, 1)
        else:
            text = "tar() { return 21; }\n" + text
        self.packer.write_text(text, encoding="utf-8")
        result = self.invoke(PACKER, self.work)
        self.assertNotEqual(result.returncode, 0, result)
        self.assertIn(b"Could not create the archive", result.stdout + result.stderr)
        self.assert_previous_kept()

    def test_incomplete_worker_cannot_publish(self):
        if WINDOWS:
            # Even a successful worker with a ready marker must supply both outputs.
            self.worker.write_text(
                'param($FilePath, $Id, $TempDir)\n'
                '"done" | Set-Content -LiteralPath "$TempDir\\$Id.ready"\n'
                'exit 0\n'
            )
        else:
            self.packer.write_text("base64() { return 22; }\n" + self.packer.read_text(encoding="utf-8"), encoding="utf-8")
        result = self.invoke(PACKER, self.work)
        self.assertNotEqual(result.returncode, 0, result)
        expected = b"Worker checksum not found:" if WINDOWS else b"Could not encode file:"
        self.assertIn(expected, result.stdout + result.stderr)
        self.assert_previous_kept()

    @unittest.skipUnless(WINDOWS, "native Windows worker")
    def test_missing_chunk_cannot_publish(self):
        self.worker.write_text(
            'param($FilePath, $Id, $TempDir)\n'
            '("a"*32) | Set-Content -Encoding ASCII -LiteralPath "$TempDir\\$Id.md5"\n'
            '"done" | Set-Content -LiteralPath "$TempDir\\$Id.ready"\n'
            'exit 0\n'
        )
        result = self.invoke(PACKER, self.work)
        self.assertNotEqual(result.returncode, 0, result)
        self.assertIn(b"Worker output not found:", result.stdout + result.stderr)
        self.assert_previous_kept()
