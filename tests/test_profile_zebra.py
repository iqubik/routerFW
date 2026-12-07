"""Profile rows keep their background through the last status cell."""
import errno
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BG, RESET, FG = b"\x1b[48;5;235m", b"\x1b[0m", b"\x1b[39m"
ANSI = re.compile(rb"\x1b\[[0-9;]*m")


def check_rows(test, output, enabled):
    rows = [line for line in output.splitlines() if b"fixture_" in line]
    test.assertEqual(len(rows), 3, output)
    plain = [ANSI.sub(b"", row) for row in rows]
    test.assertEqual(len({len(row) for row in plain}), 1, plain)
    for index, row in enumerate(rows):
        if enabled and index == 1:
            test.assertTrue(row.startswith(BG), row)
            test.assertTrue(row.endswith(b"]" + RESET), row)
            test.assertNotIn(RESET, row[:-len(RESET)], row)
            test.assertIn(FG, row)
            test.assertTrue(row.index(BG) < row.index(b"fixture_2") < row.index(b"OI") < row.index(b"OS"), row)
            test.assertIn(b"\x1b[92mOI", row)
            test.assertIn(b"\x1b[92mOS", row)
        else:
            test.assertNotIn(BG, row)
    footer = output.splitlines()[-1]
    test.assertEqual(footer, b"footer")
    return plain


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "native Bash required")
class BashZebra(unittest.TestCase):
    def command(self):
        builder = (ROOT / "_Builder.sh").read_text(encoding="utf-8-sig")
        function = "print_menu_profile_row() {\n" + builder.split("print_menu_profile_row() {\n", 1)[1]
        function, menu = function.split("# === ГЛАВНОЕ МЕНЮ ===", 1)
        self.assertIn('print_menu_profile_row "$count"', menu)
        code = r'''
ESC=$'\033'
C_GRY="${ESC}[90m" C_KEY="${ESC}[93m" C_LBL="${ESC}[36m" C_RST="${ESC}[0m"
mark="${C_GRY}·${C_RST}"
oi="${ESC}[92mOI${C_RST}" os="${ESC}[92mOS${C_RST}"
for row in 1 2 3; do
    print_menu_profile_row "$row" "fixture_$row" "aarch64_cortex-a53" \
        "$mark" "$mark" "$mark" "$mark" "$mark" "$mark" "$oi" "$os"
done
printf 'footer\n'
'''
        return ["bash", "-c", function + code]

    def test_tty_stripes_and_no_background_in_plain_output(self):
        import pty
        env = dict(os.environ, TERM="xterm-256color")
        env.pop("NO_COLOR", None)
        command = self.command()

        def run_tty(env):
            reader, writer = pty.openpty()
            try:
                with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=writer,
                                      stderr=subprocess.PIPE) as child:
                    os.close(writer)
                    writer = None
                    blocks = []
                    deadline = time.monotonic() + 10
                    while True:
                        if not select.select([reader], [], [], max(0, deadline - time.monotonic()))[0]:
                            child.kill()
                            self.fail("profile renderer did not finish")
                        try:
                            chunk = os.read(reader, 4096)
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            break
                        if not chunk:
                            break
                        blocks.append(chunk)
                    self.assertEqual(child.wait(timeout=10), 0, child.stderr.read())
                    return b"".join(blocks)
            finally:
                os.close(reader)
                if writer is not None:
                    os.close(writer)

        striped = check_rows(self, run_tty(env), True)
        redirected = subprocess.check_output(command, env=env, timeout=10)
        self.assertEqual(striped, check_rows(self, redirected, False))
        self.assertEqual(striped, check_rows(self, run_tty(env | {"NO_COLOR": "1"}), False))


@unittest.skipUnless(os.name == "nt", "native cmd.exe required")
class WindowsZebra(unittest.TestCase):
    def test_bat_renderer_does_not_leak_background_or_shift_columns(self):
        builder = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        label = ":PRINT_PROFILE_ROW\n"
        function = label + builder.split("\n" + label, 1)[1].split("\n:CHECK_DIR\n", 1)[0]
        code = r'''
@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
set "C_GRY=!ESC![90m"
set "C_KEY=!ESC![93m"
set "C_LBL=!ESC![36m"
set "C_VAL=!ESC![92m"
set "C_RST=!ESC![0m"
for %%I in (1 2 3) do call :PRINT_PROFILE_ROW fixture_%%I.conf fixture_%%I %%I
echo footer
exit /b 0
'''
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "profiles").mkdir()
            (root / "probe.cmd").write_bytes((code + function + "\n").replace("\n", "\r\n").encode())
            for i in range(1, 4):
                (root / "profiles" / f"fixture_{i}.conf").write_text('SRC_ARCH="aarch64_cortex-a53"\n')
                for target in ("imagebuilder", "sourcebuilder"):
                    folder = root / "firmware_output" / target / f"fixture_{i}"
                    folder.mkdir(parents=True)
                    (folder / "test.bin").write_bytes(b"fixture")
            env = dict(os.environ, ESC="\x1b")
            env.pop("NO_COLOR", None)
            command = ["cmd.exe", "/d", "/c", "probe.cmd"]
            painted = subprocess.check_output(command, env=env, cwd=root, timeout=20)
            no_color = subprocess.check_output(command, env=env | {"NO_COLOR": "1"}, cwd=root, timeout=20)
            self.assertEqual(check_rows(self, painted, True), check_rows(self, no_color, False))
