#!/usr/bin/env bash
# file: tests/test_src_builder_git_feeds.sh
# Offline Source Builder Git/feed state regressions; no Docker, network or firmware compilation.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
source "$ROOT/system/lang/helper.sh"
hui_init EN build
source "$ROOT/tests/test_tmp.sh"
export TMPDIR="$(routerfw_test_tmp "$ROOT")"
TMP=$(mktemp -d)
trap 'rm -rf -- "$TMP"' EXIT

awk '
    /^# BEGIN SOURCE GIT AND FEEDS HELPERS / { active=1; next }
    /^# END SOURCE GIT AND FEEDS HELPERS/ { active=0; done=1; exit }
    active { print }
    END { if (!done) exit 1 }
' "$ROOT/system/src_builder.sh" > "$TMP/functions.sh"
awk '
    /^# BEGIN SOURCE BUILD PROFILE HELPERS/ { active=1; next }
    /^# END SOURCE BUILD PROFILE HELPERS/ { active=0; done=1; exit }
    active { print }
    END { if (!done) exit 1 }
' "$ROOT/system/src_builder.sh" > "$TMP/profile-functions.sh"
cat "$TMP/profile-functions.sh" "$TMP/functions.sh" > "$TMP/all-functions.sh"
bash -n "$TMP/all-functions.sh"
# shellcheck source=/dev/null
source "$TMP/all-functions.sh"
# Эту обработку состояния ядра отдельно проверяет test_src_builder_lifecycle.sh.
source_kernel_pending() { return 0; }

PASS=0
pass() { printf '[OK] %s\n' "$1"; PASS=$((PASS+1)); }
fail() { printf '[FAIL] %s\n' "$1" >&2; exit 1; }
assert_eq() { [[ "$1" == "$2" ]] || fail "$3: expected <$2>, got <$1>"; }
assert_contains() { grep -Fq -- "$2" "$1" || fail "$3: missing <$2>"; }
assert_calls() {
    local actual=''
    [[ -f "$TMP/feeds_calls" ]] && actual=$(cat "$TMP/feeds_calls")
    assert_eq "$actual" "$1" "$2"
}

export GIT_CONFIG_NOSYSTEM=1
export GIT_CONFIG_GLOBAL="$TMP/gitconfig"
export GIT_TERMINAL_PROMPT=0
export TEST_FEED_LOG="$TMP/feeds_calls"
export ROUTERFW_FEEDS_STATE_DIR="$TMP/cache"
mkdir -p "$ROUTERFW_FEEDS_STATE_DIR" "$TMP/origin-one" "$TMP/origin-two" "$TMP/worktree/dl"
printf 'preserve separately mounted download cache\n' > "$TMP/worktree/dl/cached.tar.gz"

git -C "$TMP/origin-one" init -q -b main
git -C "$TMP/origin-one" config user.name tester
git -C "$TMP/origin-one" config user.email tester@invalid.test
mkdir -p "$TMP/origin-one/scripts"
cat > "$TMP/origin-one/scripts/feeds" <<'SH'
#!/bin/sh
printf '%s %s\n' "$1" "$2" >> "$TEST_FEED_LOG"
case "${FEEDS_FAIL_MODE:-}" in
    update) [ "$1" = update ] && exit 1 ;;
    install) [ "$1" = install ] && exit 1 ;;
esac
mkdir -p feeds/mock
printf 'updated\n' > feeds/mock/marker
SH
chmod +x "$TMP/origin-one/scripts/feeds"
printf 'src-git-feeds-fixture\n' > "$TMP/origin-one/feeds.conf.default"
printf 'first branch\n' > "$TMP/origin-one/source.txt"
git -C "$TMP/origin-one" add .
git -C "$TMP/origin-one" commit -qm 'fixture main'
MAIN_SHA=$(git -C "$TMP/origin-one" rev-parse HEAD)
git -C "$TMP/origin-one" checkout -qb alternate
printf 'alternate branch\n' > "$TMP/origin-one/source.txt"
git -C "$TMP/origin-one" commit -qam 'fixture alternate'
ALT_SHA=$(git -C "$TMP/origin-one" rev-parse HEAD)
git -C "$TMP/origin-one" checkout -q main

git -C "$TMP/origin-two" init -q -b main
git -C "$TMP/origin-two" config user.name tester
git -C "$TMP/origin-two" config user.email tester@invalid.test
printf 'different upstream\n' > "$TMP/origin-two/source.txt"
git -C "$TMP/origin-two" add .
git -C "$TMP/origin-two" commit -qm 'other upstream'

SRC_REPO="$TMP/origin-one"
SRC_BRANCH=main
SRC_FEEDS_MAX_AGE_HOURS=24
cd "$TMP/worktree"

source_sync_git > "$TMP/log" 2>&1 || { cat "$TMP/log"; fail 'fresh git checkout'; }
assert_eq "$(git rev-parse HEAD)" "$MAIN_SHA" 'fresh checkout commit'
assert_eq "$SOURCE_COMMIT" "$MAIN_SHA" 'exported selected commit'
[[ -f dl/cached.tar.gz ]] || fail 'git initialization damaged dl mounted cache'
pass 'first checkout allows the mandatory dl volume and preserves cached downloads'
pass 'first checkout selects configured origin and exact FETCH_HEAD commit'

source_sync_feeds > "$TMP/log" 2>&1 || { cat "$TMP/log"; fail 'feeds first install'; }
assert_calls $'update -a\ninstall -a' 'first feeds calls'
[[ -f "$ROUTERFW_FEEDS_STATE_DIR/.routerfw_feeds_state_v2" ]] || fail 'state file missing'
pass 'initial feeds update and install stores completed state'

source_sync_git > "$TMP/log" 2>&1 || fail 'second git checkout'
source_sync_feeds > "$TMP/log" 2>&1 || fail 'feeds cache reuse'
assert_calls $'update -a\ninstall -a' 'feeds skip calls'
assert_contains "$TMP/log" 'Cached feeds still valid' 'cache skip reason'
pass 'identical sources and fresh feeds cache -> skip slow update'

printf 'extra src-git feeds data\n' >> feeds.conf.default
source_sync_feeds > "$TMP/log" 2>&1 || fail 'config change refresh'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 4 'config change call count'
pass 'effective feed configuration changed -> refresh despite same Git commit'

# Simulate elapsed 25 hours without modifying the selected Git commit.
state="$ROUTERFW_FEEDS_STATE_DIR/.routerfw_feeds_state_v2"
read -r v fp stamp < "$state"
printf '%s %s %s\n' "$v" "$fp" "$((stamp-25*3600))" > "$state"
source_sync_feeds > "$TMP/log" 2>&1 || fail 'expired feeds refresh'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 6 'expired feeds calls'
pass 'independently moving feeds -> periodic refresh'

SRC_FEEDS_MAX_AGE_HOURS=0
source_sync_feeds > "$TMP/log" 2>&1 || fail 'forced refresh'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 8 'forced refresh calls'
pass 'SRC_FEEDS_MAX_AGE_HOURS=0 forces refresh'
SRC_FEEDS_MAX_AGE_HOURS=24

rm -rf feeds
source_sync_feeds > "$TMP/log" 2>&1 || fail 'missing feeds recovery'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 10 'missing feeds calls'
pass 'missing feeds directory forces reinstall even with fresh marker'

read -r v fp stamp < "$state"
printf '%s %s %s\n' "$v" "$fp" "$((stamp+25*3600))" > "$state"
source_sync_feeds > "$TMP/log" 2>&1 || fail 'future timestamp refresh'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 12 'clock-skew calls'
pass 'clock skew invalidates cache'

printf 'not a valid state\n' > "$state"
source_sync_feeds > "$TMP/log" 2>&1 || fail 'invalid marker refresh'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 14 'invalid marker calls'
pass 'corrupted state marker triggers refresh'

# A failed update must invalidate state even if the previous state was valid.
printf 'different feed config\n' >> feeds.conf.default
FEEDS_FAIL_MODE=update
export FEEDS_FAIL_MODE
if source_sync_feeds > "$TMP/log" 2>&1; then fail 'simulated update failure unexpectedly succeeded'; fi
[[ ! -e "$state" ]] || fail 'failed update left valid marker'
pass 'failed feeds update invalidates state and propagates failure'
unset FEEDS_FAIL_MODE
source_sync_feeds > "$TMP/log" 2>&1 || fail 'feeds retry after failed update'
assert_eq "$(wc -l < "$TMP/feeds_calls" | tr -d ' ')" 17 'failed update then retry count'
pass 'retry after failed update performs full update/install'

printf 'another feed config\n' >> feeds.conf.default
FEEDS_FAIL_MODE=install
export FEEDS_FAIL_MODE
if source_sync_feeds > "$TMP/log" 2>&1; then fail 'simulated install failure unexpectedly succeeded'; fi
[[ ! -e "$state" ]] || fail 'failed install left valid marker'
pass 'failed feeds install invalidates state and propagates failure'
unset FEEDS_FAIL_MODE
source_sync_feeds > "$TMP/log" 2>&1 || fail 'feeds retry after failed install'
pass 'retry after failed install performs full update/install'

SRC_FEEDS_MAX_AGE_HOURS=invalid
if source_sync_feeds > "$TMP/log" 2>&1; then fail 'invalid refresh interval accepted'; fi
assert_contains "$TMP/log" 'nonnegative integer' 'invalid interval error'
pass 'invalid age configuration rejected'
SRC_FEEDS_MAX_AGE_HOURS=99999
if source_sync_feeds > "$TMP/log" 2>&1; then fail 'excessive refresh interval accepted'; fi
pass 'unreasonable refresh interval rejected'
SRC_FEEDS_MAX_AGE_HOURS=024
source_sync_feeds > "$TMP/log" 2>&1 || fail 'leading zero interval failure'
pass 'decimal parsing handles leading zeros'
SRC_FEEDS_MAX_AGE_HOURS=24

# Preserve the main workdir and any locally generated/untracked files on branch switch.
printf 'valuable local state\n' > private-untracked.txt
SRC_BRANCH=alternate
source_sync_git > "$TMP/log" 2>&1 || { cat "$TMP/log"; fail 'alternate branch checkout'; }
assert_eq "$(git rev-parse HEAD)" "$ALT_SHA" 'alternate branch selected HEAD'
assert_eq "$(cat source.txt)" 'alternate branch' 'alternate branch source'
[[ -f private-untracked.txt ]] || fail 'branch switch deleted untracked workdir file'
pass 'branch changes select correct commit without deleting untracked files'

source_sync_feeds > "$TMP/log" 2>&1 || fail 'branch change refresh'
assert_contains "$TMP/log" 'repository/branch/commit/feed configuration changed' 'branch state refresh'
pass 'branch revision change invalidates feed state'

# Same branch can move without a profile change: always fetch fresh upstream HEAD.
git -C "$TMP/origin-one" checkout -q main
printf 'upstream fast-forward\n' > "$TMP/origin-one/source.txt"
git -C "$TMP/origin-one" commit -qam 'fixture main advanced'
NEW_MAIN_SHA=$(git -C "$TMP/origin-one" rev-parse HEAD)
SRC_BRANCH=main
source_sync_git > "$TMP/log" 2>&1 || { cat "$TMP/log"; fail 'branch fast forward'; }
assert_eq "$(git rev-parse HEAD)" "$NEW_MAIN_SHA" 'latest selected commit'
[[ -f private-untracked.txt ]] || fail 'fast-forward checkout deleted untracked file'
pass 'same branch advances to latest fetched commit without deleting untracked data'
source_sync_feeds > "$TMP/log" 2>&1 || fail 'main branch advanced refresh'
assert_contains "$TMP/log" 'repository/branch/commit/feed configuration changed' 'new commit refresh'
pass 'new upstream commit triggers reinstall regardless of feeds TTL'

# A different upstream cannot silently reuse an existing populated OpenWrt worktree.
old_origin=$(git remote get-url origin)
SRC_REPO="$TMP/origin-two"
if source_sync_git > "$TMP/log" 2>&1; then fail 'changing repository in populated workdir succeeded'; fi
assert_contains "$TMP/log" 'clean only this profile src-workdir' 'repo switch explanation'
assert_eq "$(git remote get-url origin)" "$old_origin" 'remote not changed on refusal'
assert_eq "$(git rev-parse HEAD)" "$NEW_MAIN_SHA" 'HEAD not changed on refusal'
[[ -f private-untracked.txt ]] || fail 'repo mismatch deleted user data'
pass 'source repository switch fails closed and preserves persistent data'

SRC_REPO="$TMP/origin-one"
SRC_BRANCH='--upload-pack=bogus'
if source_sync_git > "$TMP/log" 2>&1; then fail 'invalid branch accepted'; fi
pass 'fetch argument injection is rejected as invalid branch'
SRC_BRANCH=main

# Workdir with .git but without origin must not guess provenance of existing HEAD.
git remote remove origin
if source_sync_git > "$TMP/log" 2>&1; then fail 'existing origin-less repo accepted'; fi
pass 'populated workdir without origin fails closed'
git remote add origin "$TMP/origin-one"

# A directory without Git metadata but with unknown data is never initialized over.
mkdir -p "$TMP/non-git" && printf 'keep\n' > "$TMP/non-git/important.txt"
(cd "$TMP/non-git" && if source_sync_git > "$TMP/log" 2>&1; then exit 1; fi) || fail 'non-git workdir safety'
[[ ! -e "$TMP/non-git/.git" ]] || fail 'non-git workdir was initialized'
pass 'nonempty folder without .git refuses unsafe git init'

mkdir -p "$TMP/file-dotgit"
printf 'gitdir: other\n' > "$TMP/file-dotgit/.git"
(cd "$TMP/file-dotgit" && if source_sync_git > "$TMP/log" 2>&1; then exit 1; fi) || fail 'file .git safety'
pass 'Git worktree pointer file never overwritten'

# Unborn Git state may safely have origin repaired, because it has no existing source checkout.
mkdir -p "$TMP/unborn"
git -C "$TMP/unborn" init -q
git -C "$TMP/unborn" remote add origin "$TMP/origin-two"
(cd "$TMP/unborn" && source_sync_git > "$TMP/log" 2>&1) || { cat "$TMP/log"; fail 'unborn origin repair'; }
assert_eq "$(git -C "$TMP/unborn" remote get-url origin)" "$TMP/origin-one" 'unborn origin updated'
assert_eq "$(git -C "$TMP/unborn" rev-parse HEAD)" "$NEW_MAIN_SHA" 'unborn checkout selected commit'
pass 'unborn repository may safely update incorrect origin'
mkdir -p "$TMP/unborn-dirty"
git -C "$TMP/unborn-dirty" init -q
printf 'keep\n' > "$TMP/unborn-dirty/user-file.txt"
(cd "$TMP/unborn-dirty" && if source_sync_git > "$TMP/log" 2>&1; then exit 1; fi) || fail 'unborn workdir unknown data safety'
[[ -f "$TMP/unborn-dirty/user-file.txt" ]] || fail 'unborn checkout deleted unknown data'
pass 'unborn repository with unknown data refuses destructive checkout'

# Removing a feeds configuration cannot be interpreted as a valid fresh feed state.
cd "$TMP/worktree"
mv feeds.conf.default "$TMP/saved-feeds.conf.default"
if source_sync_feeds > "$TMP/log" 2>&1; then fail 'missing feeds configuration accepted'; fi
assert_contains "$TMP/log" 'Neither feeds.conf nor feeds.conf.default' 'missing config error'
mv "$TMP/saved-feeds.conf.default" feeds.conf.default
pass 'missing feed config fails with actionable error'

# Regression: tests must exercise functions that production actually invokes.
# Холодный профиль, повторное использование другим профилем и восстановление архива.
(
    export ROUTERFW_SB_SOURCE_CACHE_ROOT="$TMP/source-archives"
    mkdir -p "$ROUTERFW_SB_SOURCE_CACHE_ROOT" "$TMP/source-cold" "$TMP/source-warm" "$TMP/source-repair"
    SRC_REPO="$TMP/origin-one"
    ln -s source.txt "$SRC_REPO/source-link"
    git -C "$SRC_REPO" add source-link
    git -C "$SRC_REPO" commit -qm 'source metadata fixture'
    MAIN_SHA=$(git -C "$SRC_REPO" rev-parse HEAD)
    git -C "$SRC_REPO" tag -am 'signed-style annotated ref' routerfw-cache-tag "$MAIN_SHA"
    SRC_BRANCH=refs/tags/routerfw-cache-tag
    cd "$TMP/source-cold"
    source_sync_git > "$TMP/source-cold.log" 2>&1 || { cat "$TMP/source-cold.log"; exit 1; }
    assert_contains "$TMP/source-cold.log" '[SOURCE CACHE] STORE' 'cold source cache'
    assert_eq "$(git rev-parse HEAD)" "$MAIN_SHA" 'annotated tag resolves to commit'
    source_sync_git > "$TMP/source-tag-warm.log" 2>&1 || { cat "$TMP/source-tag-warm.log"; exit 1; }
    if grep -Fq '[SOURCE CACHE]' "$TMP/source-tag-warm.log"; then fail 'unchanged release tag touched archive'; fi
    mv "$SRC_REPO" "$SRC_REPO.offline"
    SRC_BRANCH="$MAIN_SHA"
    cd "$TMP/source-warm"
    source_sync_git > "$TMP/source-warm.log" 2>&1 || { cat "$TMP/source-warm.log"; exit 1; }
    assert_contains "$TMP/source-warm.log" '[SOURCE CACHE] HIT' 'offline exact checkout'
    assert_eq "$(git rev-parse HEAD)" "$MAIN_SHA" 'cached HEAD'
    assert_eq "$(git rev-parse 'refs/tags/routerfw-cache-tag^{commit}')" "$MAIN_SHA" 'cached annotated tag'
    [[ -x scripts/feeds ]] || fail 'cached executable metadata lost'
    [[ "$(readlink source-link)" == source.txt ]] || fail 'cached symlink metadata lost'
    [[ ! -e feeds ]] || fail 'feeds leaked into source archive'
    for acceptance in ROUTERFW_BUILD_RUN_ID ROUTERFW_ACCEPTANCE_FEEDS_LOCK; do
        mkdir "$TMP/$acceptance"
        if (cd "$TMP/$acceptance"; export "$acceptance=isolated"; source_sync_git > "$TMP/$acceptance.log" 2>&1); then
            fail "$acceptance used pre-existing archive while origin was offline"
        fi
        if grep -Fq '[SOURCE CACHE]' "$TMP/$acceptance.log"; then fail 'acceptance touched archive'; fi
    done
    mv "$SRC_REPO.offline" "$SRC_REPO"
    archive=("$ROUTERFW_SB_SOURCE_CACHE_ROOT/"*.tar.gz)
    [[ "${#archive[@]}" == 1 ]] || fail 'expected one shared archive'
    # Второй профиль восстанавливает ветку из того же архива, как обычный fetch.
    mkdir "$TMP/source-branch"
    (
        cd "$TMP/source-branch"
        git -C "$SRC_REPO" branch -f routerfw-cache-branch "$MAIN_SHA"
        SRC_BRANCH=routerfw-cache-branch
        # Предыдущий шаг повредил архив для теста repair, поэтому branch проверяем
        # до его порчи (см. перенос ниже).
        source_sync_git > "$TMP/source-branch.log" 2>&1 || { cat "$TMP/source-branch.log"; exit 1; }
        assert_contains "$TMP/source-branch.log" '[SOURCE CACHE] HIT' 'branch archive reuse'
        assert_eq "$(git rev-parse refs/remotes/origin/routerfw-cache-branch)" "$MAIN_SHA" 'initial branch tracking'
        git -C "$SRC_REPO" branch -f routerfw-cache-branch "$ALT_SHA"
        SRC_BRANCH="$ALT_SHA"
        source_sync_git > "$TMP/source-other.log" 2>&1 || { cat "$TMP/source-other.log"; exit 1; }
        SRC_BRANCH=routerfw-cache-branch
        source_sync_git > "$TMP/source-forward.log" 2>&1 || { cat "$TMP/source-forward.log"; exit 1; }
        assert_eq "$(git rev-parse HEAD)" "$ALT_SHA" 'available object new branch head'
        assert_eq "$(git rev-parse refs/remotes/origin/routerfw-cache-branch)" "$ALT_SHA" 'advanced branch tracking'
        git -C "$SRC_REPO" branch -f routerfw-cache-branch "$MAIN_SHA"
        source_sync_git > "$TMP/source-rewind.log" 2>&1 || { cat "$TMP/source-rewind.log"; exit 1; }
        assert_eq "$(git rev-parse HEAD)" "$MAIN_SHA" 'rewound branch HEAD'
        assert_eq "$(git rev-parse refs/remotes/origin/routerfw-cache-branch)" "$MAIN_SHA" 'rewound branch tracking'
        assert_eq "$(git rev-parse 'refs/tags/routerfw-cache-tag^{commit}')" "$MAIN_SHA" 'branch moves keep tag'
    )
    printf 'corrupt\n' > "${archive[0]}"
    mkdir "$TMP/source-repair-concurrent"
    (cd "$TMP/source-repair-concurrent"; export GIT_CONFIG_GLOBAL="$TMP/gitconfig-parallel"; source_sync_git > "$TMP/source-repair-concurrent.log" 2>&1) &
    worker=$!
    cd "$TMP/source-repair"
    source_sync_git > "$TMP/source-repair.log" 2>&1 || { cat "$TMP/source-repair.log"; exit 1; }
    wait "$worker" || { cat "$TMP/source-repair-concurrent.log"; exit 1; }
    cat "$TMP/source-repair.log" "$TMP/source-repair-concurrent.log" > "$TMP/source-parallel.log"
    assert_eq "$(grep -Fc '[SOURCE CACHE] STORE' "$TMP/source-parallel.log")" 1 'one publisher'
    assert_eq "$(grep -Fc '[SOURCE CACHE] HIT' "$TMP/source-parallel.log")" 1 'one parallel reader'
    assert_contains "$TMP/source-parallel.log" '[SOURCE CACHE] REPAIR' 'corrupt central cache'
)
pass 'source archive preserves source metadata, works offline by exact SHA and self-heals'
grep -Fq "source_measure 'git fetch and checkout' source_sync_git || exit 1" "$ROOT/system/src_builder.sh" || fail 'production Git call site missing'
grep -Fq "source_measure 'feeds refresh/check' source_sync_feeds || exit 1" "$ROOT/system/src_builder.sh" || fail 'production feeds call site missing'
pass 'production code actually invokes tested Git and feeds helpers'

# Existing marker created by the old Source Builder is not trusted as proof of feed freshness.
rm -f "$state"
printf '%s\n' "$MAIN_SHA" > "$ROUTERFW_FEEDS_STATE_DIR/.last_build_commit"
source_sync_feeds > "$TMP/log" 2>&1 || fail 'old marker migration'
assert_contains "$TMP/log" 'no validated feed state' 'legacy marker ignored'
pass 'legacy .last_build_commit marker cannot mask feed staleness'

if compgen -G "$ROUTERFW_FEEDS_STATE_DIR/.routerfw-feeds.*" > /dev/null; then
    fail 'temporary feed state files leaked'
fi
pass 'atomic state update leaves no staging files'

# Одна уцелевшая директория, .index или .tmp не заменяют checkout другого feed.
(
    mkdir -p "$TMP/partial/scripts"
    cd "$TMP/partial"
    cat > feeds.conf <<'EOF'
src-git packages https://example.invalid/packages.git
src-git-full luci https://example.invalid/luci.git
#src-git disabled https://example.invalid/disabled.git
src-git --root=extra nested https://example.invalid/nested.git
src-include other other.conf
src-dummy optional
EOF
    cat > scripts/feeds <<'SH'
#!/bin/sh
if [ "$1" = update ]; then
    mkdir -p feeds/packages feeds/luci.tmp
    : > feeds/packages/Makefile
    : > feeds/packages.index
    if [ -z "$OMIT_LUCI" ]; then
        mkdir -p feeds/luci
        : > feeds/luci/Makefile
        : > feeds/luci.index
    fi
fi
SH
    chmod +x scripts/feeds
    source_sync_feeds > "$TMP/log" 2>&1 || fail 'mixed feed syntax rejected'
    source_sync_feeds > "$TMP/log" 2>&1 || fail 'complete feed cache rejected'
    assert_contains "$TMP/log" 'Cached feeds still valid' 'complete feeds should be reused'
    mv feeds/luci saved-luci
    source_sync_feeds > "$TMP/log" 2>&1 || fail 'lost checkout refresh failed'
    [[ -f feeds/luci/Makefile ]] || fail 'neighbor feed and old index masked missing checkout'
    mv feeds/packages.index saved-index
    source_sync_feeds > "$TMP/log" 2>&1 || fail 'lost index refresh failed'
    [[ -f feeds/packages.index ]] || fail 'checkout masked missing index'
    mv feeds/luci/Makefile saved-makefile
    if OMIT_LUCI=1 source_sync_feeds > "$TMP/log" 2>&1; then
        fail 'empty feed checkout accepted after successful update/install'
    fi
    assert_contains "$TMP/log" '[FEEDS ERROR] Feed luci:' 'incomplete checkout diagnostic'
    [[ ! -e "$state" ]] || fail 'empty feed checkout left a valid marker'
)
pass 'standard Git feed checkouts and indexes must survive refresh and cache reuse'

# Immutable feed validation must tolerate OpenWrt's expected metadata dirs and fail closed.
LOCK_TMP="$TMP/feed-lock"
mkdir -p "$LOCK_TMP/worktree/scripts" "$LOCK_TMP/bin"
cat > "$LOCK_TMP/worktree/scripts/feeds" <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> "$TEST_FEED_LOG"
if [ "$1" = update ]; then
    mkdir -p feeds/mock feeds/mock.tmp
    if [ "$2" = -i ]; then
        [ "$TEST_FEED_FAIL" != reindex ] || exit 1
        cp feeds/mock/revision feeds/mock.index || exit 1
    else
        printf 'initial\n' > feeds/mock.index
    fi
elif [ "$1" = install ]; then
    grep -Fxq "$TEST_FEED_SHA" feeds/mock.index || exit 1
fi
exit 0
SH
chmod +x "$LOCK_TMP/worktree/scripts/feeds"
cat > "$LOCK_TMP/bin/git" <<'SH'
#!/usr/bin/env bash
if [[ "$1" == -C && "$2" == feeds/mock ]]; then
    shift 2
    case "$*" in
        'remote get-url origin') printf '%s\n' 'https://example.invalid/mock.git' ;;
        fetch\ origin\ *) [[ "${TEST_FEED_FAIL:-}" != fetch ]] || exit 1 ;;
        checkout\ --detach\ *) printf '%s\n' "$TEST_FEED_SHA" > feeds/mock/revision ;;
        'rev-parse HEAD') printf '%s\n' "$TEST_FEED_SHA" ;;
        *) exit 2 ;;
    esac
    exit 0
fi
exec "$ROUTERFW_REAL_GIT" "$@"
SH
chmod +x "$LOCK_TMP/bin/git"
printf '{"schema":1,"feeds":[{"name":"mock","url":"https://example.invalid/mock.git","commit":"%s"}]}\n' \
    "$MAIN_SHA" > "$LOCK_TMP/feeds-lock.json"
export ROUTERFW_ACCEPTANCE_FEEDS_LOCK="$LOCK_TMP/feeds-lock.json"
export ROUTERFW_FEEDS_STATE_DIR="$LOCK_TMP/cache"
mkdir -p "$ROUTERFW_FEEDS_STATE_DIR"
export TEST_FEED_LOG="$LOCK_TMP/feeds-calls"
export TEST_FEED_SHA="$MAIN_SHA"
export ROUTERFW_REAL_GIT="$(command -v git)"
export PATH="$LOCK_TMP/bin:$PATH"
cd "$LOCK_TMP/worktree"
SOURCE_PHASE_ROWS=()
source_measure 'locked feed fixture' source_sync_feeds > "$LOCK_TMP/log" 2>&1 || {
    cat "$LOCK_TMP/log"
    fail 'locked feed with expected .tmp metadata dirs'
}
grep -Fq "[FEEDS LOCK] mock $MAIN_SHA" "$LOCK_TMP/log" || fail 'feed commit not confirmed'
grep -Fxq 'install -a' "$TEST_FEED_LOG" || fail 'locked feed install missing'
pass 'immutable feed lock accepts OpenWrt metadata dirs and verifies commit'

rm -f "$LOCK_TMP/cache/.routerfw_feeds_state_v2" "$TEST_FEED_LOG"
TEST_FEED_FAIL=fetch
export TEST_FEED_FAIL
if source_measure 'locked feed failure' source_sync_feeds > "$LOCK_TMP/log" 2>&1; then
    fail 'failed immutable feed fetch was ignored by source_measure'
fi
if grep -Fxq 'install -a' "$TEST_FEED_LOG"; then fail 'install ran after immutable feed verification failed'; fi
[[ ! -e "$LOCK_TMP/cache/.routerfw_feeds_state_v2" ]] || fail 'failed immutable feed left a valid state marker'
pass 'immutable feed verification error propagates through source_measure and prevents install'
rm -f "$TEST_FEED_LOG"
TEST_FEED_FAIL=reindex
if source_measure 'failed feed reindex' source_sync_feeds > "$LOCK_TMP/log" 2>&1; then
    fail 'failed reindex ignored after feed checkout'
fi
grep -Fxq 'update -i -a' "$TEST_FEED_LOG" || fail 'missing offline reindex after checkout'
if grep -Fxq 'install -a' "$TEST_FEED_LOG"; then fail 'install ran after reindex failure'; fi
[[ ! -e "$LOCK_TMP/cache/.routerfw_feeds_state_v2" ]] || fail 'failed reindex left a valid marker'
pass 'immutable feed indexes must match pinned revisions before install'
unset TEST_FEED_FAIL

printf 'Source Builder Git/Feeds Consistency: %d tests passed\n' "$PASS"
