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
                report = self.root / f"operation-{fail}.txt"
                env = dict(os.environ, SYS_LANG="EN", ROUTERFW_PACKAGE_STATS=str(report))
                result = subprocess.run(
                    command, cwd=self.root, env=bash_environment(env) if shell == "sh" else env,
                    input=b"Y\n", capture_output=True, timeout=16,
                )
                logs = result.stdout + result.stderr
                self.assertTrue(report.is_file(), logs)
                self.assertEqual(report.read_text().split(), ["1", "1" if fail == "success" else "0", "0", "0"], logs)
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
        report = self.root / "partial.txt"
        env = dict(os.environ, SYS_LANG="EN", ROUTERFW_PACKAGE_STATS=str(report))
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
        self.assertEqual(report.read_text().split(), ["3", "1", "0", "2"], logs)
        details = report.with_suffix(".txt.details").read_text(encoding="utf-8")
        self.assertIn("[ERROR] 00-incomplete.ipk", details)
        self.assertIn("data.tar.gz not found", details)
        self.assertIn("[ERROR] 01-corrupt-payload.ipk", details)
        self.assertIn("[IMPORTED] sample_1.0-beta2-r3_all.ipk", details)
        self.assertEqual((self.previous / "data.tar.gz").read_bytes(), self.data)
        self.assertFalse(self.old.exists())
        self.assertEqual(list((self.root / "tmp").glob("routerfw-import.*")), [])

    def test_bash_continues_after_bad_input_and_returns_error(self):
        self.exercise_partial_input_error("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell_continues_after_bad_input_and_returns_error(self):
        self.exercise_partial_input_error("ps1")

    def exercise_failed_cleanup(self, shell):
        # Отказ удаления временной копии после публикации не отменяет замену.
        # Ошибка должна дойти до лаунчера, а сводка — отразить факт импорта.
        script = self.root / "system" / ("import_ipk." + shell)
        code = (ROOT / "system" / script.name).read_bytes()
        report = self.root / "cleanup.txt"
        env = dict(os.environ, SYS_LANG="EN", ROUTERFW_PACKAGE_STATS=str(report))
        if shell == "ps1":
            marker = b"Remove-Item -LiteralPath $tempDir"
            fault = b"if ($imported) { throw 'fixture cleanup failure' }; "
            command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                       "-ProfileID", "demo", "-TargetArch", "mips_24kc"]
        else:
            marker = b'rm -rf -- "$TEMP_DIR"'
            fault = b'if [ "$PUBLISHED" = true ]; then return 1; fi; '
            command = [bash_executable(), "system/import_ipk.sh", "demo", "mips_24kc"]
            env = bash_environment(env)
        self.assertEqual(code.count(marker), 1)
        script.write_bytes(code.replace(marker, fault + marker))
        result = subprocess.run(command, cwd=self.root, env=env, input=b"Y\n",
                                capture_output=True, timeout=16)
        logs = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, logs)
        self.assertEqual((self.previous / "data.tar.gz").read_bytes(), self.data)
        self.assertTrue((self.previous / "Makefile").is_file())
        self.assertFalse(self.old.exists())
        stale = list((self.root / "tmp").glob("routerfw-import.*"))
        self.assertEqual(len(stale), 1, logs)
        self.assertEqual((stale[0] / "previous" / "sentinel").read_bytes(), b"keep")
        self.assertEqual(report.read_text().split(), ["1", "1", "0", "0"], logs)
        details = report.with_suffix(".txt.details").read_text(encoding="utf-8")
        self.assertEqual(details.strip(), "[IMPORTED] sample_1.0-beta2-r3_all.ipk")

    def test_bash_failed_cleanup_reports_published_package(self):
        self.exercise_failed_cleanup("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell_failed_cleanup_reports_published_package(self):
        self.exercise_failed_cleanup("ps1")

    def exercise_skipped_existing(self, shell):
        report = self.root / "skipped.txt"
        script = ROOT / "system" / ("import_ipk." + shell)
        env = dict(os.environ, SYS_LANG="EN", ROUTERFW_PACKAGE_STATS=str(report))
        if shell == "ps1":
            command = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                       "-ProfileID", "demo", "-TargetArch", "mips_24kc"]
        else:
            local = self.root / "system" / script.name
            shutil.copyfile(script, local)
            command = [bash_executable(), "system/import_ipk.sh", "demo", "mips_24kc"]
            env = bash_environment(env)
        result = subprocess.run(command, cwd=self.root, env=env, input=b"N\n",
                                capture_output=True, timeout=16)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(report.read_text().split(), ["1", "0", "1", "0"])
        details = report.with_suffix(".txt.details").read_text(encoding="utf-8")
        self.assertIn("[SKIPPED] sample_1.0-beta2-r3_all.ipk", details)
        self.assertIn("confirmation declined", details)
        self.assertEqual(self.old.read_bytes(), b"keep")

    def test_bash_reports_declined_overwrite_as_skipped(self):
        self.exercise_skipped_existing("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell_reports_declined_overwrite_as_skipped(self):
        self.exercise_skipped_existing("ps1")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell_apk_rejects_bad_dumps_and_continues_without_prompts(self):
        # Имя файла похоже на имя установленного пакета. Ошибка adbdump не даёт
        # права угадывать метаданные или запрашивать подтверждение замены.
        incoming = self.root / "custom_packages" / "demo"
        (incoming / "sample_1.0-beta2-r3_all.ipk").unlink()
        invalid = ("sample-1.apk", "sample-2.apk", "sample-3.apk", "sample-4.apk")
        for name in invalid:
            (incoming / name).write_bytes(b"fixture")
        good = b"valid fixture\0\xff"
        (incoming / "z-valid.apk").write_bytes(good)
        runtime = self.root / "runtime.ps1"
        runtime.write_text(
            """if ($args[0] -eq 'info') { exit 0 }
if (($args -join ' ') -notmatch '^run --rm --network none -v .+:/data:ro alpine:latest apk adbdump ') { exit 91 }
switch ($args[-1]) {
    '/data/sample-1.apk' { '  name: sample'; '  version: 1.0'; '  arch: all'; exit 23 }
    '/data/sample-2.apk' { exit 0 }
    '/data/sample-3.apk' { '  name: sample'; '  arch: all'; exit 0 }
    '/data/sample-4.apk' { '  version: 1.0'; '  arch: all'; exit 0 }
    '/data/z-valid.apk'  { '  name: valid'; '  version: 1.2-r3'; '  arch: mips_24kc'; exit 0 }
    default { exit 92 }
}
""", encoding="utf-8")
        report = self.root / "ps-report.txt"
        result = subprocess.run(
            [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "system" / "import_ipk.ps1"), "-ProfileID", "demo", "-TargetArch", "mips_24kc"],
            cwd=self.root, env=dict(os.environ, SYS_LANG="EN", ROUTERFW_CONTAINER_RUNTIME=str(runtime),
                                    ROUTERFW_PACKAGE_STATS=str(report)),
            input=b"", capture_output=True, timeout=16,
        )
        logs = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, logs)
        self.assertEqual(report.read_text().split(), ["5", "1", "0", "4"], logs)
        details = report.with_suffix(".txt.details").read_text(encoding="utf-8")
        for name in invalid:
            self.assertIn("[ERROR] " + name, details)
        self.assertIn("exit=23", details)
        self.assertIn("[IMPORTED] z-valid.apk", details)
        self.assertEqual(self.old.read_bytes(), b"keep")
        self.assertFalse((self.previous / "Makefile").exists())
        self.assertEqual((self.previous.parent / "valid" / "data.apk").read_bytes(), good)
        self.assertEqual(list((self.root / "tmp").glob("routerfw-import.*")), [])

    @unittest.skipIf(os.name == "nt", "POSIX mock for a Windows client invoked from WSL")
    def test_wsl_windows_apk_import_streams_bytes_and_rejects_failed_metadata(self):
        incoming = self.root / "custom_packages" / "demo"
        (incoming / "sample_1.0-beta2-r3_all.ipk").unlink()
        (incoming / "a-invalid.apk").write_bytes(b"bad\0\r\n")
        good = b"good\0\xff\r\n"
        blank = b"spaces\0"
        (incoming / "b-blank-version.apk").write_bytes(blank)
        (incoming / "c-valid.apk").write_bytes(good)
        local = self.root / "system" / "import_ipk.sh"
        shutil.copyfile(ROOT / "system" / local.name, local)
        runtime = self.root / "docker.exe"
        runtime.write_text(
            "#!/bin/bash\n"
            '[[ "$1" != info ]] || exit 0\n'
            '[[ "$1 $2 $3 $4 $5 $6 $7 $8" == "run --rm -i --network none alpine:latest sh -c" ]] || exit 91\n'
            '[[ "$9" == *"apk adbdump /tmp/routerfw-import.apk" ]] || exit 92\n'
            'n=$(cat | tee -a "$PAYLOAD_LOG" | wc -c)\n'
            'if [[ "$n" == 7 ]]; then printf "  name: bridge-demo\\r\\n  version: \\t \\r\\n  arch: mips_24kc\\r\\n"; exit 0; fi\n'
            'printf "  name:  bridge-demo \\t\\r\\n  version: 1.2-r3 \\r\\n  arch: mips_24kc \\r\\n"\n'
            'if [[ "$n" == 6 ]]; then printf "fixture backend failure\\n" >&2; exit 23; fi\n'
            '[[ "$n" == 8 ]] || exit 93\n',
            encoding="utf-8",
        )
        runtime.chmod(0o700)
        report = self.root / "wsl-report.txt"
        payload = self.root / "payload.bin"
        env = dict(os.environ, SYS_LANG="EN", ROUTERFW_CONTAINER_RUNTIME=str(runtime),
                   ROUTERFW_PACKAGE_STATS=str(report), PAYLOAD_LOG=str(payload))
        result = subprocess.run(
            [bash_executable(), "system/import_ipk.sh", "demo", "mips_24kc"],
            cwd=self.root, env=bash_environment(env), input=b"", capture_output=True, timeout=16,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(b"fixture backend failure", result.stderr)
        self.assertEqual(payload.read_bytes(), b"bad\0\r\n" + blank + good)
        self.assertEqual(report.read_text().split(), ["3", "1", "0", "2"])
        details = report.with_suffix(".txt.details").read_text(encoding="utf-8")
        self.assertIn("[ERROR] a-invalid.apk", details)
        self.assertIn("exit=23", details)
        self.assertIn("[ERROR] b-blank-version.apk", details)
        self.assertIn("[IMPORTED] c-valid.apk", details)
        target = self.previous.parent / "bridge-demo"
        self.assertEqual((target / "data.apk").read_bytes(), good)
        self.assertIn("PKG_VERSION:=1.2\nPKG_RELEASE:=3", (target / "Makefile").read_text())

    def test_bash(self):
        self.exercise("sh")

    @unittest.skipUnless(PS, "requires Windows PowerShell or pwsh")
    def test_powershell(self):
        self.exercise("ps1")


if __name__ == "__main__":
    unittest.main()
