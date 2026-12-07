"""Contract checks for the released interface dictionaries and documentation."""
from collections import Counter
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
LANG = ROOT / "system" / "lang"
DOCS = ROOT / "docs"
LOCALES = ("en", "ru", "fa", "zh")
COLOR = re.compile(r"\{C_[A-Z]+\}")
PERCENT = re.compile(r"%(?:%|[sd])")
HELPER_ARG = re.compile(r"@[1-9][0-9]*@")


def read_catalog(path):
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf") or b"\r" in data:
        raise ValueError(f"{path.name}: expected UTF-8 without BOM and LF")
    result = {}
    for lineno, line in enumerate(data.decode("utf-8").splitlines(), 1):
        if not line or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key) or key in result:
            raise ValueError(f"{path.name}:{lineno}: invalid or duplicate key {key!r}")
        if not value.strip():
            raise ValueError(f"{path.name}:{lineno}: empty value for {key}")
        result[key] = value
    return result


class LocaleCatalogs(unittest.TestCase):
    def test_ui_catalogs_have_the_same_keys_and_tokens(self):
        catalogs = {loc: read_catalog(LANG / f"{loc}.env") for loc in LOCALES}
        base = catalogs["en"]
        for loc, messages in catalogs.items():
            self.assertEqual(set(base), set(messages), loc)
            for key, text in messages.items():
                with self.subTest(locale=loc, key=key):
                    self.assertEqual(Counter(PERCENT.findall(base[key])), Counter(PERCENT.findall(text)))
                    if loc in ("fa", "zh"):
                        self.assertEqual(Counter(COLOR.findall(base[key])), Counter(COLOR.findall(text)))
                        self.assertNotIn("!", text)  # cmd.exe delayed expansion
        self.assertRegex(catalogs["fa"]["L_PROFILES"], r"[\u0600-\u06ff]")
        self.assertRegex(catalogs["zh"]["L_PROFILES"], r"[\u4e00-\u9fff]")

    def test_helper_catalogs_have_the_same_keys_and_arguments(self):
        fa = read_catalog(LANG / "helper.fa.env")
        zh = read_catalog(LANG / "helper.zh.env")
        self.assertNotEqual(fa, zh)
        self.assertEqual(set(fa), set(zh))
        for key in fa:
            self.assertEqual(Counter(HELPER_ARG.findall(fa[key])), Counter(HELPER_ARG.findall(zh[key])), key)

    def test_each_localized_index_links_all_nine_lessons(self):
        for loc in ("fa", "zh"):
            index = (DOCS / f"index.{loc}.md").read_text(encoding="utf-8-sig")
            for source in sorted(DOCS.glob("[0-9][0-9]-*.en.md")):
                name = source.name.replace(".en.md", f".{loc}.md")
                with self.subTest(locale=loc, lesson=name):
                    self.assertIn(name, index)

    def test_release_packers_include_the_locales_and_public_docs(self):
        for loc in ("fa", "zh"):
            required = {
                f"system/lang/{loc}.env", f"system/lang/helper.{loc}.env", f"README.{loc}.md",
                f"docs/index.{loc}.md", f"docs/map.{loc}.md", f"docs/audit.{loc}.md",
                f"docs/ARCHITECTURE_{loc}.md", f"docs/ARCHITECTURE_diagram_{loc}.md",
            }
            lessons = {p.name.replace(".en.md", f".{loc}.md") for p in DOCS.glob("[0-9][0-9]-*.en.md")}
            self.assertEqual(len(lessons), 9)
            required.update(f"docs/{lesson}" for lesson in lessons)
            for packer, helper in (("_packer.sh", "helper.sh"), ("_packer.bat", "helper.ps1")):
                manifest = (ROOT / packer).read_text(encoding="utf-8-sig").replace("\\", "/")
                for name in sorted(required | {f"system/lang/{helper}"}):
                    with self.subTest(locale=loc, packer=packer, name=name):
                        self.assertTrue((ROOT / name).is_file())
                        self.assertEqual(manifest.count(f'"{name}"'), 1)
