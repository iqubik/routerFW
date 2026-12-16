"""Cross-runtime checks for catalog-only helper/build/packaging messages."""
from collections import Counter
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_locale_catalogs import read_catalog, HELPER_ARG, LOCALES, LANG, ROOT


def shell_lookups(text):
    return set(re.findall(r"\bhui +([A-Za-z][A-Za-z0-9_]+)", text))


class CatalogMigration(unittest.TestCase):
    def test_no_new_unclassified_prose_candidates(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts/check_i18n_coverage.py")],
            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=30,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_batch_runner_recognizes_nested_prose_not_generated_code(self):
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location("check_i18n_coverage", ROOT / "scripts/check_i18n_coverage.py")
        coverage = module_from_spec(spec)
        spec.loader.exec_module(coverage)

        generated = r'''echo # A comment in the generated runner >> "%RUNNER_SCRIPT%"
echo     grep -Fq ': export CCACHE_DIR:=$(STAGING_DIR)/ccache)' include/package.mk ^&^& >> "%RUNNER_SCRIPT%"
echo if [ "$MC_CCACHE_LEGACY" = 0 ]; then printf '%%s\n' 'CONFIG_CCACHE_DIR="/ccache"' ^>^> .config; fi >> "%RUNNER_SCRIPT%"
echo printf 'translate this text' >> "%RUNNER_SCRIPT%"
'''
        self.assertEqual(list(coverage.shell_lines(generated)), [
            (4, "printf 'translate this text' >> \"%RUNNER_SCRIPT%\""),
        ])

        powershell = """echo powershell -Command "try{throw $env:Unpack_DecodeFailed}catch{[Console]::Error.WriteLine($_.Exception.Message)}"
echo powershell -Command "try{throw 'literal error message'}catch{[Console]::Error.WriteLine($_.Exception.Message)}"
echo powershell -Command "try{throw $env:Unpack_DecodeFailed}catch{[Console]::Error.WriteLine('literal console message')}"
"""
        self.assertEqual([line for line, _ in coverage.shell_lines(powershell)], [2, 3])

    def test_domain_catalogs_have_identical_contracts(self):
        for domain in ("helper", "build", "release"):
            catalogs = {loc: read_catalog(LANG / f"{domain}.{loc}.env") for loc in LOCALES}
            english = catalogs["en"]
            for loc, messages in catalogs.items():
                with self.subTest(domain=domain, locale=loc):
                    self.assertEqual(set(english), set(messages))
                    for key, text in messages.items():
                        self.assertEqual(
                            Counter(HELPER_ARG.findall(english[key])),
                            Counter(HELPER_ARG.findall(text)), key,
                        )
                        if domain == "release":
                            # These are batch data and must not require CMD escaping
                            # when inserted into standalone unpackers.
                            self.assertNotRegex(text, r'[!%&|<>^"]', key)

    def test_calls_reference_declared_keys(self):
        helper_keys = set(read_catalog(LANG / "helper.en.env"))
        for stem in ("apk_scanner", "create_profile", "import_ipk"):
            shell = (ROOT / f"system/{stem}.sh").read_text()
            ps = (ROOT / f"system/{stem}.ps1").read_text(encoding="utf-8-sig")
            self.assertLessEqual(shell_lookups(shell), helper_keys)
            self.assertLessEqual(set(re.findall(r"\bGet-HelperText +(\w+)", ps)), helper_keys)
            self.assertNotIn("TemplateFallback", ps)
            self.assertNotRegex(shell, r"hui(?:_template)? +\w+ +['\"][^$]")
            self.assertNotRegex(ps, r"Get-HelperText +\w+ +['\"]")
        build_keys = set(read_catalog(LANG / "build.en.env"))
        for name in ("ib_builder", "src_builder", "src_prebuilt"):
            self.assertLessEqual(shell_lookups((ROOT / f"system/{name}.sh").read_text()), build_keys)
        release_keys = set(read_catalog(LANG / "release.en.env"))
        packer = (ROOT / "_packer.sh").read_text()
        self.assertLessEqual(shell_lookups(packer), release_keys)
        self.assertLessEqual(set(re.findall(r"\brelease_text +(Unpack_\w+)", packer)), release_keys)

    def test_menuconfig_runner_messages_are_safe_in_bat_to_bash_literal(self):
        bat = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        keys = set(re.findall(r"'!(L_MC_[A-Z0-9_]+)!'", bat))
        # Check the actual messages in the generated runner, not the count of
        # messages from the former inline Git/package preparation.
        self.assertLessEqual({
            "L_MC_READ_PROFILE", "L_MC_PREPARE", "L_MC_RESTORE", "L_MC_FROM_PROFILE",
            "L_MC_EXPLICIT_DEVICE", "L_MC_CCACHE_FAILED", "L_MC_LAUNCH",
        }, keys)
        for loc in LOCALES:
            catalog = read_catalog(LANG / f"{loc}.env")
            for key in keys:
                with self.subTest(locale=loc, key=key):
                    # CMD delayed expansion and the generated Bash single quotes
                    # must not reinterpret a translator's text as syntax.
                    self.assertNotRegex(catalog[key], r"['!%\r\n]")

    def test_standalone_hook_table_matches_shared_build_catalogs(self):
        script = (ROOT / "scripts/hooks.sh").read_text(encoding="utf-8-sig")
        table = script.split("<<'ROUTERFW_HOOK_CATALOG'\n", 1)[1].split(
            "\nROUTERFW_HOOK_CATALOG", 1
        )[0]
        rows = [line.split("|") for line in table.splitlines()]
        self.assertGreaterEqual(len(rows), 50)
        self.assertTrue(all(len(row) == 5 for row in rows))
        for index, loc in enumerate(LOCALES, 1):
            values = read_catalog(LANG / f"build.{loc}.env")
            self.assertEqual({row[0]: row[index] for row in rows},
                             {key: value for key, value in values.items() if key.startswith("Hook_")})

    def test_packers_ship_new_catalogs(self):
        for name in ("_packer.bat", "_packer.sh"):
            manifest = (ROOT / name).read_text(encoding="utf-8-sig")
            # Both standalone bundles run the Bash container builders.
            self.assertEqual(manifest.count('"system/lang/helper.sh"'), 1, name)
            for loc in LOCALES:
                for domain in ("build", "helper", "release"):
                    entry = f'"system/lang/{domain}.{loc}.env"'
                    self.assertEqual(manifest.count(entry), 1, (name, entry))

    def test_windows_packer_only_waits_in_the_builder_menu_child(self):
        launcher = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        packer = (ROOT / "_packer.bat").read_text(encoding="utf-8-sig")
        self.assertIn(r'start "" "%ComSpec%" /d /c .\_packer.bat --menu-window', launcher)
        main, finish = packer.split("\n:PACK_FINISH\n", 1)
        finish = finish.split("\n:ADD_FILE\n", 1)[0]
        self.assertIn('if /i "%~1"=="--menu-window" set "PACK_MENU_WINDOW=1"', main)
        self.assertIn('set "PACK_RC=1"', main)
        self.assertIn('echo  !Packer_Done! (v%PACKER_VER%)', main)
        self.assertIn('set "PACK_RC=0"\ngoto PACK_FINISH', main)
        self.assertIn('echo [ERROR] !Packer_ArchiveFailed! 1>&2\n    goto PACK_FINISH', main)
        for bypass in ("if not defined PACK_MENU_WINDOW", "if defined ROUTERFW_TEST_MODE"):
            self.assertLess(finish.index(bypass + " exit /b !PACK_RC!"),
                            finish.index("pause >nul"))
        self.assertTrue(finish.rstrip().endswith("exit /b !PACK_RC!"))
        self.assertIn("echo !Packer_CloseWindow!", finish)
        for loc in LOCALES:
            self.assertIn("Packer_CloseWindow", read_catalog(LANG / f"release.{loc}.env"))

    @unittest.skipUnless(os.name != "nt" and shutil.which("bash"), "native Bash probe")
    def test_packer_eof_or_no_keeps_previous_unpacker(self):
        for input_text in ("", "N\n"):
            with self.subTest(input=input_text), tempfile.TemporaryDirectory() as work:
                build = Path(work)
                (build / "system/lang").mkdir(parents=True)
                for name in ("helper.sh", "release.zh.env"):
                    shutil.copyfile(LANG / name, build / "system/lang" / name)
                shutil.copyfile(ROOT / "_packer.sh", build / "_packer.sh")
                (build / "_Builder.sh").write_text("exit 0\n")
                prior = build / "_unpacker.sh"
                prior.write_text("previous\n")
                env = {**os.environ, "SYS_LANG": "ZH"}
                env.pop("ROUTERFW_TEST_MODE", None)
                result = subprocess.run(
                    ["bash", "./_packer.sh"], cwd=build, input=input_text,
                    env=env, encoding="utf-8", capture_output=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(prior.read_text(), "previous\n")
                self.assertIn("已取消打包", result.stdout)

    @unittest.skipUnless(os.name != "nt" and shutil.which("bash"), "native Bash probe")
    def test_missing_values_do_not_fall_back_and_arguments_stay_literal(self):
        path = str(LANG / "helper.sh")
        token = 'profile @2@ %s ! & " \u0641\u0627\u0631\u0633\u06cc \u4e2d\u6587'
        for loc in LOCALES:
            with self.subTest(locale=loc):
                run = subprocess.run(
                    ["bash", "-c",
                     'source "$1"; hui_init "$2" build && hui Ib_ProfileMissing "$3"',
                     "bash", path, loc, token],
                    capture_output=True, encoding="utf-8", check=True,
                )
                template = read_catalog(LANG / f"build.{loc}.env")["Ib_ProfileMissing"]
                self.assertEqual(run.stdout, template.replace("@1@", token))
        with tempfile.TemporaryDirectory() as working_dir:
            script = Path(working_dir) / "helper.sh"
            shutil.copyfile(path, script)
            run = subprocess.run(
                ["bash", "-c", 'source "$1"; hui_init ZH', "bash", str(script)],
                capture_output=True,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b"helper.zh.env", run.stderr)
            missing = subprocess.run(
                ["bash", "-c", 'source "$1"; hui_init ZH && hui Nonexistent',
                 "bash", path], capture_output=True,
            )
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn(b"[i18n:Nonexistent]", missing.stdout)
