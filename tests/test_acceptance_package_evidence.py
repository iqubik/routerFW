"""The acceptance scenario may upgrade only a bound, verified Provides claim."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import acceptance


class AcceptancePackageEvidenceTests(unittest.TestCase):
    def test_only_the_same_persistent_artifact_can_supply_proof(self):
        with tempfile.TemporaryDirectory() as scratch, patch.object(acceptance, "ROOT", Path(scratch)):
            collection = Path(scratch) / "collection"
            collection.mkdir()
            image = collection / "image.bin"
            image.write_bytes(b"firmware")
            manifest = collection / "expected.manifest"
            manifest.write_bytes(b"actual - 1\n")
            digest = acceptance.sha256(image)
            detail = "all 1 currently requested packages present; exclusions absent; confirmed Provides={'ask': ['actual']}"
            report = {"schema": 1, "profile_id": "demo", "image_kind": "persistent",
                      "image_artifact": {"name": image.name, "size": image.stat().st_size,
                                         "sha256": digest, "collection": "collection"},
                      "package_manifest": {"name": manifest.name, "sha256": acceptance.sha256(manifest)},
                      "results": [{"check": name, "status": "pass", "ok": True, "detail": detail}
                                  for name in ("current profile packages", "installed packages",
                                               "selected firmware image", "SHA256 manifest")]}

            def proof(obj):
                return acceptance.package_check_from_image(obj, collection, image, "demo", digest)

            self.assertEqual(proof(report), detail)
            for keys, value in ((("image_kind",), "rescue-initramfs"),
                                (("profile_id",), "wrong"),
                                (("image_artifact", "collection"), "old"),
                                (("image_artifact", "sha256"), "ab" * 32),
                                (("image_artifact", "size"), 1),
                                (("package_manifest", "sha256"), "ab" * 32),
                                (("results", 0, "detail"), "no evidence"),
                                (("results", 1, "ok"), False),
                                (("results", 2, "status"), "unverified")):
                with self.subTest(keys=keys):
                    other = copy.deepcopy(report)
                    dest = other
                    for k in keys[:-1]:
                        dest = dest[k]
                    dest[keys[-1]] = value
                    self.assertIsNone(proof(other))
            duplicate = copy.deepcopy(report)
            duplicate["results"].append(duplicate["results"][0])
            self.assertIsNone(proof(duplicate))
            manifest.write_bytes(b"different - 1\n")
            self.assertIsNone(proof(report))


if __name__ == "__main__":
    unittest.main()
