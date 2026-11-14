#!/usr/bin/env python3
# file: tests/wizard/fixture_data.py
"""Read checked-in wizard fixtures as newline-delimited fields for Bash."""

import json
import sys
from pathlib import Path


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    case_id = sys.argv[2]
    cases = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    case = cases.get(case_id)
    if not isinstance(case, dict):
        raise ValueError(f"unknown wizard fixture case: {case_id}")
    source = case["source"]
    values = [case[k] for k in ("source", "release", "target", "subtarget", "model_id", "profile_name", "mirror", "extra_packages")]
    values += [case["listing"], case["profiles_json"]]
    for value in values:
        if "\n" in str(value) or "\t" in str(value):
            raise ValueError("fixture field contains a shell delimiter")
        print(value)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"wizard fixture error: {error}", file=sys.stderr)
        raise SystemExit(2)
