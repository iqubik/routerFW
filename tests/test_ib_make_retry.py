"""Exercise make retry policy using recorded-style opkg messages; no network or builds."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://downloads.openwrt.org/releases/24.10.5/packages/mipsel_24kc/"
FEEDS = (
    "src/gz first " + BASE + "base\n"
    "src/gz second " + BASE + "luci\n"
    "src/gz custom https://repo.invalid/base\n"
)


class ImageBuilderMakeRetry(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.repos = self.root / "repositories.conf"
        self.repos.write_bytes(FEEDS.encode())

    def invoke(self, fail_twice=False):
        source = (ROOT / "system/ib_builder.sh").read_text(encoding="utf-8")
        start = source.index("SUCCESS=0\nMAKE_LOG=")
        end = source.index('if [ "${#LOCKED_APK_EVIDENCE[@]}"', start)
        stage = source[start:end].replace("/tmp/routerfw-make-image.", "./routerfw-make-image.")
        script = r"""
set -e
hui() { printf '%s\n' "$*"; }
log() { echo "$*"; }
warn() { echo "$*" >&2; }
error() { echo "$*" >&2; exit 1; }
sleep() { echo "$*" >> delays; }
make() {
    echo "$*" >> attempts
    if [ "$1" != image ]; then return 55; fi
    if [ "$FAIL_TWICE" = 0 ] && [ -f previous ]; then return 0; fi
    touch previous
    echo "Downloading ${BASE}base/Packages.gz"
    echo "Updated list of available packages in /tmp/opkg-lists/first"
    echo "Downloading ${BASE}luci/Packages.gz"
    echo " * opkg_download: Failed to download ${BASE}luci/Packages.gz, wget returned 4."
    return 17
}
"""
        env = bash_environment()
        env.update(BASE=BASE, FAIL_TWICE=str(int(fail_twice)))
        return subprocess.run([bash_executable(), "-c", script + stage], cwd=self.root, timeout=15,
                              capture_output=True, text=True, env=env)

    def test_only_failed_official_index_switches(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = FEEDS.replace(BASE + "luci", BASE.replace("downloads.", "archive.") + "luci")
        self.assertEqual(self.repos.read_text(), expected)
        self.assertEqual(result.stdout.count("Ib_FeedsRetry"), 1)

    def test_final_failure_does_not_schedule_a_third_attempt(self):
        result = self.invoke(fail_twice=True)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual((self.root / "attempts").read_text().splitlines(), ["image", "image"])
        self.assertEqual((self.root / "delays").read_text().splitlines(), ["5"])
        self.assertEqual(result.stderr.count("Ib_MakeExit 17"), 2)
        self.assertEqual(result.stderr.count("Ib_MakeRetry"), 1)
        self.assertFalse(list(self.root.glob("routerfw-make-image.*")))
