"""Localization of checker and path-index diagnostics; no network probes."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_locale_catalogs import read_catalog

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system/lang"
LOCALES = ("en", "ru", "fa", "zh")
PS = shutil.which("powershell") or shutil.which("pwsh")
spec = importlib.util.spec_from_file_location("checker_fixture", ROOT / "scripts/checker/checker.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class OperatorMessages(unittest.TestCase):
    def test_identical_key_and_field_contracts(self):
        catalogs = [read_catalog(LANG / f"checker.{loc}.env") for loc in LOCALES]
        shapes = [{key: sorted(re.findall(r"\{[a-z]+\}", value))
                   for key, value in data.items()} for data in catalogs]
        self.assertTrue(all(shape == shapes[0] for shape in shapes))

    def test_checker_default_cancel_does_not_probe_or_remove_result_files(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "domains input.txt"
            fixture.write_text("example.invalid\n", encoding="utf-8")
            for locale in LOCALES:
                catalog = read_catalog(LANG / f"checker.{locale}.env")
                output = io.StringIO()
                with (
                    patch.object(checker, "configure_redirected_utf8"),
                    patch.object(checker.sys.stdin, "isatty", return_value=True),
                    patch("builtins.input", return_value="") as prompt,
                    patch.object(checker, "check_domain") as probe,
                    patch.object(checker.os, "remove") as remove,
                    contextlib.redirect_stdout(output),
                ):
                    self.assertEqual(checker.main(["--lang", locale, "--input", str(fixture)]), 0)
                    probe.assert_not_called()
                    remove.assert_not_called()
                    prompt.assert_called_once_with(catalog["checker_choice"] + " ")
                self.assertIn(catalog["checker_start"], output.getvalue())
                self.assertIn(catalog["checker_cancel"], output.getvalue())

    @unittest.skipUnless(PS, "PowerShell required")
    def test_tree_diagnostics_use_locale_but_artifact_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "root"
            root.mkdir()
            (root / "file").write_text("PRIVATE", encoding="utf-8")
            output = root.parent / "WORKTREE_TREE.md"
            command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(ROOT / "scripts/write_worktree_tree.ps1"), "-Output", str(output)]
            reference = None
            for locale in LOCALES:
                env = dict(os.environ, SYS_LANG=locale, PYTHONIOENCODING="utf-8")
                result = subprocess.run(command + ["-Root", str(root / "absent")], env=env,
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 1, result.stderr)
                catalog = read_catalog(LANG / f"checker.{locale}.env")
                self.assertIn(catalog["tree_missing_root"].split("{path}")[0].encode("utf-8"), result.stderr)
                result = subprocess.run(command + ["-Root", str(root)], env=env,
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                current = output.read_bytes()
                if reference is None:
                    reference = current
                self.assertEqual(current, reference)
                self.assertNotIn(b"PRIVATE", current)
