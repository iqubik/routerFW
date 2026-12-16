#!/usr/bin/env python3
# file: tests/test_src_builder_ccache.py
"""Regression for OpenWrt Source Builder compiler-cache configuration contract.

No network, Docker, device-specific fixtures, or real firmware compilation.
"""
import os
import re
import subprocess
import shutil
import sys
from contextlib import ExitStack
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

from bash_runner import bash_executable, bash_environment


def run_bash_fixture(script: str, *, env=None, **kwargs):
    """Run the exact UTF-8 fixture through the selected Bash's stdin."""
    child = bash_environment(env)
    child.pop("ROUTERFW_TEST_LANG", None)
    with ExitStack() as stack:
        # Один bash вместо конвейера bash → base64 → bash. Двоичный stdin в
        # Windows сохраняет LF и не упирается в лимит длины командной строки.
        if os.name == "nt":
            program = stack.enter_context(tempfile.TemporaryFile(dir=ROOT / "tmp"))
            program.write(script.encode("utf-8"))
            program.seek(0)
            kwargs["stdin"] = program
        else:
            kwargs["input"] = script
            kwargs.setdefault("encoding", "utf-8")
            if sys.platform.startswith("linux") and os.environ.get("WSL_DISTRO_NAME"):
                # Bash read читает каталог построчно, через DrvFS это дорого.
                # Переносим точные байты, но не результат разбора каталога.
                lang = stack.enter_context(tempfile.TemporaryDirectory(dir=child["TMPDIR"]))
                for name in ("helper.sh", "build.en.env"):
                    shutil.copyfile(ROOT / "system/lang" / name, Path(lang) / name)
                child["ROUTERFW_TEST_LANG"] = lang
        return subprocess.run([bash_executable(), "-s"], env=child, **kwargs)


ROOT = Path(__file__).resolve().parents[1]
SRC = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8")
SH = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
BAT = (ROOT / "_Builder.bat").read_text(encoding="utf-8")

START = "# 3. КОНФИГУРАЦИЯ (.config)"
END = "# 5. СБОРКА"


RUNNERS = ("sb", "sh", "bat") if os.name == "nt" else ("sb", "sh")


@lru_cache(maxsize=None)
def config_block(runner):
    """Exercise the actual generated shell, including BAT escaping and SH expansion."""
    if runner == "sb":
        return SRC.split(START, 1)[1].split(END, 1)[0]
    return generated_block(runner, "# --- 3. Prepare Configuration ---", "# --- 4. Menuconfig ---")


@lru_cache(maxsize=None)
def generated_block(runner, start, end):
    if runner == "sh":
        section = SH[SH.index(start):SH.index(end)]
        return run_bash_fixture("cat <<EOF\n" + section + "\nEOF\n", cwd=ROOT, timeout=15,
                                check=True, encoding='utf-8', capture_output=True).stdout
    if runner != "bat" or os.name != "nt":
        raise ValueError(f"Unknown or unavailable runner: {runner}")
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as work:
        section = BAT[BAT.index("echo " + start):BAT.index("echo " + end)]
        script = '@echo off\nsetlocal EnableDelayedExpansion\nset "RUNNER_SCRIPT=run.sh"\n' + section
        (Path(work) / "generate.bat").write_bytes(script.replace("\n", "\r\n").encode("utf-8"))
        subprocess.run(["cmd.exe", "/d", "/c", "generate.bat"], cwd=work, timeout=15,
                       check=True, capture_output=True)
        return (Path(work) / "run.sh").read_text(encoding="utf-8")


class SourceCacheContract(unittest.TestCase):
    def _run_config(self, manual=False, reject=False, overrides=False, legacy=False, *,
                    extra_config=None, runner="sb", missing=None):
        # Build all test fixtures in Bash's own filesystem, not in Python's
        # Windows TEMP. When invoked by Windows Python, "bash" may be WSL Bash;
        # Windows filesystem paths and PATH separators are not interchangeable.
        from types import SimpleNamespace
        block = config_block(runner)
        profile_helpers = "\n".join(
            SRC[SRC.index(f"{name}() {{"):SRC.index("\n}\n", SRC.index(f"{name}() {{")) + 2]
            for name in ("source_now_ms", "source_record_phase"))
        repro_helpers = SRC.split("# BEGIN SOURCE REPRODUCIBILITY HELPERS\n", 1)[1].split(
            "# END SOURCE REPRODUCIBILITY HELPERS", 1)[0]
        block = block.replace('/output/manual_config', 'out/manual_config')
        extra = ('# CONFIG_CCACHE is not set\nCONFIG_CCACHE_DIR=""\n'
                 '# CONFIG_DEVEL is not set') if overrides else ''
        if extra_config is not None:
            extra = extra_config
        import shlex
        variables = "\n".join([
            'SRC_TARGET=qualcommax', 'SRC_SUBTARGET=ipq807x',
            'TARGET_PROFILE=example', 'SRC_PACKAGES="pkg1 -pkg2"',
            'SRC_EXTRA_CONFIG=' + shlex.quote(extra),
            "ROOTFS_SIZE=''", "KERNEL_SIZE=''",
        ])
        fixture = """set -e
source "${ROUTERFW_TEST_LANG:-system/lang}"/helper.sh
hui_init EN build
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir -p out dl
make() {
    [ "$1" = defconfig ] || return 12
    if [ "${OLD_KCONFIG:-0}" = 1 ]; then sed -i '/^CONFIG_CCACHE_DIR=/d' .config; fi
    if [ "${REJECT_CCACHE:-0}" = 1 ] || ! grep -qx CONFIG_DEVEL=y .config; then
        sed -i -e '/^CONFIG_CCACHE=/d' -e '/^CONFIG_CCACHE_DIR=/d' .config
        printf '%s\n' '# CONFIG_CCACHE is not set' >> .config
    fi
    if [ -n "$DROP_OPTION" ]; then sed -i "/^CONFIG_$DROP_OPTION=/d" .config; fi
}
"""
        fixture += f"DROP_OPTION={missing or ''}\n"
        if reject:
            fixture += "REJECT_CCACHE=1\n"
        if legacy:
            fixture += r"""
OLD_KCONFIG=1
mkdir -p config include
printf '%s\n' 'config CCACHE' > config/Config-devel.in
printf '%s\n' '  $(if $(CONFIG_CCACHE),$(1) : export CCACHE_DIR:=$(STAGING_DIR)/ccache)' > include/package.mk
printf '%s\n' '  $(if $(CONFIG_CCACHE),$(1) : export CCACHE_DIR:=$(STAGING_DIR_HOST)/ccache)' > include/host-build.mk
"""
            if missing == 'CCACHE_DIR':
                # New Kconfig with legacy-looking export lines must remain strict.
                fixture += "echo 'config CCACHE_DIR' >> config/Config-devel.in\n"
        if manual:
            fixture += """printf '%s\n' '# CONFIG_CCACHE is not set' 'CONFIG_CCACHE_DIR=""' \
    '# CONFIG_DEVEL is not set' 'CONFIG_PACKAGE_abc=y' > out/manual_config
"""
        # Run the actual extracted SB config code in a subshell: the wrapper
        # can still inspect .config even when Source Builder deliberately exits.
        script = (fixture + variables + "\nSOURCE_PHASE_ROWS=()\n" + profile_helpers + "\n" + repro_helpers
                  + "\nSOURCE_PREP_START_MS=$(source_now_ms)\nset +e\n( set -e\n" + block
                  + "\n)\nrc=$?\nset -e\nprintf '__ROUTERFW_RC__=%s\\n' \"$rc\"\n"
                  + "if [ -f .config ]; then cat .config; fi\n")
        p = run_bash_fixture(script, cwd=ROOT, capture_output=True, text=True, timeout=20)
        marker = re.search(r"(?m)^__ROUTERFW_RC__=([0-9]+)\r?$", p.stdout)
        self.assertIsNotNone(marker, repr(p.stdout[-1500:]) + repr(p.stderr[-1500:]))
        before = p.stdout[:marker.start()]
        config = p.stdout[marker.end():].lstrip("\r\n")
        return SimpleNamespace(returncode=int(marker.group(1)), stderr=p.stderr, stdout=before), config

    def test_extra_config_preserves_default_device_and_handles_empty_last_line(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                extra = ("\n# CONFIG_TARGET_qualcommax_ipq807x_DEVICE_other is not set\n"
                         "CONFIG_TARGET_qualcommax_ipq807x_DEVICE_disabled=n\n"
                         "CONFIG_TARGET_ROOTFS_PARTSIZE=256\n")
                p, config = self._run_config(runner=runner, extra_config=extra)
                self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
                self.assertIn("CONFIG_TARGET_qualcommax_ipq807x_DEVICE_example=y\n", config)
                self.assertIn("CONFIG_TARGET_ROOTFS_PARTSIZE=256\n", config)
                self.assertIn("# CONFIG_TARGET_qualcommax_ipq807x_DEVICE_other is not set\n", config)

    def test_extra_config_explicit_devices_override_default(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                extra = ("CONFIG_TARGET_qualcommax_ipq807x_DEVICE_other-v1=y\n"
                         "CONFIG_TARGET_qualcommax_ipq807x_DEVICE_other-v2=y")
                for supplied in (extra, extra.replace("\n", r"\n")):
                    p, config = self._run_config(runner=runner, extra_config=supplied)
                    self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
                    self.assertNotIn("CONFIG_TARGET_qualcommax_ipq807x_DEVICE_example=y", config)
                    self.assertIn(extra, config)

    def test_generated_profile_enables_persistent_cache(self):
        p, config = self._run_config(overrides=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertIn('CONFIG_TARGET_qualcommax=y', config)
        self.assertIn('CONFIG_CCACHE=y\n', config)
        self.assertIn('CONFIG_DEVEL=y\n', config)
        self.assertIn('CONFIG_CCACHE_DIR="/ccache"\n', config)
        self.assertNotIn('# CONFIG_CCACHE is not set', config)
        self.assertEqual(config.count('CONFIG_CCACHE=y'), 1)

    def test_manual_config_does_not_disable_cache(self):
        p, config = self._run_config(manual=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertIn('CONFIG_PACKAGE_abc=y', config)
        self.assertIn('CONFIG_CCACHE=y', config)
        self.assertIn('CONFIG_CCACHE_DIR="/ccache"', config)

    def test_defconfig_rejection_aborts_before_compilation(self):
        p, config = self._run_config(reject=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('[CONFIG ERROR]', p.stderr)
        self.assertNotIn('CONFIG_CCACHE=y', config)

    def test_legacy_config_without_ccache_dir_is_not_rejected(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                p, config = self._run_config(legacy=True, overrides=True, runner=runner)
                self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
                self.assertIn('CONFIG_DEVEL=y', config)
                self.assertIn('CONFIG_CCACHE=y', config)
                self.assertNotIn('CONFIG_CCACHE_DIR=', config)

    def test_missing_mandatory_cache_settings_fail_in_all_runners(self):
        for runner in RUNNERS:
            for option in ("CCACHE_DIR", "DEVEL", "CCACHE"):
                with self.subTest(runner=runner, missing=option):
                    p, config = self._run_config(runner=runner, legacy=True, missing=option)
                    self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                    self.assertIn('[CONFIG ERROR]', p.stderr)
                    if option == "DEVEL":
                        self.assertIn("CONFIG_CCACHE=y", config)

    def test_menuconfig_locks_same_workdir(self):
        compose = (ROOT / 'system/docker-compose-src.yaml').read_text(encoding="utf-8")
        self.assertEqual(compose.count("src-workdir:/home/build/openwrt"), 2)
        self.assertEqual(compose.count(":/src_workdir.py"), 2)
        for selector, text in zip(RUNNERS[1:], (SH, BAT)):
            self.assertIn("/bin/bash /src_builder.sh --menuconfig", text)
            self.assertNotIn("rm -rf .git", text)
            self.assertNotIn("flock -n 9", generated_block(selector, "# BEGIN MENUCONFIG WORKDIR", "# END MENUCONFIG WORKDIR"))
            runner = next(line for line in text.splitlines() if "/src_workdir.py menu" in line)
            self.assertIn("/input_packages", runner)
            self.assertLess(text.index(runner), text.index("# --- 3. Prepare Configuration ---"))
        self.assertLess(SRC.index("source_lock_workdir /home/build/openwrt"),
                        SRC.index("source_fix_permissions /ccache"))
        bootstrap = SRC.split("# BEGIN SOURCE ROOT WORKDIR", 1)[1].split("# END SOURCE ROOT WORKDIR", 1)[0]
        self.assertEqual(SRC.count("flock -n 9"), 1)
        fixture = r"""set -e
hui() { printf '%s' "$1"; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir dl ccache
printf reserved > dl/package
stat() { printf '%s\n' build:build; }
find() { printf '%s\n' "$1" >> "$work/chown.calls"; }
""" + bootstrap + r"""
check_workdir() (
    source_lock_workdir "$work" || exit 1
    source_fix_permissions "$work/ccache"
)
if command -v flock > /dev/null; then
    exec 8<.
    flock -n 8
    if check_workdir >log 2>&1; then exit 10; fi
    exec 8<&-
else
    flock() { return 1; }
    if check_workdir >log 2>&1; then exit 11; fi
    flock() { [[ "$*" == '-n 9' ]]; }
fi
grep -Fq '[SOURCE ERROR]' log
[[ ! -e chown.calls ]]
mkdir .git
check_workdir
grep -Fxq . chown.calls
rm chown.calls
touch .git/HEAD
check_workdir
[[ ! -e chown.calls && $(cat dl/package) == reserved ]]
"""
        completed = run_bash_fixture(fixture, cwd=ROOT, timeout=15, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)

    def test_source_and_two_interactive_runners_match(self):
        for symbol in ('CONFIG_DEVEL=y', 'CONFIG_CCACHE=y', 'CONFIG_CCACHE_DIR="/ccache"'):
            for name, value in [('SB', SRC), ('SH', SH), ('BAT', BAT)]:
                with self.subTest(symbol=symbol, component=name):
                    self.assertIn(symbol, value)
        self.assertIn('hui Sb_CcacheRejected', SRC)
        english = (ROOT / 'system/lang/build.en.env').read_text(encoding='utf-8-sig')
        self.assertIn('Sb_CcacheRejected=OpenWrt rejected persistent CCache settings', english)
        self.assertIn('$q_L_MC_CCACHE_FAILED', SH)
        self.assertIn('!L_MC_CCACHE_FAILED!', BAT)
        self.assertIn('L_MC_CCACHE_FAILED=OpenWrt rejected the persistent CCache settings', (ROOT / 'system/lang/en.env').read_text(encoding='utf-8'))
        # Both Menuconfig runners must restore exact prior .config on all exits.
        for s in (SH, BAT):
            self.assertIn('ORIGINAL_CONFIG_TMP', s)
            self.assertIn('HAD_ORIGINAL_CONFIG', s)
            self.assertIn('trap restore_menuconfig_config EXIT', s)
            self.assertIn('cp -p', s)

    def test_build_profile_is_shared_by_bat_sh_and_reports_cache_delta(self):
        compose = (ROOT / "system/docker-compose-src.yaml").read_text(encoding="utf-8")
        self.assertEqual(compose.count("ROUTERFW_SRC_PROFILE=${ROUTERFW_SRC_PROFILE:-0}"), 2)
        self.assertIn("--debug=b", SRC)
        self.assertIn("[CACHE DELTA]", SRC)
        self.assertIn('if [[ -n "$CACHE_BEFORE_DOWNLOAD" && -n "$CACHE_AFTER_DOWNLOAD" ]]', SRC)
        self.assertIn("hui Sb_CacheTotal", SRC)
        english = (ROOT / "system/lang/build.en.env").read_text(encoding="utf-8-sig")
        self.assertIn("pre-download baseline unavailable; compile delta starts after download", english)
        self.assertIn("source_print_slowest_phases", SRC)

        helpers = SRC.split("# BEGIN SOURCE BUILD PROFILE HELPERS", 1)[1].split(
            "# END SOURCE BUILD PROFILE HELPERS", 1)[0]
        script = ('source "${ROUTERFW_TEST_LANG:-system/lang}"/helper.sh\nhui_init EN build\nSOURCE_PHASE_ROWS=()\n' + helpers +
                  '\nsource_cache_report_delta "10 2 8 1" "20 12 8 2" test\n'
                  "source_record_phase 10 quick\nsource_record_phase 25 slow\nsource_print_slowest_phases\n")
        result = run_bash_fixture(script, cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("cacheable +10, hits +10, misses +0, uncacheable +1, hit rate 100.00%", result.stdout)
        self.assertLess(result.stdout.index("[TOP] 25 ms | slow"), result.stdout.index("[TOP] 10 ms | quick"))

    def test_profile_mode_measures_make_target_phases_without_changing_goals(self):
        function = SRC.split("source_make_capture_hash_errors() {", 1)[1].split("\n}", 1)[0]
        script = """set -e
source_record_phase() { printf '[TIME] %s ms | %s\\n' "$1" "$2"; }
make() {
    printf "Must remake target 'target/linux/compile'.\\n"
    sleep 0.02
    printf "Successfully remade target file 'target/linux/compile'.\\n"
    printf "No need to remake target 'target/linux/install'.\\n"
    printf "Must remake target 'target/imagebuilder/install'.\\n"
    sleep 0.02
    printf "Successfully remade target file 'target/imagebuilder/install'.\\n"
}
ROUTERFW_SRC_PROFILE=1
""" + "source_make_capture_hash_errors() {" + function + "\n}\n" + "\n".join([
            'bad=$(mktemp)',
            'source_make_capture_hash_errors "$bad" -j2',
            'rm -f -- "$bad"',
        ])
        result = run_bash_fixture(script, cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"\[TIME\] [1-9][0-9]* ms \| target/linux compile")
        self.assertIn("[TIME] 0 ms | target/linux install", result.stdout)
        self.assertRegex(result.stdout, r"\[TIME\] [1-9][0-9]* ms \| target/imagebuilder install")

    def test_menuconfig_transaction_restores_prior_state(self):
        section = SH.split('# Menuconfig is a transaction:', 1)[1].split('# --- 1. Load Environment ---', 1)[0]
        section = '# Menuconfig is a transaction:' + section.replace('\\$', '$')
        for initial in (True, False):
            for abort in (True, False):
                with self.subTest(initial=initial, abort=abort):
                    # The isolated Bash transaction is portable to Linux, WSL,
                    # and a Windows Python caller (no Win32 /tmp assumptions).
                    fixture = """set -e
source "${ROUTERFW_TEST_LANG:-system/lang}"/helper.sh
hui_init EN build
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
"""
                    if initial:
                        fixture += "printf 'CONFIG_OLD=y\\r\\n' > .config\n"
                    # EXIT trap runs when the subshell finishes, whether its
                    # operations succeed or fail.
                    action = 'false' if abort else 'printf changed > .config'
                    script = (fixture + '( set -e\n' + section + '\n' + action
                              + '\n) || :\n')
                    if initial:
                        script += "test -f .config && test \"$(od -An -tx1 .config | tr -d ' \\n')\" = 434f4e4649475f4f4c443d790d0a\n"
                    else:
                        script += 'test ! -e .config\n'
                    result = run_bash_fixture(script,
                                              capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_windows_cli_workers_do_not_inherit_stdin(self):
        tester = (ROOT / "scripts/tester.bat").read_text(encoding="utf-8")
        # Both normal and forced-status asynchronous workers have redirected stdin.
        self.assertEqual(tester.count('^<nul ^> "!OUT_FILE!"'), 2)

    def test_batch_config_echo_has_escaped_shell_redirections(self):
        self.assertIn('^>^> .config >> "%RUNNER_SCRIPT%"', BAT)
        self.assertIn("echo printf '%%s\\n'", BAT)
        self.assertIn('^^CONFIG_CCACHE=/d', BAT)
        self.assertIn('^&^& grep -qx', BAT)
        # A malformed interactive CLI choice must fail, never loop into the main menu.
        self.assertIn('if not defined e_choice if defined CLI_CMD exit /b 1', BAT)
        self.assertRegex(BAT, r'(?m)^:INVALID\n[^\n]*\nif defined CLI_CMD exit /b 1$')


if __name__ == '__main__':
    unittest.main()
