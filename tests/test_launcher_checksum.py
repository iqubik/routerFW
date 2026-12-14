#!/usr/bin/env python3
"""The actual shell checksum functions must keep the original file modes."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "_Builder.sh").read_text(encoding="utf-8")


@unittest.skipIf(os.name == "nt", "POSIX mode assertions are exercised in WSL/Linux")
class LauncherChecksumTest(unittest.TestCase):
    def test_write_and_remove_keep_execute_and_abort_on_publish_failure(self):
        sections = (
            SCRIPT[SCRIPT.index("checksum_comment_prefix() {"):SCRIPT.index("extract_files_from_unpacker() {")]
            + SCRIPT[SCRIPT.index("remove_checksum_from_file() {"):SCRIPT.index("do_checksum_clear() {")]
        )
        fixture = r'''
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
printf '%s\n' '#!/bin/sh' 'exit 0' > launcher
chmod 0751 launcher
add_checksum_to_file launcher
[[ $(stat -c '%a' launcher) == 751 ]]
grep -q 'checksum:MD5=' launcher
remove_checksum_from_file launcher
[[ $(stat -c '%a' launcher) == 751 ]]
! grep -q 'checksum:MD5=' launcher
original=$(sha256sum launcher)
mv() { return 1; }
if add_checksum_to_file launcher; then exit 1; fi
if remove_checksum_from_file launcher; then exit 1; fi
[[ $(sha256sum launcher) == "$original" ]]
[[ $(stat -c '%a' launcher) == 751 ]]
[[ -z $(find . -name '*.routerfw-checksum.*' -print -quit) ]]
'''
        p = subprocess.run(["bash"], cwd=ROOT, input=sections + fixture, text=True,
                           capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
