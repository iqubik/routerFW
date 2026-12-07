"""Check that the real Source Builder sudo boundary retains the selected catalog."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from bash_runner import bash_executable
from test_locale_catalogs import read_catalog

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "system/src_builder.sh"


@unittest.skipIf(os.name == "nt", "execs a clean Bash from the sudo fixture")
class SourceBuildLanguageRuntime(unittest.TestCase):
    def test_build_user_process_loads_catalog_after_sudo(self):
        # Use the actual sudo invocation and child preamble; do not start a build,
        # invoke sudo, chown, mount files or touch an OpenWrt workdir.
        content = SCRIPT.read_text(encoding="utf-8")
        marker = content.index("\nsudo -E -u build bash ")
        end = content.index("\nsnapshot_runtime() {", marker)
        preamble = content[marker:end]
        with tempfile.TemporaryDirectory() as work:
            for locale in ("en", "ru", "fa", "zh"):
                with self.subTest(locale=locale):
                    test = Path(work) / "probe.sh"
                    test.write_text(
                        'i18n_base="$PWD/system/lang"\n'
                        'sudo() { shift 3; env -i PATH="$PATH" "$@"; }\n'
                        + preamble + '\nhui Sb_RepoRequired\nEOF\n', encoding="utf-8",
                    )
                    completed = subprocess.run(
                        [bash_executable(), str(test)], cwd=ROOT, capture_output=True,
                        text=True, encoding="utf-8", env={**os.environ, "SYS_LANG": locale.upper()},
                        timeout=15, check=False,
                    )
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    catalog = read_catalog(ROOT / f"system/lang/build.{locale}.env")
                    self.assertEqual(completed.stdout, catalog["Sb_RepoRequired"])
