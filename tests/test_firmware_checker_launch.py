"""Exercise the hidden checker hotkey in each native Builder entrypoint."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
from prompt_support import run_prompt
from test_profile_pickers import ANSI, ROOT, seed_permissions


class FirmwareCheckerLaunch(unittest.TestCase):
    def test_hotkey_is_hidden_and_requires_a_regular_scripts_launcher(self):
        bat = os.name == "nt"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        command = (["cmd.exe", "/d", "/c", "call", builder] if bat else
                   [bash_executable(), "./" + builder])
        menu = "⚡ \x1b[0m".encode()
        exit_prompt = b"Exit the program? (Y/n):\x1b[0m"
        invalid_continue = b"Press Enter to continue... \x1b[0m"
        child_prompt = b"CHECKER_INPUT:"
        for kind in ("present", "missing", "directory"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(prefix="routerfw-checker-") as directory:
                root = Path(directory)
                (root / "system/lang").mkdir(parents=True)
                for name in (builder, "system/version.env", "system/lang/en.env"):
                    shutil.copyfile(ROOT / name, root / name)
                (root / "profiles").mkdir()
                (root / "profiles/sample.conf").write_bytes(b'SRC_ARCH="aarch64_cortex-a53"\n')
                seed_permissions(root, "sample")
                (root / "scripts").mkdir()
                path = root / "scripts" / ("firmware-check.bat" if bat else "firmware-check.sh")
                if kind == "present":
                    path.write_bytes(
                        b'@echo off\r\nsetlocal\r\nset /p "answer=CHECKER_INPUT:"\r\n'
                        b'echo CHECKER_MARKER %~1 %~2 %answer%\r\nexit /b 23\r\n'
                        if bat else
                        b'printf CHECKER_INPUT:\\\\n\nread -r answer\n'
                        b'printf "CHECKER_MARKER %s %s %s\\n" "$1" "$2" "$answer"\nexit 23\n')
                elif kind == "directory":
                    path.mkdir()
                env = dict(os.environ, ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1",
                           ROUTERFW_RUNTIME="docker", TERM="dumb")
                key = "z" if kind != "directory" else "Z"
                steps = [(menu, key)]
                if kind == "present":
                    steps.append((child_prompt, "from-builder"))
                elif bat:
                    steps.append((invalid_continue, ""))
                steps.extend([(menu, "0"), (exit_prompt, "Y")])
                if bat:
                    proc = run_prompt(command + ["--lang=EN"], cwd=root, env=env, timeout=30,
                                      exchanges=[(p, (a + "\r\n").encode()) for p, a in steps])
                else:
                    proc = subprocess.run(command + ["--lang=EN"], cwd=root, env=bash_environment(env),
                                          input=("".join(a + "\n" for _, a in steps)).encode(),
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
                output = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
                self.assertEqual(proc.returncode, 0, output[-1500:])
                self.assertNotRegex(output, r"(?m)\[Z\]\s")
                self.assertEqual(output.count("CHECKER_MARKER --lang EN from-builder"), int(kind == "present"))
                self.assertEqual("Input error." in output, kind != "present")
                self.assertEqual(output.count("Press Enter to continue..."), int(bat and kind != "present"))
                self.assertNotIn("The syntax of the command is incorrect.", output)
                self.assertIn("See you soon", output)
