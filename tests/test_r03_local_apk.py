import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import acceptance


class R03LocalApkTests(unittest.TestCase):
    def test_r03_requires_unique_local_apk_package_and_payload(self):
        scenario = next(item for item in acceptance.load_scenarios()["scenarios"]
                        if item["id"] == "R03")
        package = scenario["package_lock"]["packages"][0]
        self.assertEqual(package["name"], "routerfw-acceptance-local-apk")
        self.assertEqual(package["version"], "1.0-r1")
        self.assertEqual(acceptance.sha256(ROOT / package["path"]), package["sha256"])
        self.assertIn(package["name"], scenario["image_packages"])
        self.assertNotIn("ubi-utils", scenario["image_packages"])

        digest = "5b82948b425460fcd901c0635e9e57566165d8c17b891377906ecd52d831e363"
        marker = next(item for item in scenario["postconditions"] if item["type"] == "rootfs_file")
        self.assertEqual((marker["path"], marker["sha256"]),
                         ("etc/routerfw-acceptance-local-apk/marker", digest))

        rootfs_sha = "c" * 64
        tree = {"rootfs_tree_sha256": rootfs_sha, "entries": [
            {"path": marker["path"], "type": "file", "sha256": digest}]}
        audit = {"rootfs_tree_sha256": rootfs_sha,
                 "installed_software": [{"name": package["name"], "version": package["version"]}],
                 "results": [{"check": "rootfs tree", "status": "pass", "ok": True},
                             {"check": "installed packages", "status": "pass", "ok": True}]}
        outcomes = acceptance.evaluate_postconditions(scenario, audit, tree, {}, Path("."), {})
        self.assertEqual([item["status"] for item in outcomes], ["PASS", "PASS"])

        audit["installed_software"] = []  # The local APK was ignored by the image build.
        tree["entries"] = []
        outcomes = acceptance.evaluate_postconditions(scenario, audit, tree, {}, Path("."), {})
        self.assertEqual([item["status"] for item in outcomes], ["FAIL", "FAIL"])


if __name__ == "__main__":
    unittest.main()
