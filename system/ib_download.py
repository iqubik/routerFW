"""RouterFW ImageBuilder archive acquisition. Uses GNU Wget already in the build image."""
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from urllib.parse import urlsplit, urlunsplit

# Artifact origins and checksum authorities are deliberately separate.
# A mirror can provide bytes, not a new identity for those bytes.
PROVIDERS = {
    "openwrt": (
        ("https://downloads.openwrt.org", "https://archive.openwrt.org"),
        (),
        (),
    ),
    "immortalwrt": (
        ("https://downloads.immortalwrt.org",),
        ("https://mirror.nju.edu.cn/immortalwrt",
         "https://mirrors.ustc.edu.cn/immortalwrt",
         "https://mirrors.pku.edu.cn/immortalwrt"),
        # Already selectable in the wizard; honor an explicit profile choice
        # without sending every automatic fallback to these origins.
        ("https://mirrors.sjtug.sjtu.edu.cn/immortalwrt",
         "https://immortalwrt.kyarucloud.moe"),
    ),
}
SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")
PUBLISHED_ARCHIVE = re.compile(
    r"/(?:(?:releases/(?P<release>[A-Za-z0-9][A-Za-z0-9._-]*))|(?P<snapshot>snapshots))"
    r"/targets/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/"
    r"(?P<provider>openwrt|immortalwrt)-imagebuilder-[A-Za-z0-9._-]+\.tar\.(?:xz|zst)\Z"
)
POLL_SECONDS = 1.0
MANIFEST_LIMIT = 2 * 1024 * 1024


class DownloadError(Exception):
    pass


def event(result, **fields):
    print("[ROUTERFW_IB_DOWNLOAD] result=" + result +
          "".join(" {}={}".format(k, v) for k, v in fields.items()), file=sys.stderr, flush=True)


def notice(key):
    message = os.environ.get(key)
    if message:
        print(message, file=sys.stderr, flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def usable(path, expected=None):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        return False
    return expected is None or sha256(path) == expected


def download_plan(url):
    """Return artifact candidates, trusted manifest peers and whether the alias moves."""
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        return [], [], False
    # Явный стандартный порт не превращает официальный URL в непроверяемый
    # сторонний источник. Не отбрасываем userinfo или нестандартные порты.
    default_port = ":443" if parsed.scheme == "https" else ":80"
    for provider, (authorities, mirrors, explicit) in PROVIDERS.items():
        for configured in (*authorities, *mirrors, *explicit):
            root = urlsplit(configured)
            if (parsed.netloc.lower() not in (root.netloc, root.netloc + default_port)
                    or not parsed.path.startswith(root.path + "/")):
                continue
            relative = parsed.path[len(root.path):]
            match = PUBLISHED_ARCHIVE.fullmatch(relative)
            if not match or match["provider"] != provider:
                continue
            moving = bool(match["snapshot"] or "SNAPSHOT" in (match["release"] or "").upper())
            # Retain only the chosen URL's query, never forward it to a different host.
            first = configured + relative + (("?" + parsed.query) if parsed.query else "")
            origins = (configured, *authorities, *mirrors)
            artifacts = [first] + [
                origin + relative for origin in dict.fromkeys(origins) if origin != configured
            ]
            trusted = ([configured] if configured in authorities else []) + [
                origin for origin in authorities if origin != configured
            ]
            if moving:
                trusted = list(authorities[:1])  # always resolve moving aliases at the primary publisher
            return artifacts, [origin + relative for origin in trusted], moving
    return [], [], False


def manifest_hash(body, name):
    hits = []
    for line in body.splitlines():
        # GNU sha256sum emits two spaces, or one space followed by '*'.
        fields = line.split(None, 1)
        if len(fields) == 2 and fields[1] in (name, "*" + name) and SHA256.fullmatch(fields[0]):
            hits.append(fields[0].lower())
    return hits[0] if len(hits) == 1 else None


@contextmanager
def temporary(directory):
    fd, filename = tempfile.mkstemp(prefix=".routerfw-ib-", suffix=".part", dir=str(directory))
    os.close(fd)
    path = Path(filename)
    try:
        yield path
    finally:
        if path.exists():
            path.unlink()


def stop_wget(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def transfer(url, target, *, limit, speed=0, window=35, manifest=False):
    """Retry interruptions within one GNU Wget process; enforce wall/low-speed bounds."""
    args = ["wget", "--tries=" + ("1" if manifest else "4"), "--connect-timeout=12",
            "--read-timeout=20", "--dns-timeout=12", "--retry-connrefused", "--waitretry=2"]
    if manifest:
        # Trust only the explicitly selected official HTTPS origin for digest metadata.
        args += ["--max-redirect=0", "-q"]
    else:
        args += ["--progress=dot:giga"]
    args += ["-O", str(target), "--", url]
    start = mark = time.monotonic()
    size = 0
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=sys.stderr) as child:
        try:
            while child.poll() is None:
                now = time.monotonic()
                current = target.stat().st_size
                if manifest and current > MANIFEST_LIMIT:
                    return "manifest_size"
                if now - start >= limit:
                    return "deadline"
                if speed and now - mark >= window:
                    if current - size < speed * (now - mark):
                        return "slow"
                    mark, size = now, current
                time.sleep(min(POLL_SECONDS, max(0, limit - (now - start))))
            return "ok" if child.returncode == 0 else "wget_" + str(child.returncode)
        finally:
            stop_wget(child)


def official_digest(sources, name, project_cache):
    for source in sources:
        manifest = source.split("?", 1)[0].rsplit("/", 1)[0] + "/sha256sums"
        with temporary(project_cache) as target:
            result = transfer(manifest, target, limit=15, manifest=True)
            if result == "ok" and target.stat().st_size <= MANIFEST_LIMIT:
                digest = manifest_hash(target.read_text(encoding="utf-8", errors="replace"), name)
                if digest:
                    event("manifest_ok", host=urlsplit(manifest).hostname, sha256=digest)
                    return digest
            event("manifest_unavailable", host=urlsplit(manifest).hostname)
    notice("RF_IB_DL_MANIFEST")
    raise DownloadError("manifest_unavailable")


def configured_int(value, default, low, high, label):
    if value == "":
        return default
    if not re.fullmatch(r"[0-9]{1,6}", value) or not low <= int(value) <= high:
        notice("RF_IB_DL_SETTINGS")
        raise DownloadError(label)
    return int(value)


def fill(sources, destination, expected, limit, speed):
    for index, source in enumerate(sources):
        if index:
            notice("RF_IB_DL_FALLBACK")
        with temporary(destination.parent) as part:
            # Do not discard a slow stream if it is the only candidate. Never append
            # bytes from different origins to the same partial file.
            fast_floor = speed if index + 1 < len(sources) else 0
            started = time.monotonic()
            result = transfer(source, part, limit=limit, speed=fast_floor)
            if result == "ok" and not usable(part, expected):
                result = "sha256_mismatch" if expected else "empty"
            amount = part.stat().st_size
            event(result, host=urlsplit(source).hostname, bytes=amount,
                  seconds=round(time.monotonic() - started, 1))
            if result == "ok":
                os.replace(str(part), str(destination))
                return
            if result == "slow":
                notice("RF_IB_DL_SLOW")
            elif result == "deadline":
                notice("RF_IB_DL_TIMEOUT")
    raise DownloadError("sources_exhausted")


@contextmanager
def cache_lock(directory, digest, limit):
    lock_path = directory / (digest + ".lock")
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "lock is not a regular file")
        stop = time.monotonic() + limit
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= stop:
                    # Do not start a duplicate while an owner still has the lock.
                    raise DownloadError("cache_lock_timeout")
                time.sleep(POLL_SECONDS)
        yield
    finally:
        os.close(fd)


class SharedArchiveReadError(OSError):
    """The shared source failed, not the writable project destination."""


def copy_verified(src, destination, expected):
    with temporary(destination.parent) as part:
        try:
            source = src.open("rb")
        except OSError as error:
            raise SharedArchiveReadError(error.errno, str(error)) from error
        with source, part.open("wb") as target:
            while True:
                try:
                    block = source.read(1024 * 1024)
                except OSError as error:
                    raise SharedArchiveReadError(error.errno, str(error)) from error
                if not block:
                    break
                target.write(block)
        if not usable(part, expected):
            raise DownloadError("shared_copy_sha256_mismatch")
        os.replace(str(part), str(destination))


def get_archive(url, project_cache, shared_root, pin="", mirror="", seconds="", speed_kib=""):
    limit = configured_int(seconds, 1800, 60, 86400, "IMAGEBUILDER_DOWNLOAD_MAX_SECONDS")
    speed = configured_int(speed_kib, 256, 0, 100000, "IMAGEBUILDER_MIN_KIB_S") * 1024
    parsed = urlsplit(url)
    name = parsed.path.rsplit("/", 1)[-1]
    if parsed.scheme not in ("https", "http") or not parsed.hostname or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._+-]*\.tar\.(?:xz|zst)", name):
        notice("RF_IB_DL_SETTINGS")
        raise DownloadError("IMAGEBUILDER_URL")
    if pin and not SHA256.fullmatch(pin):
        notice("RF_IB_DL_SETTINGS")
        raise DownloadError("IMAGEBUILDER_SHA256")

    sources, official, moving = download_plan(url)
    sources = sources or [url]
    expected = pin.lower() or None
    locator = hashlib.sha256(url.encode()).hexdigest()
    prior = project_cache / ("verified-" + locator + ".sha256")
    warm = None
    if not expected and official:
        # Keep offline project-cache reuse after the official list was fetched
        # and a matching archive successfully acquired in an earlier run.
        if not moving and usable(prior) and prior.stat().st_size == 65:
            previous = prior.read_text(encoding="ascii", errors="replace").strip()
            if SHA256.fullmatch(previous):
                previous_cache = project_cache / ("remote-" + previous + "-" + name)
                if usable(previous_cache, previous):
                    expected, warm = previous, previous_cache
        if not expected:
            expected = official_digest(official, name, project_cache)

    def done(path):
        if official and not pin and not warm and not moving:
            with temporary(project_cache) as staged:
                staged.write_text(expected + "\n", encoding="ascii")
                os.replace(str(staged), str(prior))
        return path

    if mirror:
        alternative = urlsplit(mirror)
        if not expected or alternative.scheme != "https" or not alternative.hostname or alternative.username:
            notice("RF_IB_DL_SETTINGS")
            raise DownloadError("IMAGEBUILDER_MIRROR_URL")
        if mirror not in sources:
            sources.insert(1, mirror)

    key = expected or locator
    destination = project_cache / ("remote-" + key + "-" + name)
    if warm or usable(destination, expected):
        event("project_cache_hit", key=key)
        return done(destination)
    # Adopt existing project cache only when an independently known digest validates it.
    legacy = project_cache / name
    if expected and usable(legacy, expected):
        event("project_cache_hit", key=key)
        if official and not pin:
            copy_verified(legacy, destination, expected)
            return done(destination)
        return legacy

    if shared_root and expected:
        # Separate from project reset targets; do not share unverified archives or feeds.
        shared_ready = False
        try:
            for directory in (shared_root.parent, shared_root):
                directory.mkdir(exist_ok=True)
                if directory.is_symlink() or not directory.is_dir():
                    raise OSError(errno.EINVAL, "unsafe shared cache")
            with cache_lock(shared_root, expected, limit * len(sources) + 60):
                shared = shared_root / (expected + ".archive")
                if usable(shared, expected):
                    event("shared_cache_hit", sha256=expected)
                else:
                    fill(sources, shared, expected, limit, speed)
                shared_ready = True
                copy_verified(shared, destination, expected)
                return done(destination)
        except OSError as exc:
            # После проверки общего архива сбой локальной записи (например,
            # ENOSPC) не исправить повторной загрузкой с тех же серверов.
            if shared_ready and not isinstance(exc, SharedArchiveReadError):
                raise
            # Some bind filesystems cannot lock. A verified project-local fetch is still safe.
            event("shared_cache_unavailable", errno=exc.errno)
    fill(sources, destination, expected, limit, speed)
    return done(destination)


def restore_project_archive(url, project_cache, shared_root, destination, pin):
    """Replace a failed profile copy from shared storage, without fetching or rewriting shared data."""
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    if (destination.parent != project_cache or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._+-]*\.tar\.(?:xz|zst)", name)):
        raise DownloadError("invalid_recovery_destination")
    if pin:
        if not SHA256.fullmatch(pin):
            raise DownloadError("invalid_recovery_pin")
        expected = pin.lower()
        # The downloader can return the legacy filename for a pinned cache hit.
        if destination.name not in (name, "remote-" + expected + "-" + name):
            raise DownloadError("invalid_recovery_destination")
    else:
        _sources, official, _moving = download_plan(url)
        match = re.fullmatch(r"remote-([0-9a-f]{64})-" + re.escape(name), destination.name)
        if not official or not match or match[1] == hashlib.sha256(url.encode()).hexdigest():
            raise DownloadError("unverified_recovery_identity")
        # This path was returned by get_archive after resolving the publisher's digest.
        expected = match[1]

    # Публикуем копию атомарно только после SHA-256; старый файл не трогаем до проверки.
    if not shared_root or any(p.is_symlink() or not p.is_dir() for p in (shared_root.parent, shared_root)):
        raise DownloadError("shared_recovery_unavailable")
    shared = shared_root / (expected + ".archive")
    if not usable(shared):
        raise DownloadError("shared_recovery_unavailable")
    copy_verified(shared, destination, expected)
    event("project_cache_restored", sha256=expected)


def main():
    def interrupted(signum, _frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        # URL and settings come from the already loaded profile, not from socket or shell output.
        args = sys.argv[1:]
        if args[:1] == ["--restore-project-archive"]:
            _, url, project, shared, destination, pin = args
            restore_project_archive(url, Path(project), Path(shared) if shared else None, Path(destination), pin)
            return 0
        path = get_archive(args[0], Path(args[1]), Path(args[2]) if args[2] else None, *args[3:])
    except DownloadError as exc:
        event("failed", reason=str(exc))
        return 1
    except OSError as exc:
        event("io_error", errno=exc.errno)
        return 1
    except ValueError:
        event("invalid_settings")
        return 1
    print(path, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
# checksum:MD5=bc34559b3a8727d5db32e26803f045e1