#!/usr/bin/env python3
"""Exercise the rename and import confirmations without a real runtime."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
LOCALES = {
    "EN": ("Only the filename changes", "compatibility cannot be checked", "all later conflicts"),
    "RU": ("Изменится только имя файла", "совместимость пакета проверить нельзя", "все следующие конфликты"),
    "FA": ("فقط نام فایل تغییر می‌کند", "سازگاری بسته قابل بررسی نیست", "تا پایان همین اجرا"),
    "ZH": ("只更改文件名", "无法验证软件包是否兼容", "本次运行中从这里起的所有冲突"),
}
METADATA = "#!/bin/sh\ncase \"$1\" in\n info) exit 0;;\n run) printf '%s\\n' '  name: demo' '  version: 1' '  arch: mips_24kc';;\n *) exit 99;;\nesac\n"


@unittest.skipIf(os.name == "nt", "Offline runtime fixture uses an executable POSIX shell script")
class HelperDialogues(unittest.TestCase):
    def exercise(self, command, suffix):
        for locale, (rename, compatibility, replace_all) in LOCALES.items():
            with self.subTest(locale=locale), tempfile.TemporaryDirectory() as work:
                tmp = Path(work)
                fake = tmp / "mockdocker"
                fake.write_text(METADATA, encoding="utf-8")
                fake.chmod(0o700)
                package_root = tmp / "custom_packages" / "sample"
                package_root.mkdir(parents=True)
                payload = b"mock APK bytes"
                # A filename resembling a template placeholder must appear verbatim.
                old = package_root / "old@2@ &.apk"
                old.write_bytes(payload)
                new = package_root / "demo-1.apk"
                env = dict(os.environ, SYS_LANG=locale, ROUTERFW_CONTAINER_RUNTIME=str(fake), TERM="dumb")
                env.pop("APK_SCANNER_LANG", None)

                def run(helper, answer):
                    proc = subprocess.run(
                        [*command, str(ROOT / "system" / (helper + suffix)), "sample"],
                        cwd=tmp, env=env, input=answer, capture_output=True, timeout=16,
                    )
                    output = proc.stdout.decode("utf-8", "replace")
                    error = proc.stderr.decode("utf-8", "replace")
                    self.assertNotIn("command not found", error)
                    self.assertNotIn("Get-HelperText:", output + error)
                    return proc.returncode, output + error

                rc, out = run("apk_scanner", b"N\n")
                self.assertEqual(rc, 1, out)
                for expected in (rename, old.name, new.name, "Enter"):
                    self.assertIn(expected, out)
                self.assertEqual(old.read_bytes(), payload)
                self.assertFalse(new.exists())
                rc, out = run("apk_scanner", b"unexpected\n")
                self.assertEqual(rc, 1, out)
                self.assertEqual(old.read_bytes(), payload)
                new.write_bytes(b"already present")
                rc, out = run("apk_scanner", b"\n")
                self.assertEqual(rc, 1, out)
                self.assertEqual(old.read_bytes(), payload)
                self.assertEqual(new.read_bytes(), b"already present")
                new.unlink()
                rc, out = run("apk_scanner", b"\n")
                self.assertEqual(rc, 0, out)
                self.assertFalse(old.exists())
                self.assertEqual(new.read_bytes(), payload)

                previous = tmp / "src_packages" / "sample" / "demo" / "sentinel"
                previous.parent.mkdir(parents=True)
                previous.write_text("existing package", encoding="utf-8")
                rc, out = run("import_ipk", b"Y\nN\n")
                self.assertEqual(rc, 0, out)
                for expected in (compatibility, replace_all):
                    self.assertIn(expected, out)
                self.assertEqual(previous.read_text(encoding="utf-8"), "existing package")
                rc, out = run("import_ipk", b"\n")
                self.assertEqual(rc, 0, out)
                self.assertIn(compatibility, out)
                self.assertNotIn(replace_all, out)
                self.assertEqual(previous.read_text(encoding="utf-8"), "existing package")
                rc, out = run("import_ipk", b"Y\nA\n")
                self.assertEqual(rc, 0, out)
                self.assertIn(replace_all, out)
                self.assertFalse(previous.exists(), out)
                self.assertEqual((previous.parent / "data.apk").read_bytes(), payload)
                # An absent architecture must not be reported as a verified "all".
                shutil.rmtree(previous.parent)
                fake.write_text(METADATA.replace(" '  arch: mips_24kc'", ""), encoding="utf-8")
                rc, out = run("import_ipk", b"\n")
                self.assertEqual(rc, 0, out)
                self.assertFalse(previous.parent.exists(), out)
                rc, out = run("import_ipk", b"Y\n")
                self.assertEqual(rc, 0, out)
                self.assertEqual((previous.parent / "data.apk").read_bytes(), payload)

    @unittest.skipUnless(all(shutil.which(x) for x in ("curl", "jq", "tar", "ar")),
                         "Bash importer dependencies unavailable")
    def test_bash_prompts_and_defaults(self):
        self.exercise(["bash"], ".sh")

    @unittest.skipUnless(shutil.which("jq"), "Bash wizard requires jq")
    def test_bash_wizard_defaults_preserve_existing_profile(self):
        for locale, mirror_label in {
            "EN": "Only the download server changes",
            "RU": "Меняется только сервер загрузки",
            "FA": "فقط سرور بارگیری عوض می‌شود",
            "ZH": "只更改下载服务器",
        }.items():
            with self.subTest(locale=locale), tempfile.TemporaryDirectory() as work:
                tmp = Path(work)
                stub = tmp / "curl"
                stub.write_text(
                    '''#!/bin/sh
case "$2" in
  */releases/) printf '%s\n' '<a href="24.10.2/">release</a>';;
  */targets/) printf '%s\n' '<a href="mediatek/">target</a>';;
  */mediatek/) printf '%s\n' '<a href="filogic/">subtarget</a>';;
  */profiles.json) printf '%s\n' '{"default_packages":["base-files"],"profiles":{"demo":{"title":"Demo","device_packages":[]}}}';;
  */filogic/) printf '%s\n' '<a href="immortalwrt-imagebuilder-demo.tar.zst">imagebuilder</a>';;
  *) exit 99;;
esac
''', encoding="utf-8",
                )
                stub.chmod(0o700)
                profiles = tmp / "profiles"
                profiles.mkdir()
                old = profiles / "demo_24102_iw_full.conf"
                old.write_bytes(b"existing profile")
                env = dict(os.environ, SYS_LANG=locale, TERM="dumb")
                env["PATH"] = str(tmp) + os.pathsep + env["PATH"]
                result = subprocess.run(
                    ["bash", str(ROOT / "system" / "create_profile.sh")], cwd=tmp, env=env,
                    input="2\n1\n1\n1\n\n\n\n\nДом\nKept-Old\n0\n".encode("utf-8"),
                    capture_output=True, timeout=16,
                )
                output = (result.stdout + result.stderr).decode("utf-8", "replace")
                self.assertEqual(result.returncode, 0, output)
                self.assertIn(mirror_label, " ".join(output.split()))
                self.assertIn(old.name, output)
                self.assertEqual(old.read_bytes(), b"existing profile")
                self.assertFalse((profiles / ".conf").exists())
                conf = (profiles / "kept_old.conf").read_text(encoding="utf-8")
                self.assertIn('PROFILE_NAME="kept_old"', conf)
                self.assertIn('mirrors.pku.edu.cn/immortalwrt/releases/24.10.2/targets/mediatek/filogic/', conf)
                self.assertIn('COMMON_LIST="base-files luci"', conf)

    def test_wizard_selection_uses_a_value_not_the_bash_exit_code(self):
        wizard = (ROOT / "system/create_profile.sh").read_text(encoding="utf-8")
        function = "wizard_viewport() {" + wizard.split("wizard_viewport() {", 1)[1]
        function = function.split("\nsource_details() {", 1)[0]
        stub = """
declare -A L=([PromptSelect]=Select [PromptBack]=Back [PromptExit]=Exit)
hui() { printf '%s' "$1"; }
wizard_items=(); wizard_details=()
for ((i=1;i<=300;i++)); do wizard_items+=("Entry $i"); done
read_wizard_page Ti Hi
printf '\nselection=%s\n' "$WIZARD_SELECTION"
"""
        result = subprocess.run(
            ["bash", "-c", function + stub],
            input=b"0256\n", capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"selection=256", result.stdout)

    @unittest.skipUnless(PWSH, "Portable PowerShell not installed")
    def test_powershell_prompts_and_defaults(self):
        self.exercise([PWSH, "-NoProfile", "-File"], ".ps1")


if __name__ == "__main__":
    unittest.main()
