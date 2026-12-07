#!/usr/bin/env python3
"""Offline localization checks at the helper entry points."""

import collections
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system" / "lang"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
HEADINGS = {
    "FA": ("گام ۱: انتخاب منبع میان‌افزار", "اسکنر APK", "دستیار وارد کردن IPK/APK"),
    "ZH": ("第 1 步：选择固件来源", "APK 扫描器", "IPK/APK 导入向导"),
    "EN": ("Step 1: Firmware Source Selection", "APK SCANNER", "IPK IMPORT WIZARD"),
    "RU": ("Шаг 1: Выбор источника прошивки", "APK СКАНЕР", "IPK IMPORT WIZARD"),
}
HELPERS = ("create_profile", "apk_scanner", "import_ipk")
MISSING_PROFILE = "routerfw_missing_locale_fixture"


class HelperLocales(unittest.TestCase):
    def test_catalog_key_and_placeholder_parity(self):
        catalogs = []
        for lang in ("fa", "zh"):
            data = {}
            raw = (LANG / f"helper.{lang}.env").read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            for line in raw.decode("utf-8").splitlines():
                if not line or line.startswith("#"):
                    continue
                key, value = line.split("=", 1)
                self.assertRegex(key, r"^[A-Za-z_][A-Za-z0-9_]*$")
                self.assertNotIn(key, data)
                self.assertTrue(value.strip(), key)
                self.assertRegex(value, r"[\u0600-\u06ff]" if lang == "fa" else r"[\u4e00-\u9fff]")
                data[key] = collections.Counter(re.findall(r"@[1-9][0-9]*@|%d|\{\d+\}", value))
            catalogs.append(data)
        self.assertEqual(*catalogs)
        self.assertEqual(catalogs[0]["Scan_DoneSh"], {"%d": 3})
        self.assertEqual(catalogs[0]["Scan_DonePs"], {"{0}": 1, "{1}": 1, "{2}": 1})
        self.assertEqual(catalogs[0]["Imp_Title"], {"@1@": 1, "@2@": 1})

    def assert_entrypoints(self, powershell):
        with tempfile.TemporaryDirectory() as working_dir:
            for locale, headings in HEADINGS.items():
                env = dict(os.environ, SYS_LANG=locale, TERM="dumb")
                env.pop("APK_SCANNER_LANG", None)  # exercise the inherited builder locale
                for helper, expected in zip(HELPERS, headings):
                    with self.subTest(locale=locale, helper=helper, powershell=powershell):
                        target = ROOT / "system" / (helper + (".ps1" if powershell else ".sh"))
                        if powershell:
                            arg = "" if helper == "create_profile" else f" '{MISSING_PROFILE}'"
                            literal_path = str(target).replace("'", "''")
                            command = [
                                POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
                                f"& '{literal_path}'{arg}; exit $LASTEXITCODE",
                            ]
                        else:
                            command = ["bash", str(target)]
                            if helper != "create_profile":
                                command.append(MISSING_PROFILE)
                        result = subprocess.run(
                            command, cwd=working_dir, env=env, input=b"0\n", capture_output=True, timeout=16,
                        )
                        output = result.stdout.decode("utf-8", errors="replace")
                        error = result.stderr.decode("utf-8", errors="replace")
                        self.assertEqual(result.returncode, 0, output + error)
                        self.assertNotIn("Get-HelperText:", output + error)
                        self.assertNotIn("hui: command not found", output + error)
                        self.assertIn(expected, output, output + error)
                        if helper != "create_profile":
                            self.assertIn(MISSING_PROFILE, output)
                        if helper == "import_ipk":
                            self.assertNotIn("@1@", output)

    @unittest.skipUnless(os.name != "nt" and shutil.which("jq") and shutil.which("curl"),
                         "Bash helper smoke needs Linux/WSL, jq and curl")
    def test_bash_helpers_use_inherited_locale(self):
        self.assert_entrypoints(powershell=False)

    @unittest.skipUnless(POWERSHELL, "PowerShell is not installed")
    def test_powershell_helpers_use_inherited_locale(self):
        self.assert_entrypoints(powershell=True)


if __name__ == "__main__":
    unittest.main()
