"""Exercise the SB snapshot and feed lock with Python 3.6 subprocess semantics."""
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import temp_support  # noqa: F401

SRC = Path(__file__).resolve().parents[1] / "system" / "src_builder.sh"


class SourceLegacyPythonTests(unittest.TestCase):
    def run_embedded(self, marker, directory, arguments, git_answers):
        script = SRC.read_text(encoding="utf-8").split(f"<<'{marker}'", 1)[1]
        script = script.split("\n", 1)[1].split(f"\n{marker}", 1)[0]
        if sys.version_info >= (3, 8):
            ast.parse(script, feature_version=(3, 6))
        # Execute the shipped helper against a subprocess interface without the
        # two 3.7 keywords, and without making Git or network calls.
        harness = r'''
import json, subprocess, sys
from pathlib import Path
answers = json.loads(Path("git-answers.json").read_text(encoding="utf-8"))
calls = []
class LegacyString(str):
    @property
    def removesuffix(self):
        raise AttributeError("str.removesuffix is unavailable in Python 3.6")
    def strip(self, chars=None):
        return LegacyString(super().strip(chars))
def legacy_run(args, *, check=False, stdout=None, stderr=None, universal_newlines=False):
    assert args[:2] == ["git", "-C"], args
    command = " ".join(args[3:])
    assert command in answers, command
    calls.append(command)
    value = answers[command]
    if value is not None:
        assert stdout == subprocess.PIPE and stderr == subprocess.PIPE and universal_newlines, args
        value = LegacyString(value + "\n")
    return subprocess.CompletedProcess(args, 0, stdout=value)
subprocess.run = legacy_run
'''
        wrapper = directory / "legacy-helper.py"
        wrapper.write_text(harness + script + "\nassert set(calls) == set(answers)\n", encoding="utf-8")
        (directory / "git-answers.json").write_text(json.dumps(git_answers), encoding="utf-8")
        return subprocess.run([sys.executable, "-B", str(wrapper), *arguments], cwd=directory,
                              env={**os.environ, "SRC_REPO": "https://example.invalid/src.git",
                                   "SRC_BRANCH": "v19.07.10"}, capture_output=True, text=True, timeout=15)

    def test_source_export_records_feed_revision_on_legacy_runtime(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "feeds/packages/.git").mkdir(parents=True)
            out = root / "output"
            out.mkdir()
            image = out / "demo.bin"
            image.write_bytes(b"fixture image")
            (root / "capture.json").write_text(json.dumps({"profile_id": "demo"}), encoding="utf-8")
            sha = "a" * 40
            remote = "https://example.invalid/packages.git"
            result = self.run_embedded("PY_ROUTERFW_SNAPSHOT", root,
                                       ["finalize", "capture.json", "output", "sourcebuilder",
                                        "no-buildinfo", "no-overlay", "no-hook", "0", "b" * 40, "", "off", "source"],
                                       {"rev-parse HEAD": sha, "remote get-url origin": remote})
            self.assertEqual(result.returncode, 0, result.stderr)
            snapshot = json.loads((out / "routerfw-build-snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(snapshot["source"]["commit"], "b" * 40)
            self.assertEqual(snapshot["feeds"]["revisions"], [{"name": "packages", "url": remote, "commit": sha}])
            sums = (out / "sha256sums").read_text(encoding="utf-8")
            self.assertIn(f"{hashlib.sha256(image.read_bytes()).hexdigest()} *demo.bin", sums)
            self.assertRegex(sums, r"(?m)^[0-9a-f]{64} \*routerfw-build-snapshot\.json$")

    def test_git_feed_lock_current_remote_can_omit_dot_git(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "feeds/packages/.git").mkdir(parents=True)
            sha = "a" * 40
            url = "https://example.invalid/packages"
            lock = {"feeds": [{"name": "packages", "url": url + ".git", "commit": sha}]}
            (root / "lock.json").write_text(json.dumps(lock), encoding="utf-8")
            result = self.run_embedded("PY_ROUTERFW_FEEDS_PIN", root,
                                       ["lock.json", "set mismatch", "origin mismatch", "commit mismatch"],
                                       {"remote get-url origin": url, "fetch origin " + sha: None,
                                        "checkout --detach " + sha: None, "rev-parse HEAD": sha})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[FEEDS LOCK] packages " + sha, result.stdout)
