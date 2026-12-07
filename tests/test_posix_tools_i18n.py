"""Verify router utilities remain standalone under POSIX sh and wget piping."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_locale_catalogs import read_catalog

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system" / "lang"
SHELL = shutil.which("sh")
LOCALES = ("en", "ru", "fa", "zh")


class GeneratedTools(unittest.TestCase):
    def test_tables_match_central_catalogs(self):
        check = subprocess.run([sys.executable, "-B", "scripts/generate_posix_tools_i18n.py", "--check"],
                               cwd=ROOT, capture_output=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    @unittest.skipUnless(os.name != "nt" and SHELL, "native POSIX sh probe")
    def test_embedded_renderer_interpolates_once_on_piped_posix_sh(self):
        sample = "iface @2@ ' \\ Ä"
        fixtures = {
            "diag": ("ToolDiag_link_up", ["@1@", "@2@", "@3@"], [sample, "1000", "full"]),
            "show_pkgs": ("ToolPkgs_rom", [], []),
            "packager": ("ToolPack_missing", ["@1@"], [sample]),
            "upgrade": ("ToolUpgrade_notice", [], []),
        }
        for locale in LOCALES:
            catalog = read_catalog(LANG / f"tools.{locale}.env")
            for script, (key, tokens, args) in fixtures.items():
                with self.subTest(locale=locale, script=script):
                    source = (ROOT / f"scripts/{script}.sh").read_text(encoding="utf-8")
                    table = source.split("# BEGIN GENERATED POSIX TOOL I18N\n")[1]
                    table = table.split("# END GENERATED POSIX TOOL I18N")[0]
                    text = table + f'routerfw_tool_text {key} "$@"\n'
                    env = dict(os.environ, ROUTERFW_LANG=locale, SYS_LANG="")
                    run = subprocess.run([SHELL, "-s", "--", *args], input=text.encode("utf-8"),
                                         capture_output=True, env=env, check=True)
                    expected = catalog[key]
                    # Reference replacement uses original template matches only.
                    import re
                    values = dict(zip(tokens, args))
                    expected = re.sub(r"@[1-3]@", lambda m: values[m[0]], expected)
                    self.assertEqual(run.stdout.decode("utf-8"), expected + "\n")

    @unittest.skipUnless(os.name != "nt" and SHELL, "native POSIX sh probe")
    def test_packager_localizes_output_without_translating_manifest(self):
        script = ROOT / "scripts/packager.sh"
        with tempfile.TemporaryDirectory() as folder:
            status = Path(folder) / "opkg fixture"
            status.write_text("Package: sample\nVersion: 1\n\nPackage: automatic\nAuto-Installed: yes\n")
            for locale in LOCALES:
                env = dict(os.environ, ROUTERFW_LANG=locale, SYS_LANG="")
                result = subprocess.run([SHELL, str(script), str(status)], env=env,
                                        capture_output=True, encoding="utf-8", check=True)
                out = Path(folder) / "status_lite"
                text = read_catalog(LANG / f"tools.{locale}.env")["ToolPack_short"]
                self.assertIn(text.replace("@1@", str(out)), result.stdout)
                self.assertEqual(out.read_text(), "sample\n")

    @unittest.skipUnless(os.name != "nt" and SHELL, "native POSIX sh probe")
    def test_upgrade_translates_failure_and_does_not_report_completion(self):
        with tempfile.TemporaryDirectory() as folder:
            opkg = Path(folder) / "opkg"
            opkg.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$OPKG_CALL_LOG\"\ncase $1 in update) exit 18;; esac\n")
            opkg.chmod(0o755)
            calls = Path(folder) / "calls"
            env = dict(os.environ, ROUTERFW_LANG="fa", SYS_LANG="", OPKG_CALL_LOG=str(calls),
                       PATH=folder + os.pathsep + os.environ["PATH"])
            result = subprocess.run([SHELL, str(ROOT / "scripts/upgrade.sh")], env=env,
                                    capture_output=True, encoding="utf-8")
            self.assertNotEqual(result.returncode, 0)
            catalog = read_catalog(LANG / "tools.fa.env")
            self.assertIn(catalog["ToolUpgrade_failed"], result.stderr)
            self.assertNotIn(catalog["ToolUpgrade_done"], result.stdout)
            self.assertEqual(calls.read_text().splitlines(), ["update"])


if __name__ == "__main__":
    unittest.main()
