#!/usr/bin/env python3
# file: tests/test_src_prebuilt.py
"""Offline tests for Source Builder prebuilt archive and lock handling."""
import os
import re
import shlex
import shutil
import sys
import unittest
import base64

from test_src_builder_ccache import ROOT, run_bash_fixture


class SourcePrebuiltTests(unittest.TestCase):
    def run_fixture(self, script, expected=None, timeout=30):
        helper = (ROOT / "system/src_prebuilt.sh").read_text(encoding="utf-8")
        fixture = r"""
set -eu
source "${ROUTERFW_TEST_LANG:-system/lang}"/helper.sh
hui_init EN build
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
python3() {
    # В WSL путь уже POSIX: не ищем отсутствующий cygpath в Windows PATH
    # при каждом вызове python3. Для Win32 оставляем конвертацию Git Bash.
    local executable=$ROUTERFW_TEST_PYTHON3
    if [[ $executable != /* ]]; then
        executable=$(cygpath -u "$executable" 2>/dev/null || printf '%s' "$executable")
    fi
    "$executable" "$@"
}
"""
        env = dict(os.environ, ROUTERFW_TEST_PYTHON3=sys.executable)
        # В WSL не ищем cygpath на каждом смонтированном Windows-диске:
        # проверяется контейнерная реализация Linux, не Windows-мосты.
        # PATH меняется лишь в этой фикстуре. Git Bash сохраняет cygpath.
        if sys.platform.startswith("linux") and os.environ.get("WSL_DISTRO_NAME"):
            native = [part for part in os.get_exec_path() if not re.match(r"^/mnt/[a-zA-Z](/|$)", part)]
            if native:
                env["PATH"] = os.pathsep.join(native)
        result = run_bash_fixture(helper + fixture + script, cwd=ROOT, env=env,
                                  capture_output=True, text=True, timeout=timeout)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        if expected is not None:
            self.assertEqual(result.stdout.strip().splitlines(), expected)

    def test_warm_cross_only_reapplies_settings_to_current_package_config(self):
        self.run_fixture(r"""
mkdir -p .routerfw-prebuilt-build/cross
printf '%s\n' 'CONFIG_ARCH="aarch64"' 'CONFIG_PACKAGE_old=y' > .routerfw-prebuilt-build/original
printf '%s\n' 'CONFIG_ARCH="aarch64"' 'CONFIG_PACKAGE_new=y' > .config
# Заглушаем внешнюю подготовку, но проверяем реальное чтение полей,
# сравнение ABI и последовательность вызовов для повторной сборки.
source_prebuilt_build_inputs() { :; }
python3() { printf '\narchive.tar.zst\n%s\n\n\n' 'fixture-digest'; }
source_prebuilt_toolchain() {
    [[ $2 == archive.tar.zst ]] && grep -Fxq 'CONFIG_PACKAGE_new=y' "$1/../original" &&
        printf '%s\n' CONFIG_EXTERNAL_TOOLCHAIN=y >> .config
}
source_prebuilt_config_check() { [[ $3 == cross ]]; }
source_prebuilt_resume
grep -Fxq 'CONFIG_PACKAGE_new=y' .routerfw-prebuilt-build/config
grep -Fxq 'CONFIG_EXTERNAL_TOOLCHAIN=y' .routerfw-prebuilt-build/config
! grep -Fq 'CONFIG_PACKAGE_old=' .routerfw-prebuilt-build/config
[[ -z $SRC_PREBUILT_LLVM_FILE && -z $SRC_PREBUILT_HOST_IMAGE ]]
printf '%s\n' 'CONFIG_ARCH="mips"' > .config
if source_prebuilt_resume; then exit 1; fi
grep -Fxq 'CONFIG_ARCH="mips"' .config
""", expected=["[PREBUILT] Verified build tools reused."])

    def test_only_exact_vermagic_edit_can_keep_cross_toolchain(self):
        self.run_fixture(r"""
git init -q
git config user.name Fixture
git config user.email fixture@localhost
git config core.autocrlf false
mkdir -p include toolchain patches/include
printf '%s\n' 'unchanged' > toolchain/recipe.mk
printf '%s\n' 'src-git packages https://git.openwrt.org/feed/packages.git' > feeds.conf.default
printf '\t%s\n' "grep '=[ym]' "'$(LINUX_DIR)/.config.set | LC_ALL=C sort | $(MKHASH) md5 > $(LINUX_DIR)/.vermagic' > include/kernel-defaults.mk
git add .
git commit -qm fixture
SOURCE_COMMIT=$(git rev-parse HEAD)
HOOKS_EXECUTED=0
ROUTERFW_PATCH_SOURCE=$PWD/patches
cp include/kernel-defaults.mk include/kernel-defaults.mk.bak
sed -i 's/$(MKHASH) md5/echo 60d938adcb727697d3015e4285d4c290/' include/kernel-defaults.mk
sed -i 's|https://git.openwrt.org/feed/|https://github.com/openwrt/|' feeds.conf.default
cp include/kernel-defaults.mk patches/include/kernel-defaults.mk
source_prebuilt_build_inputs "" "" official-cross
status=0
source_prebuilt_build_inputs host "" official-cross || status=$?
[[ $status == 21 ]]
status=0
source_prebuilt_build_inputs "" llvm official-cross || status=$?
[[ $status == 23 ]]
if source_prebuilt_build_inputs "" llvm ""; then exit 1; fi
HOOKS_EXECUTED=1
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
HOOKS_EXECUTED=0
git update-index --assume-unchanged toolchain/recipe.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
git update-index --no-assume-unchanged toolchain/recipe.mk
git update-index --skip-worktree toolchain/recipe.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
git update-index --no-skip-worktree toolchain/recipe.mk
touch toolchain/extra.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
rm toolchain/extra.mk
git add include/kernel-defaults.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
git reset -q HEAD -- include/kernel-defaults.mk
if [[ $(git config core.filemode) == true ]]; then
    chmod +x include/kernel-defaults.mk
    if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
    chmod -x include/kernel-defaults.mk
    mv include/kernel-defaults.mk real-kernel.mk
    ln -s ../real-kernel.mk include/kernel-defaults.mk
    if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
    rm include/kernel-defaults.mk
    mv real-kernel.mk include/kernel-defaults.mk
fi
printf '# different build effect\n' >> include/kernel-defaults.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
sed -i '$d' include/kernel-defaults.mk
printf '# different compiler recipe\n' >> toolchain/recipe.mk
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
git restore toolchain/recipe.mk
touch patches/another-input
if source_prebuilt_build_inputs "" "" official-cross; then exit 1; fi
""")

    def test_auto_compiler_retry_drops_both_unselected_llvm_fields(self):
        self.run_fixture(r"""
PREBUILT_MODE=auto
source_prebuilt_platform() { PREBUILT_ORIGIN=https://example.invalid; }
source_prebuilt_resolve() {
    SRC_PREBUILT_TOOLCHAIN_FILE=official-cross
    SRC_PREBUILT_TOOLCHAIN_SHA256=official-cross-sha
    SRC_PREBUILT_LLVM_FILE=official-llvm
    SRC_PREBUILT_LLVM_SHA256=official-llvm-sha
}
source_prepare_prebuilt() {
    [[ -z "$SRC_PREBUILT_LLVM_FILE" ]] || return 23
    [[ -z "$SRC_PREBUILT_LLVM_SHA256" &&
       "$SRC_PREBUILT_TOOLCHAIN_FILE" == official-cross &&
       "$SRC_PREBUILT_TOOLCHAIN_SHA256" == official-cross-sha ]]
}
source_prebuilt_select_and_prepare
""")

    def test_signed_manifest_row_requires_unique_name_and_exact_digest(self):
        self.run_fixture("""
printf '%s\n' 'aaa *tools.tar.xz' 'bbb *other-tools.tar.xz' > sums
source_prebuilt_manifest_has sums tools.tar.xz aaa
if source_prebuilt_manifest_has sums tools.tar.xz bbb; then exit 1; fi
if source_prebuilt_manifest_has sums unknown-tools.tar.xz aaa; then exit 1; fi
printf '%s\n' 'aaa *tools.tar.xz' >> sums
if source_prebuilt_manifest_has sums tools.tar.xz aaa; then exit 1; fi
""")

    def test_all_official_repository_profiles_resolve_release_and_target_artifacts(self):
        fields = ("SRC_REPO", "SRC_BRANCH", "SRC_TARGET", "SRC_SUBTARGET")
        records = []
        for profile in sorted((ROOT / "profiles").glob("*.conf")):
            text = profile.read_text(encoding="utf-8")
            values = {}
            for name in fields:
                match = re.search(rf'(?m)^{name}="([^"]*)"$', text)
                if match:
                    values[name] = match.group(1)
            if values.get("SRC_REPO", "").rstrip("/").removesuffix(".git") not in {
                    "https://github.com/openwrt/openwrt",
                    "https://github.com/immortalwrt/immortalwrt"}:
                continue
            if set(values) != set(fields):
                self.fail(f"{profile.name}: incomplete source identity")
            family = "immortalwrt" if "immortalwrt" in values["SRC_REPO"] else "openwrt"
            release = values["SRC_BRANCH"].removeprefix("v")
            filename = (f"{family}-toolchain-{release}-{values['SRC_TARGET']}-"
                        f"{values['SRC_SUBTARGET']}_gcc-14.3.0_musl.Linux-x86_64.tar.zst")
            records.append((profile.name, values, family, release, filename))

        self.assertGreaterEqual(len(records), 10, "cover all checked-in official OpenWrt/IW profiles")
        self.assertEqual({row[2] for row in records}, {"openwrt", "immortalwrt"})
        script = []
        expected = []
        for index, (name, values, family, release, filename) in enumerate(records):
            script.extend([
                "unset SRC_PREBUILT_SOURCE_COMMIT SRC_PREBUILT_HOST_IMAGE SRC_PREBUILT_TOOLCHAIN_FILE SRC_PREBUILT_TOOLCHAIN_SHA256 SRC_PREBUILT_LLVM_FILE SRC_PREBUILT_LLVM_SHA256",
                "unset ROUTERFW_SRC_PREBUILT_HOST_TOOLS ROUTERFW_SRC_PREBUILT_TOOLCHAIN ROUTERFW_SRC_PREBUILT_LLVM",
            ])
            script.extend(f"{key}={shlex.quote(value)}" for key, value in values.items())
            script.extend([
                "SOURCE_COMMIT=0123456789abcdef0123456789abcdef01234567",
                "PREBUILT_MODE=required ROUTERFW_SRC_PREBUILT_HOST_TOOLS=off ROUTERFW_SRC_PREBUILT_TOOLCHAIN=auto ROUTERFW_SRC_PREBUILT_LLVM=off",
                f'PREBUILT_MANIFEST_DIR="$work/manifest-{index}"; mkdir -p -- "$PREBUILT_MANIFEST_DIR"',
                "git() { printf '%s\\trefs/tags/%s\\n' \"$SOURCE_COMMIT\" \"$SRC_BRANCH\"; }",
                "source_prebuilt_verify_release_manifest() { mkdir -p -- \"$2\" || return 1; printf '%064d *%s\\n' 0 "
                + shlex.quote(filename) + ' > "$2/sha256sums"; }',
                "printf '%s\\n' \"CONFIG_TARGET_${SRC_TARGET}=y\" > .config",
                "source_prebuilt_resolve official .config",
                "printf '%s\\t%s\\t%s\\t%s\\t%s\\n' \"$PREBUILT_FAMILY\" \"$PREBUILT_RELEASE\" \"$PREBUILT_ORIGIN\" \"$SRC_PREBUILT_TOOLCHAIN_FILE\" \"$SRC_PREBUILT_TOOLCHAIN_SHA256\"",
            ])
            host = "downloads.immortalwrt.org" if family == "immortalwrt" else "downloads.openwrt.org"
            expected.append("\t".join((family, release,
                f"https://{host}/releases/{release}/targets/{values['SRC_TARGET']}/{values['SRC_SUBTARGET']}",
                filename, "0" * 64)))
        self.run_fixture("\n".join(script), expected)

    def test_release_family_and_archive_resolution_across_supported_series(self):
        fixtures = [
            ("openwrt", "19.07.10", "ar71xx", "tiny", "xz"),
            ("openwrt", "21.02.7", "ramips", "mt7621", "xz"),
            ("openwrt", "22.03.7", "ramips", "mt7620", "xz"),
            ("openwrt", "23.05.7", "ramips", "mt7620", "xz"),
            ("openwrt", "24.10.8", "mediatek", "filogic", "zst"),
            ("openwrt", "25.12.6", "rockchip", "armv8", "zst"),
            ("immortalwrt", "21.02.7", "ramips", "mt7621", "xz"),
            ("immortalwrt", "23.05.7", "mediatek", "filogic", "xz"),
            ("immortalwrt", "24.10.7", "ramips", "mt7621", "zst"),
            ("immortalwrt", "25.12.2", "mediatek", "filogic", "zst"),
        ]
        script = []
        expected = []
        for family, release, target, subtarget, compression in fixtures:
            repository = ("https://github.com/immortalwrt/immortalwrt.git" if family == "immortalwrt"
                          else "https://github.com/openwrt/openwrt.git")
            archive = (f"{family}-toolchain-{release}-{target}-{subtarget}_gcc-14.3.0_musl."
                       f"Linux-x86_64.tar.{compression}")
            script.extend([
                f"SRC_REPO={shlex.quote(repository)}",
                f"SRC_BRANCH={shlex.quote('v' + release)}",
                f"SRC_TARGET={shlex.quote(target)} SRC_SUBTARGET={shlex.quote(subtarget)}",
                "source_prebuilt_platform",
                f"printf '%064d *%s\\n' 0 {shlex.quote(archive)} > sums",
                "found=$(source_prebuilt_find_archive sums cross \"$PREBUILT_TOOLCHAIN_PREFIX\")",
                f"test \"$found\" = \"{archive} $(printf '%064d' 0)\"",
                "printf '%s\\t%s\\n' \"$PREBUILT_FAMILY\" \"$PREBUILT_ORIGIN\"",
            ])
            host = "downloads.immortalwrt.org" if family == "immortalwrt" else "downloads.openwrt.org"
            expected.append(f"{family}\thttps://{host}/releases/{release}/targets/{target}/{subtarget}")
        self.run_fixture("\n".join(script), expected)

    def test_forks_snapshots_and_custom_branches_are_not_mapped_to_official_releases(self):
        self.run_fixture(r"""
for identity in \
    'https://github.com/padavanonly/immortalwrt-mt798x-6.6.git|openwrt-24.10-6.6' \
    'https://github.com/openwrt/openwrt.git|master' \
    'https://github.com/immortalwrt/immortalwrt.git|openwrt-25.12'; do
    SRC_REPO=${identity%%|*}
    SRC_BRANCH=${identity#*|}
    SRC_TARGET=mediatek SRC_SUBTARGET=filogic
    if source_prebuilt_platform 2>/dev/null; then exit 1; fi
done
""")

    def test_libgcc_runtime_spec_excludes_unversioned_linker_script(self):
        self.run_fixture(r"""
source_prebuilt_libgcc_runtime_spec './aarch64-openwrt-linux-musl/lib/libgcc_s.so ./aarch64-openwrt-linux-musl/lib/libgcc_s.so.1' > selected
test "$(cat selected)" = './aarch64-openwrt-linux-musl/lib/libgcc_s.so.1'
source_prebuilt_libgcc_runtime_spec './lib/libgcc_s.so.1.2 ./lib/libgcc_s.so.1' > selected
test "$(cat selected)" = './lib/libgcc_s.so.1.2 ./lib/libgcc_s.so.1'
source_prebuilt_libgcc_runtime_spec './lib/../lib/libgcc_s.so.1 ./lib/libgcc_s.so.* /tmp/libgcc_s.so.1' > selected
test -z "$(cat selected)"
""")

    def test_manifest_verifier_dispatches_to_family_specific_trust_roots(self):
        self.run_fixture(r"""
source_prebuilt_release_manifest() { printf 'openwrt-gpg\n'; }
source_prebuilt_verify_immortal_manifest() { printf 'immortalwrt-usign\n'; }
PREBUILT_FAMILY=openwrt
source_prebuilt_verify_release_manifest fixture work
PREBUILT_FAMILY=immortalwrt
source_prebuilt_verify_release_manifest fixture work
""", ["openwrt-gpg", "immortalwrt-usign"])

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI is required for Ed25519 verification")
    def test_immortal_usign_signature_verification_accepts_only_valid_ed25519(self):
        signer = "0123456789abcdef"
        key = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
        signature = bytes.fromhex(
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")
        prefix = b"Ed" + bytes.fromhex(signer)
        key_payload = base64.b64encode(prefix + key).decode("ascii")
        signature_payload = base64.b64encode(prefix + signature).decode("ascii")
        damaged_payload = (signature_payload[:20] +
                           ("A" if signature_payload[20] != "A" else "B") + signature_payload[21:])
        script = f"""
KEY_PAYLOAD={shlex.quote(key_payload)}
SIGNATURE_PAYLOAD={shlex.quote(signature_payload)}
DAMAGED_PAYLOAD={shlex.quote(damaged_payload)}
SIGNER={shlex.quote(signer)}
source_prebuilt_https() {{
    case "$1" in
        https://fixture/sha256sums) printf 'r' > "$2" ;;
        https://fixture/sha256sums.sig)
            printf 'untrusted comment: signed by key %s\\n%s\\n' "$SIGNER" "$SIGNATURE_PAYLOAD" > "$2" ;;
        https://raw.githubusercontent.com/immortalwrt/keyring/*)
            printf 'untrusted comment: Public usign key fixture\\n%s\\n' "$KEY_PAYLOAD" > "$2" ;;
        *) return 1 ;;
    esac
}}
source_prebuilt_verify_immortal_manifest https://fixture "$work/valid"
source_prebuilt_https() {{
    case "$1" in
        https://fixture/sha256sums) printf 'r' > "$2" ;;
        https://fixture/sha256sums.sig)
            printf 'untrusted comment: signed by key %s\\n%s\\n' "$SIGNER" "$DAMAGED_PAYLOAD" > "$2" ;;
        https://raw.githubusercontent.com/immortalwrt/keyring/*)
            printf 'untrusted comment: Public usign key fixture\\n%s\\n' "$KEY_PAYLOAD" > "$2" ;;
        *) return 1 ;;
    esac
}}
if source_prebuilt_verify_immortal_manifest https://fixture "$work/damaged"; then exit 1; fi
"""
        self.run_fixture(script)

    def test_prebuilt_state_rejects_non_directory_path(self):
        self.run_fixture(r"""
printf 'not a directory\n' > .routerfw-prebuilt-build
if source_prebuilt_state_directory_safe; then exit 1; fi
rm .routerfw-prebuilt-build
mkdir .routerfw-prebuilt-build
source_prebuilt_state_directory_safe
""")

    @unittest.skipUnless(os.name == "posix", "native Windows Bash cannot reliably create POSIX symlinks")
    def test_prebuilt_state_rejects_symlink_on_posix(self):
        self.run_fixture(r"""
mkdir outside
ln -s outside .routerfw-prebuilt-build
if source_prebuilt_state_directory_safe; then exit 1; fi
""")

    def test_auto_resolves_r01_without_manual_values_and_preserves_imagebuilder(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git
SRC_BRANCH=v25.12.6
SRC_TARGET=mediatek SRC_SUBTARGET=filogic
SOURCE_COMMIT=64900e756efa667774214f9c6b17c113222e01f7
PREBUILT_MANIFEST_DIR="$work/manifest"
mkdir "$PREBUILT_MANIFEST_DIR"
git() { printf '%s\trefs/tags/v25.12.6^{}\n' "$SOURCE_COMMIT"; }
source_prebuilt_release_manifest() {
    mkdir "$2" || return 1
    printf '%064d *llvm-bpf-21.1.6.Linux-x86_64.tar.zst\n' 0 > "$2/sha256sums"
}
printf '%s\n' CONFIG_IB=y CONFIG_NEED_BPF_TOOLCHAIN=y CONFIG_BPF_TOOLCHAIN_BUILD_LLVM=y > .config
PREBUILT_MODE=required
if source_prebuilt_resolve official .config; then exit 1; fi
rm -rf -- "$PREBUILT_MANIFEST_DIR/release" "$PREBUILT_MANIFEST_DIR/verified"
unset SRC_PREBUILT_SOURCE_COMMIT SRC_PREBUILT_HOST_IMAGE SRC_PREBUILT_LLVM_FILE
PREBUILT_MODE=auto
source_prebuilt_resolve official .config
test "$SRC_PREBUILT_SOURCE_COMMIT" = "$SOURCE_COMMIT"
test -z "$SRC_PREBUILT_TOOLCHAIN_FILE"
test "$SRC_PREBUILT_LLVM_FILE" = llvm-bpf-21.1.6.Linux-x86_64.tar.zst
test -z "$SRC_PREBUILT_HOST_IMAGE"
grep -Fxq CONFIG_IB=y .config
""")

    def test_archive_resolution_rejects_ambiguous_names_and_sdk(self):
        self.run_fixture(r"""
prefix=openwrt-toolchain-24.10.5-ath79-generic_gcc-
printf '%064d *%s\n' 0 "${prefix}13.3.0_musl.Linux-x86_64.tar.xz" > sums
[[ "$(source_prebuilt_find_archive sums cross "$prefix")" == "$prefix"* ]]
printf '%064d *%s\n' 0 "${prefix}13.3.0_musl.Linux-x86_64.tar.zst" >> sums
if source_prebuilt_find_archive sums cross "$prefix"; then exit 1; fi
printf '%064d *openwrt-sdk-24.10.5-ath79-generic.Linux-x86_64.tar.zst\n' 0 > sums
if source_prebuilt_find_archive sums cross "$prefix"; then exit 1; fi
""")

    def test_llvm_mode_without_bpf_need_never_fetches_manifest(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git SRC_BRANCH=v25.12.6
SRC_TARGET=mediatek SRC_SUBTARGET=filogic
SOURCE_COMMIT=0123456789abcdef0123456789abcdef01234567
PREBUILT_MODE=auto ROUTERFW_SRC_PREBUILT_HOST_TOOLS=off
ROUTERFW_SRC_PREBUILT_TOOLCHAIN=off ROUTERFW_SRC_PREBUILT_LLVM=auto
git() { printf '%s\trefs/tags/%s\n' "$SOURCE_COMMIT" "$SRC_BRANCH"; }
source_prebuilt_verify_release_manifest() { exit 99; }
printf '%s\n' CONFIG_BPF_TOOLCHAIN_BUILD_LLVM=y > .config
rc=0
source_prebuilt_resolve official .config || rc=$?
test "$rc" = 1
test -z "$SRC_PREBUILT_LLVM_FILE"
""")

    def test_auto_retries_without_failed_component_only_after_clean_rollback(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git SRC_BRANCH=v25.12.6 SRC_TARGET=mediatek SRC_SUBTARGET=filogic
SOURCE_COMMIT=fixture PREBUILT_CONFIG_INPUT=fixture
source_prebuilt_resolve() {
    SRC_PREBUILT_LLVM_FILE=llvm.tar.zst
    SRC_PREBUILT_HOST_IMAGE=host-image
}
source_prepare_prebuilt() (
    printf '%s\n' "$SRC_PREBUILT_HOST_IMAGE:$SRC_PREBUILT_LLVM_FILE" >> attempts
    if [[ -n "$SRC_PREBUILT_HOST_IMAGE" ]]; then
        if [[ "${DIRTY:-0}" == 1 ]]; then mkdir .routerfw-prebuilt-build; fi
        return 21
    fi
)
PREBUILT_MODE=auto
source_prebuilt_select_and_prepare
test "$(cat attempts)" = $'host-image:llvm.tar.zst\n:llvm.tar.zst'
test -z "$SRC_PREBUILT_HOST_IMAGE"
: > attempts
DIRTY=1
if source_prebuilt_select_and_prepare; then exit 1; fi
test "$(cat attempts)" = host-image:llvm.tar.zst
""")

    def test_cached_archive_is_verified_before_extraction(self):
        self.run_fixture("""
mkdir fixture
printf 'prebuilt test\n' > fixture/marker
tar -cJf trusted.tar.xz -C fixture marker
read -r digest _ < <(sha256sum trusted.tar.xz)
cache="dl/.routerfw-prebuilt/$digest/tools.tar.xz"
mkdir -p "${cache%/*}"
cp trusted.tar.xz "$cache"
source_prebuilt_https() { return 1; }
source_prebuilt_archive https://example.invalid/tools.tar.xz "$digest" unpacked
cmp fixture/marker unpacked/marker
printf 'bad\n' > "$cache"
if source_prebuilt_archive https://example.invalid/tools.tar.xz "$digest" rejected; then exit 1; fi
test ! -e rejected/marker
""")


    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("xz"),
                         "exercises Linux container cache locking")
    def test_two_profiles_share_one_verified_archive_download(self):
        cache_helper = shlex.quote(str(ROOT / "system/sb_download_cache.py"))
        self.run_fixture("export ROUTERFW_SB_PREBUILT_CACHE_HELPER=" + cache_helper + r'''
mkdir shared fixture a b c d e
printf 'prebuilt test\n' > fixture/marker
tar -cJf trusted.tar.xz -C fixture marker
read -r digest _ < <(sha256sum trusted.tar.xz)
export ROUTERFW_SB_PREBUILT_CACHE_ROOT="$work/shared"
export FIXTURE_HOME="$work"
source_prebuilt_https() {
    printf 'request\n' >> "$FIXTURE_HOME/network"
    sleep 0.4
    cp "$FIXTURE_HOME/trusted.tar.xz" "$2"
}
# Same bytes at two names still share a SHA key, but extract to separate profiles.
(cd a; source_prebuilt_archive https://fixture/gcc.tar.xz "$digest" unpacked) > a.log 2>&1 &
first=$!
(cd b; source_prebuilt_archive https://fixture/llvm.tar.xz "$digest" unpacked) > b.log 2>&1 &
second=$!
wait "$first" || { cat a.log >&2; exit 1; }
wait "$second" || { cat b.log >&2; exit 1; }
test "$(wc -l < network)" -eq 1
grep -q 'result=shared_cache_hit' a.log b.log
cmp fixture/marker a/unpacked/marker
cmp fixture/marker b/unpacked/marker

# Reject corrupted shared bytes and repair with one verified download.
printf 'corrupt' > "shared/$digest.archive"
(cd c; source_prebuilt_archive https://fixture/gcc.tar.xz "$digest" unpacked)
cmp trusted.tar.xz "shared/$digest.archive"
test "$(wc -l < network)" -eq 2

# Existing private bytes seed an empty shared store without network.
rm "shared/$digest.archive"
(cd c; source_prebuilt_archive https://fixture/gcc.tar.xz "$digest" restored)
cmp trusted.tar.xz "shared/$digest.archive"
test "$(wc -l < network)" -eq 2

# Missing shared mount must preserve the old private download path.
(cd d; ROUTERFW_SB_PREBUILT_CACHE_ROOT="$work/missing" \
    source_prebuilt_archive https://fixture/gcc.tar.xz "$digest" unpacked)
cmp fixture/marker d/unpacked/marker
test "$(wc -l < network)" -eq 3

# Wrong bytes with no prior good copy are neither retried nor published.
rm "shared/$digest.archive"
source_prebuilt_https() {
    printf 'request\n' >> "$FIXTURE_HOME/network"
    printf 'corrupt' > "$2"
}
if (cd e; source_prebuilt_archive https://fixture/gcc.tar.xz "$digest" rejected); then exit 1; fi
test ! -e "shared/$digest.archive"
test ! -e e/rejected
test "$(wc -l < network)" -eq 4
''')

    @unittest.skipUnless(os.name == "posix" and shutil.which("zstd"),
                         "requires POSIX archive permission semantics and zstd")
    def test_archive_preserves_safe_signed_modes_inside_private_root(self):
        self.run_fixture(r"""
python3 -B - <<'PY'
import io
import tarfile

with tarfile.open("fixture.tar", "w:") as archive:
    directory = tarfile.TarInfo("bin")
    directory.type = tarfile.DIRTYPE
    directory.mode = 0o755
    archive.addfile(directory)
    directory = tarfile.TarInfo("lib")
    directory.type = tarfile.DIRTYPE
    directory.mode = 0o755
    archive.addfile(directory)
    executable = tarfile.TarInfo("bin/tool")
    executable.mode = 0o755
    executable.size = 4
    archive.addfile(executable, io.BytesIO(b"tool"))
    library = tarfile.TarInfo("lib/libc.so")
    library.mode = 0o644
    library.size = 4
    archive.addfile(library, io.BytesIO(b"libc"))
    hardlink = tarfile.TarInfo("lib/libc-hardlink.so")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "lib/libc.so"
    hardlink.mode = 0o644
    archive.addfile(hardlink)
    symlink = tarfile.TarInfo("lib/libc-link.so")
    symlink.type = tarfile.SYMTYPE
    symlink.linkname = "libc.so"
    symlink.mode = 0o777
    archive.addfile(symlink)
PY
for format in xz zst; do
    case "$format" in
        xz) xz -c fixture.tar > "fixture.tar.$format" ;;
        zst) zstd -q -c fixture.tar > "fixture.tar.$format" ;;
    esac
    archive="fixture.tar.$format"
    read -r digest _ < <(sha256sum "$archive")
    cache="dl/.routerfw-prebuilt/$digest/$archive"
    mkdir -p "${cache%/*}"
    cp "$archive" "$cache"
    source_prebuilt_https() { return 1; }
    source_prebuilt_archive "https://fixture/$archive" "$digest" "unpacked-$format"
done
python3 -B - <<'PY'
import os
import stat

for root in ("unpacked-xz", "unpacked-zst"):
    for path, expected in (("bin", 0o755), ("bin/tool", 0o755),
                           ("lib", 0o755), ("lib/libc.so", 0o644)):
        actual = stat.S_IMODE(os.stat(os.path.join(root, path)).st_mode)
        assert actual == expected, (root, path, oct(actual))
    assert os.path.samefile(f"{root}/lib/libc.so", f"{root}/lib/libc-hardlink.so")
    assert os.path.islink(f"{root}/lib/libc-link.so")
    assert stat.S_IMODE(os.stat(root, follow_symlinks=False).st_mode) == 0o700
PY
""")

    @unittest.skipUnless(os.name == "posix" and shutil.which("zstd"),
                         "requires POSIX archive permission semantics and zstd")
    def test_archive_rejects_unsafe_permission_bits_before_publication(self):
        self.run_fixture(r"""
python3 -B - <<'PY'
import io
import tarfile

cases = (
    ("setuid", 0o4755, False),
    ("setgid", 0o2755, True),
    ("sticky", 0o1755, True),
    ("group-writable", 0o0664, False),
    ("world-writable", 0o0666, False),
    ("group-writable-directory", 0o0775, True),
    ("world-writable-directory", 0o0757, True),
    ("unsearchable-directory", 0o0300, True),
)
for name, mode, is_directory in cases:
    with tarfile.open(name + ".tar", "w:") as archive:
        entry = tarfile.TarInfo("payload")
        entry.mode = mode
        if is_directory:
            entry.type = tarfile.DIRTYPE
            archive.addfile(entry)
        else:
            entry.size = 4
            archive.addfile(entry, io.BytesIO(b"data"))
with tarfile.open("hardlink-mode.tar", "w:") as archive:
    target = tarfile.TarInfo("target")
    target.mode = 0o644
    target.size = 4
    archive.addfile(target, io.BytesIO(b"data"))
    alias = tarfile.TarInfo("alias")
    alias.type = tarfile.LNKTYPE
    alias.linkname = "target"
    alias.mode = 0o600
    archive.addfile(alias)
for name, linkname, target_type in (
    ("hardlink-escape", "../outside", tarfile.REGTYPE),
    ("hardlink-to-symlink", "target-link", tarfile.SYMTYPE),
):
    with tarfile.open(name + ".tar", "w:") as archive:
        target = tarfile.TarInfo("target-link")
        if target_type == tarfile.SYMTYPE:
            target.type = tarfile.SYMTYPE
            target.linkname = "regular-target"
            archive.addfile(target)
            regular = tarfile.TarInfo("regular-target")
            regular.mode = 0o644
            regular.size = 4
            archive.addfile(regular, io.BytesIO(b"data"))
        else:
            target.name = "regular-target"
            target.mode = 0o644
            target.size = 4
            archive.addfile(target, io.BytesIO(b"data"))
        alias = tarfile.TarInfo("alias")
        alias.type = tarfile.LNKTYPE
        alias.linkname = linkname
        alias.mode = 0o644
        archive.addfile(alias)
PY
source_prebuilt_https() { return 1; }
for name in setuid setgid sticky group-writable world-writable group-writable-directory world-writable-directory unsearchable-directory hardlink-mode hardlink-escape hardlink-to-symlink; do
    for format in xz zst; do
        case "$format" in
            xz) xz -c "$name.tar" > "$name.tar.$format" ;;
            zst) zstd -q -c "$name.tar" > "$name.tar.$format" ;;
        esac
        archive="$name.tar.$format"
        read -r digest _ < <(sha256sum "$archive")
        cache="dl/.routerfw-prebuilt/$digest/$archive"
        mkdir -p "${cache%/*}"
        cp "$archive" "$cache"
        if source_prebuilt_archive "https://fixture/$archive" "$digest" "rejected-$name-$format"; then
            exit 1
        fi
        test ! -e "rejected-$name-$format"
        rm -f -- "$archive"
        rmdir -- "${cache%/*}" 2>/dev/null || true
        rm -rf -- "dl/.routerfw-prebuilt"
    done
done
""", timeout=60)

    @unittest.skipUnless(shutil.which("zstd"), "zstd CLI is required for the .tar.zst extraction regression")
    def test_cached_zstd_archive_is_extracted_and_verified(self):
        self.run_fixture(r"""
mkdir fixture
printf 'prebuilt zstd test\n' > fixture/marker
tar -cf fixture.tar -C fixture marker
zstd -q -c fixture.tar > trusted.tar.zst
read -r digest _ < <(sha256sum trusted.tar.zst)
cache="dl/.routerfw-prebuilt/$digest/tools.tar.zst"
mkdir -p "${cache%/*}"
cp trusted.tar.zst "$cache"
source_prebuilt_https() { return 1; }
source_prebuilt_archive https://example.invalid/tools.tar.zst "$digest" unpacked
cmp fixture/marker unpacked/marker
test ! -e unpacked/.prebuilt-source
test ! -e unpacked/.prebuilt-archive
""")

    @unittest.skipUnless(os.name == "posix", "requires POSIX shell and file semantics")
    def test_archive_second_temp_failure_cleans_first_temp_and_destination(self):
        self.run_fixture(r"""
mkdir fixture
printf 'prebuilt test\n' > fixture/marker
tar -cJf trusted.tar.xz -C fixture marker
read -r digest _ < <(sha256sum trusted.tar.xz)
cache="dl/.routerfw-prebuilt/$digest/tools.tar.xz"
mkdir -p "${cache%/*}"
cp trusted.tar.xz "$cache"
mktemp() {
    case "$1" in *prebuilt-archive*) return 1 ;; esac
    command mktemp "$@"
}
if source_prebuilt_archive https://example.invalid/tools.tar.xz "$digest" unpacked; then exit 1; fi
test ! -e unpacked
test -z "$(find . -maxdepth 1 -name '.prebuilt-source.*' -print -quit)"
""")

    @unittest.skipUnless(os.name == "posix" and shutil.which("zstd"),
                         "requires POSIX symlink semantics and zstd")
    def test_archive_rejects_transitive_symlink_escape_before_extraction(self):
        self.run_fixture(r"""
python3 -B - <<'PY'
import tarfile
with tarfile.open("fixture.tar", "w:") as archive:
    directory = tarfile.TarInfo("sub")
    directory.type = tarfile.DIRTYPE
    archive.addfile(directory)
    for name, target in (("sub/up", ".."), ("escape", "sub/up/../outside")):
        entry = tarfile.TarInfo(name)
        entry.type = tarfile.SYMTYPE
        entry.linkname = target
        archive.addfile(entry)
PY
source_prebuilt_https() { return 1; }
for format in xz zst; do
    case "$format" in
        xz) xz -c fixture.tar > "fixture.tar.$format" ;;
        zst) zstd -q -c fixture.tar > "fixture.tar.$format" ;;
    esac
    archive="fixture.tar.$format"
    read -r digest _ < <(sha256sum "$archive")
    cache="dl/.routerfw-prebuilt/$digest"
    mkdir -p "$cache"
    cp "$archive" "$cache/"
    if source_prebuilt_archive "https://fixture/$archive" "$digest" "unpacked-$format"; then exit 1; fi
    test ! -L "unpacked-$format/escape"
    test ! -d "unpacked-$format/sub"
done
""")

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlink semantics")
    def test_archive_rejects_symlinked_cache_ancestors(self):
        self.run_fixture(r"""
mkdir fixture outside dl
printf 'prebuilt test\n' > fixture/marker
tar -cJf trusted.tar.xz -C fixture marker
read -r digest _ < <(sha256sum trusted.tar.xz)
source_prebuilt_https() { return 1; }
ln -s "$PWD/outside" dl/.routerfw-prebuilt
if source_prebuilt_archive https://fixture/tools.tar.xz "$digest" from-root-link; then exit 1; fi
test ! -e outside/tools.tar.xz
rm dl/.routerfw-prebuilt
mkdir dl/.routerfw-prebuilt
ln -s "$PWD/outside" "dl/.routerfw-prebuilt/$digest"
if source_prebuilt_archive https://fixture/tools.tar.xz "$digest" from-digest-link; then exit 1; fi
test ! -e outside/tools.tar.xz
test ! -e outside/marker
""")

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlink semantics")
    def test_archive_rejects_symlinked_destination_and_preserves_target(self):
        self.run_fixture(r"""
mkdir fixture outside dl
printf 'prebuilt test\n' > fixture/marker
tar -cJf trusted.tar.xz -C fixture marker
read -r digest _ < <(sha256sum trusted.tar.xz)
cache="dl/.routerfw-prebuilt/$digest/tools.tar.xz"
mkdir -p "${cache%/*}"
cp trusted.tar.xz "$cache"
ln -s "$PWD/outside" destination-link
source_prebuilt_https() { return 1; }
if source_prebuilt_archive https://fixture/tools.tar.xz "$digest" destination-link; then exit 1; fi
test ! -e outside/marker
test -L destination-link
""")

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlink semantics")
    def test_real_preparation_rolls_back_after_defconfig_failure(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git SRC_BRANCH=v25.12.6
SRC_TARGET=mediatek SRC_SUBTARGET=filogic
SOURCE_COMMIT=64900e756efa667774214f9c6b17c113222e01f7
SRC_PREBUILT_SOURCE_COMMIT=$SOURCE_COMMIT
SRC_PREBUILT_LLVM_FILE=llvm-bpf-21.1.6.Linux-x86_64.tar.zst
SRC_PREBUILT_LLVM_SHA256=$(printf '%064d' 0)
HOOKS_EXECUTED=0
git() { return 0; }
find() { if [[ "$1" != /patches ]]; then command find "$@"; fi; }
mkdir -p toolchain staging_dir/host release
printf '%s\n' 'config HAS_PREBUILT_LLVM_TOOLCHAIN' > toolchain/Config.in
printf '%s\n' 'CONFIG_NEED_BPF_TOOLCHAIN=y' 'CONFIG_BPF_TOOLCHAIN_BUILD_LLVM=y' > .config
cp .config before
printf '%s\n' prior > staging_dir/host/marker
printf '%s *%s\n' "$SRC_PREBUILT_LLVM_SHA256" "$SRC_PREBUILT_LLVM_FILE" > release/sha256sums
printf '%s\n' fixture > release/signer
PREBUILT_VERIFIED_SUMS="$PWD/release/sha256sums"
source_prebuilt_archive() {
    mkdir -p "$3/llvm-bpf/bin"
    printf '%s\n' 21.1.6 > "$3/llvm-bpf/.llvm-version"
    printf '%s\n' '#!/bin/sh' 'exit 0' > "$3/llvm-bpf/bin/clang"
    chmod +x "$3/llvm-bpf/bin/clang"
}
make() {
    test -L llvm-bpf || return 99
    printf '%s\n' CONFIG_CHANGED=y >> .config
    printf '%s\n' reached > failed_phase
    return 1
}
rc=0
source_prepare_prebuilt || rc=$?
test "$rc" = 23
test -f failed_phase
cmp before .config
test "$(cat staging_dir/host/marker)" = prior
test ! -L llvm-bpf
test ! -e .routerfw-prebuilt-build
""")

    def test_prepared_state_is_rejected_before_metadata_or_network(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git SRC_BRANCH=v25.12.6
SRC_TARGET=mediatek SRC_SUBTARGET=filogic
mkdir .routerfw-prebuilt-build
printf 'modified evidence' > .routerfw-prebuilt-build/evidence.json
source_prebuilt_resolve() { exit 99; }
rc=0
source_prebuilt_select_and_prepare || rc=$?
test "$rc" = 2
test "$(cat .routerfw-prebuilt-build/evidence.json)" = 'modified evidence'
""")

    def test_external_cross_toolchain_rejects_imagebuilder_builds(self):
        self.run_fixture("""
printf '%s\\n' CONFIG_IB=y CONFIG_IB_STANDALONE=y > requested.config
if source_prebuilt_cross_toolchain_compatible pinned.tar.zst requested.config; then exit 1; fi
source_prebuilt_cross_toolchain_compatible '' requested.config
printf '%s\\n' CONFIG_TARGET_mediatek=y > requested.config
source_prebuilt_cross_toolchain_compatible pinned.tar.zst requested.config
""")

    def test_configuration_guard_rejects_lost_imagebuilder_selections(self):
        self.run_fixture("""
printf '%s\\n' CONFIG_IB=y CONFIG_IB_STANDALONE=y CONFIG_TARGET_mediatek=y CONFIG_ALL_KMODS=y > before.config
printf '%s\\n' CONFIG_TARGET_mediatek=y > after.config
if source_prebuilt_config_check before.config after.config; then exit 1; fi
printf '%s\\n' CONFIG_IB=y CONFIG_IB_STANDALONE=y CONFIG_TARGET_mediatek=y > after.config
if source_prebuilt_config_check before.config after.config; then exit 1; fi
printf '%s\\n' CONFIG_IB=y CONFIG_IB_STANDALONE=y CONFIG_TARGET_mediatek=y CONFIG_ALL_KMODS=y CONFIG_AUTOREMOVE=y > after.config
source_prebuilt_config_check before.config after.config host
""")

    def test_manual_host_override_requires_catalog_provenance(self):
        self.run_fixture(r"""
SRC_REPO=https://github.com/openwrt/openwrt.git
SRC_BRANCH=v25.12.6 SRC_TARGET=mediatek SRC_SUBTARGET=filogic
SOURCE_COMMIT=0123456789abcdef0123456789abcdef01234567
SRC_PREBUILT_SOURCE_COMMIT="$SOURCE_COMMIT" HOOKS_EXECUTED=0
SRC_PREBUILT_HOST_IMAGE="ghcr.io/openwrt/tools@sha256:$(printf '%064d' 0)"
git() { return 0; }
find() { return 0; }
source_prebuilt_unpack_host() { exit 99; }
rc=0
source_prepare_prebuilt || rc=$?
test "$rc" = 21
test ! -e .routerfw-prebuilt-build
""")

    def test_archive_revision_matches_tracked_release_version_before_commit(self):
        self.run_fixture(r"""
commit=64900e756efa667774214f9c6b17c113222e01f7
git() {
    test "$*" = "show $commit:version" || return 2
    printf '%s\n' r33311-981c978eff
}
printf '%s\n' REVISION:=r33311-981c978eff > version.mk
source_prebuilt_revision_matches "$(source_prebuilt_archive_revision version.mk)" "$commit"
printf '%s\n' 'REVISION:="r33311-981c978eff"' > version.mk
source_prebuilt_revision_matches "$(source_prebuilt_archive_revision version.mk)" "$commit"
if source_prebuilt_revision_matches r33310-981c978eff "$commit"; then exit 1; fi
if source_prebuilt_revision_matches r33311-64900e756e "$commit"; then exit 1; fi
git() { return 1; }
source_prebuilt_revision_matches r33311-64900e756e "$commit"
if source_prebuilt_revision_matches r33311-981c978eff "$commit"; then exit 1; fi
""")

    def test_config_contract_checks_expected_cross_and_llvm_transitions(self):
        self.run_fixture(r"""
printf '%s\n' CONFIG_NEED_TOOLCHAIN=y CONFIG_GDB=y CONFIG_MUSL_DISABLE_CRYPT_SIZE_HACK=y CONFIG_PACKAGE_busybox=y > original
printf '%s\n' CONFIG_EXTERNAL_TOOLCHAIN=y CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL=y \
    'CONFIG_TOOLCHAIN_BIN_PATH="./usr/bin ./bin"' 'CONFIG_TOOLCHAIN_LIBC="musl"' \
    CONFIG_USE_EXTERNAL_LIBC=y 'CONFIG_TOOLCHAIN_ROOT="/verified/libc"' \
    'CONFIG_LIBC_ROOT_DIR="/verified/libc"' CONFIG_PACKAGE_busybox=y > cross
source_prebuilt_config_check original cross cross
sed 's,./usr/bin ./bin,/usr/bin,' cross > bad
if source_prebuilt_config_check original bad cross; then exit 1; fi
sed 's,LIBC_ROOT_DIR="/verified/libc",LIBC_ROOT_DIR="/wrong",' cross > bad
if source_prebuilt_config_check original bad cross; then exit 1; fi
printf '%s\n' CONFIG_NEED_BPF_TOOLCHAIN=y CONFIG_BPF_TOOLCHAIN_BUILD_LLVM=y CONFIG_USE_LLVM_BUILD=y > original
printf '%s\n' CONFIG_NEED_BPF_TOOLCHAIN=y CONFIG_BPF_TOOLCHAIN_PREBUILT=y CONFIG_USE_LLVM_PREBUILT=y > llvm
source_prebuilt_config_check original llvm llvm
sed '/CONFIG_NEED_BPF_TOOLCHAIN/d' llvm > bad
if source_prebuilt_config_check original bad llvm; then exit 1; fi
""")

    def test_prebuilt_libtool_metadata_is_relocated_only_from_known_upstream_root(self):
        self.run_fixture(r"""
mkdir -p bundle/staging_dir/host/lib destination/staging_dir/host/lib
printf '%s\n' "libdir='/__w/openwrt/openwrt/openwrt/staging_dir/host/lib'" \
    "dependency_libs='/__w/openwrt/openwrt/openwrt/staging_dir/host/lib/libgmp.la'" \
    > bundle/staging_dir/host/lib/libmpfr.la
source_prebuilt_relocate_host_libtool_paths bundle/staging_dir/host destination/staging_dir/host
grep -Fq 'staging_dir/host/lib/libgmp.la' bundle/staging_dir/host/lib/libmpfr.la
if grep -Fq '/__w/openwrt/' bundle/staging_dir/host/lib/libmpfr.la; then exit 1; fi
printf '%s\n' "libdir='/unexpected/worktree/staging_dir/host/lib'" > bundle/staging_dir/host/lib/untrusted.la
if source_prebuilt_relocate_host_libtool_paths bundle/staging_dir/host destination/staging_dir/host; then exit 1; fi
""")
