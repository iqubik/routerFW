#!/usr/bin/env python3
# file: tests/test_import_transaction.py
"""Offline IPK publication: a failed replacement must not discard the old package."""

from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable

ROOT = Path(__file__).resolve().parents[1]
PS = shutil.which("powershell" if os.name == "nt" else "pwsh")


def archive(files):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tgz:
        for name, data in files.items():
            item = tarfile.TarInfo("./" + name)
            item.size = len(data)
            tgz.addfile(item, BytesIO(data))
    return stream.getvalue()


class ImportTransaction(unittest.TestCase):
    def setUp(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(prefix="import fixture ", dir=ROOT / "tmp")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        lang = self.root / "system" / "lang"
        lang.mkdir(parents=True)
        for helper in (ROOT / "system" / "lang").glob("helper.*"):
            shutil.copyfile(helper, lang / helper.name)
        self.previous = self.root / "src_packages" / "demo" / "sample"
        self.previous.mkdir(parents=True)
        self.old = self.previous / "sentinel"
        self.old.write_bytes(b"keep")
        incoming = self.root / "custom_packages" / "demo"
        incoming.mkdir(parents=True)
        control = archive({"control": b"Package: sample\nVersion: 1.0-beta2-r3\nArchitecture: all\n"})
        self.data = archive({"usr/share/demo": b"example\n"})
        (incoming / "sample_1.0-beta2-r3_all.ipk").write_bytes(archive({
            "debian-binary": b"2.0\n", "control.tar.gz": control, "data.tar.gz": self.data,
        }))

    def exercise(self, shell):
        original = (ROOT / "system" / ("import_ipk." + shell)).read_bytes()
        local = self.root / "system" / ("import_ipk." + shell)
        for fail in ("copy", "publish", "collision", "success"):
            with self.subTest(failure=fail):
                # Inject only the failure into the disposable fixture, never the source.
                code = original
                if shell == "ps1":
                    command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(local),
                               "-ProfileID", "demo", "-TargetArch", "mips_24kc"]
                    if fail == "copy":
                        marker = b"Copy-Item -LiteralPath $dataSource"
                        code = code.replace(marker, b"Copy-Item -LiteralPath ($dataSource + '.missing')")
                    elif fail in ("publish", "collision"):
                        marker = b"[IO.Directory]::Move($Stage, $Target)"
                        replacement = (b"[IO.Directory]::Move(($Stage + '.missing'), $Target)"
                                       if fail == "publish"
                                       else b"[void][IO.Directory]::CreateDirectory($Target); " + marker)
                        code = code.replace(marker, replacement)
                else:
                    command = [bash_executable(), "system/import_ipk.sh", "demo", "mips_24kc"]
                    if fail == "copy":
                        code = code.replace(b'cp -- "$DATA_SOURCE"', b'cp -- "$DATA_SOURCE.missing"')
                    elif fail in ("publish", "collision"):
                        marker = b'mv -nT -- "$STAGE" "$TARGET_PKG_DIR"'
                        replacement = (b'mv -nT -- "$STAGE.missing" "$TARGET_PKG_DIR"'
                                       if fail == "publish" else b'mkdir "$TARGET_PKG_DIR"; ' + marker)
                        code = code.replace(marker, replacement)
                if fail != "success":
                    self.assertNotEqual(code, original, "failure probe missed its insertion point")
                local.write_bytes(code)
                env = dict(os.environ, SYS_LANG="EN")
                result = subprocess.run(
                    command, cwd=self.root, env=bash_environment(env) if shell == "sh" else env,
                    input=b"Y\n", capture_output=True, timeout=16,
                )
                logs = result.stdout + result.stderr
                stale = list((self.root / "tmp").glob("routerfw-import.*"))
                if fail == "success":
                    self.assertEqual(result.returncode, 0, logs)
                    self.assertIn(b"[OK]", logs)
                    self.assertFalse(self.old.exists())
                    self.assertEqual((self.previous / "data.tar.gz").read_bytes(), self.data)
                    make = (self.previous / "Makefile").read_text(encoding="utf-8")
                    self.assertIn("PKG_VERSION:=1.0-beta2\nPKG_RELEASE:=3", make)
                    self.assertIn("cp ./data.tar.gz $(PKG_BUILD_DIR)/\n", make)
                else:
                    self.assertNotEqual(result.returncode, 0, logs)
                    self.assertNotIn(b"[OK]", logs)
                    self.assertFalse((self.previous / "Makefile").exists())
                    if fail == "collision":
                        self.assertEqual(len(stale), 1, logs)
                        self.assertIn(b"previous", logs)
                        backup = stale[0] / "previous"
                        self.assertEqual((backup / "sentinel").read_bytes(), b"keep")
                        # Restore our fixture for the unmodified success case.
                        self.previous.rmdir()
                        backup.rename(self.previous)
                        shutil.rmtree(stale[0])
                        continue
                    self.assertEqual(self.old.read_bytes(), b"keep")
                self.assertEqual(stale, [], logs)

    @unittest.skipUnless(os.name == "nt" and PS, "requires Windows PowerShell")
    def test_powershell_literal_staging_root(self):
        # В абсолютном пути временного каталога скобки не являются маской.
        project = self.root / "[dev] project"
        project.mkdir()
        shutil.copytree(self.root / "custom_packages", project / "custom_packages")
        result = subprocess.run(
            [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
             "Set-Location -LiteralPath $env:FIXTURE_ROOT -ErrorAction Stop; "
             "& $env:FIXTURE_SCRIPT -ProfileID demo -TargetArch mips_24kc; exit $LASTEXITCODE"],
            cwd=self.root, input=b"", capture_output=True, timeout=16,
            env=dict(os.environ, SYS_LANG="EN", FIXTURE_ROOT=str(project),
                     FIXTURE_SCRIPT=str(ROOT / "system" / "import_ipk.ps1")),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        package = project / "src_packages" / "demo" / "sample"
        self.assertEqual((package / "data.tar.gz").read_bytes(), self.data)
        self.assertIn("PKG_RELEASE:=3", (package / "Makefile").read_text(encoding="utf-8"))

    def exercise_partial_input_error(self, shell):
        # Некомплектный IPK перед рабочим не останавливает очередь и не маскирует ошибку.
        incoming = self.root / "custom_packages" / "demo"
        (incoming / "00-incomplete.ipk").write_bytes(archive({"debian-binary": b"2.0\n"}))
        kept = self.previous.parent / "already-installed"
        kept.mkdir()
        (kept / "sentinel").write_bytes(b"working payload")
        control = archive({"control": b"Package: already-installed\nVersion: 1.0-1\nArchitecture: all\n"})
        (incoming / "01-corrupt-payload.ipk").write_bytes(archive({
            "debian-binary": b"2.0\n", "control.tar.gz": control, "data.tar.gz": b"not a gzip archive",
        }))
        local = self.root / "system" / ("import_ipk." + shell)
        shutil.copyfile(ROOT / "system" / local.name, local)
        env = dict(os.environ, SYS_LANG="EN")
        if shell == "ps1":
            command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(local),
                       "-ProfileID", "demo", "-TargetArch", "mips_24kc"]
        else:
            command = [bash_executable(), "system/import_ipk.sh", "demo", "mips_24kc"]
            env = bash_environment(env)
        result = subprocess.run(command, cwd=self.root, env=env, input=b"Y\nY\n", capture_output=True, timeout=16)
        logs = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, logs)
        self.assertIn(b"[ERR] 00-incomplete.ipk", logs)
        self.assertIn(b"[ERR] 01-corrupt-payload.ipk", logs)
        self.assertEqual((kept / "sentinel").read_bytes(), b"working payload")
        self.assertFalse((kept / "Makefile").exists())
        self.assertIn(b"Packages imported: 1", logs)
        self.assertEqual((self.previous / "data.tar.gz").read_bytes(), self.data)
        self.assertFalse(self.old.exists())
        self.assertEqual(list((self.root / "tmp").glob("routerfw-import.*")), [])

    def test_bash_continues_after_bad_input_and_returns_error(self):
        self.exercise_partial_input_error("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell_continues_after_bad_input_and_returns_error(self):
        self.exercise_partial_input_error("ps1")

    def test_bash(self):
        self.exercise("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell(self):
        self.exercise("ps1")


if __name__ == "__main__":
    unittest.main()
