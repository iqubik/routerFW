import hashlib
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AcceptanceFixtureHashTests(unittest.TestCase):
    def test_sha_pinned_text_fixtures_keep_checkout_bytes(self):
        expected = {
            "tests/acceptance/fixtures/r10-upstream-abi-evidence.json":
                "f7c88ca98a5f0f3b6e184ee1c40106e7ff0becb21793e1ce8dd17a67516ae05e",
            "tests/acceptance/fixtures/custom_files/acceptance-marker.txt":
                "889b5d8a3e9d6966cecfdfa7f3be03b28c480f2d427d9dc08d1991fdc4a13689",
            "tests/acceptance/fixtures/custom_files/hooks.sh":
                "910698b8ab1e8c57e9835aeb4a5e346c0ac9f7007341fc94162143dd3daf0a6f",
            "tests/acceptance/fixtures/custom_packages/routerfw-acceptance-marker/Makefile":
                "04d6cc15db9499a16c492649c9ad0feb2e7d6717d45f7549785ed1e897a00e8d",
            "tests/acceptance/fixtures/custom_packages/routerfw-acceptance-marker/files/marker.txt":
                "381c80fa104ad3ec54770055f40521c3c5f7606f9d0fe70e6630d4906e9deaed",
            "tests/acceptance/fixtures/custom_packages/routerfw-acceptance-local-apk/rootfs/etc/routerfw-acceptance-local-apk/marker":
                "5b82948b425460fcd901c0635e9e57566165d8c17b891377906ecd52d831e363",
            "tests/acceptance/fixtures/custom_patches/package/base-files/files/etc/routerfw-acceptance/patch-marker":
                "66a962f550873ea7b17bd0d7f4de32281946e34e65dcbc0785bf2b21c9e84f32",
            "tests/acceptance/fixtures/package_manifests/r08-initramfs-factory.manifest":
                "c7c329207e5bf13916ae489df2fb70fb632e63168534950280c8b979374f5ec2",
            "tests/acceptance/fixtures/profiles/acceptance_iw_25122_filogic.conf":
                "2d0e273e93c03f2f714a62b1b2d493da670e9453290a257063496aa93fdfff91",
        }
        for relative, digest in expected.items():
            with self.subTest(path=relative):
                self.assertEqual(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest(), digest)
        git = ["git", "-c", "core.safecrlf=false", "hash-object"]
        raw = subprocess.check_output([*git, "--no-filters", "--", *expected], cwd=ROOT).splitlines()
        staged = subprocess.check_output([*git, "--", *expected], cwd=ROOT).splitlines()
        self.assertEqual(len(raw), len(expected))
        self.assertEqual(len(staged), len(expected))
        for path, before, after in zip(expected, raw, staged):
            with self.subTest(path=path):
                self.assertEqual(before, after, f"Git changes the bytes when staging {path}")

    def test_fixture_attributes_preserve_text_and_exclude_apk_normalization(self):
        text_path = "tests/acceptance/fixtures/custom_packages/routerfw-acceptance-marker/Makefile"
        apk_path = "tests/acceptance/fixtures/custom_packages/routerfw-acceptance-local-apk-1.0-r1.apk"
        result = subprocess.run(
            ["git", "check-attr", "text", "eol", "--", text_path, apk_path],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        attrs = {}
        for line in result.stdout.splitlines():
            path, name, value = line.rsplit(": ", 2)
            attrs[(path, name)] = value
        self.assertEqual(attrs[(text_path, "text")], "set")
        self.assertEqual(attrs[(text_path, "eol")], "lf")
        self.assertEqual(attrs[(apk_path, "text")], "unset")
        self.assertEqual(attrs[(apk_path, "eol")], "unspecified")


if __name__ == "__main__":
    unittest.main()
