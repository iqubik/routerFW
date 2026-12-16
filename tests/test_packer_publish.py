"""Black-box release gate using a one-file fixture, never the project unpackers."""

import hashlib
import os
from pathlib import Path
import re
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


def checked_manifest_rows(payload):
    footer = re.search(rb"(?m)^# checksum:MD5=([0-9a-f]{32})\r?\n?\Z", payload)
    if footer is None:
        raise AssertionError("missing final MD5 footer")
    body = payload[:footer.start()]
    if hashlib.md5(body).hexdigest().encode() != footer[1]:
        raise AssertionError("manifest MD5 mismatch")
    return body.decode("ascii").splitlines()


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

    def test_update_manifests_track_only_shipped_service_files(self):
        packer = (ROOT / PACKER).read_text(encoding="utf-8")
        if WINDOWS:
            paths = re.findall(r'^call :ADD_FILE "([^"]+)"\s*$', packer, re.M)
        else:
            block = packer.split("FILES=(", 1)[1].split("\n)", 1)[0]
            paths = re.findall(r'^\s*"([^"]+)"\s*$', block, re.M)
        paths = {p.replace("\\", "/") for p in paths}
        service = {
            p for p in paths if p.startswith("system/") or p in (".dockerignore", "_Builder." + EXT)
        }
        allowlist = checked_manifest_rows((ROOT / f"system/update_managed.{EXT}.txt").read_bytes())
        self.assertEqual(len(allowlist), len(set(allowlist)))
        self.assertEqual(set(allowlist), service)
        baseline = checked_manifest_rows((ROOT / f"system/update_baseline.{EXT}.tsv").read_bytes())
        self.assertEqual(len(baseline), len(set(baseline)))
        versions = set()
        for row in baseline:
            version, path, digest = row.split("\t")
            self.assertRegex(version, r"^[0-9]+(?:\.[0-9]+)+$")
            self.assertIn(path, service)
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
            versions.add(version)
        self.assertTrue({"4.60", "4.70", "4.71"}.issubset(versions))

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
        metadata = {f"system/update_managed.{EXT}.txt": b"_Builder." + EXT.encode() + b"\n",
                    f"system/update_baseline.{EXT}.tsv": b"4.71\t_Builder." + EXT.encode() + b"\n"}
        for path, body in metadata.items():
            (self.work / path).write_bytes(body + b"# checksum:MD5=" + b"0" * 32)
        source = self.packer.read_text(encoding="utf-8")
        extra = ("profiles/demo.conf", "system/version.env", "LICENSE", "LICENSE.en", "sample.sh", *metadata)
        if WINDOWS:
            before = 'call :ADD_FILE "sample.txt"'
            after = before + "".join(
                f'\ncall :ADD_FILE "{name}"'
                for name in extra
            )
        else:
            before = "FILES=(sample.txt)"
            after = "FILES=(sample.txt " + " ".join(extra) + ")"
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
        for path, body in metadata.items():
            self.assertEqual((self.work / path).read_bytes(), body + b"# checksum:MD5=" + b"0" * 32)
            self.assertEqual(checked_manifest_rows((destination / path).read_bytes()), body.decode().splitlines())
        for name in ("LICENSE", "LICENSE.en"):
            self.assertEqual((destination / name).read_bytes(), license_bytes)
        if not WINDOWS:
            self.assertEqual(sample.stat().st_mode & 0o777, 0o644)
            self.assertEqual((destination / "sample.sh").stat().st_mode & 0o777, 0o755)
        self.assertTrue((destination / "profiles/personal.flag").is_file())
        self.assertTrue((destination / profile).read_bytes().startswith(b"fixture profile"))
        executable = destination / "sample.sh"
        expected_script = executable.read_bytes()
        if not WINDOWS:
            executable.chmod(0o644)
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
        if not WINDOWS:
            self.assertTrue(executable.stat().st_mode & 0o100)
            self.assertEqual(executable.read_bytes(), expected_script)
            self.assertFalse((destination / "sample.sh.routerfw.bak").exists())

    def test_different_installed_version_without_updater_aborts_without_writes(self):
        result = self.invoke(PACKER, self.work)
        self.assertEqual(result.returncode, 0, result.stderr)
        destination = self.work / "old release"
        (destination / "system").mkdir(parents=True)
        (destination / "profiles").mkdir()
        version = destination / "system/version.env"
        version.write_bytes(b"ROUTERFW_VERSION=4.71\n")
        profile = destination / "profiles/personal.flag"
        profile.write_bytes(b"sentinel")
        shutil.copyfile(self.previous, destination / UNPACKER)
        for repair in (False, True):
            with self.subTest(repair=repair):
                result = self.invoke(UNPACKER, destination, repair=repair)
                self.assertNotEqual(result.returncode, 0, result)
                self.assertIn(b"clean folder", result.stderr)
                self.assertFalse((destination / "sample.txt").exists())
                self.assertEqual(version.read_bytes(), b"ROUTERFW_VERSION=4.71\n")
                self.assertEqual(profile.read_bytes(), b"sentinel")

    def test_other_platform_is_rejected_before_same_version_repair(self):
        self.assertEqual(self.invoke(PACKER, self.work).returncode, 0)
        dst = self.work / "other platform"
        (dst / "system").mkdir(parents=True)
        other = dst / ("_Builder.sh" if WINDOWS else "_Builder.bat")
        other.write_bytes(b"other launcher")
        version = dst / "system/version.env"
        version.write_bytes(b"ROUTERFW_VERSION=fixture-mark\n")
        shutil.copyfile(self.previous, dst / UNPACKER)
        for repair in (False, True):
            with self.subTest(repair=repair):
                result = self.invoke(UNPACKER, dst, repair=repair)
                self.assertNotEqual(result.returncode, 0, result)
                self.assertIn(b"different platform", result.stderr)
                self.assertFalse((dst / "sample.txt").exists())
                self.assertEqual(other.read_bytes(), b"other launcher")
                self.assertEqual(version.read_bytes(), b"ROUTERFW_VERSION=fixture-mark\n")

    def test_old_legacy_and_pending_installations_dispatch_from_a_private_stage(self):
        install_helper = (
            "system/update_install.ps1" if WINDOWS else "system/update_install.sh"
        )
        self.assertFalse((self.work / install_helper).exists())
        helper_code = (
            r"""param([string]$Mode,[string]$Target)
$root = Split-Path -Parent $PSScriptRoot
if ((Get-Item -LiteralPath $root).FullName -eq $Target -or
    (Test-Path -LiteralPath (Join-Path $root 'profiles'))) { exit 7 }
[IO.File]::WriteAllText((Join-Path $Target 'update-route.txt'), $Mode)
exit 0
"""
            if WINDOWS else
            "#!/bin/bash\n"
            'root=$(cd -P -- "$(dirname -- "$0")/.." && pwd)\n'
            '[[ "$root" != "$2" && ! -e "$root/profiles" ]] || exit 7\n'
            'printf "%s" "$1" > "$2/update-route.txt"\n'
        )
        (self.work / install_helper).write_text(helper_code, encoding="utf-8")
        packer = self.packer.read_text(encoding="utf-8")
        old, new = (
            ('call :ADD_FILE "sample.txt"',
             f'call :ADD_FILE "sample.txt"\ncall :ADD_FILE "{install_helper}"')
            if WINDOWS else
            ("FILES=(sample.txt)", f"FILES=(sample.txt {install_helper})")
        )
        self.assertIn(old, packer)
        self.packer.write_text(packer.replace(old, new, 1), encoding="utf-8")
        self.assertEqual(self.invoke(PACKER, self.work).returncode, 0)
        for name, version, pending, expected in (
            ("older than 4.71", "4.60", False, "apply"),
            ("versionless install", None, False, "apply"),
            ("new version with pending receipt", "fixture-mark", True, "recover"),
        ):
            with self.subTest(name=name):
                target = self.work / name
                (target / "system").mkdir(parents=True)
                profile = target / "profiles/personal.flag"
                profile.parent.mkdir()
                profile.write_bytes(b"sentinel")
                if version:
                    (target / "system/version.env").write_bytes(
                        f"ROUTERFW_VERSION={version}\n".encode("ascii")
                    )
                else:
                    (target / f"_Builder.{EXT}").write_bytes(b"historic launcher")
                if pending:
                    receipt = target / ".routerfw-update/pending.json"
                    receipt.parent.mkdir()
                    receipt.write_text("test-only", encoding="utf-8")
                shutil.copyfile(self.previous, target / UNPACKER)
                result = self.invoke(UNPACKER, target)
                self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
                self.assertEqual((target / "update-route.txt").read_text(), expected)
                self.assertEqual(profile.read_bytes(), b"sentinel")
                self.assertFalse((target / "sample.txt").exists())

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
