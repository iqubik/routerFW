"""Windows updater input/transaction tests; never run Builder or containers."""

import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import json

import temp_support


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "system/update_install.ps1").read_bytes()
BASELINE = "system/update_baseline.bat.tsv"
MANAGED = "system/update_managed.bat.txt"
VERSION = "system/version.env"
UPDATER = "system/update_install.ps1"
SETTINGS = (b'SRC_PREBUILT="off"', b'SRC_PREBUILT_HOST_TOOLS="auto"',
            b'SRC_PREBUILT_TOOLCHAIN="auto"', b'SRC_PREBUILT_LLVM="auto"')


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def assemble(root, files):
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and ".routerfw-update" not in p.relative_to(root).parts}


@unittest.skipUnless(os.name == "nt", "Windows PowerShell 5 updater")
class WindowsUpdateInstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="updater windows ")
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name)
        self.src = self.parent / "new release"
        self.dst = self.parent / "old install"
        self.source = self.src / UPDATER
        self.state = self.dst / ".routerfw-update"
        self.old = {"_Builder.bat": b"@echo off\r\nrem old launcher",
                    "system/tool.ps1": b"old service",
                    VERSION: b"ROUTERFW_VERSION=4.71\r\n# old marker"}
        self.legacy = {"_Builder.bat": b"@echo off\r\nrem legacy 4.50",
                       "system/tool.ps1": b"legacy service"}
        self.new = {"_Builder.bat": b"@echo off\r\nrem new launcher",
                    ".dockerignore": b"*\n",
                    "system/tool.ps1": b"new service",
                    VERSION: b"ROUTERFW_VERSION=4.80\r\n# new marker",
                    UPDATER: SCRIPT}
        baseline = "".join(f"{ver}\t{name}\t{sha(payload)}\n"
                           for ver, pack in (("4.71", self.old), ("4.50", self.legacy)) for name, payload in pack.items())
        self.new[BASELINE] = baseline.encode()
        self.new[MANAGED] = ("\n".join([*self.new, MANAGED]) + "\n").encode()
        self.personal = {
            "profiles/personal.flag": b"personal data\r\n",
            "profiles/personal.conf": (b'\xef\xbb\xbfPROFILE_NAME="My profile"\r\nSRC_PREBUILT="required"\r\n'
                    b'SRC_PREBUILT_LLVM="off"\r\n'
                    b"SRC_EXTRA_CONFIG='abc\r\nSRC_PREBUILT_TOOLCHAIN=off\r\n'\r\n"
                    b"# user comment with no final CRLF"),
            "profiles/other.conf": b'TARGET_PROFILE="x"\n',
            "profiles/complete.conf": b'PROFILE_NAME="complete"\n' + b"\n".join(SETTINGS) + b"\n",
            "profiles/not-a-profile.conf": b'# user notes\n',
            "profiles/unsupported.conf": b'PROFILE_NAME="other"\nif true; then\n  echo yes\nfi\n',
            "custom_patches/personal/test.patch": b"do not touch",
            "custom_packages/personal/my.apk": b"local archive\x00",
            "src_packages/personal/test/Makefile": b"my files",
            "firmware_output/sourcebuilder/personal/manual_config": b"CONFIG_CUSTOM=y\n",
            "firmware_output/.sb-download-cache/keep": b"cache file",
        }
        assemble(self.src, self.new)
        assemble(self.dst, self.old | self.personal)
        # A distributed example does NOT authorize writing a profile to the target.
        assemble(self.src, {"profiles/intentionally-deleted.conf": b'PROFILE_NAME="do not restore"\n'})

    def run_update(self, mode, *, target=None, input_data=b""):
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(self.source), "-Mode", mode, "-Target", str(target or self.dst)],
            cwd=self.parent, input=input_data, capture_output=True, timeout=30
        )

    def assert_code(self, value, mode):
        result = self.run_update(mode)
        self.assertEqual(result.returncode, value, result.stdout + result.stderr)
        return result

    def assert_personal_updated_only(self):
        expected = dict(self.personal)
        expected["profiles/personal.conf"] += b"\r\n" + b"\r\n".join(SETTINGS[1:3]) + b"\r\n"
        expected["profiles/other.conf"] += b"\n".join(SETTINGS) + b"\n"
        self.assertEqual(tree(self.dst), self.new | expected)

    def test_plan_apply_and_no_profile_repopulation(self):
        earlier = tree(self.dst)
        plan = self.assert_code(0,"plan")
        self.assertIn(b"PROFILE_ADD_MISSING profiles/personal.conf", plan.stdout)
        self.assertNotIn(b"PROFILE_ADD_MISSING profiles/complete.conf", plan.stdout)
        self.assertIn(b"PROFILE_SKIPPED unsupported.conf", plan.stdout)
        self.assertEqual(tree(self.dst), earlier)
        self.assertFalse(self.state.exists())
        self.assertIn(b"UPDATE_APPLIED", self.assert_code(0,"apply").stdout)
        self.assert_personal_updated_only()
        receipts = sorted(self.state.glob("txn-*/receipts/*.intent.json"))
        self.assertEqual(json.loads(receipts[0].read_text())["Path"], "_Builder.bat")
        self.assertEqual(json.loads(receipts[-1].read_text())["Path"], VERSION)
        self.assertFalse((self.state / "pending.json").exists())
        self.assert_code(3,"apply")  # cannot append a second time / reinstall same version
        self.assert_personal_updated_only()
        self.assertIn(b"UPDATE_NO_WORK", self.assert_code(10,"recover").stdout)

    def test_signed_metadata_rejects_bad_checksum_before_writing(self):
        for path in (MANAGED, BASELINE):
            body = self.new[path]
            self.new[path] = body + b"# checksum:MD5=" + hashlib.md5(body).hexdigest().encode()
        assemble(self.src, self.new)
        before = tree(self.dst)
        for path in (MANAGED, BASELINE):
            with self.subTest(path=path):
                data = self.new[path]
                altered = data.replace(b"system/tool.ps1", b"system/tooz.ps1")
                self.assertNotEqual(altered, data)
                assemble(self.src, {path: altered})
                result = self.run_update("apply")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"UPDATE_METADATA_CHECKSUM_MISMATCH", result.stderr)
                self.assertEqual(tree(self.dst), before)
                self.assertFalse(self.state.exists())
                assemble(self.src, {path: data})
        self.assertIn(b"UPDATE_APPLIED", self.assert_code(0, "apply").stdout)
        self.assert_personal_updated_only()

    def test_missing_current_version_routes_to_repair_only_for_exact_launcher(self):
        (self.dst / VERSION).unlink()
        assemble(self.dst, {"_Builder.bat": self.new["_Builder.bat"]})
        before = tree(self.dst)
        self.assertIn(b"UPDATE_REPAIR_CURRENT", self.assert_code(11, "apply").stdout)
        self.assertEqual(tree(self.dst), before)
        self.assertFalse(self.state.exists())
        assemble(self.dst, {"_Builder.bat": self.new["_Builder.bat"] + b"\nrem modified"})
        self.assertNotEqual(self.run_update("apply").returncode, 11)
        self.assertFalse(self.state.exists())

    def test_profile_migration_refreshes_valid_footer_and_preserves_legacy_pins(self):
        def signed(body):
            return body + b"# checksum:MD5=" + hashlib.md5(body).hexdigest().encode()
        profile = "profiles/signed.conf"
        body = b'\xef\xbb\xbfPROFILE_NAME="signed"\r\n'
        pin = "profiles/pinned.conf"
        legacy = b'PROFILE_NAME="pinned"\nSRC_PREBUILT="required"\nSRC_PREBUILT_SOURCE_COMMIT=aaaaaaaa\n'
        assemble(self.dst, {profile: signed(body), pin: legacy})
        self.assert_code(0, "apply")
        expected = signed(body + b"\r\n".join(SETTINGS) + b"\r\n")
        self.assertEqual((self.dst / profile).read_bytes(), expected)
        self.assertEqual((self.dst / pin).read_bytes(), legacy)
        stored = list(self.state.glob("txn-*/backup/" + profile))
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].read_bytes(), signed(body))
        self.assert_code(3, "apply")
        self.assertEqual((self.dst / profile).read_bytes(), expected)

    def test_profile_at_eof_continuation_is_not_migrated(self):
        examples = {"profiles/lf.conf": b'PROFILE_NAME="lf"\nSRC_EXTRA_CONFIG=value\\\n',
                    "profiles/crlf.conf": b'PROFILE_NAME="crlf"\r\nSRC_EXTRA_CONFIG=value\\\r\n'}
        self.personal.update(examples)
        assemble(self.dst, examples)
        output = self.assert_code(0, "apply").stdout
        for path, data in examples.items():
            self.assertIn(b"PROFILE_SKIPPED " + path.split("/")[-1].encode(), output)
            self.assertEqual((self.dst / path).read_bytes(), data)
        self.assert_personal_updated_only()

    def test_legacy_version_identified_by_known_launcher_without_marker(self):
        (self.dst / VERSION).unlink()
        assemble(self.dst,self.legacy)
        result = self.assert_code(0,"apply")
        self.assertIn(b"RouterFW 4.50 -> 4.80", result.stdout)
        self.assert_personal_updated_only()

    def test_unknown_version_and_modified_service_refused_noninteractively(self):
        assemble(self.dst, {VERSION: b"ROUTERFW_VERSION=4.51\n", "system/tool.ps1": b"private edit"})
        before = tree(self.dst)
        plan = self.assert_code(3,"plan")
        self.assertIn(b"CONFLICT system/tool.ps1", plan.stdout)
        self.assert_code(3,"apply")
        self.assertEqual(self.run_update("apply", input_data=b"B\r\n").returncode,3)
        self.assertEqual(tree(self.dst), before)
        self.assertFalse(self.state.exists())

    def test_conflict_choice_backs_up_reviewed_preimages(self):
        # A pipe is deliberately never treated as consent in the shipping helper.
        # Expose only the existing Read-Host branch on this disposable script copy
        # to cover the choice semantics with a fixture pipe.
        detector = b"![Console]::IsInputRedirected -and ![Console]::IsOutputRedirected"
        self.assertEqual(SCRIPT.count(detector),1)
        self.new[UPDATER] = SCRIPT.replace(detector,b"$true")
        self.source.write_bytes(self.new[UPDATER])
        original = b"reviewed customization"
        assemble(self.dst, {"system/tool.ps1": original})
        before = tree(self.dst)
        declined = self.run_update("apply",input_data=b"0\r\n")
        self.assertEqual(declined.returncode,3,declined.stdout+declined.stderr)
        self.assertEqual(tree(self.dst),before)
        self.assertFalse(self.state.exists())
        accepted = self.run_update("apply",input_data=b"B\r\n")
        self.assertEqual(accepted.returncode,0,accepted.stdout+accepted.stderr)
        self.assert_personal_updated_only()
        backups = list(self.state.glob("txn-*/backup/system/tool.ps1"))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),original)

    def test_mixed_install_and_linked_service_are_rejected(self):
        mixed = self.dst / "_Builder.sh"
        mixed.write_bytes(b"not a supported cross-platform install")
        self.assert_code(3,"apply")
        mixed.unlink()
        service = self.dst / "system/tool.ps1"
        service.unlink()
        os.link((self.src / "system/tool.ps1"),service)
        before = tree(self.dst)
        self.assert_code(3,"apply")
        self.assertEqual(tree(self.dst), before)
        self.assertFalse(self.state.exists())

    def test_profile_attributes_and_invalid_or_readonly_files(self):
        win = ctypes.WinDLL("kernel32",use_last_error=True)
        attributes = win.SetFileAttributesW
        attributes.argtypes = [ctypes.c_wchar_p,ctypes.c_uint32]
        attributes.restype = ctypes.c_int
        editable = self.dst / "profiles/personal.conf"
        untouched = self.dst / "profiles/other.conf"
        self.assertTrue(attributes(str(editable), 32 | 2))  # ARCHIVE|HIDDEN
        self.assertTrue(attributes(str(untouched), 32 | 1))  # ARCHIVE|READONLY
        self.addCleanup(lambda: attributes(str(untouched), 32))
        self.assert_code(0,"apply")
        self.assertEqual(editable.stat().st_file_attributes & 0x23, 32 | 2)
        self.assertEqual(untouched.stat().st_file_attributes & 0x23, 32 | 1)
        self.assertEqual(untouched.read_bytes(), self.personal["profiles/other.conf"])

    def interrupt(self, case):
        data = SCRIPT
        anchors = {
            "before-first": (b"        $staged = Join-Path $tx ('stage/' + $row.Path)",
                         b"        if ($row.Number -eq 1) { [Environment]::Exit(99) }\n", False),
            "after-first": (b"        if ((Digest $destination) -cne $row.After)",
                        b"        if ($row.Number -eq 1) { [Environment]::Exit(99) }\n", False),
            "after-profile": (b"        if ((Digest $destination) -cne $row.After)",
                          b"        if ($row.Action -ceq 'profile-migrate') { [Environment]::Exit(99) }\n", False),
            "after-version": (b"        if ((Digest $destination) -cne $row.After)",
                          b"        if ($row.Path -ceq 'system/version.env') { [Environment]::Exit(99) }\n", False),
            "committed": (b"    Finish-Transaction $state $tx",
                          b"    [Environment]::Exit(99)\n", False),
        }
        anchor, line, _ = anchors[case]
        self.assertEqual(data.count(anchor), 1)
        self.source.write_bytes(data.replace(anchor,line+anchor,1))
        self.new[UPDATER] = self.source.read_bytes()
        self.assert_code(99,"apply")
        self.assertTrue((self.state / "pending.json").is_file())
        self.assert_code(4,"apply")

    def assert_rollback(self, case):
        before = tree(self.dst)
        self.interrupt(case)
        self.assertIn(b"UPDATE_ROLLED_BACK", self.assert_code(0,"recover").stdout)
        self.assertEqual(tree(self.dst), before)
        self.assert_code(10,"recover")

    def test_hard_cut_before_first_replacement(self):
        self.assert_rollback("before-first")

    def test_hard_cut_after_replace_before_done(self):
        self.assert_rollback("after-first")

    def test_hard_cut_after_profile_edits(self):
        self.assert_rollback("after-profile")

    def test_hard_cut_after_version_marker_before_commit(self):
        self.assert_rollback("after-version")

    def test_hard_cut_after_durable_commit_finalizes(self):
        self.interrupt("committed")
        self.assertIn(b"UPDATE_FINALIZED", self.assert_code(0,"recover").stdout)
        self.assert_personal_updated_only()
        self.assert_code(10,"recover")

    def test_post_interruption_profile_edit_prevents_any_rollback_writes(self):
        self.interrupt("after-profile")
        profile = self.dst / "profiles/other.conf"
        profile.write_bytes(profile.read_bytes() + b"# local change\n")
        before_recover = tree(self.dst)
        self.assertIn(b"UPDATE_RECOVERY_CONFLICT: profiles/other.conf", self.assert_code(4,"recover").stderr)
        self.assertEqual(tree(self.dst), before_recover)
        self.assertTrue((self.state / "pending.json").exists())

    def test_real_sharing_lock_causes_clean_rollback(self):
        before = tree(self.dst)
        win = ctypes.WinDLL("kernel32", use_last_error=True)
        make = win.CreateFileW
        make.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                         ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        make.restype = ctypes.c_void_p
        handle = make(str(self.dst / "_Builder.bat"), 0x80000000, 1, None, 3, 0, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        try:
            result = self.assert_code(5,"apply")
            self.assertIn(b"UPDATE_ROLLED_BACK",result.stdout)
        finally:
            win.CloseHandle.argtypes = [ctypes.c_void_p]
            win.CloseHandle(handle)
        self.assertEqual(tree(self.dst),before)
        self.assertFalse((self.state / "pending.json").exists())


if __name__ == "__main__":
    unittest.main()
