#!/usr/bin/env python3
"""Track direct prose candidates while routerFW migrates to central catalogs.

Default: fail when a new candidate appears. --report: show the remaining
candidates for human classification. This is a conservative source check;
it is not a proof of runtime coverage or a shell/PowerShell parser.
"""
import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "system/lang/coverage-debt.json"
CANDIDATE = re.compile(r"[^\W\d_]{3,}(?:[ \t]+[^\W\d_]{3,})", re.UNICODE)
SINK = re.compile(
    r"(?i)(?:\b(?:echo|printf|read|log|warn|error|throw|write-host|write-warning|"
    r"write-error|read-host|set /p)\b)[ \t]+(.+)"
)
VARIABLES = re.compile(
    r"\$\{[^}]+\}|\$\([\w .-]+\)|\$\w+|![\w.]+!|%[\w~]+%|%[bds]|%%\w|"
    r"\[[A-Z0-9 _/-]+\]|\\[nrt]"
)


def is_prose(s):
    return bool(CANDIDATE.search(VARIABLES.sub(" ", s)))


def python_lines(text):
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name in {"print", "input", "error", "exit", "warn", "ArgumentParser", "add_argument", "add_parser"}:
            args = node.args[:1] if name not in {"add_argument", "add_parser"} else []
            args = args + [item.value for item in node.keywords if item.arg in {"help", "description", "epilog"}]
            for arg in args:
                values = arg.values if isinstance(arg, ast.JoinedStr) else [arg]
                for part in values:
                    if isinstance(part, ast.Constant) and isinstance(part.value, str) and is_prose(part.value):
                        yield part.lineno, part.value


def shell_lines(text):
    for lineno, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("#", "::", "rem ", "REM ")):
            continue
        match = SINK.search(line)
        if not match:
            continue
        payload = match[1]
        if re.search(r"\b(?:hui|Get-HelperText|Get-TreeMessage|release_text|routerfw_tool_text|hook_text)\b", payload):
            continue
        # An environment variable reference is not natural-language prose.
        payload_for_check = re.sub(r"\$env:[A-Za-z_][A-Za-z0-9_]*", " ", payload)
        payload_for_check = re.sub(r"(?i)\s+-ForegroundColor\s+\w+", " ", payload_for_check)
        # A generated Kconfig guard is code; its only printed text is a key.
        if "!L_MC_CCACHE_FAILED!" in payload_for_check and "CONFIG_CCACHE_DIR" in payload_for_check:
            continue
        if is_prose(payload_for_check):
            yield lineno, payload.strip()


def sources():
    for path in sorted(ROOT.iterdir()):
        if path.is_file() and path.suffix in {".py", ".sh", ".bat", ".ps1"} and not path.name.startswith("_unpacker."):
            yield path
    for directory in ("system", "scripts"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and path.suffix in {".py", ".sh", ".bat", ".ps1"} and "__pycache__" not in path.parts:
                yield path


def inventory():
    for path in sources():
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        detected = python_lines(text) if path.suffix == ".py" else shell_lines(text)
        for line, candidate in detected:
            normalized = " ".join(candidate.split())
            key = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
            yield relative, line, candidate, key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    seen = Counter()
    failures = 0
    for path, line, phrase, key in inventory():
        seen[path, key] += 1
        new = seen[path, key] > baseline.get(path, {}).get(key, 0)
        if new:
            failures += 1
        if new or args.report:
            print(f"{path}:{line}: {'NEW' if new else 'DEBT'}: {phrase}")
    print(f"i18n candidates={sum(seen.values())} new={failures}")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
