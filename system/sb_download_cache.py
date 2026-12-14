"""Optional SHA-256 cache in front of the upstream SourceBuilder downloader."""
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time


def archive_reader(path, limit=None):
    if path.is_symlink() or not path.is_file():
        return None
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (limit is not None and info.st_size > limit):
            return None
        stream = os.fdopen(fd, "rb")
        fd = None
        return stream
    finally:
        if fd is not None:
            os.close(fd)


def archive_digest(stream, target=None, limit=None):
    digest = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        size += len(block)
        if limit is not None and size > limit:
            return None
        digest.update(block)
        if target is not None:
            target.write(block)
    return digest.hexdigest()


def matches(path, expected, limit=None):
    stream = archive_reader(path, limit)
    if stream is None:
        return False
    with stream:
        return archive_digest(stream, limit=limit) == expected


def copy_checked(source, destination, expected, limit=None):
    stream = archive_reader(source, limit)
    if stream is None:
        return False
    with stream:
        fd, filename = tempfile.mkstemp(prefix=".routerfw-sb-", dir=str(destination.parent))
        tmp = Path(filename)
        try:
            with os.fdopen(fd, "wb") as target:
                if archive_digest(stream, target, limit) != expected:
                    return False
            os.replace(str(tmp), str(destination))
            return True
        finally:
            if tmp.exists():
                tmp.unlink()


def reserve(path, wait_seconds=900):
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "cache lock not regular")
        until = time.monotonic() + wait_seconds
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.25)
    except BaseException:
        os.close(fd)
        raise


def event(result, expected, error=None):
    line = "[ROUTERFW_SB_DOWNLOAD_CACHE] result={} sha256={}".format(result, expected)
    if error is not None:
        line += " errno={}".format(error.errno)
    print(line, flush=True)


def run(command, shared, project):
    if len(command) < 4 or not shared or not project:
        return subprocess.call(command)
    args = command[1:]
    name, expected = args[1], args[2].lower()
    if not re.fullmatch(r"[a-f0-9]{64}", expected) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+~-]*", name):
        return subprocess.call(command)
    if os.path.realpath(args[0]) != os.path.realpath(project):
        return subprocess.call(command)
    root = Path(shared)
    dest = Path(args[0]) / name
    archive = root / (expected + ".archive")
    try:
        if dest.is_symlink() or root.is_symlink() or not root.is_dir():
            return subprocess.call(command)
        if matches(dest, expected):
            return 0
        fd = reserve(root / (expected + ".lock"))
    except OSError as exc:
        event("unavailable", expected, exc)
        return subprocess.call(command)
    try:
        try:
            if copy_checked(archive, dest, expected):
                event("shared_cache_hit", expected)
                return 0
        except OSError as exc:
            event("read_failed", expected, exc)
        rc = subprocess.call(command)
        if rc == 0:
            try:
                if not matches(archive, expected) and copy_checked(dest, archive, expected):
                    event("stored", expected)
            except OSError as exc:
                event("write_failed", expected, exc)
        return rc
    finally:
        os.close(fd)


def prebuilt_event(result, digest, error=None):
    line = "[ROUTERFW_SB_PREBUILT_CACHE] result={} sha256={}".format(result, digest)
    if error is not None:
        line += " errno={}".format(error.errno)
    print(line, flush=True)


def prebuilt(shared, digest, private, command):
    """0: verified copy ready; 1: fetch failed; 2: fall back to private dl."""
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        return 2
    limit = 1024 ** 3  # Same maximum as the prebuilt archive extractor.
    root = Path(shared)
    dest = Path(private)
    archive = root / (digest + ".archive")
    try:
        if root.is_symlink() or not root.is_dir() or dest.is_symlink():
            return 2
        # Allow enough time for the downloader's initial attempt plus both retries.
        fd = reserve(root / (digest + ".lock"), wait_seconds=2800)
    except OSError as exc:
        prebuilt_event("unavailable", digest, exc)
        return 2
    try:
        try:
            if matches(dest, digest, limit):
                result = "private_cache_hit"
            elif copy_checked(archive, dest, digest, limit):
                prebuilt_event("shared_cache_hit", digest)
                return 0
            else:
                result = "downloaded"
        except OSError as exc:
            prebuilt_event("unavailable", digest, exc)
            return 2
        if result == "downloaded":
            try:
                if subprocess.call(command) != 0 or not matches(dest, digest, limit):
                    return 1
            except OSError as exc:
                prebuilt_event("unavailable", digest, exc)
                return 2
        else:
            prebuilt_event(result, digest)
        try:
            if not matches(archive, digest, limit) and copy_checked(dest, archive, digest, limit):
                prebuilt_event("stored", digest)
        except OSError as exc:
            prebuilt_event("write_failed", digest, exc)
        return 0
    finally:
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) >= 6 and sys.argv[1] == "--prebuilt":
        sys.exit(prebuilt(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]))
    sys.exit(run(sys.argv[1:], os.environ.get("ROUTERFW_SB_CACHE_ROOT"),
                 os.environ.get("ROUTERFW_SB_DL_DIR")))
# checksum:MD5=e4379c027228785cd67d41531585d556