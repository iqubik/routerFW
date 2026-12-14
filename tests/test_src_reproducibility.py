"""Offline regression for Source Builder reproducibility policies."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
BODY = (ROOT / "system/src_builder.sh").read_text(encoding="utf-8").split(
    "# BEGIN SOURCE REPRODUCIBILITY HELPERS\n", 1
)[1].split("# END SOURCE REPRODUCIBILITY HELPERS", 1)[0]
CA_HASH = "33b44ef78653ecd3f0f2f13e5bba6be466be2e7da72182f737912b81798ba5d2"


@unittest.skipIf(os.name == "nt" or not shutil.which("bash") or not shutil.which("make"),
                 "exercises the Source Builder's Linux/GNU tools")
class SourceReproducibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def shell(self, script):
        p = subprocess.run(
            ["bash", "-eu", "-c", BODY + "\n" + script],
            cwd=self.root, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_kernel_default_applies_only_to_supported_empty_values(self):
        self.shell(r'''
mkdir config
printf '%s\n' 'CONFIG_EXISTING=y' > .config
cp .config before
source_repro_kernel_host
cmp before .config
test "$SOURCE_REPRO_KERNEL_DEFAULT" = 0

printf '\tconfig KERNEL_BUILD_DOMAIN\n' > config/Config-kernel.in
printf '%s\n' '# CONFIG_KERNEL_BUILD_DOMAIN is not set' 'CONFIG_KERNEL_BUILD_DOMAIN=""' >> .config
source_repro_kernel_host
test "$SOURCE_REPRO_KERNEL_DEFAULT" = 1
test "$(grep -c CONFIG_KERNEL_BUILD_DOMAIN .config)" = 1
grep -qx 'CONFIG_KERNEL_BUILD_DOMAIN="routerfw"' .config
grep -qx 'CONFIG_EXISTING=y' .config

sed -i 's/routerfw/my-explicit-host/' .config
cp .config before
source_repro_kernel_host
cmp before .config
test "$SOURCE_REPRO_KERNEL_DEFAULT" = 0
''')

    def test_real_make_hook_regenerates_after_stale_output_and_restores_recipe(self):
        recipe = self.root / "package/system/ca-certificates/Makefile"
        recipe.parent.mkdir(parents=True)
        recipe.write_text(
            "PKG_NAME:=ca-certificates\n"
            f"PKG_HASH:={CA_HASH}\n"
            "define Build/Install\nendef\n",
            encoding="utf-8",
        )
        self.shell(r'''
mkdir -p .git generated/mozilla staging/usr/share/ca-certificates/mozilla
printf '%s\n' 'CONFIG_PACKAGE_ca-bundle=y' > .config
recipe=package/system/ca-certificates/Makefile
cp "$recipe" original
trap source_repro_ca_restore EXIT
source_repro_ca_prepare
source_repro_ca_prepare
test "$(grep -c '^Hooks/Compile/Pre +=' "$recipe")" = 1
printf old > generated/mozilla/root_2.crt
printf old > staging/usr/share/ca-certificates/mozilla/root_2.crt
cat > generated/mozilla/Makefile <<'MAKE'
.PHONY: all clean
all:
	printf payload > $(if $(wildcard root.crt),root_2.crt,root.crt)
clean:
	rm -f -- *.crt
MAKE
cat > Makefile <<'MAKE'
PKG_BUILD_DIR := generated
PKG_INSTALL_DIR := staging
include package/system/ca-certificates/Makefile
.PHONY: compile
compile:
	$(foreach hook,$(Hooks/Compile/Pre),$(call $(hook)))
	$(MAKE) -C generated/mozilla all
	cp generated/mozilla/*.crt staging/usr/share/ca-certificates/mozilla/
MAKE
for iteration in 1 2; do
    make -s compile
    test "$(cat generated/mozilla/root.crt)" = payload
    test ! -e generated/mozilla/root_2.crt
    test ! -e staging/usr/share/ca-certificates/mozilla/root_2.crt
    cmp generated/mozilla/root.crt staging/usr/share/ca-certificates/mozilla/root.crt
done
source_repro_ca_restore
cmp original "$recipe"
test -z "$(find .git -type f -print -quit)"
''')

    def test_neither_other_source_hash_nor_custom_compile_is_modified(self):
        self.shell(r'''
mkdir -p package/system/ca-certificates .git
recipe=package/system/ca-certificates/Makefile
printf '%s\n' 'CONFIG_PACKAGE_ca-certificates=m' > .config
printf '%s\n' 'PKG_NAME:=ca-certificates' 'PKG_HASH:=other' 'define Build/Install' 'endef' > "$recipe"
cp "$recipe" original
source_repro_ca_prepare
cmp original "$recipe"
sed -i "s/other/$1/" "$recipe"
printf '%s\n' 'define Build/Compile' 'endef' >> "$recipe"
cp "$recipe" original
source_repro_ca_prepare
cmp original "$recipe"
'''.replace('$1', CA_HASH))

    def test_old_target_and_host_make_recipes_use_persistent_ccache(self):
        self.shell(r'''
mkdir -p .git config include
printf '%s\n' 'config CCACHE' > config/Config-devel.in
for pair in 'package.mk STAGING_DIR' 'host-build.mk STAGING_DIR_HOST'; do
    set -- $pair
    printf 'define test_export\n  $(if $(CONFIG_CCACHE),$(1) : export CCACHE_DIR:=$(%s)/ccache)\nendef\n' "$2" > "include/$1"
done
cp include/package.mk original.target
cp include/host-build.mk original.host
cat > Makefile <<'MAKE'
CONFIG_CCACHE := y
STAGING_DIR := /old-target
STAGING_DIR_HOST := /old-host
include include/package.mk
$(eval $(call test_export,target))
include include/host-build.mk
$(eval $(call test_export,host))
target host:
	@printf '%s\n' "$$CCACHE_DIR"
MAKE
test "$(make -s target host)" = $'/old-target/ccache\n/old-host/ccache'
trap source_ccache_legacy_restore EXIT
source_ccache_legacy_patch
test "$(make -s target host)" = $'/ccache\n/ccache'
source_ccache_legacy_restore
cmp original.target include/package.mk
cmp original.host include/host-build.mk
test -z "$(find .git -type d -mindepth 1 -print -quit)"
printf '\tconfig CCACHE_DIR\n' >> config/Config-devel.in
if source_ccache_legacy_supported; then exit 1; fi
''')
