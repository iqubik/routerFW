#!/bin/bash
# file: tester.sh
# Offline host checks using Apple's system Bash and a disposable project.
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir -p system/lang profiles tests
cp "$root/_Builder.sh" .
cp "$root"/system/{apk_scanner,import_ipk,create_profile}.sh system/
cp "$root"/system/lang/*.env "$root/system/lang/helper.sh" system/lang/
cp "$root/system/version.env" system/
cp -R "$root/tests/wizard" tests/

for script in "$root"/{_Builder,_packer,tester}.sh system/*.sh system/lang/*.sh; do
    /bin/bash -n "$script"
done
export ROUTERFW_TEST_MODE=1 ROUTERFW_NO_CLS=1 SYS_LANG=EN TERM=dumb
/bin/bash ./_Builder.sh --LaNg=eN help > help.log
grep -Fq '_Builder.sh' help.log
if /bin/bash ./_Builder.sh --lang=invalid help > /dev/null; then exit 1; fi

mkdir -p tmp/profiles
/bin/bash system/create_profile.sh --contract-test "$work/tests/wizard/fixtures" openwrt-release "$work/tmp/profiles"
cp tmp/profiles/fixture_ow_release.conf profiles/
ROUTERFW_STATE_PROFILE=1 /bin/bash ./_Builder.sh state > state.log 2> timings.log
grep -Fq 'fixture_ow_release' state.log
grep -Fq 'scan-total=' timings.log

for runtime in docker podman; do
    ROUTERFW_RUNTIME=$runtime ROUTERFW_TEST_COMPOSE_BASE=system/docker-compose.yaml \
        ROUTERFW_TEST_COMPOSE_ARGS='-p fixture config' ROUTERFW_TEST_COMPOSE_LOG="$runtime.log" \
        /bin/bash ./_Builder.sh help > /dev/null
    grep -Fq -- '-p fixture config' "$runtime.log"
done
for helper in apk_scanner import_ipk; do
    /bin/bash "system/${helper}.sh" missing_profile </dev/null > "$helper.log"
    grep -Fq missing_profile "$helper.log"
done
printf 'macOS host checks passed with %s\n' "$(/bin/bash -c 'echo "$BASH_VERSION"')"
