"""Diff-bundle tree inventory regressions (Windows PowerShell runtime where available)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


REPO = Path(__file__).resolve().parents[1]
import temp_support
from prompt_support import run_prompt
SCRIPT = REPO / "scripts" / "write_worktree_tree.ps1"
BATCH = REPO / "scripts/capture_worktree_diff.bat"
PUBLISH = REPO / "scripts" / "publish_worktree_diff.ps1"
SHELL = None
if sys.platform == "win32":
    SHELL = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
# A Windows .exe found in WSL cannot consume the Linux paths (notably /tmp)
# used by this fixture. Native Windows coverage runs in tester.bat instead.
PORTABLE_PS = SHELL if sys.platform == "win32" else shutil.which("pwsh")
if sys.platform != "win32" and PORTABLE_PS and Path(PORTABLE_PS).resolve().suffix.casefold() == ".exe":
    PORTABLE_PS = None


class DiffTreeWiringTests(unittest.TestCase):
    def test_helper_is_wired_to_zip_before_compression(self):
        batch = BATCH.read_text(encoding="utf-8-sig")
        self.assertIn('set "TREE_INDEX=%OUT_DIR%\\WORKTREE_TREE.md"', batch)
        self.assertIn('scripts\\write_worktree_tree.ps1', batch)
        self.assertIn('if errorlevel 1 (', batch)
        self.assertIn('CreateEntryFromFile', PUBLISH.read_text())
        self.assertIn("publish_worktree_diff.ps1", batch)
        self.assertIn("WORKTREE_TREE.md", PUBLISH.read_text())
        self.assertIn('WORKTREE_TREE.md: full path-only tree', batch)
        self.assertIn('except root .git', batch)
        self.assertLess(batch.index('write_worktree_tree.ps1'), batch.index('publish_worktree_diff.ps1'))
        self.assertIn("$env:L_CAPTURE_SHARE", batch)
        self.assertIn("[Console]::ReadLine()", batch)
        self.assertIn('set "FRESH_ARCHIVE=%OUT_DIR%\\diff-%STAMP%.zip"', batch)
        self.assertIn('-SourceDir "%OUT_DIR%"', batch)
        for locale in ("en", "ru", "fa", "zh"):
            value = next(line for line in (REPO / f"system/lang/{locale}.env").read_text(
                encoding="utf-8").splitlines() if line.startswith("L_CAPTURE_OVERWRITE="))
            self.assertIn("Enter", value)
            self.assertIn("N", value)
            self.assertIn("diff.zip", value)
            self.assertIn("Y", value)

    def test_inventory_never_reads_file_payloads_or_follows_links(self):
        ps = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertIn('GetFileSystemEntries', ps)
        self.assertIn('GetAttributes', ps)
        self.assertIn('StringComparer]::Ordinal', ps)
        self.assertIn('if ($isDirectory -and -not $isLink)', ps)
        self.assertNotIn('Get-Content', ps)
        self.assertNotIn('ReadAllBytes', ps)
        self.assertIn('exit 1', ps)


@unittest.skipUnless(sys.platform == "win32", "requires native cmd.exe")
class DiffOverwritePromptTests(unittest.TestCase):
    def test_localized_prompt_accepts_enter_and_y_and_respects_n(self):
        batch = BATCH.read_text(encoding="utf-8-sig")
        prompt = ":confirm_overwrite\n" + batch.split("\n:confirm_overwrite\n", 1)[1]
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "fixture.bat"
            content = "@echo off\nchcp 65001 >nul\ngoto :confirm_overwrite\n" + prompt
            script.write_bytes(content.replace("\n", "\r\n").encode())
            for locale in ("en", "ru", "fa", "zh"):
                catalog = (REPO / f"system/lang/{locale}.env").read_text(
                    encoding="utf-8").splitlines()
                values = dict(line.split("=", 1) for line in catalog if line.startswith("L_CAPTURE_"))
                message = values["L_CAPTURE_OVERWRITE"].encode()
                for answers, expected in (((b"",), 0), ((b"Y",), 0), ((b"N",), 1),
                                          ((b"MAYBE", b"N"), 1)):
                    with self.subTest(locale=locale, answers=answers):
                        result = run_prompt(
                            ["cmd.exe", "/d", "/c", script.name], cwd=directory,
                            env=os.environ | values,
                            exchanges=[(message + b": ", answer + b"\r\n") for answer in answers],
                            timeout=15,
                        )
                        self.assertEqual(result.returncode, expected, result.stdout)
                        self.assertEqual(result.stdout.count(message), len(answers))


@unittest.skipUnless(PORTABLE_PS, "native PowerShell required for ZIP publication")
class DiffPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "path [x]! (space)"
        self.root.mkdir()
        self.latest = self.root / "diff.zip"
        self.original = b"old"
        self.latest.write_bytes(self.original)
        self.source = self.root / "inputs [01]"
        self.source.mkdir()
        self.staged = self.source / "diff.new.zip"
        self.fresh = self.root / "diff-test.zip"

    def stage(self, payload=b"fresh", include_tree=True):
        for name in ("HEAD.txt", "branch.txt", "status.txt", "untracked-paths.txt",
                     "diff.patch", "stat.txt", "diff-check.txt", "git-warnings.txt", "README.txt"):
            (self.source / name).write_bytes(payload if name == "diff.patch" else b"")
        (self.source / "WORKTREE_TREE.md").write_bytes(b"d" * (100 if include_tree else 1))
        (self.source / "unrelated.bin").write_bytes(b"not in the ZIP")

    def publish(self, script=PUBLISH):
        return subprocess.run(
            [PORTABLE_PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
             "-SourceDir", str(self.source), "-Temporary", str(self.staged), "-Fresh", str(self.fresh), "-Latest", str(self.latest)],
            capture_output=True, timeout=30,
        )

    def test_replace_then_replace_again_without_changing_first_fresh_zip(self):
        first = self.fresh
        self.stage()
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = first.read_bytes()
        with zipfile.ZipFile(first) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("diff.patch"), b"fresh")
            self.assertNotIn("unrelated.bin", z.namelist())
        self.fresh = self.root / "diff-next.zip"
        self.stage(b"second")
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.latest.read_bytes(), self.fresh.read_bytes())
        with zipfile.ZipFile(self.fresh) as z:
            self.assertEqual(z.read("diff.patch"), b"second")
        self.assertEqual(first.read_bytes(), payload)
        self.assertFalse(self.staged.exists())

    def test_invalid_archive_preserves_old_alias(self):
        self.stage(include_tree=False)
        result = self.publish()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.latest.read_bytes(), self.original)
        self.assertFalse(self.fresh.exists())

    def test_corrupted_alias_copy_does_not_replace_previous_archive(self):
        self.stage()
        script = self.root / "damaged-copy.ps1"
        source = PUBLISH.read_text(encoding="utf-8-sig")
        copy = "    [IO.File]::Copy($Fresh, $Temporary)"
        self.assertIn(copy, source)
        script.write_text(source.replace(
            copy, copy + "\n    [IO.File]::WriteAllText($Temporary, 'interrupted copy')", 1,
        ), encoding="utf-8-sig")
        result = self.publish(script)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.latest.read_bytes(), self.original)
        with zipfile.ZipFile(self.fresh) as archive:
            self.assertEqual(archive.read("diff.patch"), b"fresh")
        self.assertFalse(self.staged.exists())

    def test_first_run_creates_alias(self):
        self.latest.unlink()
        self.stage()
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.latest.read_bytes(), self.fresh.read_bytes())

    def test_failed_publication_still_keeps_verified_unique_archive(self):
        self.latest.unlink()
        self.latest.mkdir()
        (self.latest / "existing").write_bytes(self.original)
        self.stage()
        result = self.publish()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual((self.latest / "existing").read_bytes(), self.original)
        with zipfile.ZipFile(self.fresh) as z:
            self.assertEqual(z.read("diff.patch"), b"fresh")
        self.assertFalse(self.staged.exists())


@unittest.skipUnless(SHELL and shutil.which("git"), "requires native cmd.exe, Windows PowerShell and Git")
class DiffCaptureEndToEndTests(unittest.TestCase):
    def test_enter_replaces_old_zip_and_only_the_fresh_zip_is_offered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("scripts/capture_worktree_diff.bat", "scripts/write_worktree_tree.ps1",
                             "scripts/publish_worktree_diff.ps1", "system/lang/en.env",
                             "system/lang/checker.en.env"):
                item = root / relative
                item.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / relative, item)
            shutil.copyfile(REPO / ".gitignore", root / ".gitignore")
            probe = root / "probe.txt"
            probe.write_text("before\n")
            for args in (["init", "-q"], ["add", "."],
                         ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                          "commit", "-qm", "base"]):
                subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
            backup = root / ".routerfw-update/txn-001/backup/profiles/demo.conf"
            backup.parent.mkdir(parents=True)
            backup.write_bytes(b"UPDATE_BACKUP_MUST_NOT_BE_SHARED")
            (root / "system/version.env.routerfw.bak").write_bytes(b"REPAIR_BACKUP_MUST_NOT_BE_SHARED")
            latest = root / "diff.zip"
            latest.write_bytes(b"old")
            probe.write_text("after  \n")
            extra = root / "new file!.txt"
            extra.write_bytes("added  \nТестовая строка\n".encode("utf-8"))
            empty = root / "empty.txt"
            empty.write_bytes(b"")
            binary = root / "blob.dat"
            binary.write_bytes(b"\x00\x01\xff")
            catalog = dict(line.split("=", 1) for line in
                           (root / "system/lang/en.env").read_text(encoding="utf-8").splitlines()
                           if line.startswith("L_CAPTURE_"))
            result = run_prompt(
                ["cmd.exe", "/d", "/c", r"scripts\capture_worktree_diff.bat"], cwd=root,
                env=os.environ | {"SYS_LANG": "EN"},
                exchanges=[((catalog["L_CAPTURE_OVERWRITE"] + ": ").encode(), b"\r\n")],
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn(catalog["L_CAPTURE_WHITESPACE"].encode(), result.stdout)
            self.assertNotIn(catalog["L_CAPTURE_CHECK_FAILED"].encode(), result.stdout)
            fresh, = (root / "artifacts/worktree_diffs").glob("*/diff-*.zip")
            payload = fresh.read_bytes()
            self.assertEqual(latest.read_bytes(), payload)
            self.assertIn((catalog["L_CAPTURE_SHARE"] + " " + str(fresh)).encode(), result.stdout)
            self.assertIn(hashlib.sha256(payload).hexdigest().upper().encode(), result.stdout)
            with zipfile.ZipFile(fresh) as z:
                patch = z.read("diff.patch")
                # WORKTREE_TREE.md по контракту показывает пути, но не содержимое.
                self.assertNotIn(b".routerfw-update", patch)
                self.assertNotIn(b".routerfw.bak", patch)
                self.assertNotIn(b"UPDATE_BACKUP_MUST_NOT_BE_SHARED", patch)
                self.assertNotIn(b"REPAIR_BACKUP_MUST_NOT_BE_SHARED", patch)
                self.assertIn(b"+after", patch)
                self.assertIn(b"+added", patch)
                self.assertIn(b"b/empty.txt", patch)
                self.assertIn(b"GIT binary patch", patch)
                self.assertIn("Тестовая строка".encode("utf-8"), patch)

            # The first prompt only appears after git ls-files. Remove one of
            # those files before confirming, without timing sleeps or mocks.
            def replies():
                prompt = (catalog["L_CAPTURE_OVERWRITE"] + ": ").encode()
                yield prompt, b"maybe\r\n"
                extra.unlink()
                yield prompt, b"\r\n"

            missing = run_prompt(
                ["cmd.exe", "/d", "/c", r"scripts\capture_worktree_diff.bat"], cwd=root,
                env=os.environ | {"SYS_LANG": "EN"}, exchanges=replies(), timeout=60,
            )
            self.assertNotEqual(missing.returncode, 0, missing.stdout)
            self.assertIn(catalog["L_CAPTURE_GIT_FAILED"].encode(), missing.stdout)
            self.assertNotIn(catalog["L_CAPTURE_SHARE"].encode(), missing.stdout)
            self.assertEqual(latest.read_bytes(), payload)
            self.assertEqual(list((root / "artifacts/worktree_diffs").glob("*/diff-*.zip")), [fresh])
            empty.unlink()
            binary.unlink()
            probe.write_text("before\n")
            clean = subprocess.run(["cmd.exe", "/d", "/c", r"scripts\capture_worktree_diff.bat"], cwd=root,
                                   env=os.environ | {"SYS_LANG": "EN"}, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(clean.returncode, 0, clean.stdout)
            self.assertNotIn(catalog["L_CAPTURE_SHARE"].encode(), clean.stdout)
            self.assertEqual(latest.read_bytes(), payload)


@unittest.skipUnless(SHELL, "Windows PowerShell is unavailable (the integration test runs on Windows CI)")
class DiffTreePowerShellRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="routerfw-tree-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "routerFW"
        self.root.mkdir()
        self.output = Path(self.tmp.name) / "WORKTREE_TREE.md"

    def add(self, name: str, data: bytes = b"INTERNAL_PRIVATE_PAYLOAD_NOT_FOR_TREE") -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def run_tree(self, cap: int = 500000, root: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-Root", str(root or self.root), "-Output", str(self.output), "-MaxEntries", str(cap)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", timeout=30,
            check=False,
        )

    def test_all_names_including_gitignored_and_generated_but_no_contents(self):
        self.add(".git/objects/ab/abcdef")
        self.add("firmware_output/huge-itb.bin", b"PRIVATE_FIRMWARE_CONTENT_MARKER")
        self.add("builds/image.tar.gz")
        self.add("bck/backup.zip")
        self.add("nw_test/result.txt")
        self.add("nl_test/result.txt")
        self.add("custom_files/private.conf", b"PRIVATE_CONFIG_CONTENT_MARKER")
        self.add("profiles/cmcc_rax3000me.conf")
        self.add("profiles/cmcc_rax3000m.conf")
        (self.root / "empty_dir").mkdir()
        result = self.run_tree()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.output.read_text(encoding="utf-8-sig")
        for item in ("firmware_output/", "huge-itb.bin", "bck/", "nw_test/",
                     "nl_test/", "custom_files/", "private.conf", "empty_dir/", "profiles/"):
            self.assertIn(item, text)
        tree = text.split("```text\n", 1)[1].split("\n```", 1)[0]
        self.assertNotIn(".git", tree)
        self.assertNotIn("PRIVATE_FIRMWARE_CONTENT_MARKER", text)
        self.assertNotIn("PRIVATE_CONFIG_CONTENT_MARKER", text)
        self.assertLess(text.index("cmcc_rax3000m.conf"), text.index("cmcc_rax3000me.conf"))
        self.assertIn("Всего:", text)

    def test_repeat_is_deterministic(self):
        self.add("a/deep/file.md")
        self.add("b/other.py")
        first = self.run_tree()
        self.assertEqual(first.returncode, 0, first.stderr)
        body = self.output.read_bytes()
        second = self.run_tree()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(body, self.output.read_bytes())

    def test_entry_limit_fails_closed_and_deletes_partial_output(self):
        self.add("one.txt")
        self.add("two.txt")
        result = self.run_tree(cap=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.output.exists())

    def test_missing_root_fails_without_index(self):
        result = self.run_tree(root=self.root / "not-exists")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.output.exists())

    def test_directory_symlink_is_not_followed(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "private_outside.txt").write_text("SENSITIVE", encoding="utf-8")
        try:
            (self.root / "linked_dir").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable without developer privileges on this Windows host")
        result = self.run_tree()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.output.read_text(encoding="utf-8-sig")
        self.assertIn("linked_dir/ [link: not traversed]", text)
        self.assertNotIn("private_outside.txt", text)


if __name__ == "__main__":
    unittest.main()
