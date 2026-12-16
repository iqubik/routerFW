import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "system/src_workdir.py"


@unittest.skipUnless(shutil.which("git"), "git is required for workdir fixtures")
class SourceWorkdirTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.upstream_seed = Path(temp.name) / "upstream"
        cls.upstream_seed.mkdir()
        cls.git(cls.upstream_seed, "init", "-q")
        cls.git(cls.upstream_seed, "config", "user.name", "Fixture")
        cls.git(cls.upstream_seed, "config", "user.email", "fixture@localhost")
        (cls.upstream_seed / "Makefile").write_text("one\n", encoding="utf-8")
        (cls.upstream_seed / "package").mkdir()
        (cls.upstream_seed / "package" / "README").write_text("upstream\n", encoding="utf-8")
        cls.git(cls.upstream_seed, "add", ".")
        cls.git(cls.upstream_seed, "commit", "-qm", "base")
        cls.git(cls.upstream_seed, "tag", "v1")
        (cls.upstream_seed / "Makefile").write_text("two\n", encoding="utf-8")
        cls.git(cls.upstream_seed, "commit", "-qam", "second")
        cls.git(cls.upstream_seed, "tag", "v2")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.source = base / "input"
        self.source.mkdir()
        self.work = base / "work"
        self.work.mkdir()
        self.upstream = base / "upstream"
        # Каждый сценарий получает свою копию истории, включая .git:
        # сценарий восстановления после fetch дописывает в upstream новый тег.
        shutil.copytree(self.upstream_seed, self.upstream)

    @staticmethod
    def git(cwd, *args):
        return subprocess.check_output(["git", *args], cwd=cwd, text=True, stderr=subprocess.PIPE).strip()

    def invoke(self, *args, success=True):
        result = subprocess.run([sys.executable, "-B", str(HELPER), *map(str, args)], cwd=self.work,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def warm(self):
        self.git(self.work, "clone", "-q", "--branch", "v1", str(self.upstream), ".")
        (self.work / "feeds").mkdir()
        (self.work / "feeds" / "base.index").touch()

    def recipe(self):
        path = self.source / "demo"
        path.mkdir()
        (path / "Makefile").write_text("recipe\n", encoding="utf-8")
        (path / "old.patch").write_text("patch\n", encoding="utf-8")
        return path

    def test_menu_refuses_unknown_partial_git_without_losing_marker(self):
        git_dir = self.work / ".git"
        git_dir.mkdir()
        marker = git_dir / "marker"
        marker.write_bytes(b"keep")
        result = self.invoke("menu", self.upstream, "v1", success=False)
        self.assertIn("[SOURCE SAFETY]", result.stderr)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertFalse((self.work / "Makefile").exists())

    def test_menu_refuses_unrelated_config_without_initializing_git(self):
        config = self.work / ".config"
        config.write_bytes(b"CONFIG_LOCAL=y\n")
        result = self.invoke("menu", self.upstream, "v1", success=False)
        self.assertIn("[SOURCE SAFETY]", result.stderr)
        self.assertEqual(config.read_bytes(), b"CONFIG_LOCAL=y\n")
        self.assertFalse((self.work / ".git").exists())

    def test_menu_build_repeat_and_remove(self):
        self.warm()
        recipe = self.recipe()
        self.invoke("menu", self.upstream, "v1")
        self.invoke("sync", self.source)
        managed = self.work / "package/custom-imports/demo"
        self.assertFalse((self.work / "package/demo").exists())
        self.assertEqual((managed / "Makefile").read_bytes(), (recipe / "Makefile").read_bytes())
        cache = self.work / "tmp"
        cache.mkdir()
        (cache / ".packageinfo").touch()
        (cache / "info").mkdir()
        scan = cache / "info/.files-packageinfo-old"
        scan.touch()
        (cache / "unrelated").touch()
        self.invoke("record", self.upstream, "v1")
        self.invoke("sync", self.source)
        self.assertTrue((cache / ".packageinfo").exists())
        (recipe / "old.patch").unlink()
        self.invoke("sync", self.source)
        self.assertFalse((managed / "old.patch").exists())
        self.assertFalse((cache / ".packageinfo").exists())
        self.assertFalse(scan.exists())
        (recipe / "Makefile").unlink()
        recipe.rmdir()
        self.invoke("sync", self.source)
        self.assertFalse(managed.exists())
        self.assertTrue((cache / "unrelated").exists())
        self.assertTrue((self.work / "package/README").exists())
        self.invoke("sync", self.source)

    def prepared(self):
        self.warm()
        state = self.work / ".routerfw-prebuilt-build"
        (state / "cross").mkdir(parents=True)
        for file in ("original", "config", "evidence.json", "cross/compiler"):
            (state / file).write_text(file, encoding="utf-8")
        (state / "release-evidence").mkdir()
        (state / "release-evidence/sha256sums").write_text("signed", encoding="utf-8")
        self.invoke("prebuilt-select", "--", "", "archive.tar.zst", "a" * 64, "", "")
        return state

    def test_auto_refreshes_for_added_changed_and_removed_hook_and_patch(self):
        state = self.prepared()
        self.invoke("prebuilt-publish", "profile")
        hook, patches = self.source / "hooks.sh", self.source / "patches"
        patches.mkdir()
        (self.work / "dl").mkdir()
        (self.work / "dl/cached.tar.gz").write_bytes(b"download cache")
        custom = self.work / "unmanaged"
        custom.write_bytes(b"must not delete")
        args = ("source-inputs", "--", hook, patches, "profile")
        self.assertEqual(self.invoke(*args).stdout.strip(), "reuse")
        hook.write_bytes(b"first hook")
        self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
        self.assertFalse(state.exists())
        saved = list((self.work / ".git").glob("routerfw-source-saved-*"))
        self.assertEqual(len(saved), 1)
        self.assertEqual((saved[0] / "worktree" / custom.name).read_bytes(), b"must not delete")
        self.assertTrue((saved[0] / "worktree" / state.name / "published.json").is_file())
        for update in (lambda: hook.write_bytes(b"changed hook"),
                       lambda: (patches / "change").write_bytes(b"patch"),
                       hook.unlink, (patches / "change").unlink):
            self.git(self.work, "reset", "--hard", "HEAD")
            self.assertEqual(self.invoke(*args).stdout.strip(), "reuse")
            update()
            self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
            self.assertEqual((self.work / "dl/cached.tar.gz").read_bytes(), b"download cache")
        self.assertFalse((self.work / ".git/routerfw-source-refresh.json").exists())

    def test_auto_prunes_only_sealed_build_outputs_after_publish(self):
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        (self.work / "build_dir").mkdir()
        (self.work / "build_dir/output").touch()
        self.invoke("source-inputs-seal")
        # A newly created directory without a sealed inode is not ours to delete.
        (self.work / "staging_dir").mkdir()
        (self.work / "staging_dir/keep-me").touch()
        (self.source / "hooks.sh").write_bytes(b"hook")
        self.invoke(*args)
        saved, = (self.work / ".git").glob("routerfw-source-saved-*")
        self.assertTrue((saved / "worktree" / "build_dir/output").exists())
        self.invoke("source-inputs-seal")
        self.assertFalse((saved / "worktree" / "build_dir").exists())
        self.assertTrue((saved / "worktree" / "staging_dir/keep-me").exists())

    def test_refresh_never_prunes_preexisting_or_modified_generated_names(self):
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        (self.work / "bin").mkdir()
        (self.work / "bin/manual").write_bytes(b"untouchable")
        self.invoke(*args)
        (self.work / "staging_dir").mkdir()
        (self.work / "staging_dir/known").touch()
        self.invoke("source-inputs-seal")
        # A foreign file added after the proven run dirties the managed inode.
        (self.work / "staging_dir/manual").write_bytes(b"also untouchable")
        (self.source / "hooks.sh").write_bytes(b"hook")
        self.invoke(*args)
        saved, = (self.work / ".git").glob("routerfw-source-saved-*")
        self.invoke("source-inputs-seal")
        self.assertEqual((saved / "worktree/bin/manual").read_bytes(), b"untouchable")
        self.assertEqual((saved / "worktree/staging_dir/manual").read_bytes(), b"also untouchable")

    def test_failed_fresh_metadata_scan_preserves_generated_and_succeeds(self):
        import json
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        (self.work / "build_dir").mkdir()
        (self.work / "build_dir/to-preserve").touch()
        code = """
import runpy
import sys
impl = runpy.run_path(sys.argv[1])
def denied(*args):
    raise OSError("fixture stat denied")
impl["source_inputs_seal"].__globals__["source_generated"] = denied
impl["source_inputs_seal"]()
"""
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, str(HELPER)],
                                cwd=self.work, encoding="utf-8", capture_output=True,
                                env=dict(os.environ, SYS_LANG="EN"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Could not record generated worktree metadata; retained: fixture stat denied",
                      result.stderr)
        self.assertTrue((self.work / "build_dir/to-preserve").exists())
        state = json.loads((self.work / ".git/routerfw-source-inputs.json").read_text())
        self.assertEqual(state["generated"], {})
        self.assertFalse(state["seal_generation"])

    def test_failed_postbuild_archive_cleanup_preserves_receipt_and_succeeds(self):
        import json
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        (self.work / "build_dir").mkdir()
        (self.work / "build_dir/output").touch()
        self.invoke("source-inputs-seal")
        (self.source / "hooks.sh").write_bytes(b"hook")
        self.invoke(*args)
        saved, = (self.work / ".git").glob("routerfw-source-saved-*")
        code = """
import runpy
import sys
impl = runpy.run_path(sys.argv[1])
def denied(*args):
    raise PermissionError("fixture cleanup denied")
impl["shutil"].rmtree = denied
impl["source_inputs_seal"]()
"""
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, str(HELPER)],
                                cwd=self.work, encoding="utf-8", capture_output=True,
                                env=dict(os.environ, SYS_LANG="RU"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Оно сохранено для проверки: fixture cleanup denied", result.stderr)
        self.assertIn(saved.name, result.stderr)
        self.assertRegex(result.stderr, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]+Z")
        self.assertTrue((saved / "routerfw-generated.json").exists())
        self.assertTrue((saved / "worktree/build_dir/output").exists())
        source_state = json.loads((self.work / ".git/routerfw-source-inputs.json").read_text())
        self.assertFalse(source_state["seal_generation"])

    def test_routine_warm_run_does_not_rescan_or_reseal_outputs(self):
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        (self.work / "build_dir").mkdir()
        (self.work / "build_dir/previous").touch()
        self.invoke("source-inputs-seal")
        stamp = self.work / ".git/routerfw-source-inputs.json"
        initial = stamp.read_bytes()
        (self.work / "build_dir/warm-edit").touch()
        code = """
import runpy
import sys
impl = runpy.run_path(sys.argv[1])
def unexpected(*args):
    raise AssertionError("Warm lifecycle must not recursively scan outputs")
impl["source_inputs"].__globals__["source_generated"] = unexpected
impl["source_inputs"](*sys.argv[2:])
impl["source_inputs_seal"]()
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, str(HELPER), *map(str, args[2:])],
                                cwd=self.work, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "reuse")
        self.assertEqual(stamp.read_bytes(), initial)

    def test_refresh_preserves_user_feeds_and_archives_owned_feeds(self):
        import hashlib
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        hook, patches = self.source / "hooks.sh", self.source / "patches"
        patches.mkdir()
        self.invoke(*args)
        feeds = self.work / "feeds.conf"
        feeds.write_bytes(b"custom user feeds")
        hook.write_bytes(b"hook")
        (patches / "feeds.conf").write_bytes(b"patch collision")
        self.invoke(*args, success=False)
        self.assertTrue((self.work / "Makefile").is_file())
        (patches / "feeds.conf").unlink()
        self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
        self.assertEqual(feeds.read_bytes(), b"custom user feeds")
        self.git(self.work, "reset", "--hard", "HEAD")
        feeds.write_bytes(b"managed patch feeds")
        (self.work / ".routerfw_patch_owned_v1").write_bytes(
            hashlib.sha256(feeds.read_bytes()).hexdigest().encode("ascii") + b"\0feeds.conf\0")
        hook.unlink()
        self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
        self.assertFalse(feeds.exists())

    def test_interrupted_managed_warm_run_gets_fresh_tree_for_retry(self):
        state = self.prepared()
        hook, patches = self.source / "hooks.sh", self.source / "patches"
        hook.write_bytes(b"old hook")
        self.invoke("source-inputs-init", "--", hook, patches, "profile")
        self.invoke("prebuilt-publish", "profile")
        self.invoke("prebuilt-begin", "profile")
        (state / "cross/compiler").write_bytes(b"partly modified during failed run")
        hook.unlink()
        self.assertEqual(self.invoke("source-inputs", "--", hook, patches, "profile").stdout.strip(), "refresh")
        self.assertFalse(state.exists())
        saved, = (self.work / ".git").glob("routerfw-source-saved-*")
        self.assertTrue((saved / "worktree" / state.name / "running.json").is_file())
        self.assertEqual((saved / "worktree" / state.name / "cross/compiler").read_bytes(),
                         b"partly modified during failed run")

    def test_fresh_prebuilt_claim_allows_rebuild_but_never_reuse(self):
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        self.invoke("prebuilt-claim", "profile")
        pending = self.work / ".routerfw-prebuilt-build"
        (pending / "install-incomplete").touch()
        self.invoke("prebuilt-check", "profile", success=False)
        self.invoke("prebuilt-begin", "profile", success=False)
        self.invoke(*args[:-1], "different-profile", success=False)
        self.assertTrue((pending / "install-incomplete").exists())
        self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
        self.assertFalse(pending.exists())
        saved, = (self.work / ".git").glob("routerfw-source-saved-*")
        self.assertTrue((saved / "worktree" / pending.name / "claim.json").is_file())

    def test_retry_after_ready_write_before_running_removal_is_safe(self):
        state = self.prepared()
        self.invoke("prebuilt-publish", "profile")
        self.invoke("prebuilt-begin", "profile")
        shutil.copyfile(state / "running.json", state / "published.json")
        self.invoke("prebuilt-check", "profile", success=False)
        self.assertEqual(self.invoke("source-inputs", "--", self.source / "hooks.sh",
                                     self.source / "patches", "profile").stdout.strip(), "refresh")
        self.assertFalse(state.exists())

    def test_running_input_receipt_rejects_changed_hook_copy_and_patch(self):
        self.warm()
        hook, patches = self.source / "hooks.sh", self.source / "patches"
        hook.write_bytes(b"configured\r\n")
        patches.mkdir()
        patch = patches / "kernel"
        patch.write_bytes(b"initial")
        self.invoke("source-inputs-init", "--", hook, patches, "profile")
        copy = self.work / "copied-hook"
        shutil.copyfile(hook, copy)
        self.invoke("source-inputs-verify", "--", copy, patches)
        copy.write_bytes(b"changed")
        self.invoke("source-inputs-verify", "--", copy, patches, success=False)
        patch.write_bytes(b"changed")
        self.invoke("source-inputs-verify", "--", hook, patches, success=False)

    def test_partial_refresh_blocks_menuconfig_and_resumes_remaining_moves(self):
        import json
        self.warm()
        args = ("source-inputs", "--", self.source / "hooks.sh", self.source / "patches", "profile")
        self.invoke(*args)
        git_state = self.work / ".git"
        archive = git_state / "routerfw-source-saved-fixture"
        payload = archive / "worktree"
        payload.mkdir(parents=True)
        (self.work / "Makefile").rename(payload / "Makefile")
        identity = json.loads((git_state / "routerfw-source-inputs.json").read_text())["identity"]
        (git_state / "routerfw-source-refresh.json").write_text(json.dumps({
            "identity": identity, "archive": archive.name, "user_feeds": None,
        }), encoding="utf-8")
        result = self.invoke("menu", self.upstream, "v1", success=False)
        self.assertIn("Source refresh interrupted", result.stderr)
        self.assertFalse((self.work / "Makefile").exists())
        self.assertTrue((self.work / "package").is_dir())
        self.assertEqual(self.invoke(*args).stdout.strip(), "refresh")
        self.assertTrue((payload / "Makefile").is_file())
        self.assertTrue((payload / "package/README").is_file())
        self.assertFalse((git_state / "routerfw-source-refresh.json").exists())

    def test_auto_refuses_to_refresh_an_unpublished_prebuilt_tree(self):
        state = self.prepared()
        hook = self.source / "hooks.sh"
        hook.write_bytes(b"hook")
        self.invoke("source-inputs", "--", hook, self.source / "patches", "profile", success=False)
        self.assertTrue(state.is_dir())
        self.assertTrue((self.work / "Makefile").is_file())

    def test_prebuilt_reopens_only_after_publish_and_reseals(self):
        state = self.prepared()
        self.invoke("prebuilt-begin", "profile", success=False)
        self.invoke("prebuilt-publish", "profile")
        self.invoke("prebuilt-begin", "profile")
        self.assertFalse((state / "published.json").exists())
        self.assertTrue((state / "running.json").exists())
        self.invoke("prebuilt-begin", "profile", success=False)
        self.invoke("prebuilt-resume", "profile")
        (state / "config").write_text("new build", encoding="utf-8")
        self.invoke("prebuilt-publish", "profile")
        self.assertFalse((state / "running.json").exists())
        self.invoke("prebuilt-begin", "profile")

    def test_prebuilt_rejects_identity_and_content_changes_before_open(self):
        state = self.prepared()
        self.invoke("prebuilt-publish", "profile")
        self.invoke("prebuilt-begin", "different-profile", success=False)
        self.assertTrue((state / "published.json").exists())
        (state / "cross/compiler").write_text("bad bytes", encoding="utf-8")
        self.assertIn("files changed", self.invoke("prebuilt-begin", "profile", success=False).stderr)
        self.assertTrue((state / "published.json").exists())
        self.assertFalse((state / "running.json").exists())

    def test_prebuilt_cannot_publish_new_commit_over_running_state(self):
        state = self.prepared()
        self.invoke("prebuilt-publish", "profile")
        self.invoke("prebuilt-begin", "profile")
        self.git(self.work, "checkout", "-q", "v2")
        self.invoke("prebuilt-resume", "profile", success=False)
        self.invoke("prebuilt-publish", "profile", success=False)
        self.assertTrue((state / "running.json").exists())
        self.assertFalse((state / "published.json").exists())

    def test_ref_and_origin_mismatch_do_not_replace_checkout(self):
        self.warm()
        head = self.git(self.work, "rev-parse", "HEAD")
        no_stamp = self.invoke("menu", self.upstream, "v2", success=False)
        self.assertIn("SRC_BRANCH", no_stamp.stderr)
        self.invoke("menu", self.upstream, "v1")
        self.assertIn("SRC_BRANCH", self.invoke("menu", self.upstream, "v2", success=False).stderr)
        self.assertIn("SRC_REPO", self.invoke("menu", "wrong", "v1", success=False).stderr)
        self.assertEqual(head, self.git(self.work, "rev-parse", "HEAD"))
        self.assertEqual("one", (self.work / "Makefile").read_text(encoding="utf-8").strip())

    @unittest.skipIf(os.name == "nt", "feed preparation executes a POSIX fixture")
    def test_retry_after_interrupted_initial_fetch(self):
        (self.work / "dl").mkdir()
        (self.work / "dl/keep").touch()
        self.invoke("menu", self.upstream, "missing", success=False)
        self.assertTrue((self.work / ".git/HEAD").exists())
        self.assertFalse((self.work / "Makefile").exists())
        (self.upstream / "scripts").mkdir()
        feeds = self.upstream / "scripts/feeds"
        feeds.write_text("#!/bin/sh\nmkdir -p feeds\ntouch feeds/base.index\n", encoding="utf-8")
        feeds.chmod(0o755)
        self.git(self.upstream, "add", "scripts/feeds")
        self.git(self.upstream, "commit", "-qm", "feed fixture")
        self.git(self.upstream, "tag", "missing")
        self.invoke("menu", self.upstream, "missing")
        self.assertTrue((self.work / "dl/keep").exists())
        self.assertTrue((self.work / "feeds/base.index").exists())
        pending = self.work / ".git/routerfw-menu-feeds-pending.json"
        pending.write_text("true", encoding="utf-8")
        index = self.work / "feeds/base.index"
        os.utime(index, (1, 1))
        self.invoke("menu", self.upstream, "missing")
        self.assertFalse(pending.exists())
        self.assertGreater(index.stat().st_mtime, 1)

    @unittest.skipIf(os.name == "nt", "feed preparation executes a POSIX fixture")
    def test_menu_repairs_feed_links_and_only_fetches_missing_indexes(self):
        self.warm()
        recipe = self.recipe()
        config = self.work / "feeds.conf"
        config.write_text("src-git base https://example.invalid/base\nsrc-git extra https://example.invalid/extra\n",
                          encoding="utf-8")
        feeds = self.work / "scripts/feeds"
        feeds.parent.mkdir()
        feeds.write_text("""#!/bin/sh
set -e
if [ "$1" = list ]; then
    test "$2" = -n
    printf '%s\\n' base extra
    exit 0
fi
echo "$1" >> calls
case "$1" in
    update) mkdir -p feeds/base feeds/extra; touch feeds/base.index feeds/extra.index ;;
    install)
        test -f package/custom-imports/demo/Makefile
        mkdir -p package/feeds/base
        ln -sfn ../../../package/custom-imports/demo package/feeds/base/demo
        ;;
esac
""", encoding="utf-8")
        feeds.chmod(0o755)
        self.invoke("menu", self.upstream, "v1", self.source)
        link = self.work / "package/feeds/base/demo"
        self.assertTrue(link.is_symlink())
        self.assertEqual(recipe.joinpath("Makefile").read_bytes(), link.joinpath("Makefile").read_bytes())
        link.unlink()
        self.invoke("menu", self.upstream, "v1", self.source)
        self.assertTrue(link.is_symlink())
        self.assertEqual(["update", "install", "install"],
                         (self.work / "calls").read_text(encoding="utf-8").splitlines())
        self.assertTrue((recipe / "Makefile").exists())

    @unittest.skipIf(os.name == "nt", "fixture uses POSIX symlinks and find")
    def test_previous_scan_boundary_survives_managed_namespace_and_removal(self):
        self.warm()
        normal = self.recipe() / "Makefile"
        deep = self.source / "outer/middle/group/deep/Makefile"
        deep.parent.mkdir(parents=True)
        deep.write_text("deep recipe\n", encoding="utf-8")
        (deep.parent / "payload.txt").write_text("sibling input\n", encoding="utf-8")
        self.invoke("sync", self.source)
        stage = self.work / "package/custom-imports"

        def find_recipes():
            found = subprocess.check_output(
                ["find", "-L", "package", "-mindepth", "1", "-maxdepth", "5", "-name", "Makefile"],
                cwd=self.work, text=True).splitlines()
            return [self.work / path for path in found]

        observed = find_recipes()
        self.assertEqual(2, len(observed))
        alias, = (path for path in observed if path.read_bytes() == deep.read_bytes())
        self.assertEqual(deep.read_bytes(), alias.read_bytes())
        # OpenWrt строит имя install-метки из последнего компонента пути.
        self.assertEqual(alias.parent.name, deep.parent.name)
        self.assertEqual("sibling input\n", (alias.parent / "payload.txt").read_text(encoding="utf-8"))
        self.assertEqual((stage / deep.relative_to(self.source)).resolve(), alias.resolve())
        self.invoke("sync", self.source)
        self.assertEqual(2, len(find_recipes()))
        deep.unlink()
        self.invoke("sync", self.source)
        recipe, = find_recipes()
        self.assertEqual(normal.read_bytes(), recipe.read_bytes())
        self.assertFalse(alias.parent.exists())

    def test_legacy_duplicates_archived_and_unknown_preserved(self):
        self.warm()
        recipe = self.recipe()
        dest = self.work / "package/custom-imports"
        dest.mkdir()
        shutil.copytree(recipe, dest / "demo")
        legacy = self.work / "package/demo"
        shutil.copytree(recipe, legacy)
        self.invoke("sync", self.source)
        self.assertFalse(legacy.exists())
        self.assertEqual(1, len(list((self.work / ".git").glob("routerfw-legacy-packages-*/demo/Makefile"))))
        unknown = self.work / "package/unrelated"
        unknown.mkdir()
        (unknown / "Makefile").write_text("unowned", encoding="utf-8")
        self.assertIn("Unknown legacy", self.invoke("sync", self.source, success=False).stderr)
        self.assertTrue((unknown / "Makefile").exists())

    def test_modified_managed_tree_is_not_overwritten(self):
        self.warm()
        recipe = self.recipe()
        self.invoke("sync", self.source)
        target = self.work / "package/custom-imports/demo/Makefile"
        target.write_text("local edits", encoding="utf-8")
        (recipe / "Makefile").write_text("new input", encoding="utf-8")
        self.assertIn("local edits", self.invoke("sync", self.source, success=False).stderr)
        self.assertEqual("local edits", target.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "fixture uses POSIX symlinks")
    def test_link_inside_source_kept_and_external_link_rejected(self):
        self.warm()
        recipe = self.recipe()
        (recipe / "inside").symlink_to("old.patch")
        self.invoke("sync", self.source)
        managed = self.work / "package/custom-imports/demo"
        self.assertEqual("old.patch", os.readlink(managed / "inside"))
        (recipe / "outside").symlink_to("../../shared")
        self.assertIn("leaves its root", self.invoke("sync", self.source, success=False).stderr)
        self.assertFalse((managed / "outside").exists())

    def test_interrupted_directory_swap_retries(self):
        self.warm()
        recipe = self.recipe()
        self.invoke("sync", self.source)
        (self.work / "package/custom-imports").rename(self.work / ".git/routerfw-packages.previous")
        (recipe / "old.patch").unlink()
        self.invoke("sync", self.source)
        self.assertFalse((self.work / ".git/routerfw-packages.previous").exists())
        self.assertTrue((self.work / "package/custom-imports/demo/Makefile").exists())
        self.assertFalse((self.work / "package/custom-imports/demo/old.patch").exists())
