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

    def wizard_page_fixture(self):
        self.copy_wizard()
        shutil.copyfile(ROOT / "system/create_profile.sh", self.output / "system/create_profile.sh")
        self.output.joinpath("releases.html").write_text(
            '<a href="24.10.2/">stable</a>\n' +
            "".join(f'<a href="24.09.{i:02d}/">old</a>\n' for i in range(40)),
            encoding="utf-8")
        self.output.joinpath("catalog.json").write_text(json.dumps({
            "default_packages": ["base-files"] + [f"lab-package-{i:02d}" for i in range(1, 41)],
            "profiles": {f"router_{i:03d}": {"titles": [{"title": f"Device {i:03d}"}],
                                             "device_packages": []}
                         for i in range(1, 301)},
        }), encoding="utf-8")

    def assert_wizard_pages(self, command, answers):
        env = os.environ.copy()
        env["SYS_LANG"] = "EN"
        result = subprocess.run(command, cwd=self.output, input=answers,
                                capture_output=True, timeout=30, env=env)
        output = result.stdout.decode("utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, (output, result.stderr))
        # Размер страницы может зависеть от ширины текста. Проверяем факт
        # перелистывания и точное соответствие модели, а не случайную ёмкость.
        self.assertRegex(output, r"OpenWrt FW (Windows|Linux) Builder")
        self.assertIn("Profile wizard / Step 1:", output)
        self.assertIn("ImmortalWrt (More packages, optimized)", output)
        self.assertIn("┌", output)
        release = re.split(r"Step [23]:[^\r\n]*[\r\n]+", output)[1]
        release_row = next(line for line in release.splitlines() if re.search(r"\[1\] +24\.10\.2", line))
        self.assertIn("[4]", release_row)
        release_rows = [line for line in release.splitlines() if re.search(r"\[\d+\] +24\.", line)]
        offsets = lambda line: [m.start() for m in re.finditer(r"24\.\d+\.\d+", line)]
        self.assertGreaterEqual(len(release_rows), 3)
        self.assertEqual(offsets(release_rows[0]), offsets(release_rows[2]), release)
        self.assertLess(release_row.index("[2]"), 25, release_row)
        self.assertIn("development.", release)
        self.assertNotIn("...", release)
        frames = re.split(r"Step 5:[^\r\n]*[\r\n]+", output)
        self.assertEqual(len(frames), 5, output)
        pages = [re.search(r"Page (\d+)/(\d+) +\| +Ahead: (\d+)", f) for f in frames[1:]]
        self.assertTrue(all(pages), output)
        self.assertEqual([int(p[1]) for p in pages[:3]], [1, 2, 1], output)
        for page in pages:
            self.assertEqual(int(page[2]) - int(page[1]), int(page[3]), output)
        numbers = [re.findall(r"\[(\d+)\] +Device \d+", f) for f in frames[1:]]
        self.assertEqual(numbers[0], numbers[2])
        self.assertEqual(int(numbers[0][-1])+1, int(numbers[1][0]))
        self.assertRegex(frames[1], r"(?m)\[1\] +Device 001 +\[2\] +Device 002")
        self.assertIn("280", numbers[3])
        self.assertIn("router_280", frames[4])
        package_frames = re.split(r"Default packages:[\r\n]+", frames[4])
        package_pages = [f for f in package_frames[1:] if re.search(r"Page \d+/\d+", f)]
        self.assertEqual(len(package_pages), 2, output)
        self.assertNotIn("lab-package-40", package_pages[0])
        self.assertIn("lab-package-40", package_pages[1])
        self.assertIn('TARGET_PROFILE="router_280"',
                      (self.output / "profiles" / "paged.conf").read_text(encoding="utf-8"))

    def wizard_pages_command(self, powershell):
        if not powershell:
            return [bash_executable(), "-c", """
curl() {
    case "$2" in
      */releases/) cat releases.html;;
      */targets/) echo '<a href="mediatek/">target</a>';;
      */mediatek/) echo '<a href="filogic/">subtarget</a>';;
      */filogic/) echo '<a href="openwrt-imagebuilder-demo.tar.zst">imagebuilder</a>';;
      */profiles.json) cat catalog.json;;
      *) return 99;;
    esac
}
. ./system/create_profile.sh
"""]
        fixture = self.output / "wizard-pages.ps1"
        fixture.write_text("""
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing) {
    $html = switch -Wildcard ($Uri) {
        '*/releases/' { Get-Content -Raw releases.html }
        '*/targets/' { '<a href="mediatek/">target</a>' }
        '*/mediatek/' { '<a href="filogic/">subtarget</a>' }
        '*/filogic/' { '<a href="openwrt-imagebuilder-demo.tar.zst">imagebuilder</a>' }
        default { throw "Unexpected URL: $Uri" }
    }
    return @{ Content=$html }
}
function Invoke-RestMethod { Get-Content -Raw catalog.json | ConvertFrom-Json }
. ./system/create_profile.ps1
""", encoding="utf-8-sig")
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture)]

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"),
                         "Windows PowerShell wizard is exercised on Windows CI")
    def test_powershell_paged_device_catalog(self):
        self.wizard_page_fixture()
        self.assert_wizard_pages(self.wizard_pages_command(True),
                                 b"1\n1\n1\nn\np\n?280\n280\n?\nn\n0\n\npaged\n0\n")

    @unittest.skipUnless(os.name != "nt" and shutil.which("jq"),
                         "Bash wizard paging is exercised on Linux/WSL with jq")
    def test_bash_paged_device_catalog(self):
        self.wizard_page_fixture()
        self.assert_wizard_pages(self.wizard_pages_command(False),
                                 b"1\n1\n1\nn\np\n?280\n280\n?\nn\n0\n\npaged\n0\n")

    @unittest.skipUnless(shutil.which("powershell" if os.name == "nt" else "jq"),
                         "Requires Windows PowerShell or Linux jq")
    def test_narrow_wizard_keeps_revision_and_overwrite_path(self):
        self.wizard_page_fixture()
        is_ps = os.name == "nt"
        extension = "ps1" if is_ps else "sh"
        script = self.output / "system" / f"create_profile.{extension}"
        encoding = "utf-8-sig" if is_ps else "utf-8"
        # Подменяем только датчик размеров в копии: 40×16, правый столбец зарезервирован.
        sensor = ("function Get-WizardViewport { @{ Width=39; Height=16 } }" if is_ps else
                  "wizard_viewport() { WIZARD_WIDTH=39; WIZARD_HEIGHT=16; }")
        marker = "# --- ОСНОВНОЙ ЦИКЛ ---"
        original = script.read_text(encoding=encoding)
        self.assertEqual(original.count(marker), 1)
        script.write_bytes(original.replace(marker, sensor).encode(encoding))
        stem = "vendor_" + "long_device_name_" * 4
        model = stem + "v1"
        catalog = {"default_packages": ["base-files"], "profiles": {
            stem + f"v{i}": {"title": "Shared model prefix", "device_packages": []}
            for i in range(1, 21)}}
        (self.output / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
        profile = self.output / "profiles" / f"{model}_24102_ow_full.conf"
        profile.parent.mkdir(exist_ok=True)
        profile.write_bytes(b"sentinel\n")
        env = dict(os.environ, SYS_LANG="RU")
        if not is_ps:
            env["LC_ALL"] = "C"
        result = subprocess.run(self.wizard_pages_command(is_ps), cwd=self.output,
                                input=b"1\n1\n1\n?1\n1\n\n\nn\nz\n0\n", env=env,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        output = result.stdout.decode("utf-8")
        pages = [s for s in re.split(r"(?m)^\s*OpenWrt FW ", output) if "Шаг 5:" in s]
        self.assertEqual(len(pages), 3, output)
        for page in pages:
            self.assertLessEqual(len(page.splitlines()), 16, page)
            self.assertIn("[N]", page)
        self.assertIn(model, "".join(pages[1].splitlines()))
        prompt = output.split("[!] Профиль уже существует:", 1)[1].split("Заменить существующий", 1)[0]
        self.assertIn(f"profiles/{profile.name}", "".join(prompt.splitlines()))
        self.assertEqual(profile.read_bytes(), b"sentinel\n")
        self.assertEqual(list(profile.parent.iterdir()), [profile])

    def test_existing_profiles_use_supported_prebuilt_modes(self):
        profiles = sorted((ROOT / "profiles").glob("*.conf"))
        self.assertTrue(profiles)
        for path in profiles:
            with self.subTest(profile=path.name):
                text, values = parse_conf(path)
                self.assertIn(values.get("SRC_PREBUILT"), ("off", "auto", "required"))
                self.assertIn("# Master switch: SRC_PREBUILT=off | auto | required.", text)
                self.assertIn("# These component selectors are subordinate to SRC_PREBUILT", text)
                for key in ("SRC_PREBUILT", *PREBUILT_COMPONENT_KEYS):
                    self.assertEqual(len(re.findall(rf"(?m)^{key}=", text)), 1)
                for key in PREBUILT_COMPONENT_KEYS:
                    self.assertIn(values.get(key), ("off", "auto"), key)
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
