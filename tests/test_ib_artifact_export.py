#!/usr/bin/env python3
"""Exercise the actual Image Builder export helpers without firmware builds."""
from pathlib import Path
import shlex
import sys
import unittest

from test_src_builder_ccache import run_bash_fixture

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "system/ib_builder.sh").read_text(encoding="utf-8")
SNAPSHOT = SCRIPT.split("snapshot_runtime() {\n", 1)[1].split("\n}\n", 1)[0]
EXPORT = SCRIPT.split("# BEGIN IB ARTIFACT EXPORT\n", 1)[1].split("# END IB ARTIFACT EXPORT", 1)[0]


class ImageArtifactExport(unittest.TestCase):
    def exercise(self, scenario, expected):
        fixture = r'''
set -e
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir -p bin/targets/test/sub/packages out overlay
error() { printf '%s\n' "$*" >&2; exit 1; }
hui() { printf '%s' "$*"; }
leaf=bin/targets/test/sub
printf 'kernel config\n' > .config
printf '{"schema":1}\n' > capture.json
printf 'package\n' > "$leaf/packages/example.apk"
printf 'upstream checksums\n' > "$leaf/sha256sums"
printf '{}\n' > "$leaf/profiles.json"
case "$scenario" in
    good|copy-fail|snapshot-fail|duplicate|case-duplicate|collision)
        printf 'image contents\n' > "$leaf/firmware.odd-format" ;;
    zero) : > "$leaf/firmware.odd-format"; printf check > "$leaf/md5sums" ;;
esac
case "$scenario" in
    missing) mv bin/targets bin/missing ;;
    duplicate) mkdir "$leaf/duplicate"; cp "$leaf/firmware.odd-format" "$leaf/duplicate/" ;;
    case-duplicate) mkdir "$leaf/duplicate"; cp "$leaf/firmware.odd-format" "$leaf/duplicate/Firmware.odd-format" ;;
    collision) mkdir out/run; printf 'old artifact\n' > out/run/keep ;;
    copy-fail) cp() { [[ $2 != */firmware.odd-format ]] || return 42; command cp "$@"; } ;;
    snapshot-fail) rm -- capture.json ;;
esac
set +e
ib_export_artifacts bin/targets out/run capture.json overlay absent-hook unused-cache https://example.invalid/
rc=$?
set -e
if [[ $scenario == good ]]; then
    [[ $rc == 0 ]]
    cmp "$leaf/firmware.odd-format" out/run/firmware.odd-format
    cmp .config out/run/config.buildinfo
    cmp "$leaf/sha256sums" out/run/.routerfw-upstream.sha256sums
    [[ ! -e out/run/example.apk ]]
    (cd out/run && tr -d '\r' < sha256sums | sha256sum -c -)
else
    [[ $rc != 0 ]]
    if [[ $scenario == collision ]]; then
        [[ $(cat out/run/keep) == 'old artifact' ]]
    else
        [[ ! -e out/run ]]
    fi
fi
[[ -z $(find out -maxdepth 1 -name '.routerfw-staging.*' -print -quit) ]]
'''
        p = run_bash_fixture(
            f"scenario={shlex.quote(scenario)}\n"
            f"python3() {{ {shlex.quote(Path(sys.executable).as_posix())} \"$@\"; }}\n"
            f"snapshot_runtime() {{\n{SNAPSHOT}\n}}\n"
            + EXPORT + "\n" + fixture,
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(expected, p.stdout + p.stderr)

    def test_publishes_verified_firmware_and_metadata(self):
        self.exercise("good", "firmware.odd-format: OK")

    def test_blocks_incomplete_or_ambiguous_collections(self):
        for case, message in (
            ("missing", "SbExportScan"), ("metadata", "SbExportNoFirmware"),
            ("zero", "SbExportNoFirmware"), ("copy-fail", "SbExportCopy"),
            ("duplicate", "SbExportReserved"), ("case-duplicate", "SbExportReserved"), ("collision", "Ib_Collection"),
            ("snapshot-fail", "capture.json"),
        ):
            with self.subTest(case=case):
                self.exercise(case, message)
