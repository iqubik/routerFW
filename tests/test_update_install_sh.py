"""Black-box Linux installer checks. Fixtures live on a native Linux filesystem."""
from pathlib import Path
import hashlib
import os
import signal
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

import temp_support

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "system/update_install.sh"
CATALOG = "system/update_baseline.sh.tsv"
MANIFEST = "system/update_managed.sh.txt"
VERSION = "system/version.env"
LAUNCHER = "_Builder.sh"


def signed_catalog(body, footer_eol=b"", uppercase=False):
    digest = hashlib.md5(body, usedforsecurity=False).hexdigest().encode("ascii")
    if uppercase:
        digest = digest.upper()
    return body + b"# checksum:MD5=" + digest + footer_eol


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux filesystem and flock semantics")
class LinuxUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="routerfw-sh-update-")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.source = self.work / "new release"
        self.root = self.work / "old release"
        self.script = self.source / SCRIPT
        self.state = self.root / ".routerfw-update"
        self.pending = self.state / "pending.json"
        self.profile = self.root / "profiles/mine.conf"
        self.profile.parent.mkdir(parents=True)
        self.profile.write_bytes(
            b"\xef\xbb\xbf# SRC_PREBUILT=required\r\nPROFILE_NAME=mine\r\n"
            b"SRC_EXTRA_CONFIG='foo\r\nSRC_PREBUILT_LLVM=off\r\nbar'\r\n"
            b'export SRC_PREBUILT_HOST_TOOLS="off" # intentional\r\n# checksum:MD5=' + b"a" * 32
        )
        self.profile.chmod(0o640)
        (self.root / "profiles/personal.flag").touch()
        (self.root / "notes").write_bytes(b"untouched")
        (self.source / "system/lang").mkdir(parents=True)
        (self.root / "system").mkdir()
        old = {LAUNCHER: b"old\n", VERSION: b"ROUTERFW_VERSION=4.71\n", "system/tool.sh": b"old tool\n"}
        self.originals = old
        for path, data in old.items():
            (self.root / path).write_bytes(data)
        (self.root / LAUNCHER).chmod(0o751)
        (self.source / LAUNCHER).write_bytes(b"new\n")
        (self.source / VERSION).write_bytes(b"ROUTERFW_VERSION=4.80\n")
        (self.source / ".dockerignore").write_bytes(b"*\n")
        (self.source / "system/tool.sh").write_bytes(b"new tool\n")
        self.managed = [LAUNCHER, ".dockerignore", "system/tool.sh", SCRIPT, CATALOG, MANIFEST,
                        "system/lang/helper.sh", "system/lang/release.en.env", VERSION]
        for path in (SCRIPT, "system/lang/helper.sh", "system/lang/release.en.env"):
            shutil.copyfile(ROOT / path, self.source / path)
        self.original_script = self.script.read_text(encoding="utf-8")
        self.catalogs = {
            MANIFEST: ("\n".join(self.managed) + "\n").encode("ascii"),
            CATALOG: "".join(
                f"4.71\t{path}\t{hashlib.sha256(data).hexdigest()}\n" for path, data in old.items()
            ).encode("ascii"),
        }
        for path, content in self.catalogs.items():
            (self.source / path).write_bytes(signed_catalog(content))

    def invoke(self, action, expected=0, reply=None):
        def run(stdin):
            return subprocess.run(
                ["bash", self.script, action, self.root], cwd=self.work,
                env=dict(os.environ, SYS_LANG="en"), stdin=stdin, capture_output=True, timeout=30
            )

        if reply is None:
            result = run(subprocess.DEVNULL)
        else:
            master, slave = os.openpty()
            try:
                os.write(master, reply + b"\n")
                result = run(slave)
            finally:
                os.close(master)
                os.close(slave)
        self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
        return result.stdout + result.stderr

    def test_profile_migration_refreshes_signed_bom_crlf_and_preserves_legacy_pins(self):
        profile = self.root / "profiles/signed.conf"
        body = b'\xef\xbb\xbfPROFILE_NAME="signed"\r\n'
        before = signed_catalog(body, footer_eol=b"\r\n")
        profile.write_bytes(before)
        pin = self.root / "profiles/pinned.conf"
        legacy = b'PROFILE_NAME="pinned"\nSRC_PREBUILT="required"\nSRC_PREBUILT_SOURCE_COMMIT=aaaaaaaa\n'
        pin.write_bytes(legacy)
        self.invoke("apply")
        expected = signed_catalog(body + b'SRC_PREBUILT="off"\r\nSRC_PREBUILT_HOST_TOOLS="auto"\r\n'
                                         b'SRC_PREBUILT_TOOLCHAIN="auto"\r\nSRC_PREBUILT_LLVM="auto"\r\n')
        self.assertEqual(profile.read_bytes(), expected)
        self.assertEqual(pin.read_bytes(), legacy)
        backup, = self.state.glob("txn-*/backup/profiles/signed.conf")
        self.assertEqual(backup.read_bytes(), before)
        self.invoke("apply", 2)
        self.assertEqual(profile.read_bytes(), expected)

    def test_missing_current_version_routes_to_repair_only_for_exact_launcher(self):
        (self.root / VERSION).unlink()
        (self.root / LAUNCHER).write_bytes((self.source / LAUNCHER).read_bytes())
        before = self.snapshot()
        self.assertIn(b"UPDATE_REPAIR_CURRENT", self.invoke("apply", 11))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.state.exists())
        (self.root / LAUNCHER).write_bytes(b"locally modified")
        self.invoke("apply", 3)
        self.assertFalse(self.state.exists())

    def snapshot(self):
        return {p.relative_to(self.root): (stat.S_IMODE(p.stat().st_mode),
                                           p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*") if self.state not in p.parents and p != self.state}

    def inject(self, anchor, code, before=False):
        # В поставке нет тестовых выключателей: сбой внедряем только в копию.
        self.assertEqual(self.original_script.count(anchor), 1)
        replacement = (code + "\n" + anchor) if before else (anchor + "\n" + code)
        self.script.write_text(self.original_script.replace(anchor, replacement), encoding="utf-8")

    def test_plan_update_and_profile_migration(self):
        old = self.snapshot()
        profile = self.profile.read_bytes()
        untouched = self.root / "profiles/commands.conf"
        untouched.write_bytes(b'PROFILE_NAME=bad\nx=$(touch executed)\n')
        (self.root / "profiles/empty.conf").touch()
        (self.source / "profiles").mkdir()
        (self.source / "profiles/deleted.conf").write_bytes(b"PROFILE_NAME=deleted\n")
        before = self.snapshot()
        self.assertIn(b"MIGRATE profiles/mine.conf", self.invoke("plan"))
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.state.exists())
        self.assertIn(b"COMMITTED", self.invoke("apply"))
        self.assertFalse(self.pending.exists())
        for path in self.managed:
            target = self.root / path
            self.assertEqual(target.read_bytes(), (self.source / path).read_bytes())
            if path.endswith(".sh"):
                self.assertTrue(os.access(target, os.X_OK))
        self.assertEqual(self.profile.read_bytes(),
                         profile + b'\r\nSRC_PREBUILT="off"\r\nSRC_PREBUILT_TOOLCHAIN="auto"\r\n'
                                   b'SRC_PREBUILT_LLVM="auto"\r\n')
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o640)
        self.assertFalse((self.work / "executed").exists())
        self.assertFalse((self.root / "profiles/deleted.conf").exists())
        self.assertEqual(untouched.read_bytes(), before[untouched.relative_to(self.root)][1])
        self.assertEqual(self.snapshot()[Path("notes")], old[Path("notes")])
        self.assertTrue((self.root / "profiles/personal.flag").exists())
        updated = self.snapshot()
        self.invoke("apply", 2)
        self.assertEqual(self.snapshot(), updated)

    def test_conflict_requires_positive_interactive_approval(self):
        tool = self.root / "system/tool.sh"
        tool.write_bytes(b"private edition\n")
        before = self.snapshot()
        self.assertIn(b"CONFLICT system/tool.sh", self.invoke("plan", 3))
        self.invoke("apply", 3)
        self.invoke("apply", 3, b"")
        self.assertFalse(self.state.exists())
        self.assertEqual(self.snapshot(), before)
        self.invoke("apply", reply=b"B")
        tx, = self.state.glob("txn-*")
        self.assertEqual((tx / "backup/system/tool.sh").read_bytes(), b"private edition\n")
        self.assertEqual(tool.read_bytes(), b"new tool\n")

    def test_versionless_legacy_real_digest_and_unknown_version(self):
        (self.root / VERSION).unlink()
        before = self.snapshot()
        self.assertIn(b"4.71 -> 4.80", self.invoke("plan"))
        self.assertEqual(self.snapshot(), before)
        (self.root / LAUNCHER).write_bytes(b"unrecognized")
        self.invoke("apply", 3)
        self.assertFalse(self.state.exists())

    def test_valid_crlf_catalog_footer_and_legacy_raw_manifest(self):
        data = self.catalogs[CATALOG].replace(b"\n", b"\r\n")
        (self.source / CATALOG).write_bytes(signed_catalog(data, b"\r\n", uppercase=True))
        (self.source / MANIFEST).write_bytes(self.catalogs[MANIFEST].rstrip(b"\n"))
        self.invoke("plan")
        self.assertFalse(self.state.exists())
        self.assertIn(b"COMMITTED", self.invoke("apply"))
        self.assertEqual((self.root / CATALOG).read_bytes(), (self.source / CATALOG).read_bytes())
        self.assertEqual((self.root / MANIFEST).read_bytes(), (self.source / MANIFEST).read_bytes())

    def test_tampered_ambiguous_or_malformed_metadata_never_writes(self):
        before = self.snapshot()
        for path, body in self.catalogs.items():
            file = self.source / path
            signed = signed_catalog(body)
            footer = signed[len(body):]
            cases = {
                "changed_body": signed.replace(b"\n", b"\r\n", 1),
                "wrong_digest": body + b"# checksum:MD5=" + b"0" * 32,
                "duplicate": signed + b"\n" + footer,
                "internal": footer + b"\n" + body,
                "trailing_line": signed + b"\n\n",
                "trailing_space": signed + b" ",
                "trailing_nul": signed + b"\n\0",
                "invalid_footer": body + b"# checksum:MD5=bad",
            }
            for case, modified in cases.items():
                with self.subTest(path=path, case=case):
                    file.write_bytes(modified)
                    output = self.invoke("apply", 2)
                    if case in ("changed_body", "wrong_digest"):
                        self.assertIn(b"checksum mismatch", output)
                    self.assertIn(path.encode("ascii"), output)
                    self.assertFalse(self.state.exists())
                    self.assertEqual(self.snapshot(), before)
            file.write_bytes(signed)

    def test_links_mixed_install_manifest_and_lock_refused(self):
        import fcntl
        tool = self.root / "system/tool.sh"
        outside = self.work / "outside"
        tool.replace(outside)
        tool.symlink_to(outside)
        self.invoke("apply", 2)
        tool.unlink()
        os.link(outside, tool)
        self.invoke("apply", 2)
        tool.unlink()
        outside.replace(tool)
        (self.root / "_Builder.bat").touch()
        self.invoke("apply", 2)
        (self.root / "_Builder.bat").unlink()
        self.assertFalse(self.state.exists())
        self.state.mkdir()
        with (self.state / "lock").open("w") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.invoke("apply", 4)
        with (self.source / MANIFEST).open("a") as out:
            out.write("\nsystem/../notes\n")
        self.invoke("apply", 2)
        self.assertFalse(self.pending.exists())

    def test_sigkill_recovery_and_preflight_collision(self):
        before = self.snapshot()
        anchor = '        mv -fT -- "$tx/stage/$i" "$root/$file"'
        for point, prior in ((0, True), (2, False), (len(self.managed), False)):
            with self.subTest(point=point, prior=prior):
                self.inject(anchor, f"        if (( i == {point} )); then kill -KILL \"$BASHPID\"; fi", prior)
                self.invoke("apply", -signal.SIGKILL)
                self.assertTrue(self.pending.exists())
                if point == len(self.managed):
                    self.assertIn(b"4.80", (self.root / VERSION).read_bytes())
                    original = (self.root / LAUNCHER).read_bytes()
                    (self.root / LAUNCHER).write_bytes(b"concurrent edit")
                    mixed = self.snapshot()
                    self.invoke("recover", 4)
                    self.assertEqual(self.snapshot(), mixed)
                    (self.root / LAUNCHER).write_bytes(original)
                self.invoke("recover")
                self.assertEqual(self.snapshot(), before)
                self.assertIn(b"NO_PENDING", self.invoke("recover"))

    def test_recovery_rechecks_backups_and_restarts_after_interruption(self):
        self.inject('    finish COMMITTED\n    trap - EXIT', '    kill -KILL "$BASHPID"', True)
        script = self.script.read_text(encoding="utf-8")
        restore = '            mv -fT -- "$temp" "$root/$file"'
        self.assertIn(restore, script)
        self.script.write_text(script.replace(restore, restore + '''
            if [[ "$file" == "$version" ]]; then kill -KILL "$BASHPID"; fi'''), encoding="utf-8")
        before = self.snapshot()
        self.invoke("apply", -signal.SIGKILL)
        tx, = self.state.glob("txn-*")
        backup = tx / "backup/profiles/mine.conf"
        original = backup.read_bytes()
        backup.write_bytes(b"damage")
        mixed = self.snapshot()
        self.invoke("recover", 4)
        self.assertEqual(mixed, self.snapshot())
        backup.write_bytes(original)
        self.invoke("recover", -signal.SIGKILL)
        self.assertEqual((self.root / VERSION).read_bytes(), self.originals[VERSION])
        self.assertTrue(self.pending.exists())
        self.assertIn(b"ROLLED_BACK", self.invoke("recover"))
        self.assertEqual(before, self.snapshot())

    def test_commit_marker_survives_crash_before_pending_removal(self):
        self.inject('    progress "$1" "$last"',
                    '    if [[ "$1" == COMMITTED && "$operation" == apply ]]; then kill -KILL "$BASHPID"; fi')
        self.invoke("apply", -signal.SIGKILL)
        self.assertTrue(self.pending.exists())
        updated = self.snapshot()
        self.assertIn(b"COMMITTED", self.invoke("recover"))
        self.assertFalse(self.pending.exists())
        self.assertEqual(updated, self.snapshot())

    def test_controlled_failure_auto_rollback(self):
        self.inject('        mv -fT -- "$tx/stage/$i" "$root/$file"',
                    '        if [[ "$file" == system/tool.sh ]]; then exit 42; fi')
        before = self.snapshot()
        self.assertIn(b"ROLLED_BACK", self.invoke("apply", 42))
        self.assertFalse(self.pending.exists())
        self.assertEqual(before, self.snapshot())

    def test_existing_selectors_and_unsafe_profiles_untouched(self):
        profiles = self.profile.parent
        self.profile.write_bytes(
            b'TARGET_PROFILE="mine"\nSRC_PREBUILT="required"\nSRC_PREBUILT_TOOLCHAIN="off"\n'
            b'SRC_PREBUILT_HOST_TOOLS="auto"\nSRC_PREBUILT_LLVM="off"\n')
        (profiles / "unsupported.conf").write_bytes(b"PROFILE_NAME=test\nx=\x00")
        (profiles / "odd.conf").write_bytes(b"PROFILE_NAME=test\nx=\\")
        (profiles / "sym.conf").symlink_to(self.work / "other")
        other = self.work / "other"
        other.write_bytes(b"PROFILE_NAME=other\n")
        os.link(other, profiles / "hard.conf")
        existing = {p.name: p.read_bytes() for p in profiles.iterdir()}
        self.invoke("apply")
        self.assertEqual(existing, {p.name: p.read_bytes() for p in profiles.iterdir()})
        self.assertTrue((profiles / "sym.conf").is_symlink())
        self.assertTrue((profiles / "hard.conf").samefile(other))
