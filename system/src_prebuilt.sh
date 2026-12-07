#!/usr/bin/env bash
# file: system/src_prebuilt.sh
# Called after the normal Source Builder configuration has been resolved.

source_prebuilt_error() {
    printf '[PREBUILT] %s\n' "$*" >&2
    return 1
}

source_prebuilt_https() {
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 20 --max-time 900 --retry 2 --output "$2" "$1"
}

source_prebuilt_release_manifest() {
    local origin="$1" work="$2" signer
    local key_url='https://raw.githubusercontent.com/openwrt/keyring/fbae29d730f81c892f52e0ff00fe867444aeeae6/gpg/0x1D53D1877742E911.asc'
    # Git Bash/MSYS: mkdir -m creates the directory, then fails to chmod it.
    (umask 077 && mkdir -- "$work") || return 1
    chmod 700 -- "$work" || return 1
    source_prebuilt_https "$key_url" "$work/release.asc" &&
        source_prebuilt_https "$origin/sha256sums" "$work/sha256sums" &&
        source_prebuilt_https "$origin/sha256sums.asc" "$work/sha256sums.asc" || return 1
    gpg --no-options --batch --homedir "$work" --dearmor --output "$work/release.gpg" "$work/release.asc" || return 1
    signer=$(gpg --no-options --batch --homedir "$work" --no-default-keyring --keyring "$work/release.gpg" \
        --status-fd 1 --verify "$work/sha256sums.asc" "$work/sha256sums") || return 1
    awk '$1 == "[GNUPG:]" && $2 == "VALIDSIG" &&
         $NF == "8A8BC12F46B836C0F9CDB36F1D53D1877742E911" { valid = 1 }
         END { if (!valid) exit 1; print "gpg:8A8BC12F46B836C0F9CDB36F1D53D1877742E911" }' <<< "$signer" > "$work/signer"
}

source_prebuilt_platform() {
    local repository="${SRC_REPO%/}"
    repository="${repository%.git}"
    case "$repository" in
        https://github.com/openwrt/openwrt|https://github.com/immortalwrt/immortalwrt)
            ;;
        *)
            source_prebuilt_error "No official prebuilt metadata provider for $repository."
            return 1
            ;;
    esac
    [[ "$SRC_BRANCH" =~ ^v[0-9]{2}\.[0-9]{2}\.[0-9]+$ &&
       "$SRC_TARGET" =~ ^[a-z0-9_]+$ && "$SRC_SUBTARGET" =~ ^[a-z0-9_]+$ &&
       "$(uname -m)" == x86_64 ]] || {
        source_prebuilt_error "Prebuilt resolution requires a versioned release tag and an x86_64 host (ref=$SRC_BRANCH)."
        return 1
    }
    PREBUILT_FAMILY=openwrt
    PREBUILT_RELEASE="${SRC_BRANCH#v}"
    PREBUILT_GIT_URL="$repository.git"
    PREBUILT_ORIGIN="https://downloads.openwrt.org/releases/$PREBUILT_RELEASE/targets/$SRC_TARGET/$SRC_SUBTARGET"
    PREBUILT_TOOLCHAIN_PREFIX="openwrt-toolchain-$PREBUILT_RELEASE-$SRC_TARGET-${SRC_SUBTARGET}_gcc-"
    if [[ "$repository" == https://github.com/immortalwrt/immortalwrt ]]; then
        PREBUILT_FAMILY=immortalwrt
        PREBUILT_ORIGIN="https://downloads.immortalwrt.org/releases/$PREBUILT_RELEASE/targets/$SRC_TARGET/$SRC_SUBTARGET"
        PREBUILT_TOOLCHAIN_PREFIX="immortalwrt-toolchain-$PREBUILT_RELEASE-$SRC_TARGET-${SRC_SUBTARGET}_gcc-"
    fi
}

source_prebuilt_verify_immortal_manifest() {
    local origin="$1" work="$2" signer signer_id key_url
    local keyring_commit='14e1f88b521f6466dfcc06b055646cfa25e8e02f'
    # Git Bash/MSYS: mkdir -m creates the directory, then fails to chmod it.
    (umask 077 && mkdir -- "$work") || return 1
    chmod 700 -- "$work" || return 1
    source_prebuilt_https "$origin/sha256sums" "$work/sha256sums" &&
        source_prebuilt_https "$origin/sha256sums.sig" "$work/sha256sums.sig" || return 1
    IFS= read -r signer < "$work/sha256sums.sig"
    [[ "$signer" =~ ^untrusted\ comment:\ signed\ by\ key\ ([0-9a-f]{16})$ ]] || return 1
    signer_id="${BASH_REMATCH[1]}"
    key_url="https://raw.githubusercontent.com/immortalwrt/keyring/$keyring_commit/usign/$signer_id"
    source_prebuilt_https "$key_url" "$work/release.pub" || return 1
    IFS= read -r signer < "$work/release.pub"
    [[ "$signer" == 'untrusted comment: Public usign key'* ]] || return 1
    python3 -B - "$work/release.pub" "$work/release.der" "$work/signature.raw" "$signer_id" <<'PY'
import base64
import sys
from pathlib import Path

key_path, der_path, signature_path = map(Path, sys.argv[1:4])
expected_id = bytes.fromhex(sys.argv[4])
key_lines = key_path.read_text(encoding="ascii").splitlines()
signature_lines = Path(key_path.parent / "sha256sums.sig").read_text(encoding="ascii").splitlines()
if len(key_lines) != 2 or len(signature_lines) != 2:
    raise SystemExit("unexpected usign key/signature format")
key_record = base64.b64decode(key_lines[1], validate=True)
signature_record = base64.b64decode(signature_lines[1], validate=True)
prefix = b"Ed" + expected_id
if not key_record.startswith(prefix) or not signature_record.startswith(prefix):
    raise SystemExit("usign key ID does not match the signed manifest")
key = key_record[len(prefix):]
signature = signature_record[len(prefix):]
if len(key) != 32 or len(signature) != 64:
    raise SystemExit("unexpected Ed25519 key/signature size")
# DER SubjectPublicKeyInfo prefix for an Ed25519 public key.
der_path.write_bytes(bytes.fromhex("302a300506032b6570032100") + key)
signature_path.write_bytes(signature)
PY
    [[ -s "$work/release.der" && -s "$work/signature.raw" ]] || return 1
    openssl pkey -pubin -inform DER -in "$work/release.der" -out "$work/release.pem" >/dev/null 2>&1 &&
        openssl pkeyutl -verify -pubin -inkey "$work/release.pem" -rawin \
            -in "$work/sha256sums" -sigfile "$work/signature.raw" >/dev/null 2>&1 &&
        printf 'usign:%s\n' "$signer_id" > "$work/signer"
}

source_prebuilt_verify_release_manifest() {
    local origin="$1" work="$2"
    case "${PREBUILT_FAMILY:-}" in
        openwrt) source_prebuilt_release_manifest "$origin" "$work" ;;
        immortalwrt) source_prebuilt_verify_immortal_manifest "$origin" "$work" ;;
        *) return 1 ;;
    esac
}

source_prebuilt_manifest_has() {
    awk -v file="$2" -v hash="$3" '
        $2 == "*" file || $2 == file { count++; matched = ($1 == hash) }
        END { exit !(count == 1 && matched) }
    ' "$1"
}

source_prebuilt_find_archive() {
    local sums="$1" kind="$2" prefix="$3"
    awk -v kind="$kind" -v prefix="$prefix" '
        NF == 2 && length($1) == 64 && $1 !~ /[^0-9a-f]/ {
            name = $2
            sub(/^\*/, "", name)
            if (kind == "llvm")
                match_name = name ~ /^llvm-bpf-[0-9.]+\.Linux-x86_64\.tar\.(xz|zst)$/
            else
                match_name = index(name, prefix) == 1 &&
                    name ~ /^(openwrt|immortalwrt)-toolchain-[a-zA-Z0-9._-]+\.Linux-x86_64\.tar\.(xz|zst)$/
            if (match_name) { count++; selected = name " " $1 }
        }
        END { if (count != 1) exit 1; print selected }
    ' "$sums"
}

source_prebuilt_host_image() {
    # Enable an entry only after upstream producer provenance establishes
    # equivalence with the selected release and host build inputs.
    return 1
}

source_prebuilt_is_release() {
    source_prebuilt_platform >/dev/null 2>&1
}

source_prebuilt_resolve() {
    local host="${ROUTERFW_SRC_PREBUILT_HOST_TOOLS:-${SRC_PREBUILT_HOST_TOOLS:-}}"
    local cross="${ROUTERFW_SRC_PREBUILT_TOOLCHAIN:-${SRC_PREBUILT_TOOLCHAIN:-}}"
    local llvm="${ROUTERFW_SRC_PREBUILT_LLVM:-${SRC_PREBUILT_LLVM:-}}"
    local origin="$1" config="$2" package tag_ref refs commit kind problem
    local legacy="${SRC_PREBUILT_SOURCE_COMMIT:-}" failed=0 manifest_attempted=0

    source_prebuilt_platform || return 1
    origin="$PREBUILT_ORIGIN"

    # Preserve profiles that supplied a fixed set before component selectors existed.
    if [[ -n "$legacy" ]]; then
        [[ -z "${SRC_PREBUILT_HOST_IMAGE:-}" ]] || host=${host:-auto}
        [[ -z "${SRC_PREBUILT_TOOLCHAIN_FILE:-}" ]] || cross=${cross:-auto}
        [[ -z "${SRC_PREBUILT_LLVM_FILE:-}" ]] || llvm=${llvm:-auto}
        host=${host:-off} cross=${cross:-off} llvm=${llvm:-off}
    else
        host=${host:-auto} cross=${cross:-auto} llvm=${llvm:-auto}
    fi
    [[ "$host:$cross:$llvm" =~ ^(auto|off):(auto|off):(auto|off)$ ]] || {
        source_prebuilt_error 'Component selectors must be auto or off.'
        return 2
    }

    if [[ "$host" == off ]]; then SRC_PREBUILT_HOST_IMAGE=''; fi
    if [[ "$cross" == off ]]; then SRC_PREBUILT_TOOLCHAIN_FILE=''; fi
    if [[ "$llvm" == off ]]; then SRC_PREBUILT_LLVM_FILE=''; fi
    [[ "$host:$cross:$llvm" != off:off:off ]] || return 1
    source_prebuilt_is_release || {
        source_prebuilt_error 'Automatic use requires a supported numbered OpenWrt or ImmortalWrt release on x86_64.'
        return 1
    }
    if [[ -z "$legacy" ]]; then
        if [[ -n "${SRC_PREBUILT_HOST_IMAGE:-}${SRC_PREBUILT_TOOLCHAIN_FILE:-}${SRC_PREBUILT_LLVM_FILE:-}" ]]; then
            source_prebuilt_error 'A manual artifact override requires its source commit.'
            return 2
        fi
    fi
    tag_ref="refs/tags/$SRC_BRANCH"
        refs=$(git -c http.lowSpeedLimit=1 -c http.lowSpeedTime=30 ls-remote --exit-code \
            "$PREBUILT_GIT_URL" "$tag_ref" "$tag_ref^{}") || return 1
        commit=$(awk -v ref="$tag_ref" '
            $2 == ref { direct = $1 }
            $2 == ref "^{}" { peeled = $1 }
            END { print (peeled ? peeled : direct) }
        ' <<< "$refs")
        [[ "$commit" == "$SOURCE_COMMIT" && "$commit" =~ ^[a-f0-9]{40}$ ]] || {
            source_prebuilt_error 'The checkout does not match the official release tag.'
            return 1
        }
    [[ -z "$legacy" || "$legacy" == "$commit" ]] || return 1
    SRC_PREBUILT_SOURCE_COMMIT="$commit"

    if [[ "$host" == auto && -z "${SRC_PREBUILT_HOST_IMAGE:-}" ]]; then
        if ! SRC_PREBUILT_HOST_IMAGE=$(source_prebuilt_host_image "$SRC_BRANCH" "$SOURCE_COMMIT" "$SRC_TARGET/$SRC_SUBTARGET"); then
            source_prebuilt_error 'Host tools: no compatible OCI digest in the routerFW catalog.' || :
            failed=1
        fi
    fi

    for kind in cross llvm; do
        problem=''
        case "$kind" in
            cross)
                [[ "$cross" == auto ]] || continue
                if ! source_prebuilt_cross_toolchain_compatible requested "$config" ||
                    grep -Eq '^CONFIG_(EXTERNAL_TOOLCHAIN|NATIVE_TOOLCHAIN|TOOLCHAINOPTS|SDK|PACKAGE_TOOLCHAIN)=y$' "$config"; then
                    problem='configuration requires the internal toolchain'
                elif [[ -n "${SRC_PREBUILT_TOOLCHAIN_FILE:-}" ]]; then continue
                fi
                ;;
            llvm)
                [[ "$llvm" == auto ]] || continue
                if ! grep -Fxq CONFIG_NEED_BPF_TOOLCHAIN=y "$config" ||
                    ! grep -Eq '^CONFIG_BPF_TOOLCHAIN_(BUILD_LLVM|PREBUILT)=y$' "$config"; then
                    SRC_PREBUILT_LLVM_FILE=''
                    printf '%s\n' '[PREBUILT] LLVM/BPF: configuration does not request LLVM for BPF.'
                    continue
                fi
                [[ -z "${SRC_PREBUILT_LLVM_FILE:-}" ]] || continue
                ;;
        esac
        if [[ -z "$problem" ]]; then
            if (( manifest_attempted == 0 )); then
                manifest_attempted=1
                if source_prebuilt_verify_release_manifest "$origin" "$PREBUILT_MANIFEST_DIR/release"; then
                    touch "$PREBUILT_MANIFEST_DIR/verified" || return 2
                fi
            fi
            if [[ -f "$PREBUILT_MANIFEST_DIR/verified" ]] &&
                package=$(source_prebuilt_find_archive "$PREBUILT_MANIFEST_DIR/release/sha256sums" "$kind" \
                    "$PREBUILT_TOOLCHAIN_PREFIX"); then
                if [[ "$kind" == cross ]]; then
                    read -r SRC_PREBUILT_TOOLCHAIN_FILE SRC_PREBUILT_TOOLCHAIN_SHA256 <<< "$package"
                else
                    read -r SRC_PREBUILT_LLVM_FILE SRC_PREBUILT_LLVM_SHA256 <<< "$package"
                fi
            else
                problem='no unique compatible archive in a verified release manifest'
            fi
        fi
        if [[ -n "$problem" ]]; then
            source_prebuilt_error "$kind: $problem." || :
            failed=1
            if [[ "$kind" == cross ]]; then SRC_PREBUILT_TOOLCHAIN_FILE=''; fi
        fi
    done
    [[ "$PREBUILT_MODE" != required || "$failed" == 0 ]] || return 1
    [[ -n "${SRC_PREBUILT_HOST_IMAGE:-}${SRC_PREBUILT_TOOLCHAIN_FILE:-}${SRC_PREBUILT_LLVM_FILE:-}" ]]
}

source_prebuilt_select_and_prepare() {
    local status origin
    local PREBUILT_MANIFEST_DIR PREBUILT_VERIFIED_SUMS=''
    source_prebuilt_platform || return 1
    origin="$PREBUILT_ORIGIN"
    if [[ -e .routerfw-prebuilt-build || -L .routerfw-prebuilt-build ]]; then
        source_prebuilt_error 'Use a fresh workdir for prebuilt preparation. Verified downloads remain cached.'
        return 2
    fi
    PREBUILT_MANIFEST_DIR=$(mktemp -d) || return 2
    if source_prebuilt_resolve "$origin" .config; then
        if [[ -f "$PREBUILT_MANIFEST_DIR/verified" ]]; then
            PREBUILT_VERIFIED_SUMS="$PREBUILT_MANIFEST_DIR/release/sha256sums"
        fi
        while :; do
            if source_prepare_prebuilt; then
                status=0
                break
            else
                status=$?
            fi
            if [[ "$PREBUILT_MODE" != auto || -e .routerfw-prebuilt-build || -L .routerfw-prebuilt-build ]]; then
                break
            fi
            case "$status" in
                21) SRC_PREBUILT_HOST_IMAGE='' ;;
                22) SRC_PREBUILT_TOOLCHAIN_FILE='' ;;
                23) SRC_PREBUILT_LLVM_FILE='' ;;
                *) break ;;
            esac
            printf '%s\n' '[PREBUILT] Retrying with the remaining verified components after rollback.'
            status=1
            [[ -n "${SRC_PREBUILT_HOST_IMAGE:-}${SRC_PREBUILT_TOOLCHAIN_FILE:-}${SRC_PREBUILT_LLVM_FILE:-}" ]] || break
        done
    else
        status=$?
    fi
    rm -rf -- "$PREBUILT_MANIFEST_DIR" || return 2
    return "$status"
}

source_prebuilt_archive() (
    local url="$1" digest="$2" destination="$3" cache temporary unpacked cache_root digest_dir
    local source_snapshot destination_parent archive_name python_root
    local limit=1073741824
    # shellcheck disable=SC2034 # Referenced from the EXIT trap below.
    local destination_created=0
    umask 077
    source_snapshot=''
    unpacked=''
    trap 'status=$?; [[ -z "$source_snapshot" ]] || rm -f -- "$source_snapshot"; [[ -z "$unpacked" ]] || rm -f -- "$unpacked"; if (( status != 0 && destination_created )); then rm -rf -- "$destination"; fi' EXIT
    archive_name=${url##*/}
    [[ "$digest" =~ ^[0-9a-f]{64}$ && "$archive_name" =~ ^[A-Za-z0-9._+-]+\.tar\.(xz|zst)$ ]] || return 1
    [[ "$archive_name" != . && "$archive_name" != .. && ! -L dl ]] || return 1
    [[ -d dl ]] || { [[ ! -e dl ]] && mkdir -- dl; } || return 1
    cache_root=dl/.routerfw-prebuilt
    digest_dir="$cache_root/$digest"
    cache="$digest_dir/$archive_name"
    destination_parent=${destination%/*}
    [[ "$destination_parent" != "$destination" ]] || destination_parent=.
    python_root=$PWD
    if command -v cygpath >/dev/null 2>&1; then
        python_root=$(cygpath -w "$PWD") || return 1
    fi
    python3 -B - "$PWD" "$cache" "$destination" <<'PY' || return 1
import os
import stat
import sys

cwd, cache, destination = (os.path.abspath(value) for value in sys.argv[1:])
def under(path, root):
    return os.path.commonpath((path, root)) == root

def check_directory_chain(path, root, allow_missing):
    if not under(path, root):
        raise ValueError("managed path leaves its expected root")
    current = root
    relative = os.path.relpath(path, root)
    if relative == ".":
        parts = []
    else:
        parts = relative.split(os.sep)
    for part in parts:
        current = os.path.join(current, part)
        try:
            mode = os.lstat(current).st_mode
        except FileNotFoundError:
            if allow_missing:
                continue
            raise
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise ValueError("managed directory path contains a symlink or non-directory")

try:
    check_directory_chain(os.path.join(cwd, "dl"), cwd, True)
    check_directory_chain(os.path.dirname(cache), os.path.join(cwd, "dl"), True)
    if os.path.lexists(cache):
        mode = os.lstat(cache).st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
            raise ValueError("cached archive is not a regular file")
    if not under(destination, cwd) or os.path.lexists(destination):
        raise ValueError("extraction destination must be a new path inside the build tree")
    check_directory_chain(os.path.dirname(destination), cwd, False)
except (OSError, ValueError):
    sys.exit("unsafe prebuilt cache or extraction path")
PY
    for directory in dl "$cache_root" "$digest_dir"; do
        if [[ -L "$directory" || ( -e "$directory" && ! -d "$directory" ) ]]; then return 1; fi
        if [[ ! -d "$directory" ]]; then mkdir -- "$directory" || return 1; fi
    done
    [[ ! -L "$cache" && ( ! -e "$cache" || -f "$cache" ) ]] || return 1
    if [[ ! -f "$cache" ]] || ! printf '%s  %s\n' "$digest" "$cache" | sha256sum --check --status; then
        temporary=$(umask 077; mktemp "$digest_dir/download.XXXXXXXX") || return 1
        if ! (ulimit -f 1048576 && source_prebuilt_https "$url" "$temporary") ||
            ! printf '%s  %s\n' "$digest" "$temporary" | sha256sum --check --status ||
            ! mv -fT -- "$temporary" "$cache"; then
            rm -f -- "$temporary"
            return 1
        fi
    fi
    [[ $(stat -c %s -- "$cache") -le "$limit" ]] || return 1
    mkdir -- "$destination" || return 1
    # shellcheck disable=SC2034 # Read by the EXIT trap in this subshell.
    destination_created=1
    chmod 700 -- "$destination" || return 1
    source_snapshot=$(umask 077; mktemp "$destination_parent/.prebuilt-source.XXXXXXXX") || return 1
    unpacked=$(umask 077; mktemp "$destination_parent/.prebuilt-archive.XXXXXXXX") || return 1
    python3 -B - "$python_root" "$cache" "$source_snapshot" "$digest" "$limit" <<'PY' || return 1
import hashlib
import os
import stat
import sys

root, source, snapshot, expected = sys.argv[1:5]
root = os.path.abspath(root)
source = os.path.abspath(os.path.join(root, source))
snapshot = os.path.abspath(os.path.join(root, snapshot))
limit = int(sys.argv[5])
binary = getattr(os, "O_BINARY", 0)
fd = os.open(source, os.O_RDONLY | binary | getattr(os, "O_NOFOLLOW", 0))
try:
    source_info = os.fstat(fd)
    if not stat.S_ISREG(source_info.st_mode) or source_info.st_size > limit:
        sys.exit("cached archive is not a regular file")
    out = os.open(snapshot, os.O_WRONLY | os.O_TRUNC | binary | getattr(os, "O_NOFOLLOW", 0))
    digest = hashlib.sha256()
    copied = 0
    try:
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            copied += len(block)
            if copied > limit:
                sys.exit("cached archive exceeds the private copy size limit")
            digest.update(block)
            view = memoryview(block)
            while view:
                view = view[os.write(out, view):]
        os.fsync(out)
        os.fchmod(out, 0o400)
    finally:
        os.close(out)
finally:
    os.close(fd)
if copied != source_info.st_size:
    sys.exit(f"cached archive size changed while copying: before={source_info.st_size} copied={copied}")
if digest.hexdigest() != expected:
    sys.exit("cached archive digest changed while taking a private verified copy")
PY
    python3 -B - "$python_root" "$source_snapshot" "$unpacked" "$archive_name" <<'PY' || return 1
import posixpath
import os
from collections import deque
import subprocess
import tarfile
import sys

root, source, unpacked, archive_name = sys.argv[1:]
root = os.path.abspath(root)
source = os.path.abspath(os.path.join(root, source))
unpacked = os.path.abspath(os.path.join(root, unpacked))
decoder = "xz" if archive_name.endswith(".tar.xz") else "zstd" if archive_name.endswith(".tar.zst") else None
if not decoder:
    sys.exit("unsupported prebuilt archive compression")
with subprocess.Popen([decoder, "-dc", "--", source], stdout=subprocess.PIPE) as process:
    try:
        remaining = 4 * 1024**3
        with open(unpacked, "wb") as stream:
            while True:
                block = process.stdout.read(1024**2)
                if not block:
                    break
                remaining -= len(block)
                if remaining < 0:
                    sys.exit("prebuilt archive exceeds the expanded size limit")
                stream.write(block)
        if process.wait():
            sys.exit("prebuilt archive decompression failed")
    finally:
        if process.poll() is None:
            process.kill()

def safe(path):
    return bool(path) and not path.startswith("/") and ".." not in path.split("/")

def check_permissions(name, member):
    mode = member.mode
    if mode < 0 or mode & ~0o777:
        sys.exit(f"archive entry {name!r} has special or unsupported permission bits ({mode:04o})")
    if member.issym():
        # Symlink mode bits are not applied by Unix filesystems; reject special
        # bits above, but do not interpret the usual 0777 as writable content.
        return
    if mode & 0o022:
        sys.exit(f"archive entry {name!r} is group/world writable ({mode:04o})")
    if member.isdir() and mode & 0o500 != 0o500:
        sys.exit(f"archive directory {name!r} lacks owner read/search permissions ({mode:04o})")
    if (member.isfile() or member.islnk()) and mode & 0o400 != 0o400:
        sys.exit(f"archive file {name!r} lacks owner read permission ({mode:04o})")

entries = {}
links = {}
with tarfile.open(unpacked, "r:") as archive:
    for member in archive:
        name = posixpath.normpath(member.name)
        if (len(entries) >= 200000 or not safe(member.name) or name in ("", ".") or name in entries
                or not (member.isfile() or member.isdir() or member.issym() or member.islnk())
                or getattr(member, "sparse", None) is not None):
            sys.exit("unsupported prebuilt archive entry")
        check_permissions(name, member)
        entries[name] = member
        if member.issym() or member.islnk():
            target = member.linkname
            if not target or target.startswith("/"):
                sys.exit("invalid archive link target")
            if member.islnk() and not safe(target):
                sys.exit("archive link leaves the extraction root")
            links[name] = target

def check_symlink(name):
    resolved = name.split("/")[:-1]
    pending = deque(links[name].split("/"))
    hops = 1
    while pending:
        part = pending.popleft()
        if part in ("", "."):
            continue
        if part == "..":
            if not resolved:
                sys.exit("archive link leaves the extraction root")
            resolved.pop()
            continue
        path = "/".join(resolved + [part])
        entry = entries.get(path)
        if entry is not None and entry.issym():
            hops += 1
            if hops > 40:
                sys.exit("archive symlink chain exceeds the resolution limit")
            pending.extendleft(reversed(links[path].split("/")))
        else:
            resolved.append(part)

for name, member in entries.items():
    parent = posixpath.dirname(name)
    while parent:
        if parent in entries and not entries[parent].isdir():
            sys.exit("archive entry has a non-directory ancestor")
        parent = posixpath.dirname(parent)
    if member.issym():
        check_symlink(name)
    if member.islnk():
        target = entries.get(posixpath.normpath(links[name]))
        if target is None or not target.isfile():
            sys.exit("archive hardlink must reference a regular archive member")
        if member.mode != target.mode:
            sys.exit("archive hardlink permissions differ from its target")
PY
    tar --extract --file "$unpacked" --directory "$destination" --no-same-owner --same-permissions || return 1
    python3 -B - "$destination" "$unpacked" <<'PY'
import os
import posixpath
import stat
import tarfile
from pathlib import Path
import sys

root = Path(os.path.abspath(sys.argv[1]))
archive_path = sys.argv[2]
if root.is_symlink() or root.resolve(strict=True) != root:
    sys.exit("extraction destination changed or traverses a symlink")
if os.name == "posix" and stat.S_IMODE(os.lstat(root).st_mode) != 0o700:
    sys.exit("private extraction root permissions changed")
def fail(error):
    raise error

with tarfile.open(archive_path, "r:") as archive:
    for member in archive:
        name = posixpath.normpath(member.name)
        entry = root.joinpath(*name.split("/"))
        try:
            entry_stat = os.lstat(entry)
        except OSError as error:
            raise SystemExit(f"extracted archive entry is missing: {name}") from error
        if member.isdir():
            valid_type = stat.S_ISDIR(entry_stat.st_mode)
        elif member.isfile():
            valid_type = stat.S_ISREG(entry_stat.st_mode)
        elif member.issym():
            valid_type = stat.S_ISLNK(entry_stat.st_mode)
        else:
            valid_type = stat.S_ISREG(entry_stat.st_mode)
        if not valid_type:
            sys.exit(f"extracted archive entry type changed: {name}")
        if os.name == "posix" and not member.issym():
            actual_mode = stat.S_IMODE(entry_stat.st_mode)
            if actual_mode != member.mode:
                sys.exit(f"extracted permission mode mismatch: {name}")
        if member.islnk() and os.name == "posix":
            target = root.joinpath(*posixpath.normpath(member.linkname).split("/"))
            if not os.path.samefile(entry, target):
                sys.exit(f"extracted hardlink target mismatch: {name}")

for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
    for name in dirs + files:
        entry = Path(directory) / name
        if entry.is_symlink():
            resolved = entry.resolve()
            if resolved != root and root not in resolved.parents:
                sys.exit("extracted archive link leaves the extraction root")
PY
)

source_prebuilt_check_oci() {
    python3 -B - "$@" <<'PY'
import hashlib
import json
import re
import sys
from pathlib import Path

root, expected = Path(sys.argv[1]), sys.argv[2]

def verify(descriptor):
    digest = descriptor["digest"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("unsupported OCI digest")
    path = root / "blobs" / "sha256" / digest.split(":")[1]
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    actual_size = path.stat().st_size
    if digest != f"sha256:{actual}" or actual_size != descriptor["size"]:
        raise ValueError(f"OCI blob {digest}: actual=sha256:{actual}, size={actual_size}, expected_size={descriptor['size']}")
    return path

try:
    manifests = json.loads((root / "index.json").read_text())["manifests"]
    if len(manifests) != 1 or manifests[0]["digest"] != expected:
        raise ValueError("expected the pinned linux/amd64 image manifest")
    manifest = json.loads(verify(manifests[0]).read_text())
    config = json.loads(verify(manifest["config"]).read_text())
    if (config["os"], config["architecture"]) != ("linux", "amd64"):
        raise ValueError("unsupported host tools image platform")
    for descriptor in manifest["layers"]:
        verify(descriptor)
except (OSError, ValueError, KeyError, TypeError) as error:
    sys.exit(f"[PREBUILT] OCI cache validation failed: {error}")
PY
}

source_prebuilt_unpack_host() (
    local image="$1" destination="$2" digest="${1##*@}" temporary='' attempt published=0
    local cache="dl/.routerfw-prebuilt/oci-${digest#sha256:}"
    mkdir -p -- dl/.routerfw-prebuilt || return 1
    exec 8>"$cache.lock" || return 1
    flock 8 || return 1
    if [[ ! -d "$cache" ]] || ! source_prebuilt_check_oci "$cache" "$digest"; then
        for attempt in 1 2 3; do
            temporary=$(mktemp -d dl/.routerfw-prebuilt/oci-download.XXXXXXXX) || return 1
            if skopeo --override-os linux --override-arch amd64 copy --preserve-digests \
                "docker://$image" "oci:$temporary:tools" &&
                source_prebuilt_check_oci "$temporary" "$digest"; then
                rm -rf -- "$cache" && mv -T -- "$temporary" "$cache" || return 1
                temporary=''
                published=1
                break
            fi
            printf '[PREBUILT] OCI copy/verification attempt %s/3 failed; discarding the temporary layout.\n' "$attempt" >&2
            rm -rf -- "$temporary" || return 1
            temporary=''
        done
        (( published == 1 )) || return 1
    fi
    umoci --log error unpack --rootless --image "$cache:tools" "$destination"
)

source_prebuilt_cross_toolchain_compatible() {
    local archive="$1" config="$2"
    [[ -z "$archive" ]] || ! grep -Fxq 'CONFIG_IB=y' "$config"
}

source_prebuilt_relocate_host_libtool_paths() {
    python3 -B - "$1" "$2" <<'PY'
import re
import sys
from pathlib import Path

host_tree = Path(sys.argv[1])
current = str(Path(sys.argv[2]).resolve()).replace("\\", "/")
pattern = re.compile(rb"(?P<prefix>/[^\s'\";=]+?/staging_dir/host)(?=/|[\s'\";=]|$)")
files, old_prefixes = [], set()
for path in host_tree.rglob("*.la"):
    if path.is_symlink() or not path.is_file():
        continue
    data = path.read_bytes()
    prefixes = {match.group("prefix").decode("utf-8") for match in pattern.finditer(data)}
    files.append((path, data, prefixes))
    old_prefixes.update(prefix for prefix in prefixes if prefix != current)

if any(not prefix.endswith("/openwrt/openwrt/openwrt/staging_dir/host")
       for prefix in old_prefixes):
    sys.exit("prebuilt host tools contain an unknown absolute libtool staging path")
if len(old_prefixes) > 1:
    sys.exit("prebuilt host tools contain multiple absolute libtool staging roots")
if old_prefixes:
    old = next(iter(old_prefixes)).encode("utf-8")
    new = current.encode("utf-8")
    changed = 0
    for path, data, prefixes in files:
        if old.decode("utf-8") in prefixes:
            path.write_bytes(data.replace(old, new))
            changed += 1
    print(f"[PREBUILT] Relocated libtool metadata in {changed} host libraries.")
PY
}

source_prebuilt_revision_matches() {
    local revision="$1" commit="$2" release_version
    [[ "$revision" =~ ^r[0-9]+(-[a-f0-9]{10,40})$ ]] || return 1
    # Official tagged source can carry a generated release revision in its
    # tracked version file. Upstream getver.sh uses it in preference to Git.
    if release_version=$(git show "$commit:version" 2>/dev/null); then
        [[ "$revision" == "$release_version" ]]
    else
        [[ "$commit" == "${revision#*-}"* ]]
    fi
}

source_prebuilt_archive_revision() {
    sed -nE 's/^REVISION:="(r[0-9]+-[a-f0-9]{10,40})"$/\1/p; s/^REVISION:=(r[0-9]+-[a-f0-9]{10,40})$/\1/p' "$1"
}

source_prebuilt_toolchain() {
    local base="$1" archive="$2" prefix gcc triple version libc release_root revision sysroot arch
    local -a candidates
    release_root="$base/${archive%.tar.*}"
    [[ -d "$release_root" && ! -L "$release_root" && -f "$release_root/version.mk" &&
       ! -L "$release_root/version.mk" ]] || return 1
    revision=$(source_prebuilt_archive_revision "$release_root/version.mk") || return 1
    if ! source_prebuilt_revision_matches "$revision" "$SOURCE_COMMIT"; then
        source_prebuilt_error 'Archive revision differs from the tagged source release version.'
        return 1
    fi
    candidates=("$release_root"/toolchain-*)
    [[ "${#candidates[@]}" == 1 && -d "${candidates[0]}/bin" ]] || return 1
    local toolchain="${candidates[0]}"
    # OpenWrt GCC specs append $STAGING_DIR/usr/include. An unset staging
    # directory can pick up native libc headers during the compiler probes.
    mkdir -- "$base/probe-staging" || return 1
    candidates=("$toolchain"/bin/*-openwrt-linux-musl*-gcc)
    [[ "${#candidates[@]}" == 1 && -x "${candidates[0]}" ]] || return 1
    gcc="${candidates[0]}"
    prefix="${gcc##*/}"
    prefix="${prefix%gcc}"
    triple=$("$gcc" -dumpmachine) || return 1
    version=$("$gcc" -dumpfullversion) || return 1
    arch=$(sed -n 's/^CONFIG_ARCH="\([^"]*\)"$/\1/p' .config)
    libc="${archive#*_gcc-}"
    libc="${libc#*_}"
    libc="${libc%%.*}"
    [[ -n "$arch" && "$triple-" == "$prefix" && "$triple" == "$arch"-openwrt-linux-musl* &&
       "$libc" =~ ^musl(_eabi)?$ && "$archive" == *"_gcc-${version}_${libc}."* &&
       "$toolchain" == *"/toolchain-$arch"*"_gcc-${version}_${libc}" ]] ||
        return 1
    sysroot=$("$gcc" -print-sysroot) || return 1
    sysroot=$(realpath -e -- "$sysroot") || return 1
    [[ -d "$sysroot" && ( "$sysroot" == "$toolchain" || "$sysroot" == "$toolchain/"* ) ]] || return 1
    grep -Fxq "CONFIG_GCC_VERSION=\"$version\"" .config || return 1
    grep -Fxq CONFIG_USE_MUSL=y .config || return 1
    [[ -x scripts/ext-toolchain.sh ]] || return 1
    printf 'int main(void) { return 0; }\n' |
        STAGING_DIR="$base/probe-staging" "$gcc" -x c - -o /dev/null || return 1
    printf '#include <iostream>\nint main() { std::cout << 1; }\n' |
        STAGING_DIR="$base/probe-staging" "${gcc%gcc}g++" -x c++ - -o /dev/null || return 1
    ./scripts/ext-toolchain.sh --toolchain "$toolchain" --overwrite-config --config "$SRC_TARGET/$SRC_SUBTARGET" ||
        return 1
    # ext-toolchain.sh discovers `libgcc_s.so` as well as `libgcc_s.so.N`.
    # The unversioned file is a GNU ld script used while linking; it is not a
    # runtime shared object. OpenWrt's external-toolchain package copies every
    # CONFIG_LIBGCC_FILE_SPEC match into /lib, so keep only versioned SONAMEs.
    local detected_libgcc_spec runtime_libgcc_spec
    detected_libgcc_spec=$(sed -n 's/^CONFIG_LIBGCC_FILE_SPEC="\([^"]*\)"$/\1/p' .config)
    runtime_libgcc_spec=$(source_prebuilt_libgcc_runtime_spec "$detected_libgcc_spec") || return 1
    [[ -n "$runtime_libgcc_spec" ]] || {
        source_prebuilt_error 'External toolchain has no versioned libgcc runtime shared object.'
        return 1
    }
    sed -i "/^CONFIG_LIBGCC_FILE_SPEC=/cCONFIG_LIBGCC_FILE_SPEC=\"$runtime_libgcc_spec\"" .config || return 1
    # Upstream also proposes package and feature defaults. Keep the profile's
    # existing selections and take only the detected compiler/library wiring.
    local settings='CONFIG_(EXTERNAL_TOOLCHAIN(_LIBC_USE_(MUSL|GLIBC))?|TOOLCHAIN_(ROOT|PREFIX)|TARGET_NAME|EXTERNAL_GCC_VERSION|LIB[A-Z]+_FILE_SPEC|LDD_FILE_SPEC|LDCONFIG_FILE_SPEC)'
    grep -E "^${settings}=" .config > "$base/settings" || return 1
    sed -E "/^(# )?${settings}[ =]/d" "$base/../original" > .config &&
        cat "$base/settings" >> .config && make defconfig || return 1
    grep -Fxq 'CONFIG_EXTERNAL_TOOLCHAIN=y' .config &&
        grep -Fxq 'CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL=y' .config &&
        grep -Fxq "CONFIG_TOOLCHAIN_ROOT=\"$toolchain\"" .config &&
        grep -Fxq "CONFIG_TOOLCHAIN_PREFIX=\"$prefix\"" .config &&
        grep -Fxq "CONFIG_EXTERNAL_GCC_VERSION=\"$version\"" .config &&
        grep -Fxq "CONFIG_LIBGCC_FILE_SPEC=\"$runtime_libgcc_spec\"" .config || return 1
    printf '%s\t%s\t%s\t%s\n' "$triple" "$version" "$revision" "$sysroot" > "$base/compiler"
}

source_prebuilt_libgcc_runtime_spec() {
    local token result='' mode
    local -A seen=()
    for token in $1; do
        # ext-toolchain.sh emits concrete paths rooted at ./; reject traversal,
        # whitespace and wildcard syntax instead of copying it into Kconfig.
        [[ "$token" =~ ^\./[A-Za-z0-9._+/-]+/libgcc_s\.so\.[0-9]+([.][0-9]+)*$ &&
           "$token" != *'/../'* && "$token" != *'//'* ]] || continue
        [[ -z "${seen[$token]:-}" ]] || continue
        seen[$token]=1
        result+="${result:+ }$token"
    done
    printf '%s\n' "$result"
}

source_prebuilt_config_check() {
    python3 -B - "$1" "$2" "${3:-unchanged}" <<'PY'
import re
import sys
from pathlib import Path

def settings(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        match = re.fullmatch(r'(CONFIG_[\w.-]+)=(.*)', line)
        if match:
            result[match[1]] = match[2]
        else:
            match = re.fullmatch(r'# (CONFIG_[\w.-]+) is not set', line)
            if match:
                result[match[1]] = "n"
    return result

before, after = map(settings, sys.argv[1:3])
phase = sys.argv[3]
expected = {
    "host": {"CONFIG_AUTOREMOVE": "y"},
    "llvm": {"CONFIG_USE_LLVM_BUILD": "n", "CONFIG_USE_LLVM_PREBUILT": "y",
             "CONFIG_BPF_TOOLCHAIN_BUILD_LLVM": "n", "CONFIG_BPF_TOOLCHAIN_PREBUILT": "y",
             "CONFIG_HAS_PREBUILT_LLVM_TOOLCHAIN": "y"},
    "cross": {"CONFIG_EXTERNAL_TOOLCHAIN": "y", "CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL": "y",
              "CONFIG_USE_EXTERNAL_LIBC": "y", "CONFIG_GDB": "n",
              "CONFIG_MUSL_DISABLE_CRYPT_SIZE_HACK": "n",
              "CONFIG_NEED_TOOLCHAIN": "n", "CONFIG_TOOLCHAIN_LIBC": '"musl"',
              "CONFIG_TOOLCHAIN_BIN_PATH": '"./usr/bin ./bin"',
              "CONFIG_TOOLCHAIN_INC_PATH": '"./usr/include ./include/fortify ./include"',
              "CONFIG_TOOLCHAIN_LIB_PATH": '"./usr/lib ./lib"'},
    "unchanged": {},
}[phase]
wiring = {"CONFIG_TARGET_NAME", "CONFIG_TOOLCHAIN_ROOT", "CONFIG_TOOLCHAIN_PREFIX",
          "CONFIG_EXTERNAL_GCC_VERSION", "CONFIG_LDD_FILE_SPEC", "CONFIG_LDCONFIG_FILE_SPEC"}

def allowed(key):
    value = after.get(key, "n")
    if key in expected:
        return value == expected[key] or (
            phase == "cross" and key in {"CONFIG_TOOLCHAIN_LIBC", "CONFIG_TOOLCHAIN_BIN_PATH",
                                        "CONFIG_TOOLCHAIN_INC_PATH", "CONFIG_TOOLCHAIN_LIB_PATH"}
            and key not in after)
    if phase == "cross" and re.fullmatch(r"CONFIG_LIB[A-Z_]+_ROOT_DIR", key):
        root = after.get("CONFIG_TOOLCHAIN_ROOT", "")
        return root.startswith('"/') and value == root
    return phase == "cross" and (key in wiring or re.fullmatch(r"CONFIG_LIB[A-Z]+_FILE_SPEC", key))

changed = [key for key in before.keys() | after.keys()
           if before.get(key, "n") != after.get(key, "n") and not allowed(key)]
if changed:
    sys.exit('Prebuilt configuration changes profile/build selections: ' + ', '.join(sorted(changed)))
PY
}

source_prebuilt_state_directory_safe() {
    [[ ! -L .routerfw-prebuilt-build &&
       ( ! -e .routerfw-prebuilt-build || -d .routerfw-prebuilt-build ) ]]
}

source_prepare_prebuilt() (
    local root="$PWD/.routerfw-prebuilt-build" stage='' complete=0 had_staging=0
    local origin archive
    local host="${SRC_PREBUILT_HOST_IMAGE:-}" cross="${SRC_PREBUILT_TOOLCHAIN_FILE:-}"
    local llvm="${SRC_PREBUILT_LLVM_FILE:-}" cross_sha="${SRC_PREBUILT_TOOLCHAIN_SHA256:-}"
    local llvm_sha="${SRC_PREBUILT_LLVM_SHA256:-}" pin="${SRC_PREBUILT_SOURCE_COMMIT:-}"
    if ! source_prebuilt_platform || [[ ! "$pin" =~ ^[0-9a-f]{40}$ || "$SOURCE_COMMIT" != "$pin" ]]; then
        source_prebuilt_error "Unsupported source identity: repo=${SRC_REPO%.git} ref=$SRC_BRANCH checked_out=$SOURCE_COMMIT pin=$pin host=$(uname -m)."
        return 1
    fi
    origin="$PREBUILT_ORIGIN"
    [[ "$HOOKS_EXECUTED" == 0 && -z "$(find /patches -mindepth 1 ! -type d -print -quit)" ]] ||
        { source_prebuilt_error 'Hooks or source patches require the source-only path.'; return 1; }
    local -a build_inputs=(tools toolchain include scripts rules.mk Config.in Makefile config target
                           package/Makefile package/libs/toolchain .gitignore version)
    local extra_inputs
    # defconfig creates ignored Kconfig build products under scripts/config.
    extra_inputs=$(git ls-files --others --exclude-standard -- "${build_inputs[@]}") || return 1
    if ! git diff --quiet "$SOURCE_COMMIT" -- "${build_inputs[@]}" || [[ -n "$extra_inputs" ]]; then
        source_prebuilt_error 'Build system inputs differ from pinned source (tracked or untracked).'
        return 1
    fi
    [[ -n "$host$cross$llvm" ]] || { source_prebuilt_error 'No pinned components configured.'; return 1; }
    if [[ -n "$host" ]]; then
        local approved_host
        if ! approved_host=$(source_prebuilt_host_image "$SRC_BRANCH" "$pin" "$SRC_TARGET/$SRC_SUBTARGET") ||
            [[ "$PREBUILT_FAMILY" != openwrt || "$approved_host" != "$host" ]]; then
            source_prebuilt_error 'Host tools lack verified producer provenance for this release.'
            return 21
        fi
    fi
    if [[ -n "$cross" ]]; then
        [[ "$cross" =~ ^(openwrt|immortalwrt)-toolchain-[a-zA-Z0-9._-]+\.Linux-x86_64\.tar\.(xz|zst)$ &&
           "$cross" == "$PREBUILT_TOOLCHAIN_PREFIX"* &&
           "$cross_sha" =~ ^[0-9a-f]{64}$ ]] || return 1
        source_prebuilt_cross_toolchain_compatible "$cross" .config || {
            source_prebuilt_error 'This OpenWrt source selects CONFIG_IB, which is incompatible with its external cross-toolchain Kconfig.'
            return 1
        }
        if grep -Eq '^CONFIG_(EXTERNAL_TOOLCHAIN|NATIVE_TOOLCHAIN|TOOLCHAINOPTS|SDK|PACKAGE_TOOLCHAIN)=y$' .config; then
            source_prebuilt_error 'Custom toolchain or SDK export requires the source-only path.'
            return 1
        fi
    fi
    if [[ -n "$llvm" ]]; then
        [[ "$llvm" =~ ^llvm-bpf-[0-9.]+\.Linux-x86_64\.tar\.(xz|zst)$ &&
           "$llvm_sha" =~ ^[0-9a-f]{64}$ ]] || return 1
        grep -Fxq CONFIG_NEED_BPF_TOOLCHAIN=y .config &&
            grep -q '^config HAS_PREBUILT_LLVM_TOOLCHAIN' toolchain/Config.in || return 1
    fi
    if ! source_prebuilt_state_directory_safe; then
        source_prebuilt_error 'Prepared workdir state must be a real directory, not a symlink or special file.'
        return 1
    fi
    if [[ -e "$root" ]]; then
        source_prebuilt_error 'Prepared workdirs cannot be reused without independent integrity verification. Use a fresh workdir; verified downloads can be reused.'
        return 2
    fi
    for archive in build_dir bin llvm-bpf; do
        if [[ -e "$archive" || -L "$archive" ]]; then
            source_prebuilt_error 'Preparation requires a fresh source workdir.'
            return 1
        fi
    done
    [[ ! -L staging_dir && ( ! -e staging_dir || -d staging_dir ) ]] || return 1
    if [[ -d staging_dir ]]; then
        had_staging=1
        [[ ! -L staging_dir && ! -L staging_dir/host &&
           -z "$(find staging_dir -mindepth 1 -maxdepth 1 ! -name host -print -quit)" &&
           ! -e staging_dir/host/stamp ]] || return 1
    fi
    mkdir -- "$root" || return 1
    if ! cp -- .config "$root/original"; then
        rm -f -- "$root/original" && rmdir -- "$root"
        return 1
    fi
    trap '
        if [[ "$complete" == 0 ]]; then
            if cp -- "$root/original" .config; then
                rm -f -- llvm-bpf || exit 1
                if [[ -d "$root/prereq-host" ]]; then
                    rm -rf -- staging_dir/host || exit 1
                    mv -T -- "$root/prereq-host" staging_dir/host || exit 1
                elif [[ -e "$root/host-install-started" ]]; then
                    rm -rf -- staging_dir/host || exit 1
                fi
                rm -rf -- build_dir/host || exit 1
                if [[ -d build_dir ]]; then rmdir -- build_dir || exit 1; fi
                if [[ "$had_staging" == 0 && -d staging_dir ]]; then rmdir -- staging_dir || exit 1; fi
                rm -rf -- "$root" || exit 1
            fi
        fi
    ' EXIT
    if [[ -n "$cross$llvm" ]]; then
        local signed_sums="${PREBUILT_VERIFIED_SUMS:-$root/release/sha256sums}"
        if [[ -z "${PREBUILT_VERIFIED_SUMS:-}" ]]; then
            source_prebuilt_verify_release_manifest "$origin" "$root/release" ||
                { source_prebuilt_error 'Release manifest signature verification failed.'; return 1; }
        fi
        for archive in "$cross" "$llvm"; do
            [[ -n "$archive" ]] || continue
            local digest="$llvm_sha"
            [[ "$archive" != "$cross" ]] || digest="$cross_sha"
            source_prebuilt_manifest_has "$signed_sums" "$archive" "$digest" ||
                { source_prebuilt_error "Pinned digest not found in signed manifest: $archive"; return 1; }
        done
        local signed_dir="${signed_sums%/*}"
        mkdir -- "$root/release-evidence" || return 1
        for archive in sha256sums sha256sums.asc sha256sums.sig signer release.asc release.pub; do
            if [[ -f "$signed_dir/$archive" ]]; then
                cp -- "$signed_dir/$archive" "$root/release-evidence/" || return 1
            fi
        done
        [[ -s "$root/release-evidence/signer" ]] || return 1
    fi
    if [[ -n "$cross" ]]; then
        if ! source_prebuilt_archive "$origin/$cross" "$cross_sha" "$root/cross" ||
            ! source_prebuilt_toolchain "$root/cross" "$cross" ||
            ! source_prebuilt_config_check "$root/original" .config cross; then
            source_prebuilt_error 'Cross-toolchain archive verification or compiler/configuration probe failed.'
            return 22
        fi
    fi
    if [[ -n "$llvm" ]]; then
        cp -- .config "$root/before-llvm" || return 1
        source_prebuilt_archive "$origin/$llvm" "$llvm_sha" "$root/llvm" ||
            { source_prebuilt_error 'LLVM archive download, checksum or extraction failed.'; return 23; }
        local llvm_version="${llvm#llvm-bpf-}"
        llvm_version="${llvm_version%%.Linux-*}"
        if ! grep -Fxq "$llvm_version" "$root/llvm/llvm-bpf/.llvm-version" ||
            ! "$root/llvm/llvm-bpf/bin/clang" --target=bpf -x c -c /dev/null -o /dev/null ||
            ! ln -s -- "$root/llvm/llvm-bpf" llvm-bpf; then
            source_prebuilt_error 'LLVM/BPF executable or archive layout failed validation.'
            return 23
        fi
        sed -i -E '/^(# )?CONFIG_BPF_TOOLCHAIN_(NONE|HOST|PREBUILT|BUILD_LLVM)[ =]/d' .config || return 1
        printf '%s\n' 'CONFIG_BPF_TOOLCHAIN_PREBUILT=y' >> .config || return 1
        if ! make defconfig || ! grep -Fxq CONFIG_USE_LLVM_PREBUILT=y .config ||
            ! source_prebuilt_config_check "$root/before-llvm" .config llvm; then
            source_prebuilt_error 'Kconfig rejected prebuilt LLVM/BPF.'
            return 23
        fi
    fi
    if [[ -n "$host" ]]; then
        cp -- .config "$root/before-host" || return 1
        # Upstream's prebuilt tools use the reproducible stamp format selected
        # by AUTOREMOVE. Without it make prepares the same tools again.
        if ! sed -i -E '/^(# )?CONFIG_AUTOREMOVE[ =]/d' .config ||
            ! printf '%s\n' CONFIG_AUTOREMOVE=y >> .config ||
            ! make defconfig || ! grep -Fxq CONFIG_AUTOREMOVE=y .config ||
            ! source_prebuilt_config_check "$root/before-host" .config host; then
            source_prebuilt_error 'Kconfig rejected prebuilt host tools.'
            return 21
        fi
    fi
    if [[ -n "$host" ]]; then
        [[ -x scripts/ext-tools.sh ]] ||
            { source_prebuilt_error 'Upstream ext-tools.sh is unavailable.'; return 21; }
        source_prebuilt_unpack_host "$host" "$root/bundle" ||
            { source_prebuilt_error 'Pinned host tools OCI image could not be copied or unpacked.'; return 21; }
        stage="$root/bundle/rootfs/prebuilt_tools"
        if [[ ! -d "$stage/build_dir/host" || ! -d "$stage/staging_dir/host/stamp" ]] ||
            ! "$stage/staging_dir/host/bin/cmake" --version >/dev/null; then
            source_prebuilt_error 'Host tools layout or executable failed validation.'
            return 21
        fi
        source_prebuilt_relocate_host_libtool_paths "$stage/staging_dir/host" "$(pwd)/staging_dir/host" || {
            source_prebuilt_error 'Prebuilt host library metadata is not relocatable to this build path.'
            return 21
        }
        mkdir -p build_dir staging_dir || return 1
        if [[ -d staging_dir/host ]]; then
            mv -T -- staging_dir/host "$root/prereq-host" || return 1
        fi
        touch "$root/host-install-started" &&
            mv -T -- "$stage/build_dir/host" build_dir/host &&
            mv -T -- "$stage/staging_dir/host" staging_dir/host &&
            ./scripts/ext-tools.sh --refresh || return 1
        rm -rf -- "$root/bundle" || return 1
    fi
    python3 -B - "$root" "$pin" "$host" "$origin" "$cross" "$cross_sha" "$llvm" "$llvm_sha" <<'PY' || return 1
import json
import hashlib
import sys
from pathlib import Path

root, commit, image, origin, toolchain, toolchain_sha, llvm, llvm_sha = sys.argv[1:]
root = Path(root)
evidence = {"source_commit": commit, "components": {}}
release = root / "release-evidence"
if release.is_dir():
    evidence["release_manifest"] = {
        "signer": (release / "signer").read_text().strip(),
        "sha256": hashlib.sha256((release / "sha256sums").read_bytes()).hexdigest(),
    }
components = evidence["components"]
if image:
    components["host_tools"] = {"image": image, "integration": "ext-tools --refresh",
                                "autoremove": True}
if toolchain:
    triple, gcc, revision, sysroot = (root / "cross/compiler").read_text().rstrip("\n").split("\t")
    components["cross_toolchain"] = {"url": f"{origin}/{toolchain}", "sha256": toolchain_sha,
                                     "triple": triple, "gcc": gcc, "libc": "musl",
                                     "archive_revision": revision, "sysroot": sysroot,
                                     "release_signature_verified": True}
if llvm:
    components["llvm_bpf"] = {"url": f"{origin}/{llvm}", "sha256": llvm_sha,
                              "version": llvm[len("llvm-bpf-"):].split(".Linux-", 1)[0],
                              "integration": "CONFIG_USE_LLVM_PREBUILT",
                              "release_signature_verified": True}
(root / "evidence.json").write_text(json.dumps(evidence) + "\n")
PY
    cp -- .config "$root/config" || return 1
    complete=1
    echo '[PREBUILT] Pinned components prepared and configured.'
)
# checksum:MD5=eb34502e329c1e27e9b83bd66acc4224