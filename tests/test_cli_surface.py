#!/usr/bin/env python3
# file: tests/test_cli_surface.py
"""SH/BAT CLI contract regression without Docker/Podman or firmware compilation."""

from concurrent.futures import ThreadPoolExecutor
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from bash_runner import bash_executable, bash_environment
import temp_support

REPO = Path(__file__).resolve().parents[1]
PLATFORMS = ("sh", "bat") if os.name == "nt" else ("sh",)
CLI_FIXTURE = None


def invoke(name, *args, input_text=None, cwd=None, runtime=None):
    cwd = cwd or CLI_FIXTURE or REPO
    env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1", TERM="dumb")
    if runtime is not None:
        env["ROUTERFW_RUNTIME"] = runtime
    if name == "sh":
        # Execute the checked interpreter, not an unrelated bash on PATH.
        # The -c wrapper keeps argument quoting intact across Win32/MSYS/WSL.
        cmd = [bash_executable(), "-c", 'exec "$BASH" ./_Builder.sh "$@"',
               "routerfw-cli-test", "--lang=EN", *args]
        env = bash_environment(env)
    elif name == "bat":
        cmd = ["cmd.exe", "/d", "/c", "call", "_Builder.bat", "--lang=EN", *args]
    else:
        raise ValueError(name)
    # Windows text=True converts LF to CRLF before writing to stdin. WSL Bash
    # then sees a literal trailing CR, so entering "0" becomes "0\r" and fails
    # the cancellation check. Feed protocol-native bytes without translation.
    payload = None
    if input_text is not None:
        payload = input_text.encode("utf-8")
        if name == "bat":
            payload = payload.replace(b"\n", b"\r\n")
    p = subprocess.run(cmd, input=payload, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=30, env=env, cwd=cwd)
    from types import SimpleNamespace
    return SimpleNamespace(returncode=p.returncode,
                           stdout=p.stdout.decode("utf-8", "replace"))


def seed_permissions(root, profile):
    # У прогретого профиля этот пользовательский файл уже есть; BAT не должен
    # запускать PowerShell заново для каждого постороннего профиля из списка.
    path = root / "custom_files" / profile / "etc/uci-defaults/99-permissions.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"#!/bin/sh\n# local override\nexit 0\n")


def invoke_cases(cases, *, cwd=None, prepare=None):
    # Даже help создаёт служебные файлы. Каждой команде даём личную копию,
    # чтобы параллельный запуск не менял ни исходную фикстуру, ни её соседей.
    def run(case):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(cwd or CLI_FIXTURE, root, dirs_exist_ok=True)
            if prepare is not None:
                prepare(root, case)
            return invoke(case[0], *case[1], input_text=case[2], cwd=root)

    bash_executable()
    try:
        workers_count = max(1, min(4, int(os.environ.get("ROUTERFW_TEST_JOBS", "4"))))
    except ValueError:
        workers_count = 1
    with ThreadPoolExecutor(max_workers=workers_count) as workers:
        # Длинные BAT-команды пускаем первыми, затем короткие SH. Дожидаемся
        # всех результатов и проверяем их в исходном порядке теста.
        queue = sorted(range(len(cases)), key=lambda i: cases[i][0] != "bat")
        tasks = {i: workers.submit(run, cases[i]) for i in queue}
        return [(*case, tasks[i].result()) for i, case in enumerate(cases)]


class CliSurfaceParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global CLI_FIXTURE
        cls.fixture = tempfile.TemporaryDirectory(prefix="routerfw-cli-fixture-")
        CLI_FIXTURE = Path(cls.fixture.name)
        (CLI_FIXTURE / "system" / "lang").mkdir(parents=True)
        (CLI_FIXTURE / "profiles").mkdir()
        for name in ("_Builder.sh", "_Builder.bat"):
            shutil.copy2(REPO / name, CLI_FIXTURE / name)
        for name in ("en.env", "ru.env"):
            shutil.copy2(REPO / "system" / "lang" / name, CLI_FIXTURE / "system" / "lang" / name)
        shutil.copy2(REPO / "system" / "version.env", CLI_FIXTURE / "system" / "version.env")
        (CLI_FIXTURE / "profiles" / "fixture.conf").write_text(
            'PROFILE_NAME="fixture"\nTARGET_PROFILE="fixture"\nSRC_ARCH="test"\n',
            encoding="utf-8",
        )
        for directory in (
            "custom_files", "custom_packages", "src_packages", "custom_patches",
            "firmware_output/imagebuilder", "firmware_output/sourcebuilder",
        ):
            (CLI_FIXTURE / directory).mkdir(parents=True)
        seed_permissions(CLI_FIXTURE, "fixture")

    @unittest.skipUnless(os.name == "nt", "CMD absolute entrypoint")
    def test_batch_absolute_launcher_uses_only_its_own_worktree(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            own = scratch / "own install"
            other = scratch / "other install"
            shutil.copytree(CLI_FIXTURE, own)
            (other / ".routerfw-update").mkdir(parents=True)
            (other / ".routerfw-update/pending.json").write_text("{}")
            (other / "system").mkdir()
            (other / "system/version.env").write_bytes(b"ROUTERFW_VERSION=9.91\n")
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1")
            cmd = ["cmd.exe", "/d", "/c", "call", str(own / "_Builder.bat"), "--lang=EN", "help"]
            wanted = subprocess.run(cmd, cwd=own, env=env, capture_output=True, timeout=15)
            actual = subprocess.run(cmd, cwd=other, env=env, capture_output=True, timeout=15)
            self.assertEqual((wanted.returncode, actual.returncode), (0, 0), actual)
            self.assertEqual(wanted.stdout, actual.stdout)
            self.assertEqual((other / "system/version.env").read_bytes(), b"ROUTERFW_VERSION=9.91\n")
            (own / ".routerfw-update").mkdir()
            (own / ".routerfw-update/pending.json").write_text("{}")
            blocked = subprocess.run(cmd, cwd=other, env=env, capture_output=True, timeout=15)
            self.assertEqual(blocked.returncode, 4, blocked)
            self.assertIn(b"[UPDATE_PENDING]", blocked.stderr)

    @classmethod
    def tearDownClass(cls):
        global CLI_FIXTURE
        cls.fixture.cleanup()
        CLI_FIXTURE = None

    def test_shell_profile_scan_preserves_conflicting_paths(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-cli-conflict-") as directory:
            root = Path(directory) / "fixture"
            shutil.copytree(CLI_FIXTURE, root, ignore=shutil.ignore_patterns(
                "custom_files", "custom_packages", "firmware_output", "src_packages",
                "custom_patches",
            ))
            profile = root / "profiles" / "fixture.conf"
            with profile.open("a", encoding="utf-8") as file:
                file.write('IMAGEBUILDER_URL="https://example.invalid/imagebuilder.tar.zst"\n')
            overlay = root / "custom_files" / "fixture" / "etc"
            package = root / "custom_packages" / "fixture"
            for marker in (overlay, package):
                marker.parent.mkdir(parents=True)
                marker.write_bytes(b"keep this")
            for command in ("help", "state"):
                with self.subTest(command=command):
                    p = invoke("sh", command, cwd=root)
                    self.assertEqual(p.returncode, 0, p.stdout[-1500:])
                    self.assertEqual(overlay.read_bytes(), b"keep this")
                    self.assertEqual(package.read_bytes(), b"keep this")
            p = invoke("sh", "build", "fixture", cwd=root)
            self.assertNotEqual(p.returncode, 0, p.stdout[-1500:])
            self.assertIn("Could not create the directory:", p.stdout)
            self.assertEqual(overlay.read_bytes(), b"keep this")
            self.assertEqual(package.read_bytes(), b"keep this")

    def _check_shell_build_paths(self, mode, needed, unrelated):
        for blocked in (False, True):
            with self.subTest(mode=mode, blocked=blocked), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
                profile = root / "profiles" / "fixture.conf"
                with profile.open("a", encoding="utf-8") as file:
                    file.write('IMAGEBUILDER_URL="https://example.invalid/imagebuilder.tar.zst"\n'
                               'SRC_BRANCH="main"\n')
                sentinel = b"keep original bytes"
                paths = (*unrelated, needed[0]) if blocked else unrelated
                for path in paths:
                    (root / path).write_bytes(sentinel)

                # Идём через настоящий SH-вход. Заглушка заменяет только фазу сборки,
                # поэтому код 23 показывает, что проверка каталогов уже пройдена.
                with patch.dict(os.environ, ROUTERFW_TEST_BUILD_STATUS="23"):
                    p = invoke("sh", mode, "build", "fixture", cwd=root)
                self.assertEqual(p.returncode, 1 if blocked else 23, p.stdout[-1500:])
                self.assertEqual("Forcing build status: 23" in p.stdout, not blocked, p.stdout[-1500:])
                for path in paths:
                    self.assertEqual((root / path).read_bytes(), sentinel)
                    if path != needed[0]:
                        self.assertNotIn(path, p.stdout)
                if blocked:
                    self.assertIn(f"Could not create the directory: {needed[0]}", p.stdout)
                else:
                    for path in needed:
                        self.assertTrue((root / path).is_dir(), path)

    def test_image_build_ignores_source_paths(self):
        self._check_shell_build_paths(
            "ib", ("custom_packages/fixture", "firmware_output/imagebuilder/fixture"),
            ("src_packages/fixture", "custom_patches/fixture", "firmware_output/sourcebuilder/fixture"),
        )

    def test_source_build_ignores_image_paths(self):
        self._check_shell_build_paths(
            "src", ("src_packages/fixture", "custom_patches/fixture", "firmware_output/sourcebuilder/fixture"),
            ("custom_packages/fixture", "firmware_output/imagebuilder/fixture"),
        )

    def test_runtime_accepts_mixed_case_and_rejects_unknown(self):
        options = {
            ("--runtime=DoCkEr", "help"): True,
            ("--runtime", "PODMAN", "help"): True,
            ("-r", "AuTo", "help"): True,
            ("--runtime=invalid", "help"): False,
        }
        cases = [(platform, args, None) for platform in PLATFORMS for args in options]
        for platform, args, _, p in invoke_cases(cases):
            with self.subTest(platform=platform, args=args):
                self.assertEqual(p.returncode == 0, options[args], p.stdout[-1200:])

    @unittest.skipUnless(os.name == "nt", "native BAT profile migration")
    def test_batch_legacy_keys_preserve_references_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
            perms = root / "custom_files/fixture/etc/uci-defaults/99-permissions.sh"
            perms.unlink()  # Холодный старт при миграции: ещё нет скрипта прав.
            profile = root / "profiles" / "fixture.conf"
            with profile.open("a", encoding="utf-8") as conf:
                conf.write('PKGS="luci"\n# PKGS="optional"\n# EXTRA_IMAGE_NAME="reserved"\n'
                           'COMMON_LIST="$PKGS extra"\n')
            p = invoke("bat", "help", cwd=root)
            self.assertEqual(p.returncode, 0, p.stdout[-1000:])
            self.assertTrue(perms.read_bytes().startswith(b"#!/bin/sh"))
            text = profile.read_text(encoding="utf-8")
            self.assertIn('\n# IMAGE_PKGS="optional"\n# IMAGE_EXTRA_NAME="reserved"\n', text)
            self.assertIn('COMMON_LIST="$IMAGE_PKGS extra"', text)
            parsed = subprocess.run([bash_executable(), "-n", "profiles/fixture.conf"], cwd=root,
                                    capture_output=True, timeout=10, env=bash_environment())
            self.assertEqual(parsed.returncode, 0, parsed.stderr)

    def test_help_lists_all_aliases_and_actual_contract(self):
        cases = [(platform, ("help",), None) for platform in PLATFORMS]
        for platform, _, _, p in invoke_cases(cases):
            self.assertEqual(p.returncode, 0, p.stdout[-1200:])
            for expected in ["build_all", "[id/All]", "[1-6/1-3]", "edit, e",
                             "parallel", "sequential", "SOURCE unsupported", "source menuconfig 1"]:
                with self.subTest(platform=platform, expected=expected):
                    self.assertIn(expected, p.stdout)
            self.assertNotIn("source build-all", p.stdout)
            self.assertRegex(p.stdout, r"(?m)^[^\n]*clean, c\s+\[1-6/1-3\] \[id/A\]")
            self.assertRegex(p.stdout, r"(?m)^[^\n]*check-clear\s+\[id/All\]")

    def test_batch_soft_clean_needs_makefile_and_propagates_make_failure(self):
        bat = (REPO / "_Builder.bat").read_text(encoding="utf-8-sig")
        block = bat.split("\n:EXEC_SRC_SOFT\n", 1)[1].split("\n:EXEC_SRC_WORK\n", 1)[0]
        command = block.split(" /bin/bash -c ", 1)[1].splitlines()[0]
        # Подменяем только cwd и make, выполняем тот же фрагмент Bash в пустой фикстуре.
        (script,) = shlex.split(command)
        self.assertIn('-e "ROUTERFW_CLEAN_MISSING=!L_CLEAN_MAKEFILE_MISSING!"', block)
        env = bash_environment(dict(os.environ, ROUTERFW_CLEAN_MISSING="missing Makefile"))
        self.assertTrue(script.startswith("cd /home/build/openwrt && "))
        script = 'make() { return 23; }\n' + script.replace("cd /home/build/openwrt", "cd .", 1)
        with tempfile.TemporaryDirectory() as work:
            for has_makefile, expected in ((False, 1), (True, 23)):
                if has_makefile:
                    (Path(work) / "Makefile").touch()
                p = subprocess.run([bash_executable(), "-c", script], cwd=work, timeout=10,
                                   capture_output=True, env=env)
                self.assertEqual(p.returncode, expected, p.stderr)
                if not has_makefile:
                    self.assertIn(b"missing Makefile", p.stderr)

    def test_edit_without_id_selects_or_cancels(self):
        cases = [(platform, ("edit",), choice)
                 for platform in PLATFORMS for choice in ("0\n", "invalid\n")]
        # Отдельно проверяем EOF у BAT: это не то же самое, что edit "   ".
        if "bat" in PLATFORMS:
            cases.append(("bat", ("edit",), ""))
        for platform, _, choice, p in invoke_cases(cases):
            with self.subTest(platform=platform, choice=choice.strip() or "EOF"):
                self.assertEqual(p.returncode == 0, choice == "0\n", p.stdout[-1200:])
                if not choice:
                    self.assertEqual(p.returncode, 1, p.stdout[-1200:])
                    self.assertIn("PROFILE EDITOR", p.stdout)

    def test_sh_edit_propagates_editor_exit_code_for_id_and_picker(self):
        for status in (0, 23):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
                editor = root / "fixture-editor"
                editor.write_bytes(f"#!/bin/bash\nexit {status}\n".encode())
                editor.chmod(0o755)
                # A relative path works in both native Bash and Git Bash on Windows.
                with patch.dict(os.environ, {"EDITOR": "./fixture-editor"}):
                    for args, selection in ((("edit", "fixture"), None), (("edit",), "1\n")):
                        result = invoke("sh", *args, cwd=root, input_text=selection)
                        self.assertEqual(result.returncode, status, result.stdout)

    def test_bulk_build_rejects_reuse_of_an_acceptance_project(self):
        cases = [(platform, ("build-all",), None) for platform in PLATFORMS]
        with patch.dict(os.environ, {"ROUTERFW_ACCEPTANCE_PROJECT": "routerfw-accept-012345abcdef-r01"}):
            for platform, _, _, p in invoke_cases(cases):
                with self.subTest(platform=platform):
                    self.assertEqual(p.returncode, 1, p.stdout)
                    self.assertIn("An acceptance project cannot be reused", p.stdout)

    def test_helpers_propagate_real_failure_codes(self):
        helpers = {("wizard",): "create_profile", ("src", "import", "fixture"): "import_ipk"}

        def write_helper(root, case):
            frontend, args, _ = case
            helper = root / "system" / f"{helpers[args]}.{'ps1' if frontend == 'bat' else 'sh'}"
            helper.write_text(
                'Write-Host "fixture stopped"; exit 23\n' if frontend == "bat"
                else "printf 'fixture stopped\\n'; exit 23\n",
                encoding="utf-8",
            )

        cases = [(frontend, args, "") for frontend in PLATFORMS for args in helpers]
        for frontend, args, _, p in invoke_cases(cases, prepare=write_helper):
            with self.subTest(frontend=frontend, helper=helpers[args]):
                self.assertIn("fixture stopped", p.stdout)
                self.assertEqual(p.returncode, 23, p.stdout[-1500:])

    def test_build_all_alias_dispatched_and_source_refused(self):
        cases = [(platform, ("src", alias), None)
                 for platform in PLATFORMS for alias in ("build-all", "build_all")]
        for platform, (_, alias), _, p in invoke_cases(cases):
            with self.subTest(platform=platform, alias=alias):
                self.assertNotEqual(p.returncode, 0, p.stdout[-1500:])
                # This must be the source-build restriction, not "profile not found".
                self.assertNotIn("Profile not found", p.stdout)
                self.assertNotIn("Specify profile", p.stdout)

    def test_build_all_rejects_empty_queue(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
            (root / "profiles" / "fixture.conf").unlink()
            cases = [(platform, ("build-all",), None) for platform in PLATFORMS]
            for platform, _, _, p in invoke_cases(cases, cwd=root):
                with self.subTest(platform=platform):
                    self.assertNotEqual(p.returncode, 0, p.stdout[-1200:])
                    self.assertIn("Build Profiles", p.stdout)
                    self.assertNotIn("All builds are complete", p.stdout)

    def test_decimal_profile_index_uses_same_target_on_both_launchers(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, ROUTERFW_TEST_BUILD_STATUS="23"):
            root = Path(d)
            shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
            (root / "profiles" / "fixture.conf").unlink()
            for n in range(1, 11):
                # Обе спорные цели (010 как 10 или как 8) оставляем без
                # автозаполнения. Остальные восемь нужны только для нумерации.
                config = 'PROFILE_NAME="test"\nTARGET_PROFILE="test"\nIMAGEBUILDER_URL="fixture"\n'
                if n not in (8, 10):
                    seed_permissions(root, f"r{n:02}")
                    config += 'SRC_ARCH="test"\n'
                (root / "profiles" / f"r{n:02}.conf").write_text(config, encoding="utf-8")
            cases = [(platform, ("build", "010"), None) for platform in PLATFORMS]
            for platform, _, _, p in invoke_cases(cases, cwd=root):
                with self.subTest(platform=platform):
                    self.assertEqual(p.returncode, 23, p.stdout[-1200:])
                    self.assertIn("r10", p.stdout)
                    self.assertNotIn("r08", p.stdout)

    def test_source_single_only_cleanup_rejected_before_unlock(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
            path = root / "_Builder.sh"
            source = path.read_text(encoding="utf-8")
            # Ловим обращение к движку до проверки цели, не трогая реальный runtime.
            for name in ("run_container", "run_compose", "release_locks"):
                marker = "\n" + name + "() {\n"
                self.assertEqual(source.count(marker), 1)
                source = source.replace(marker, marker + '    echo UNEXPECTED_RUNTIME >&2; return 73\n')
            path.write_bytes(source.encode("utf-8"))
            cases = [("sh", ("src", "clean", k, "A"), None) for k in ("1", "5")]
            for _, args, _, p in invoke_cases(cases, cwd=root):
                with self.subTest(kind=args[2]):
                    self.assertNotEqual(p.returncode, 0, p.stdout[-1200:])
                    self.assertIn("not available for all profiles", p.stdout)
                    self.assertNotIn("UNEXPECTED_RUNTIME", p.stdout)

    def test_checksum_all_and_global_clear_fail_without_unpacker(self):
        # Профили уже готовы, но распаковщиков в тестовой копии нет.
        # Нужен именно отказ из-за их отсутствия, а не произвольное падение.
        cases = [(platform, (command,), None)
                 for platform in PLATFORMS for command in ("check-all", "check-clear")]
        for platform, args, _, p in invoke_cases(cases):
            with self.subTest(platform=platform, command=args[0]):
                self.assertNotEqual(p.returncode, 0, p.stdout[-1500:])
                self.assertIn("Unpacker (_unpacker.sh/_unpacker.bat) not found.", p.stdout)

    def test_source_tools_bind_only_the_selected_profile(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(CLI_FIXTURE, root, dirs_exist_ok=True)
            profile = root / "profiles" / "fixture.conf"
            with profile.open("a", encoding="utf-8") as conf:
                conf.write('SRC_BRANCH="v25.12.0"\n')
            for platform in PLATFORMS:
                path = root / ("_Builder." + platform)
                source = path.read_text(encoding="utf-8")
                # Перехватываем Compose и блокируем любые реальные действия над контейнерами.
                if platform == "sh":
                    for fn in ("run_container", "run_compose", "run_compose_interactive", "release_locks"):
                        marker = "\n" + fn + "() {\n"
                        self.assertEqual(source.count(marker), 1)
                        code = "return 75" if fn == "run_container" else "return 0"
                        if fn.startswith("run_compose"):
                            code = ('echo "BIND $SELECTED_CONF $HOST_FILES_DIR $HOST_PKGS_DIR '
                                    '$HOST_PATCHES_DIR $HOST_OUTPUT_DIR"; return 0')
                        source = source.replace(marker, marker + code + "\n")
                else:
                    for label in ("RUN_COMPOSE", "CLEAN_RUNTIME_TARGETS"):
                        marker = "\n:" + label + "\n"
                        self.assertEqual(source.count(marker), 1)
                        code = ("echo BIND !SELECTED_CONF! !HOST_FILES_DIR! !HOST_PKGS_DIR! "
                                "!HOST_PATCHES_DIR! !HOST_OUTPUT_DIR!\nexit /b 0"
                                if label == "RUN_COMPOSE" else "exit /b 75")
                        source = source.replace(marker, marker + code + "\n")
                    source = source.replace("\n", "\r\n")
                path.write_bytes(source.encode("utf-8"))
            cases = [(platform, ("src", *args), "") for platform in PLATFORMS
                     for args in (("clean", "1", "1"), ("clean", "5", "1"), ("menuconfig", "1"))]
            for platform, args, _, p in invoke_cases(cases, cwd=root):
                with self.subTest(platform=platform, args=args[1:]):
                    self.assertEqual(p.returncode, 0, p.stdout[-1000:])
                    self.assertIn("BIND fixture.conf ./custom_files/fixture ./src_packages/fixture "
                                  "./custom_patches/fixture ./firmware_output/sourcebuilder/fixture", p.stdout)

    def test_source_contract_in_batch_and_bash(self):
        sh = (REPO / "_Builder.sh").read_text(encoding="utf-8")
        bat = (REPO / "_Builder.bat").read_text(encoding="utf-8")
        self.assertIn('BUILD-ALL|BUILD_ALL|ALL|A)', sh)
        self.assertIn('if /i "!c1!"=="build_all" set "CLI_CMD=BUILD_ALL"', bat)
        self.assertRegex(sh, r'CHECKSUM_ALL\)\s+do_checksum_all\s+exit \$\?')
        self.assertIsNotNone(re.search(r'CHECKSUM_CLEAR\).*?do_checksum_clear "\$CLI_ARG1"\s+exit \$\?', sh, re.S))
        self.assertIn('if not defined CLI_ARG1 (\n    set "ROUTERFW_CLI_EDIT_PICKER=1"\n    goto EDIT_PROFILE\n)', bat)
        self.assertIn('goto CLI_BUILD_ALL_DENIED', bat)
        self.assertIn(':CLI_BUILD_ALL_DENIED', bat)
        self.assertIn('if defined CLI_CMD exit /b 0', bat)
        self.assertIn('_val="${_val,,}"', sh)
        # Intentional divergence in scheduling policy, not command API.
        self.assertIn('ROUTERFW_JOBS', sh)
        self.assertIn(':BUILD_ALL', bat)


if __name__ == "__main__":
    unittest.main()
