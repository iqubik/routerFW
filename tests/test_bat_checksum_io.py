"""A Windows profile checksum must not report success when the copy fails."""

import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

import temp_support

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "native Windows read-only attribute")
class BatChecksumIOTests(unittest.TestCase):
    def test_check_and_clear_report_write_failure_and_can_retry(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            for path in ("_Builder.bat", "system/lang/en.env", "system/lang/ru.env", "system/version.env"):
                (work / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / path, work / path)
            profile = work / "profiles/fixture.conf"
            profile.parent.mkdir()
            body = b'PROFILE_NAME="fixture"\nTARGET_PROFILE="fixture"\nSRC_ARCH="test"\n'
            signed = body + b"# checksum:MD5=" + hashlib.md5(body).hexdigest().encode()
            profile.write_bytes(body)
            env = dict(os.environ, TEMP=name, TMP=name, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1")

            def invoke(action):
                return subprocess.run(
                    ["cmd.exe", "/d", "/c", "call", "_Builder.bat", "--lang=EN", action, "1"],
                    cwd=work, env=env, input=b"", capture_output=True, timeout=30,
                )

            for action, expected in (("check", signed), ("check-clear", body)):
                with self.subTest(action=action):
                    before = profile.read_bytes()
                    profile.chmod(stat.S_IREAD)
                    try:
                        denied = invoke(action)
                        self.assertNotEqual(denied.returncode, 0, denied)
                        self.assertEqual(profile.read_bytes(), before)
                    finally:
                        profile.chmod(stat.S_IREAD | stat.S_IWRITE)
                    allowed = invoke(action)
                    self.assertEqual(allowed.returncode, 0, allowed)
                    self.assertEqual(profile.read_bytes(), expected)
