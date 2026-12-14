#!/usr/bin/env python3
# file: tests/test_wizard_contract.py
"""Offline contract tests for the shared Windows and Bash profile wizard."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from bash_runner import bash_environment, bash_executable

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "wizard" / "fixtures"
CASES = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
GOLDEN = json.loads((FIXTURES / "golden.json").read_text(encoding="utf-8"))


PREBUILT_COMPONENT_KEYS = ("SRC_PREBUILT_HOST_TOOLS", "SRC_PREBUILT_TOOLCHAIN", "SRC_PREBUILT_LLVM")
MANUAL_PIN = r"(?m)^SRC_PREBUILT_(?:SOURCE_COMMIT|HOST_IMAGE|(?:TOOLCHAIN|LLVM)_(?:FILE|SHA256))="

def parse_conf(path):
    text = path.read_text(encoding="utf-8")
    values = {}
    for key in ("PROFILE_NAME", "TARGET_PROFILE", "COMMON_LIST", "IMAGEBUILDER_URL",
                "SRC_REPO", "SRC_BRANCH", "SRC_TARGET", "SRC_SUBTARGET", "SRC_ARCH",
                "SRC_PACKAGES", "SRC_CORES", "SRC_PREBUILT", *PREBUILT_COMPONENT_KEYS):
        match = re.search(rf'(?m)^{key}="(.*)"$', text)
        if match:
            values[key] = match.group(1)
    return text, values


class WizardContract(unittest.TestCase):
    def setUp(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        self.output = Path(tempfile.mkdtemp(prefix="wizard-contract-", dir=ROOT / "tmp"))

    def tearDown(self):
        shutil.rmtree(self.output, ignore_errors=True)

    def run_bash(self, case, overwrite="no"):
        env = bash_environment()
        env["ROUTERFW_CONTRACT_PYTHON"] = os.sys.executable
        def bash_path(path):
            value = str(path)
            if os.name == "nt":
                value = value.replace("\\", "/")
                value = "/" + value[0].lower() + value[2:] if re.match(r"^[A-Za-z]:/", value) else value
            return value
        return subprocess.run(
            [bash_executable(), "system/create_profile.sh", "--contract-test",
             bash_path(FIXTURES), case, bash_path(self.output), overwrite],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20,
        )

    def run_powershell(self, case, overwrite=False):
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(ROOT / "system" / "create_profile.ps1"), "-ContractTest",
                   "-FixtureRoot", str(FIXTURES), "-Case", case,
                   "-OutputDir", str(self.output)]
        if overwrite:
            command.append("-Overwrite")
        return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)

    def assert_case(self, case, values):
        golden = GOLDEN[case]
        self.assertEqual(values["SRC_REPO"], golden["repo"])
        self.assertEqual(values["SRC_BRANCH"], golden["branch"])
        self.assertEqual(values["SRC_TARGET"], golden["target"])
        self.assertEqual(values["SRC_SUBTARGET"], golden["subtarget"])
        self.assertEqual(values["SRC_ARCH"], golden["arch"])
        self.assertEqual(values["IMAGEBUILDER_URL"], golden["ib_url"])
        self.assertEqual(values["COMMON_LIST"], GOLDEN["packages"])
        self.assertEqual(values["SRC_CORES"], "safe")
        self.assertEqual(values["SRC_PREBUILT"], "off")
        for key in PREBUILT_COMPONENT_KEYS:
            self.assertEqual(values[key], "auto")

    @unittest.skipUnless(os.name != "nt" and shutil.which("jq"),
                         "Bash wizard contract runs on Linux/WSL with jq")
    def test_bash_generates_golden_profiles_for_release_and_snapshot(self):
        for case in CASES:
            if case not in GOLDEN:
                continue
            with self.subTest(case=case):
                result = self.run_bash(case)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                text, values = parse_conf(self.output / f"{CASES[case]['profile_name']}.conf")
                self.assert_case(case, values)
                self.assertIn("# Master switch: SRC_PREBUILT=off | auto | required.", text)
                self.assertIn("# These component selectors are subordinate to SRC_PREBUILT", text)
                self.assertNotRegex(text, MANUAL_PIN)
                self.assertIn('CONFIG_DEVEL=y', text)
                self.assertIn('CONFIG_CCACHE=y', text)
                self.assertIn('CONFIG_CCACHE_DIR="/ccache"', text)
                self.assertIn(f"CONFIG_TARGET_{GOLDEN[case]['target']}=y", text)
                self.assertIn(f"CONFIG_TARGET_{GOLDEN[case]['target']}_{GOLDEN[case]['subtarget']}=y", text)
                self.assertIn(f"CONFIG_TARGET_{GOLDEN[case]['target']}_{GOLDEN[case]['subtarget']}_DEVICE_fixture-device=y", text)

    @unittest.skipUnless(os.name != "nt" and shutil.which("jq"),
                         "Bash wizard contract runs on Linux/WSL with jq")
    def test_bash_unknown_target_fails_without_writing(self):
        for case in ("unknown-target", "unknown-subtarget", "invalid-profile-json", "missing-profile",
                     "empty-profiles", "missing-imagebuilder"):
            with self.subTest(case=case):
                result = self.run_bash(case)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("[WIZARD CONTRACT ERROR]", result.stderr)
                self.assertFalse((self.output / f"{CASES[case]['profile_name']}.conf").exists())

    @unittest.skipUnless(os.name != "nt" and shutil.which("jq"),
                         "Bash wizard contract runs on Linux/WSL with jq")
    def test_bash_overwrite_requires_explicit_flag(self):
        name = CASES["openwrt-release"]["profile_name"]
        path = self.output / f"{name}.conf"
        self.assertEqual(self.run_bash("openwrt-release").returncode, 0)
        path.write_text("sentinel\n", encoding="utf-8")
        refused = self.run_bash("openwrt-release")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "sentinel\n")
        accepted = self.run_bash("openwrt-release", "yes")
        self.assertEqual(accepted.returncode, 0, accepted.stderr + accepted.stdout)
        _, values = parse_conf(path)
        self.assert_case("openwrt-release", values)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_generates_the_same_golden_profiles(self):
        for case in CASES:
            if case not in GOLDEN:
                continue
            with self.subTest(case=case):
                result = self.run_powershell(case)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                text, values = parse_conf(self.output / f"{CASES[case]['profile_name']}.conf")
                self.assert_case(case, values)
                self.assertIn("# Master switch: SRC_PREBUILT=off | auto | required.", text)
                self.assertIn("# These component selectors are subordinate to SRC_PREBUILT", text)
                self.assertNotRegex(text, MANUAL_PIN)

    def copy_wizard(self):
        wizard = self.output / "system" / "create_profile.ps1"
        lang = wizard.parent / "lang"
        lang.mkdir(parents=True)
        shutil.copyfile(ROOT / "system" / wizard.name, wizard)
        for helper in (ROOT / "system" / "lang").glob("helper.*"):
            shutil.copyfile(helper, lang / helper.name)
        return wizard

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_interactive_eof_and_invalid_selection(self):
        wizard = self.copy_wizard()
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wizard)]
        for answers, code in ((b"", 1), (b"\n99999999999999999999\n0\n", 0)):
            with self.subTest(answers=answers):
                result = subprocess.run(command, cwd=self.output, input=answers,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=12)
                self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(list((self.output / "profiles").iterdir()), [])

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_interactive_name_retry_and_eof_after_save(self):
        self.copy_wizard()
        fixture = self.output / "wizard-fixture.ps1"
        fixture.write_text("""
$script:answers = [Collections.Queue]::new()
foreach ($v in '1','1','1','1','','Дом','Kept-Old') { $script:answers.Enqueue($v) }
function Read-Host { if ($script:answers.Count) { return $script:answers.Dequeue() } }
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing) {
    $html = switch -Wildcard ($Uri) {
        '*/releases/' { '<a href="24.10.2/">release</a>' }
        '*/targets/' { '<a href="mediatek/">target</a>' }
        '*/mediatek/' { '<a href="filogic/">subtarget</a>' }
        '*/filogic/' { '<a href="openwrt-imagebuilder-demo.tar.zst">imagebuilder</a>' }
        default { throw "Unexpected URL: $Uri" }
    }
    return @{ Content=$html }
}
function Invoke-RestMethod($Uri) {
    return '{"default_packages":["base-files"],"profiles":{"demo":{"title":"Demo","device_packages":[]}}}' | ConvertFrom-Json
}
. ./system/create_profile.ps1
""", encoding="utf-8-sig")
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture)],
            cwd=self.output, input=b"", capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        profiles = self.output / "profiles"
        self.assertEqual([p.name for p in profiles.iterdir()], ["kept_old.conf"])
        self.assertIn('PROFILE_NAME="kept_old"', (profiles / "kept_old.conf").read_text(encoding="utf-8"))

    def assert_missing_json_returns_to_target(self, command, env):
        env["SYS_LANG"] = "EN"
        result = subprocess.run(command, cwd=self.output, input=b"1\n1\n1\n0\n",
                                capture_output=True, timeout=12, env=env)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(output.count(b"Error loading profiles.json."), 1, output)
        self.assertEqual(output.count(b"Step 3:"), 2, output)
        self.assertEqual(list((self.output / "profiles").iterdir()), [])

    def test_bash_single_subtarget_missing_json_returns_to_target(self):
        self.copy_wizard()
        shutil.copyfile(ROOT / "system/create_profile.sh", self.output / "system/create_profile.sh")
        stub = '''
clear() { :; }
jq() { return 1; }
tries=0
sleep() { ((++tries < 3)) || exit 47; }
curl() {
    case "$2" in
      */releases/) echo '<a href="24.10.2/">release</a>';;
      */targets/) echo '<a href="mediatek/">target</a>';;
      */mediatek/) echo '<a href="filogic/">subtarget</a>';;
      */profiles.json) return 22;;
      *) return 99;;
    esac
}
. ./system/create_profile.sh
'''
        self.assert_missing_json_returns_to_target([bash_executable(), "-c", stub], bash_environment())

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_single_subtarget_missing_json_returns_to_target(self):
        self.copy_wizard()
        fixture = self.output / "wizard-offline.ps1"
        fixture.write_text('''
function Clear-Host {}
$script:tries = 0
function Start-Sleep { if (++$script:tries -ge 3) { throw 'Repeated retry' } }
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing) {
    $html = switch -Wildcard ($Uri) {
        '*/releases/' { '<a href="24.10.2/">release</a>' }
        '*/targets/' { '<a href="mediatek/">target</a>' }
        '*/mediatek/' { '<a href="filogic/">subtarget</a>' }
        default { throw "Unexpected URL: $Uri" }
    }
    return @{Content=$html}
}
function Invoke-RestMethod { throw 'offline' }
. ./system/create_profile.ps1
''', encoding="utf-8-sig")
        self.assert_missing_json_returns_to_target(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture)],
            os.environ.copy())

    def test_existing_profiles_default_to_prebuilt_off(self):
        profiles = sorted((ROOT / "profiles").glob("*.conf"))
        self.assertTrue(profiles)
        for path in profiles:
            with self.subTest(profile=path.name):
                text, values = parse_conf(path)
                self.assertEqual(values.get("SRC_PREBUILT"), "off")
                self.assertIn("# Master switch: SRC_PREBUILT=off | auto | required.", text)
                self.assertIn("# These component selectors are subordinate to SRC_PREBUILT", text)
                for key in ("SRC_PREBUILT", *PREBUILT_COMPONENT_KEYS):
                    self.assertEqual(len(re.findall(rf"(?m)^{key}=", text)), 1)
                for key in PREBUILT_COMPONENT_KEYS:
                    self.assertEqual(values.get(key), "auto")
                self.assertNotRegex(text, MANUAL_PIN)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_unknown_target_fails_closed(self):
        for case in ("unknown-target", "unknown-subtarget", "invalid-profile-json", "missing-profile",
                     "empty-profiles", "missing-imagebuilder"):
            with self.subTest(case=case):
                result = self.run_powershell(case)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("WIZARD CONTRACT ERROR", result.stderr)
                self.assertFalse((self.output / f"{CASES[case]['profile_name']}.conf").exists())

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_overwrite_requires_explicit_flag(self):
        name = CASES["openwrt-release"]["profile_name"]
        path = self.output / f"{name}.conf"
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(ROOT / "system" / "create_profile.ps1"), "-ContractTest",
                   "-FixtureRoot", str(FIXTURES), "-Case", "openwrt-release",
                   "-OutputDir", str(self.output)]
        self.assertEqual(self.run_powershell("openwrt-release").returncode, 0)
        path.write_text("sentinel\n", encoding="utf-8")
        refused = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "sentinel\n")
        accepted = subprocess.run(command + ["-Overwrite"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(accepted.returncode, 0, accepted.stderr + accepted.stdout)
        _, values = parse_conf(path)
        self.assert_case("openwrt-release", values)


if __name__ == "__main__":
    unittest.main()
