"""Small strict catalog reader shared by routerFW's optional Python CLIs."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import os
from pathlib import Path
import re
import sys

LANGUAGES = ("RU", "EN", "FA", "ZH")
CATALOG_DIR = Path(__file__).resolve().parent
_selected = ContextVar("routerfw_language", default=None)


def language():
    """Explicit selection, inherited routerFW selection, then system locale."""
    if _selected.get() is not None:
        return _selected.get()
    for name in ("SYS_LANG", "ROUTERFW_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        candidate = re.split(r"[^a-zA-Z]", os.environ.get(name, ""), maxsplit=1)[0].upper()
        if candidate in LANGUAGES:
            return candidate
    return "RU"


@contextmanager
def using_locale(selected):
    if selected is not None and selected not in LANGUAGES:
        raise ValueError(f"{selected!r} not in {LANGUAGES}")
    token = _selected.set(selected)
    try:
        yield
    finally:
        _selected.reset(token)


@lru_cache(maxsize=32)
def _catalog(selected, domain):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", domain):
        raise ValueError(f"{domain!r}: invalid catalog domain")
    path = CATALOG_DIR / f"{domain}.{selected.lower()}.env"
    result = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in result or not value:
            raise ValueError(f"{path.name}:{number}: invalid catalog entry")
        result[key] = value
    return result


def text(key, *, domain="cli", **params):
    return _catalog(language(), domain)[key].format(**params)


def locale_option(argv):
    """Read the long option before constructing localized argparse help."""
    import argparse
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    add_locale_option(parser, describe=False)
    options, _ = parser.parse_known_args(argv)
    return options.lang


def add_locale_option(parser, *, describe=True):
    parser.add_argument("--lang", type=str.upper, choices=LANGUAGES,
                        help=text("cli_help_language") if describe else None)


def configure_redirected_utf8():
    """Use one reliable wire encoding when Windows redirects CLI streams."""
    if os.name == "nt" and not os.environ.get("PYTHONIOENCODING"):
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream is not None and not stream.isatty():
                stream.reconfigure(encoding="utf-8")


def print_frame(title, *, color=None):
    """Decorate interactive screens without touching machine-readable output."""
    from shutil import get_terminal_size

    if not sys.stdout.isatty():
        print(title)
        return
    if color is None:
        color = not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb" and (
            os.name != "nt" or bool(os.environ.get("WT_SESSION") or os.environ.get("ANSICON"))
        )

    def paint(value, code):
        return f"\x1b[{code}m{value}\x1b[0m" if color else value

    version = ""
    try:
        version = next((line.partition("=")[2].strip()
                        for line in (CATALOG_DIR.parent / "version.env").read_text(
                            encoding="utf-8-sig").splitlines()
                        if line.startswith("ROUTERFW_VERSION=")), "")
    except OSError:
        pass
    platform = "Windows" if os.name == "nt" else "Linux"
    brand = f"  OpenWrt FW {platform} Builder{' ' + version if version else ''} [{language()}]"
    url = "https://github.com/iqubik/routerFW"
    width = min(118, get_terminal_size((80, 24)).columns - 1)
    if width >= len(brand):
        rail = "─" * (width - 2)
        print(paint(f"┌{rail}┐", 90))
        tail = paint("    " + url, 36) if width >= len(brand) + len(url) + 4 else ""
        print(paint(brand, 92) + tail)
        print(paint(f"└{rail}┘", 90))
    else:
        print(paint("RouterFW", 92))
    print(paint("   " + title, 36))
