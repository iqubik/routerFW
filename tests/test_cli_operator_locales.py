"""Public Python CLI locales and important questions exercised end to end."""
import ast
import os
from pathlib import Path
import re
import string
import subprocess
import sys
import tempfile
import unittest

from test_locale_catalogs import read_catalog

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system" / "lang"
SIGNATURES = {
    "EN": ("distribution", "memory", "both suites", "excluded filenames", "replaces"),
    "RU": ("дистрибутив", "память", "оба набора", "исключённых файлов", "заменяет"),
    "FA": ("توزیع", "حافظه", "دو مجموعه", "کنارگذاشته‌شده", "جایگزینی"),
    "ZH": ("发行版", "内存", "两个测试套件", "被排除文件", "替换"),
}


class CliOperatorLocales(unittest.TestCase):
    def invoke(self, script, *args, answer=""):
        env = os.environ | {"PYTHONIOENCODING": "utf-8", "SYS_LANG": "EN"}
        return subprocess.run([sys.executable, "-B", str(ROOT / 'scripts' / script), *args],
                              env=env, input=answer, encoding="utf-8",
                              capture_output=True, timeout=15)

    def test_strict_key_and_placeholder_parity_and_literal_call_coverage(self):
        catalogs = {loc: read_catalog(LANG / f"cli.{loc.lower()}.env") for loc in SIGNATURES}
        english = catalogs["EN"]
        for loc, messages in catalogs.items():
            self.assertEqual(messages.keys(), english.keys())
            for key, source in english.items():
                with self.subTest(locale=loc, key=key):
                    fields = lambda value: {item[1:3] for item in string.Formatter().parse(value)
                                            if item[1] is not None}
                    self.assertEqual(fields(source), fields(messages[key]))
                    if loc != "EN":
                        self.assertNotEqual(source, messages[key])
        for filename in ("testgate.py", "package_source_zip.py"):
            script = ast.parse((ROOT / 'scripts' / filename).read_text(encoding="utf-8"))
            for node in ast.walk(script):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "text"):
                    key = node.args[0].value
                    self.assertIn(key, english)
                    expected = {field for _, field, _, _ in string.Formatter().parse(english[key])
                                if field is not None}
                    self.assertEqual({keyword.arg for keyword in node.keywords}, expected, key)

    def test_testgate_questions_explain_resource_tradeoff_and_safe_cancel(self):
        for loc, terms in SIGNATURES.items():
            with self.subTest(locale=loc):
                result = self.invoke("testgate.py", "--menu", "--lang=" + loc, answer="\n\n\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                for term in (*terms[:3], "Enter", "WSL", "Y"):
                    self.assertIn(term.casefold(), result.stdout.casefold())
                self.assertNotRegex(result.stdout, re.compile(r"(?:tester\.sh|tester\.bat).*(?:started)", re.I))

    def test_zip_questions_explain_path_privacy_and_overwrite_default(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.zip"
            output.write_bytes(b"ORIGINAL")
            for loc, terms in SIGNATURES.items():
                with self.subTest(locale=loc):
                    result = self.invoke("package_source_zip.py", "--menu", "--lang", loc,
                                         "--root", directory, "--output", str(output),
                                         answer="2\nn\nn\n")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    for term in (*terms[3:], "Enter", "existing.zip", "[Y/n]"):
                        self.assertIn(term, result.stdout)
                    self.assertEqual(output.read_bytes(), b"ORIGINAL")


@unittest.skipUnless(os.name == "nt", "requires native cmd.exe")
class BatchBootstrapLocales(unittest.TestCase):
    def test_batch_bootstrap_works_without_python_and_respects_language(self):
        import shutil
        with tempfile.TemporaryDirectory(prefix="routerfw ! & bootstrap-") as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "system/lang").mkdir(parents=True)
            for name in ("testgate.bat", "package_source_zip.bat"):
                shutil.copyfile(ROOT / 'scripts' / name, root / 'scripts' / name)
            (root / "scripts/package_source_zip.py").touch()
            (root / "scripts/python_runtime.bat").write_bytes(
                b'@echo off\r\nset "ROUTERFW_PYTHON_EXE="\r\nexit /b 0\r\n'
            )
            shutil.copyfile(LANG / "cli_bootstrap.bat", root / "system/lang/cli_bootstrap.bat")
            for loc in SIGNATURES:
                name = f"cli.{loc.lower()}.env"
                shutil.copyfile(LANG / name, root / "system/lang" / name)
                expected = read_catalog(LANG / name)["cli_boot_no_python"].encode("utf-8")
                for wrapper, args in (
                    ("testgate.bat", f"--lang={loc}"),
                    ("package_source_zip.bat", f"--lang {loc}"),
                    ("testgate.bat", f'"--lang={loc}"'),
                    ("testgate.bat", ""),
                ):
                    with self.subTest(locale=loc, wrapper=wrapper, args=args):
                        env = os.environ | {"SYS_LANG": "EN" if args else loc}
                        # cmd parses the /c remainder itself, not as CRT argv.
                        # Passing a list here adds backslashes before the literal quotes.
                        result = subprocess.run(
                            f"cmd.exe /d /c scripts\\{wrapper} {args}", cwd=root,
                            env=env, capture_output=True, timeout=15,
                        )
                        self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
                        self.assertIn(expected, result.stderr)
