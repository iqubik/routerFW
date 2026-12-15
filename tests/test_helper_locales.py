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
    "RU": ("Шаг 1: Выбор источника прошивки", "APK СКАНЕР", "МАСТЕР ИМПОРТА IPK/APK"),
}
HELPERS = ("create_profile", "apk_scanner", "import_ipk")
MISSING_PROFILE = "routerfw_missing_locale_fixture"


class HelperLocales(unittest.TestCase):
    def test_catalog_key_and_placeholder_parity(self):
        catalogs = []
        for lang in ("fa", "zh", "ru", "en"):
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
                if lang in ("fa", "zh"):
                    self.assertRegex(value, r"[\u0600-\u06ff]" if lang == "fa" else r"[\u4e00-\u9fff]")
                data[key] = collections.Counter(re.findall(r"@[1-9][0-9]*@|%d|\{\d+\}", value))
            catalogs.append(data)
        for catalog in catalogs[1:]:
            self.assertEqual(catalogs[0], catalog)
        self.assertEqual(catalogs[0]["Scan_DoneSh"], {"%d": 3})
        self.assertEqual(catalogs[0]["Scan_DonePs"], {"{0}": 1, "{1}": 1, "{2}": 1})
        self.assertEqual(catalogs[0]["Imp_Title"], {"@1@": 1, "@2@": 1})

    def exercise_legacy_results(self, powershell):
        # A partial update may leave an older helper catalog alongside new scripts.
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            script = "helper.ps1" if powershell else "helper.sh"
            shutil.copyfile(LANG / script, root / script)
            keys = ("Result_Checked Result_Imported Result_Skipped Result_Error Result_Warning "
                    "Result_Pending Result_Declined Result_Interrupted")
            expected = []
            for locale in ("ru", "en", "fa", "zh"):
                name = f"helper.{locale}.env"
                lines = (LANG / name).read_text(encoding="utf-8").splitlines()
                old = [line for line in lines if not line.startswith("Result_")]
                old.append(f"Result_Checked=local-{locale}")
                old.append("Result_Declined=")
                (root / name).write_bytes(("\n".join(old) + "\n").encode())
                # The actual catalog wins; only missing package labels get defaults.
                base = "ru" if locale == "ru" else "en"
                lines = (LANG / f"helper.{base}.env").read_text(encoding="utf-8").splitlines()
                labels = dict(line.split("=", 1) for line in lines if line.startswith("Result_"))
                labels["Result_Checked"] = f"local-{locale}"
                expected.extend(labels[key] for key in keys.split())
            if powershell:
                cmd = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                       "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
                       ". ./helper.ps1; foreach ($lang in 'RU','EN','FA','ZH') { "
                       "Initialize-HelperMessages $lang; "
                       f"foreach ($k in '{keys}'.Split(' ')) {{ Get-HelperText $k }} }}; "
                       "try { Get-HelperText Unrelated_Missing; exit 9 } "
                       "catch { if ($_.Exception.Message -ne '[i18n:Unrelated_Missing]') {throw}; exit 0 }"]
            else:
                cmd = ["bash", "-c", 'source ./helper.sh; for lang in RU EN FA ZH; do '
                       'hui_init "$lang" || exit 8; '
                       f'for k in {keys}; do hui "$k" || exit 7; echo; done; done; '
                       'if hui Unrelated_Missing >/dev/null; then exit 9; fi']
            result = subprocess.run(cmd, cwd=root, capture_output=True, timeout=16)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.decode("utf-8").splitlines(), expected)

    @unittest.skipUnless(os.name != "nt" and shutil.which("bash"), "native Bash probe")
    def test_bash_legacy_package_results(self):
        self.exercise_legacy_results(powershell=False)

    @unittest.skipUnless(POWERSHELL, "PowerShell is not installed")
    def test_powershell_legacy_package_results(self):
        # Windows PowerShell 5.1 otherwise reads the embedded labels as ANSI.
        self.assertTrue((LANG / "helper.ps1").read_bytes().startswith(b"\xef\xbb\xbf"))
        self.exercise_legacy_results(powershell=True)

    @unittest.skipUnless(os.name != "nt" and shutil.which("bash"), "native Bash probe")
    def test_packed_checksum_footer_does_not_change_success_in_any_locale(self):
        for lc in ("C", "C.UTF-8"):
            for locale in HEADINGS:
                with self.subTest(lc=lc, locale=locale), tempfile.TemporaryDirectory() as work:
                    root = Path(work)
                    loader = root / "helper.sh"
                    shutil.copyfile(LANG / loader.name, loader)
                    content = (LANG / f"helper.{locale.lower()}.env").read_bytes()
                    content = b"\n".join(line for line in content.splitlines()
                                         if not line.startswith(b"# checksum:MD5="))
                    # Packers may emit the footer without a terminating newline.
                    (root / f"helper.{locale.lower()}.env").write_bytes(
                        content + b"\n# checksum:MD5=00000000000000000000000000000000")
                    result = subprocess.run(
                        ["bash", "-c", 'source "$1"; hui_init "$2" && hui Scan_Title',
                         "bash", str(loader), locale],
                        env=dict(os.environ, LC_ALL=lc), capture_output=True, timeout=5,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(HEADINGS[locale][1], result.stdout.decode("utf-8"))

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
                        self.assertRegex(output, r"OpenWrt FW (Windows|Linux) Builder")
                        self.assertIn(f"[{locale}]", output)
                        self.assertIn("\N{BOX DRAWINGS LIGHT DOWN AND RIGHT}", output)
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
