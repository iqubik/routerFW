#!/usr/bin/env python3
# file: scripts/firmware_audit/extract_rootfs.py
"""Extract OpenWrt root filesystems from common archives, filesystems and wrappers."""
import argparse
import errno
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import posixpath
import re
import stat
import struct
import subprocess
import sys
import tarfile
import zlib

sys.dont_write_bytecode = True

from common import command

MAX_DECOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024
MAX_MATERIALIZED_BYTES = 1536 * 1024 * 1024
MAX_EMBEDDED_LZMA_DICT_BYTES = 256 * 1024 * 1024


def find_magic(path, magics, start=0):
    carry = b""
    with Path(path).open("rb") as stream:
        position, size = start, Path(path).stat().st_size
        sparse = hasattr(os, "SEEK_DATA") and hasattr(os, "SEEK_HOLE")
        while position < size:
            if sparse:
                try:
                    data_start = os.lseek(stream.fileno(), position, os.SEEK_DATA)
                except OSError as error:
                    if error.errno == errno.ENXIO:
                        return None
                    if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
                        raise
                    sparse = False
                    data_start = position
                if data_start > position:
                    carry = b""
                try:
                    extent_end = os.lseek(stream.fileno(), data_start, os.SEEK_HOLE) if sparse else size
                except OSError as error:
                    if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
                        raise
                    sparse = False
                    extent_end = size
            else:
                data_start, extent_end = position, size
            stream.seek(data_start)
            while stream.tell() < extent_end:
                block = stream.read(min(1024 * 1024, extent_end - stream.tell()))
                if not block:
                    break
                data = carry + block
                base = stream.tell() - len(block) - len(carry)
                for magic in magics:
                    offset = data.find(magic)
                    if offset >= 0:
                        return base + offset
                carry = data[-max(map(len, magics)) + 1:]
            if extent_end <= position:
                break
            position = extent_end
    return None


def _file_crc(path, end):
    checksum = 0
    with Path(path).open("rb") as stream:
        remaining = end
        while remaining:
            block = stream.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Truncated firmware while validating fwtool trailer")
            checksum = zlib.crc32(block, checksum)
            remaining -= len(block)
    return checksum ^ 0xFFFFFFFF


def _crc32_range(path, start, size):
    checksum = 0
    with Path(path).open("rb") as stream:
        stream.seek(start)
        remaining = size
        while remaining:
            block = stream.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Truncated firmware while validating uImage data CRC")
            checksum = zlib.crc32(block, checksum)
            remaining -= len(block)
    return checksum & 0xFFFFFFFF


def _expand_mips_lzma_uimage(image, scratch, depth):
    image = Path(image)
    with image.open("rb") as stream:
        header = stream.read(64)
    if len(header) < 4 or header[:4] != b"\x27\x05\x19\x56":
        return None
    if len(header) != 64:
        raise ValueError("Truncated legacy uImage header")
    magic, header_crc, _timestamp, size, _load, _entry, data_crc, os_id, arch, kind, compression, _name = struct.unpack(
        ">7I4B32s", header
    )
    check = bytearray(header)
    check[4:8] = b"\0" * 4
    if zlib.crc32(check) & 0xFFFFFFFF != header_crc:
        raise ValueError("Legacy uImage header CRC does not match")
    if (magic != 0x27051956 or os_id != 5 or arch != 5 or kind != 2 or compression != 3):
        raise ValueError("Unsupported legacy uImage (expected Linux/MIPS/kernel/LZMA)")
    if size > MAX_DECOMPRESSED_BYTES or size > image.stat().st_size - 64:
        raise ValueError("Legacy uImage payload size is invalid or truncated")
    if _crc32_range(image, 64, size) != data_crc:
        raise ValueError("Legacy uImage data CRC does not match")

    compressed = scratch / f"uimage-lzma-{depth}.bin"
    expanded = scratch / f"uimage-expanded-{depth}.bin"
    _copy_range(image, compressed, 64, size)
    try:
        with lzma.open(compressed, "rb", format=lzma.FORMAT_ALONE) as source, expanded.open("wb") as destination:
            _copy_limited(source, destination)
    except lzma.LZMAError as error:
        raise ValueError("Legacy uImage LZMA payload is invalid") from error
    return expanded


def _embedded_lzma_streams(image, scratch, depth):
    # shortcut: probe unknown-size LZMA-alone streams only; extend when another kernel format is observed.
    marker = b"\xff" * 8
    previous_end = -1
    candidates = 0
    for marker_at in _iter_magic_offsets(image, marker):
        if marker_at < 5 or marker_at < previous_end:
            continue
        offset = marker_at - 5
        with Path(image).open("rb") as stream:
            stream.seek(offset)
            header = stream.read(13)
        if len(header) != 13:
            continue
        properties = header[0]
        dictionary = struct.unpack_from("<I", header, 1)[0]
        if properties > 224 or not 4096 <= dictionary <= MAX_EMBEDDED_LZMA_DICT_BYTES:
            continue
        candidates += 1
        if candidates > 64:
            return
        previous_end = marker_at + 8
        expanded = Path(scratch) / f"embedded-lzma-{depth}-{offset}.bin"
        try:
            with Path(image).open("rb") as raw:
                raw.seek(offset)
                with lzma.LZMAFile(raw, "rb", format=lzma.FORMAT_ALONE) as source, expanded.open("wb") as destination:
                    _copy_limited(source, destination)
        except (EOFError, lzma.LZMAError, ValueError, OSError):
            expanded.unlink(missing_ok=True)
            continue
        yield expanded


def _fwtool_data_end(path):
    path = Path(path)
    end = path.stat().st_size
    metadata = None
    for _ in range(8):
        if end < 16:
            break
        with path.open("rb") as stream:
            stream.seek(end - 16)
            trailer = stream.read(16)
        magic, expected_crc, kind, _, record_size = struct.unpack(">IIB3sI", trailer)
        if magic != 0x46577830:
            break
        if record_size < 16 or record_size > 1024 * 1024 or record_size > end:
            raise ValueError("Invalid fwtool record size")
        trailer_at = end - 16
        if _file_crc(path, trailer_at) != expected_crc:
            raise ValueError("fwtool record CRC does not match firmware bytes")
        start = end - record_size
        if kind == 1:
            data_start = start + 8
            data_end = trailer_at
            with path.open("rb") as stream:
                stream.seek(start)
                header = stream.read(8)
                stream.seek(data_start)
                payload = stream.read(data_end - data_start).lstrip(b"\0")
            version, _flags = struct.unpack(">II", header)
            try:
                metadata = json.loads(payload)
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError("Invalid fwtool image metadata") from error
            if version != 0 or not isinstance(metadata, dict):
                raise ValueError("Unsupported fwtool image metadata")
        elif kind != 0:
            raise ValueError(f"Unsupported fwtool record type: {kind}")
        end = start
    return end


def _sercomm_header(path):
    path = Path(path)
    if path.stat().st_size < 176:
        return None
    with path.open("rb") as stream:
        header = stream.read(160)
    if (len(header) != 160 or any(header[:32]) or any(header[64:128])):
        return None
    version = header[32:64].split(b"\0", 1)[0]
    raw_size = header[128:160].split(b"\0", 1)[0]
    if not re.fullmatch(rb"[0-9]{1,31}", version) or not re.fullmatch(rb"[0-9]{1,31}", raw_size):
        return None
    size = int(raw_size)
    cipher_size = (size + 15) & ~15
    if size < 160 or size > MAX_DECOMPRESSED_BYTES or path.stat().st_size != 160 + cipher_size:
        return None
    key = (hashlib.md5(header[96:128] + header[32:64]).digest()
           + hashlib.md5(header[128:160] + header[32:64]).digest())
    return size, key.hex()


def _extract_sercomm(image, rootfs, scratch, depth, size, key):
    ciphertext = scratch / f"sercomm-ciphertext-{depth}.bin"
    plaintext = scratch / f"sercomm-payload-{depth}.bin"
    _copy_prefix_range(image, ciphertext, 160)
    _run(["openssl", "enc", "-d", "-aes-256-cbc", "-md", "md5", "-K", key,
          "-iv", "0" * 32, "-in", str(ciphertext), "-out", str(plaintext)])
    if plaintext.stat().st_size != size:
        raise ValueError("Sercomm decrypted payload size does not match its header")
    with plaintext.open("rb") as stream:
        prefix = stream.read(160)
        compressed = scratch / f"sercomm-rootfs-{depth}.gz"
        with compressed.open("wb") as output:
            _copy_limited(_LimitedReader(stream, size - len(prefix)), output)
    digest = hashlib.sha256()
    with compressed.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    with compressed.open("rb") as stream:
        gzip_magic = stream.read(2)
    if len(prefix) != 160 or prefix[0x80:0xA0] != digest.digest() or gzip_magic != b"\x1f\x8b":
        raise ValueError("Sercomm payload checksum or gzip stream is invalid")
    try:
        return _extract(compressed, rootfs, scratch, depth + 1)
    except ValueError as error:
        nested = scratch / f"decompressed-{depth + 1}"
        if str(error) == "No recognizable OpenWrt rootfs in supported firmware formats":
            reconstructed = _sercomm_cpj_uimage(nested, scratch, depth + 1)
            if reconstructed:
                try:
                    return _extract(reconstructed, rootfs, scratch, depth + 1)
                except (OSError, RuntimeError, ValueError, tarfile.TarError) as nested_error:
                    raise ValueError(
                        "Sercomm CPJ wrapper, partition checksums and reconstructed uImage verified; "
                        f"rootfs extraction failed: {nested_error}"
                    ) from nested_error
        raise


def _sercomm_cpj_uimage(path, scratch, depth):
    path = Path(path)
    if not path.is_file() or path.stat().st_size < 8 or path.stat().st_size > MAX_DECOMPRESSED_BYTES:
        return None

    records = []
    offset = 0
    for expected_name in ("kernel2", "rootfs2", "kernel", "rootfs"):
        with path.open("rb") as stream:
            stream.seek(offset)
            tag = stream.read(160)
        if len(tag) != 160:
            return None
        name, raw_size, version, reserved, rootfs_version = (
            tag[index:index + 32].split(b"\0", 1)[0]
            for index in range(0, 160, 32)
        )
        if (name.decode("ascii", errors="replace") != expected_name
                or not re.fullmatch(rb"[0-9]{1,31}", raw_size)
                or version != b"1001" or reserved or rootfs_version):
            return None
        size = int(raw_size)
        if size > path.stat().st_size - offset - 160:
            return None
        records.append((offset + 160, size))
        offset += 160 + size
    if offset != path.stat().st_size:
        return None

    kernel2_at, kernel2_size = records[0]
    rootfs2_at, rootfs2_size = records[1]
    kernel1_at, kernel1_size = records[2]
    rootfs1_at, rootfs1_size = records[3]
    if kernel2_size < 256 or kernel1_size < 256:
        return None
    if _cpj_kernel_header(path, kernel2_at, kernel2_size, rootfs2_at, rootfs2_size) is False:
        return None
    if _cpj_kernel_header(path, kernel1_at, kernel1_size, rootfs1_at, rootfs1_size) is False:
        return None

    output = scratch / f"sercomm-reconstructed-uimage-{depth}.bin"
    with output.open("wb") as dst:
        for start, size in ((kernel2_at + 256, kernel2_size - 256), (rootfs2_at, rootfs2_size)):
            with path.open("rb") as src:
                src.seek(start)
                remaining = size
                while remaining:
                    block = src.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ValueError("Truncated Sercomm CPJ partition data")
                    dst.write(block)
                    remaining -= len(block)
    _expand_mips_lzma_uimage(output, scratch, depth)
    return output


def _cpj_kernel_header(path, kernel_at, kernel_size, rootfs_at, rootfs_size):
    with Path(path).open("rb") as stream:
        stream.seek(kernel_at)
        header = bytearray(stream.read(256))
    if len(header) != 256 or header[:4] != b"Ser\0":
        return False
    expected_header_crc = struct.unpack_from("<I", header, 8)[0]
    stored_kernel_size = struct.unpack_from("<I", header, 0x14)[0]
    stored_kernel_crc = struct.unpack_from("<I", header, 0x18)[0]
    stored_rootfs_size = struct.unpack_from("<I", header, 0x2c)[0]
    stored_rootfs_crc = struct.unpack_from("<I", header, 0x30)[0]
    check = bytearray(header)
    check[:4] = b"\xff" * 4
    check[8:12] = b"\xff" * 4
    if zlib.crc32(check) & 0xFFFFFFFF != expected_header_crc:
        return False
    if stored_kernel_size != kernel_size - 256 or stored_rootfs_size != rootfs_size:
        return False
    if _crc32_range(path, kernel_at + 256, stored_kernel_size) != stored_kernel_crc:
        return False
    return _crc32_range(path, rootfs_at, rootfs_size) == stored_rootfs_crc


class _LimitedReader:
    def __init__(self, stream, limit):
        self.stream = stream
        self.remaining = limit

    def read(self, size=-1):
        if self.remaining <= 0:
            return b""
        if size < 0 or size > self.remaining:
            size = self.remaining
        block = self.stream.read(size)
        self.remaining -= len(block)
        return block


def squashfs_magic(path, start=0):
    return find_magic(path, (b"hsqs", b"sqsh"), start)


def _ext4_offsets(path):
    size = Path(path).stat().st_size
    for magic_at in _iter_magic_offsets(path, b"\x53\xef", 1080):
        base = magic_at - 1080
        if base < 0 or base + 2048 > size:
            continue
        with Path(path).open("rb") as stream:
            stream.seek(base + 1024)
            superblock = stream.read(1024)
        if len(superblock) != 1024 or superblock[56:58] != b"\x53\xef":
            continue
        inode_count, block_count = struct.unpack_from("<II", superblock, 0)
        log_block_size = struct.unpack_from("<I", superblock, 24)[0]
        blocks_per_group, inodes_per_group = struct.unpack_from("<II", superblock, 32)
        inode_size = struct.unpack_from("<H", superblock, 88)[0]
        incompat = struct.unpack_from("<I", superblock, 96)[0]
        if incompat & 0x80:
            block_count |= struct.unpack_from("<I", superblock, 0x150)[0] << 32
        if (not inode_count or not block_count or log_block_size > 6 or not blocks_per_group
                or not inodes_per_group or inode_size < 128 or inode_size & (inode_size - 1)
                or inode_size > (1024 << log_block_size)
                or block_count * (1024 << log_block_size) > size - base):
            continue
        yield base


def _iter_magic_offsets(path, magic, start=0):
    carry = b""
    with Path(path).open("rb") as stream:
        position, size = start, Path(path).stat().st_size
        sparse = hasattr(os, "SEEK_DATA") and hasattr(os, "SEEK_HOLE")
        while position < size:
            if sparse:
                try:
                    data_start = os.lseek(stream.fileno(), position, os.SEEK_DATA)
                except OSError as error:
                    if error.errno == errno.ENXIO:
                        return
                    if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
                        raise
                    sparse = False
                    data_start = position
                if data_start > position:
                    carry = b""
                try:
                    extent_end = os.lseek(stream.fileno(), data_start, os.SEEK_HOLE) if sparse else size
                except OSError as error:
                    if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
                        raise
                    sparse = False
                    extent_end = size
            else:
                data_start, extent_end = position, size
            stream.seek(data_start)
            while stream.tell() < extent_end:
                block = stream.read(min(1024 * 1024, extent_end - stream.tell()))
                if not block:
                    break
                data = carry + block
                base = stream.tell() - len(block) - len(carry)
                cursor = 0
                while (offset := data.find(magic, cursor)) >= 0:
                    yield base + offset
                    cursor = offset + 1
                carry = data[-len(magic) + 1:]
            if extent_end <= position:
                break
            position = extent_end


def _run(args):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} failed ({result.returncode})")
    return result.stdout


def _root_candidate(path):
    root = Path(path)
    if root.is_symlink() or not root.is_dir():
        return False
    for marker in ("etc/openwrt_release", "lib/apk/db/installed", "usr/lib/opkg/status"):
        current = root
        parts = Path(marker).parts
        for index, part in enumerate(parts):
            current = current / part
            try:
                mode = current.lstat().st_mode
            except (FileNotFoundError, NotADirectoryError):
                break
            if stat.S_ISLNK(mode):
                break
            if index < len(parts) - 1 and not stat.S_ISDIR(mode):
                break
        else:
            if stat.S_ISREG(mode):
                return True
    return False


def _verified_root(path):
    if not _root_candidate(path):
        raise ValueError(f"Extracted payload has no recognizable OpenWrt rootfs markers: {path}")
    return path


def _is_tar(path):
    with Path(path).open("rb") as stream:
        header = stream.read(512)
    return any(header) and tarfile.is_tarfile(path)


def _extract_tar(archive, destination):
    members = archive.getmembers()
    if sum(member.size for member in members if member.isfile()) > MAX_DECOMPRESSED_BYTES:
        raise ValueError(f"Tar rootfs exceeds {MAX_DECOMPRESSED_BYTES} decompressed bytes")
    for member in members:
        name = member.name.replace("\\", "/")
        if name.startswith("/") or PureWindowsPath(name).drive or ".." in PurePosixPath(name).parts:
            raise ValueError(f"Unsafe tar member: {member.name}")
        if member.issym() or member.islnk():
            link = member.linkname.replace("\\", "/")
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link) if member.issym() else link)
            if link.startswith("/") or PureWindowsPath(link).drive or target == ".." or target.startswith("../"):
                raise ValueError(f"Unsafe tar link: {member.name} -> {member.linkname}")
    if sys.version_info >= (3, 12):
        def safe_metadata(member, _):
            member.uid = member.gid = None
            member.uname = member.gname = None
            if member.mode is not None:
                member.mode &= 0o777
            return member
        archive.extractall(destination, members=members, filter=safe_metadata)
    else:
        archive.extractall(destination, members=members)


def _copy_limited(source, destination):
    total = materialized = 0
    while block := source.read(1024 * 1024):
        total += len(block)
        if total > MAX_DECOMPRESSED_BYTES:
            raise ValueError(f"Decompressed data exceeds {MAX_DECOMPRESSED_BYTES} bytes")
        if not any(block):
            destination.seek(len(block), 1)
        else:
            materialized += len(block)
            if materialized > MAX_MATERIALIZED_BYTES:
                raise ValueError(f"Decompressed image contains more than {MAX_MATERIALIZED_BYTES} non-sparse bytes")
            destination.write(block)
    destination.truncate(total)


def _decompress(args, destination):
    with destination.open("wb") as output:
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            _copy_limited(process.stdout, output)
        except BaseException:
            process.kill()
            process.communicate()
            raise
        _, stderr = process.communicate()
    if process.returncode:
        raise RuntimeError(stderr.decode(errors="replace").strip() or f"{args[0]} decompression failed")


def _copy_prefix(source, destination, size):
    with Path(source).open("rb") as src, Path(destination).open("wb") as dst:
        remaining = size
        while remaining:
            block = src.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Firmware ended while copying compressed payload")
            dst.write(block)
            remaining -= len(block)


def _copy_prefix_range(source, destination, offset):
    with Path(source).open("rb") as src, Path(destination).open("wb") as dst:
        src.seek(offset)
        while block := src.read(1024 * 1024):
            dst.write(block)


def _copy_range(source, destination, offset, size):
    with Path(source).open("rb") as src, Path(destination).open("wb") as dst:
        src.seek(offset)
        remaining = size
        while remaining:
            block = src.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Firmware ended while copying uImage payload")
            dst.write(block)
            remaining -= len(block)


def _extract_squashfs(image, scratch, depth):
    offsets = []
    start = 0
    while len(offsets) < 32:
        offset = squashfs_magic(image, start)
        if offset is None:
            break
        offsets.append(offset)
        start = offset + 4
    for index, offset in enumerate(offsets):
        candidate = scratch / f"squashfs-root-{depth}-{index}"
        args = ["unsquashfs", "-no-progress", "-d", str(candidate)]
        if offset:
            args += ["-offset", str(offset)]
        try:
            command(args + [str(image)])
        except (OSError, RuntimeError):
            continue
        if _root_candidate(candidate):
            return candidate
    return None


def _extract_ext4(image, scratch, depth):
    for index, offset in enumerate(_ext4_offsets(image)):
        source = Path(image)
        if offset:
            source = scratch / f"ext4-image-{depth}-{index}.img"
            with Path(image).open("rb") as src, source.open("wb") as dst:
                src.seek(offset)
                _copy_limited(src, dst)
        candidate = scratch / f"ext4-root-{depth}-{index}"
        candidate.mkdir()
        try:
            _run(["debugfs", "-R", f"rdump / {candidate}", str(source)])
        except (OSError, RuntimeError):
            continue
        if _root_candidate(candidate):
            return candidate
    return None


def _extract_ubi(image, rootfs, scratch, depth):
    if find_magic(image, (b"UBI#", b"\x31\x18\x10\x06")) is None:
        return None
    extractors = ("ubireader_extract_files", "ubireader_extract_images")
    for index, extractor in enumerate(extractors):
        extracted = scratch / f"ubi-root-{depth}-{index}"
        extracted.mkdir()
        args = [extractor]
        if extractor == "ubireader_extract_images":
            args += ["-u", "UBIFS"]
        try:
            _run(args + ["-o", str(extracted), str(image)])
        except (OSError, RuntimeError):
            continue
        candidates = ([extracted] if _root_candidate(extracted) else []) + [
            item for item in extracted.rglob("*") if item.is_dir() and _root_candidate(item)]
        if candidates:
            return candidates[0] if len(candidates) == 1 else None
        for item in sorted(extracted.rglob("*")):
            if not item.is_file():
                continue
            try:
                return _extract(item, rootfs, scratch, depth + 1)
            except (OSError, EOFError, RuntimeError, ValueError, tarfile.TarError):
                continue
    return None


def _fit_payloads(image, scratch):
    mode = "flat_dt"
    try:
        listing = command(["dumpimage", "-T", mode, "-l", str(image)])
    except (OSError, RuntimeError):
        mode = None
        try:
            listing = command(["dumpimage", "-l", str(image)])
        except (OSError, RuntimeError):
            return []
    records = []
    record = None
    for line in listing.splitlines():
        line = line.strip()
        match = re.match(r"Image\s+(\d+)\s+\(([^)]*)\)", line)
        if match:
            record = {"position": int(match.group(1)), "name": match.group(2).lower(), "details": []}
            records.append(record)
        elif record is not None:
            record["details"].append(line.lower())
    records.sort(key=lambda item: (
        0 if "rootfs" in item["name"] else
        1 if any("filesystem image" in line for line in item["details"]) else 2,
        item["position"],
    ))
    payloads = []
    for item in records:
        position = item["position"]
        payload = scratch / f"fit-{position}.bin"
        args = ["dumpimage"] + (["-T", mode] if mode else []) + ["-p", str(position), "-o", str(payload), str(image)]
        result = subprocess.run(args,
                                capture_output=True, text=True, errors="replace")
        if result.returncode == 0 and payload.is_file():
            payloads.append(payload)
    return payloads


def _extract(image, rootfs, scratch, depth=0):
    if depth > 8:
        raise ValueError("Firmware container nesting exceeds 8 levels")
    image = Path(image)
    rootfs.mkdir(parents=True, exist_ok=True)

    # OpenWrt emits compressed rootfs archives and compressed whole-device images.
    with image.open("rb") as stream:
        magic = stream.read(8)
    sercomm = _sercomm_header(image)
    if sercomm:
        return _extract_sercomm(image, rootfs, scratch, depth, *sercomm)
    if magic[:2] == b"\x1f\x8b":
        expanded = scratch / f"decompressed-{depth}"
        payload_end = _fwtool_data_end(image)
        compressed = image
        if payload_end < image.stat().st_size:
            compressed = scratch / f"gzip-payload-{depth}.gz"
            _copy_prefix(image, compressed, payload_end)
        with gzip.open(compressed, "rb") as src, expanded.open("wb") as dst:
            _copy_limited(src, dst)
        return _extract(expanded, rootfs, scratch, depth + 1)
    if magic[:4] == b"\x28\xb5\x2f\xfd":
        expanded = scratch / f"decompressed-{depth}"
        payload_end = _fwtool_data_end(image)
        compressed = image
        if payload_end < image.stat().st_size:
            compressed = scratch / f"zstd-payload-{depth}.zst"
            _copy_prefix(image, compressed, payload_end)
        _decompress(["zstd", "-dc", str(compressed)], expanded)
        return _extract(expanded, rootfs, scratch, depth + 1)
    if magic[:6] == b"\xfd7zXZ\0":
        expanded = scratch / f"decompressed-{depth}"
        payload_end = _fwtool_data_end(image)
        compressed = image
        if payload_end < image.stat().st_size:
            compressed = scratch / f"xz-payload-{depth}.xz"
            _copy_prefix(image, compressed, payload_end)
        _decompress(["xz", "-dc", str(compressed)], expanded)
        return _extract(expanded, rootfs, scratch, depth + 1)

    if magic[:4] == b"\x27\x05\x19\x56":
        expanded = _expand_mips_lzma_uimage(image, scratch, depth)
        cpio_at = find_magic(expanded, (b"070701", b"070702", b"070707"))
        if cpio_at is not None:
            archive = scratch / f"uimage-initramfs-{depth}.cpio"
            _copy_prefix_range(expanded, archive, cpio_at)
            try:
                return _extract(archive, rootfs, scratch, depth + 1)
            except (OSError, RuntimeError, ValueError):
                pass
        try:
            return _extract(expanded, rootfs, scratch, depth + 1)
        except ValueError as error:
            if str(error) != "No recognizable OpenWrt rootfs in supported firmware formats":
                raise
            for candidate in _embedded_lzma_streams(expanded, scratch, depth + 1):
                try:
                    return _extract(candidate, rootfs, scratch, depth + 2)
                except (OSError, RuntimeError, ValueError, tarfile.TarError):
                    continue
            result = _extract_squashfs(image, scratch, depth)
            if result:
                return _verified_root(result)
            raise

    if _is_tar(image):
        archive_dir = scratch / f"tar-{depth}"
        archive_dir.mkdir()
        with tarfile.open(image, "r:*") as archive:
            _extract_tar(archive, archive_dir)
        candidates = ([archive_dir] if _root_candidate(archive_dir) else []) + [
            item for item in archive_dir.rglob("*") if item.is_dir() and _root_candidate(item)]
        if candidates:
            return candidates[0]
        members = [item for item in archive_dir.rglob("*") if item.is_file()]
        for member in members:
            try:
                result = _extract(member, rootfs, scratch, depth + 1)
                return _verified_root(result)
            except (OSError, RuntimeError, ValueError, tarfile.TarError):
                continue
        raise ValueError("Tar archive contains no recognizable OpenWrt rootfs")

    if magic[:6] in (b"070701", b"070702", b"070707"):
        cpio_dir = scratch / f"cpio-{depth}"
        cpio_dir.mkdir()
        with image.open("rb") as source:
            result = subprocess.run(["cpio", "-idm", "--no-absolute-filenames"], cwd=cpio_dir, stdin=source,
                                    capture_output=True, text=True, errors="replace")
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f"cpio failed ({result.returncode})")
        return _verified_root(cpio_dir)

    if magic[:4] == b"\xd0\x0d\xfe\xed":
        fit_scratch = scratch / f"fit-{depth}"
        fit_scratch.mkdir(exist_ok=True)
        for payload in _fit_payloads(image, fit_scratch):
            candidate_root = fit_scratch / f"root-{payload.stem}"
            try:
                result = _extract(payload, candidate_root, scratch, depth + 1)
                if _root_candidate(result):
                    return result
            except (OSError, RuntimeError, ValueError, tarfile.TarError):
                continue

    if magic[:4] == b"UBI#":
        result = _extract_ubi(image, rootfs, scratch, depth)
        if result:
            return result

    result = _extract_squashfs(image, scratch, depth)
    if result:
        return result

    erofs_offset = find_magic(image, (b"\xe2\xe1\xf5\xe0",), 1024)
    if erofs_offset is not None:
        base = erofs_offset - 1024
        source = image
        if base:
            source = scratch / f"erofs-{depth}.img"
            with image.open("rb") as src, source.open("wb") as dst:
                src.seek(base)
                _copy_limited(src, dst)
        candidate = scratch / f"erofs-root-{depth}"
        candidate.mkdir()
        try:
            _run(["fsck.erofs", f"--extract={candidate}", str(source)])
        except (OSError, RuntimeError):
            pass
        else:
            if _root_candidate(candidate):
                return candidate

    result = _extract_ext4(image, scratch, depth)
    if result:
        return result

    jffs2_offset = find_magic(image, (b"\x85\x19", b"\x19\x85"))
    if jffs2_offset is not None:
        source = image
        if jffs2_offset:
            source = scratch / f"jffs2-{depth}.img"
            with image.open("rb") as src, source.open("wb") as dst:
                src.seek(jffs2_offset)
                _copy_limited(src, dst)
        jffs2_root = scratch / f"jffs2-root-{depth}"
        try:
            _run(["jefferson", str(source), "-d", str(jffs2_root)])
        except (OSError, RuntimeError):
            pass
        else:
            if _root_candidate(jffs2_root):
                return jffs2_root

    if magic[:4] != b"UBI#":
        result = _extract_ubi(image, rootfs, scratch, depth)
        if result:
            return result

    raise ValueError("No recognizable OpenWrt rootfs in supported firmware formats")


def extract(image, destination):
    image, destination = Path(image), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    scratch = destination / "extract-work"
    scratch.mkdir(exist_ok=True)
    rootfs = destination / "rootfs"
    result = _extract(image, rootfs, scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        print(extract(args.image, args.destination))
        return 0
    except (OSError, ValueError, RuntimeError, tarfile.TarError) as error:
        parser.exit(1, f"FAIL | rootfs extraction | {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
