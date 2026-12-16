#!/usr/bin/env python3
"""Общее состояние постоянного дерева Source Builder и Menuconfig."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time


PACKAGE_DIR = Path("package/custom-imports")
GIT_DIR = Path(".git")
CHECKOUT = GIT_DIR / "routerfw-checkout.json"
PREVIOUS = GIT_DIR / "routerfw-packages.previous"
FEEDS_PENDING = GIT_DIR / "routerfw-menu-feeds-pending.json"
MARKER = ".routerfw-packages.json"
DEPTH_ALIAS = ".routerfw-depth-"
# Стандартная глубина поиска пакетов в поддерживаемых ветках OpenWrt.
PACKAGE_SCAN_DEPTH = 5


def operator_text(key, *values):
    # Не исполняем каталоги как shell-код. Протокольные reuse/refresh не переводим.
    lang = re.split(r"[_\-.@]", os.environ.get("SYS_LANG", "en").lower(), maxsplit=1)[0]
    if lang not in ("ru", "en", "fa", "zh"):
        lang = "en"
    roots = (Path("/routerfw-lang"), Path(__file__).resolve().with_name("lang"))
    for root in roots:
        for locale in dict.fromkeys((lang, "en")):
            try:
                lines = (root / ("build." + locale + ".env")).read_text(encoding="utf-8-sig").splitlines()
            except OSError:
                continue
            prefix = key + "="
            for line in lines:
                if line.startswith(prefix):
                    return re.sub(r"@([1-9][0-9]*)@", lambda match: (
                        str(values[int(match[1]) - 1]) if int(match[1]) <= len(values) else match[0]
                    ), line[len(prefix):])
    return "{} {}".format(key, " ".join(map(str, values))).rstrip()


def git(*args):
    return subprocess.check_output(["git", *args], universal_newlines=True).strip()


def present(path):
    return path.exists() or path.is_symlink()


def directory(path):
    if path.is_symlink() or not path.is_dir():
        raise ValueError("Not a regular directory: {}".format(path))


def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Not a regular state file: {}".format(path))
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=str(path.parent),
                                     prefix=".routerfw-", delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(value, handle, sort_keys=True)
            handle.close()
            os.replace(str(temp), str(path))
        finally:
            if temp.exists():
                temp.unlink()


def verify_ref(repo, ref):
    if not repo or not ref or ref.startswith("-"):
        raise ValueError("SRC_REPO and SRC_BRANCH must be set")
    git("check-ref-format", "--branch", ref)


def origin(repo):
    if git("remote", "get-url", "origin") != repo:
        raise ValueError("SRC_REPO differs from the populated checkout; keep or reset this profile's source workdir")


def record(repo, ref):
    directory(GIT_DIR)
    origin(repo)
    write_json(CHECKOUT, [repo, ref, git("rev-parse", "--verify", "HEAD")])


def menu_feeds_incomplete():
    # Наличие индекса одного фида не подтверждает индексы остальных.
    config = next((path for path in (Path("feeds.conf"), Path("feeds.conf.default"))
                   if path.is_file()), None)
    if config is None:
        return not any(Path("feeds").glob("*.index"))
    # OpenWrt сам разворачивает src-include и разбирает флаги фидов.
    names = subprocess.check_output(["./scripts/feeds", "list", "-n"],
                                    universal_newlines=True).splitlines()
    if any(not re.fullmatch(r"\w+", name) for name in names):
        raise ValueError("Unexpected output from scripts/feeds list -n")
    root = Path("feeds")
    return any(not (root / name).is_dir() or not (root / (name + ".index")).is_file()
               for name in names)


def menu_checkout(repo, ref, source=None):
    if present(SOURCE_REFRESH):
        raise ValueError("Source refresh interrupted; retry the original Source Builder profile first")
    verify_ref(repo, ref)
    if present(GIT_DIR):
        directory(GIT_DIR)
        if not (GIT_DIR / "HEAD").is_file() or (GIT_DIR / "HEAD").is_symlink():
            raise ValueError("Unexpected .git metadata; source workdir left unchanged")
        result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, universal_newlines=True)
        head = result.stdout.strip() if result.returncode == 0 else ""
    else:
        head = ""
    if head:
        origin(repo)
        requested = [repo, ref, head]
        if present(CHECKOUT):
            if read_json(CHECKOUT) != requested:
                raise ValueError("SRC_BRANCH does not match the prepared checkout; run Source Builder for this profile first")
        else:
            # Старые тома не имеют штампа. Не меняем checkout ради проверки.
            git("fetch", "--no-tags", "origin", ref)
            if git("rev-parse", "--verify", "FETCH_HEAD^{commit}") != head:
                raise ValueError("SRC_BRANCH does not match the prepared checkout; run Source Builder first")
        if not Path("Makefile").is_file():
            raise ValueError("Prepared checkout is missing Makefile")
    else:
        if any(p.name not in (".git", "dl") for p in Path(".").iterdir()):
            raise ValueError("Cannot initialize a nonempty source workdir")
        if not present(GIT_DIR):
            git("init")
        if "origin" not in git("remote").splitlines():
            git("remote", "add", "origin", repo)
        origin(repo)
        git("fetch", "--no-tags", "origin", ref)
        write_json(FEEDS_PENDING, True)
        git("checkout", "--detach", git("rev-parse", "--verify", "FETCH_HEAD^{commit}"))
    refresh = present(FEEDS_PENDING) or menu_feeds_incomplete()
    if refresh:
        write_json(FEEDS_PENDING, True)
        subprocess.check_call(["./scripts/feeds", "update", "-a"])
        if menu_feeds_incomplete():
            raise ValueError("Missing feeds indexes after update")
    if source is not None:
        synchronize(Path(source))
    if refresh or source is not None:
        # Индекс и ссылки package/feeds — разное состояние. На прогретом
        # дереве это локальный install без повторного сетевого update.
        subprocess.check_call(["./scripts/feeds", "install", "-a"])
    if refresh:
        FEEDS_PENDING.unlink()
    if not present(CHECKOUT):
        record(repo, ref)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inventory(root, managed=False):
    directory(root)
    resolved_root = root.resolve()
    rows = {}

    def walk(path):
        rel = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            rows[rel] = ["dir", stat.S_IMODE(mode)]
            for child in sorted(path.iterdir()):
                walk(child)
        elif stat.S_ISREG(mode):
            rows[rel] = [sha256(path), stat.S_IMODE(mode)]
        elif stat.S_ISLNK(mode):
            target = os.readlink(str(path))
            if Path(target).is_absolute():
                raise ValueError("Absolute source package link: {}".format(path))
            try:
                path.resolve().relative_to(resolved_root)
            except (ValueError, RuntimeError):
                raise ValueError("Source package link leaves its root or loops: {}".format(path))
            rows[rel] = ["link", target]
        else:
            raise ValueError("Unsupported package entry: {}".format(path))

    for entry in sorted(root.iterdir()):
        if not (managed and entry.name == MARKER):
            walk(entry)
    return rows


def path_rows(rows, name):
    return {key: value for key, value in rows.items() if key == name or key.startswith(name + "/")}


def migrate_root(rows, tracked):
    moves = []
    for path in sorted(PACKAGE_DIR.parent.iterdir()):
        if path == PACKAGE_DIR or path.name in tracked:
            continue
        # Раньше SB копировал прямо в package/. Не удаляем неизвестное: для
        # точной копии сохраняем архив, остальное требует чистого рабочего тома.
        expected = path_rows(rows, path.name)
        looks_like_package = not path.is_symlink() and path.is_dir() and any(path.rglob("Makefile"))
        if not expected and not looks_like_package:
            continue
        if not expected or path.is_symlink():
            raise ValueError("Unknown legacy source package {}; use a clean source workdir or move it explicitly".format(path))
        if path.is_dir():
            actual = {path.name: ["dir", stat.S_IMODE(path.stat().st_mode)]}
            actual.update({path.name + "/" + key: item for key, item in inventory(path).items()})
        elif path.is_file():
            actual = {path.name: [sha256(path), stat.S_IMODE(path.stat().st_mode)]}
        else:
            raise ValueError("Unexpected legacy package entry: {}".format(path))
        if actual != expected:
            raise ValueError("Legacy source package differs from input: {}; use a clean source workdir or move it explicitly".format(path))
        moves.append(path)
    return moves


def depth_aliases(source):
    # Перенос в package/custom-imports добавил один уровень. Даём короткий
    # путь только каталогам на прежней границе сканирования; самого рецепта
    # не копируем второй раз, его соседние файлы и ссылки остаются на месте.
    aliases = {}
    for current, dirs, files in os.walk(str(source), followlinks=True, onerror=_raise_walk_error):
        path = Path(current).relative_to(source)
        depth = len(path.parts)
        if depth >= PACKAGE_SCAN_DEPTH - 1:
            dirs.clear()
        if depth == PACKAGE_SCAN_DEPTH - 1 and "Makefile" in files:
            target = path.as_posix()
            container = DEPTH_ALIAS + hashlib.sha256(target.encode("utf-8")).hexdigest()
            # package/install берёт имя каталога из пути метаданных, а
            # компилятор пишет *.install под фактическим именем рецепта.
            # Хеш может именовать только родителя, не каталог рецепта.
            aliases[container] = ["dir", 0o755]
            aliases[container + "/" + path.name] = ["link", "../" + target]
    return aliases


def synchronize(source):
    directory(GIT_DIR)
    directory(PACKAGE_DIR.parent)
    if git("ls-files", "--", str(PACKAGE_DIR)):
        raise ValueError("Upstream already uses {}".format(PACKAGE_DIR))
    rows = inventory(source)
    if MARKER in rows or any(key.startswith(DEPTH_ALIAS) for key in rows):
        raise ValueError("Reserved source package name in {}".format(source))
    aliases = depth_aliases(source)
    desired = dict(rows)
    desired.update(aliases)
    if present(PREVIOUS):
        directory(PREVIOUS)
        if inventory(PREVIOUS, True) != read_json(PREVIOUS / MARKER):
            raise ValueError("Interrupted package update preserved at {}".format(PREVIOUS))
        if not present(PACKAGE_DIR):
            PREVIOUS.rename(PACKAGE_DIR)
        elif inventory(PACKAGE_DIR, True) == read_json(PACKAGE_DIR / MARKER):
            shutil.rmtree(str(PREVIOUS))
        else:
            raise ValueError("Interrupted package update preserved at {}".format(PREVIOUS))

    tracked = {name.split("/")[1] for name in git("ls-files", "-z", "--", "package/").split("\0")
               if "/" in name}
    moves = migrate_root(rows, tracked)
    old = inventory(PACKAGE_DIR, True) if present(PACKAGE_DIR) else None
    if old is not None:
        marker = PACKAGE_DIR / MARKER
        if present(marker):
            if read_json(marker) != old:
                raise ValueError("Managed source packages have local edits: {}".format(PACKAGE_DIR))
        elif old != rows:
            raise ValueError("Unknown legacy Menuconfig packages at {}; use a clean source workdir or move it explicitly".format(PACKAGE_DIR))
        else:
            write_json(marker, old)

    update = old != desired and (old is not None or bool(desired))
    # scan.mk может не заметить удаление последнего Makefile без перескана.
    if moves or update:
        # Не трогаем промежуточную сборку; сбрасываем только индекс пакетов.
        tmp = Path("tmp")
        if present(tmp):
            directory(tmp)
        info = tmp / "info"
        if present(info):
            directory(info)
        scan = [tmp / ".packageinfo"]
        scan.extend(info.glob(".files-packageinfo-*"))
        scan.extend(info.glob(".overrides-packageinfo-*"))
        scan.extend((info / ".files-packageinfo.mk", info / ".files-packageinfo.stamp"))
        for path in scan:
            if present(path):
                path.unlink()

    if moves:
        backup = Path(tempfile.mkdtemp(prefix="routerfw-legacy-packages-", dir=str(GIT_DIR)))
        for path in moves:
            path.rename(backup / path.name)
        print("[PKG] " + operator_text("Sb_LegacyPackagesSaved", backup), flush=True)
    if update:
        with tempfile.TemporaryDirectory(prefix="routerfw-packages-", dir=str(GIT_DIR)) as name:
            tree = Path(name) / "tree"
            shutil.copytree(str(source), str(tree), symlinks=True)
            if inventory(tree) != rows:
                raise ValueError("Source packages changed during synchronization")
            for name, (kind, value) in sorted(aliases.items()):
                path = tree / name
                if kind == "dir":
                    path.mkdir(mode=value)
                    path.chmod(value)
                else:
                    path.symlink_to(value, target_is_directory=True)
            if inventory(tree) != desired:
                raise ValueError("Managed package aliases do not match the snapshot")
            write_json(tree / MARKER, desired)
            if old is not None:
                PACKAGE_DIR.rename(PREVIOUS)
            try:
                tree.rename(PACKAGE_DIR)
            except OSError:
                if present(PREVIOUS) and not present(PACKAGE_DIR):
                    PREVIOUS.rename(PACKAGE_DIR)
                raise
            if present(PREVIOUS):
                shutil.rmtree(str(PREVIOUS))



PREBUILT = Path(".routerfw-prebuilt-build")
PREBUILT_READY = PREBUILT / "published.json"
PREBUILT_RUNNING = PREBUILT / "running.json"
PREBUILT_SELECTION = PREBUILT / "selection.json"
PREBUILT_CLAIM = PREBUILT / "claim.json"


def prebuilt_identity(values):
    return [1, *values, git("rev-parse", "--verify", "HEAD")]


def prebuilt_tree(path):
    """Фиксируем байты, типы, права и ссылки, не переходя по symlink."""
    directory(path)
    digest = hashlib.sha256()
    for current, dirs, files in os.walk(str(path), followlinks=False, onerror=_raise_walk_error):
        dirs.sort()
        for name in sorted(dirs + files):
            child = Path(current) / name
            mode = child.lstat().st_mode
            if stat.S_ISLNK(mode):
                payload = os.readlink(str(child))
            elif stat.S_ISREG(mode):
                payload = sha256(child)
            elif stat.S_ISDIR(mode):
                payload = None
            else:
                raise ValueError("Unexpected prebuilt file: {}".format(child))
            row = (str(child.relative_to(path)), mode, payload)
            digest.update(json.dumps(row).encode("ascii") + b"\n")
    return digest.hexdigest()


def _raise_walk_error(error):
    raise error


def prebuilt_components():
    values = read_json(PREBUILT_SELECTION)
    if not isinstance(values, list) or len(values) != 5 or any(
            not isinstance(value, str) or any(c.isspace() for c in value) for value in values):
        raise ValueError("Invalid prebuilt component selection")
    host, cross, cross_sha, llvm, llvm_sha = values
    if not (host or cross or llvm) or bool(cross) != bool(cross_sha) or bool(llvm) != bool(llvm_sha):
        raise ValueError("Incomplete prebuilt component selection")
    return values


def prebuilt_fingerprint():
    host, cross, _, llvm, _ = prebuilt_components()
    paths = [PREBUILT / name for name in ("selection.json", "original", "config", "evidence.json")]
    if cross or llvm:
        paths.append(PREBUILT / "release-evidence")
    if cross:
        paths.append(PREBUILT / "cross")
    if llvm:
        link = Path("llvm-bpf")
        if not link.is_symlink() or os.readlink(str(link)) != str((PREBUILT / "llvm/llvm-bpf").absolute()):
            raise ValueError("Unexpected llvm-bpf symlink")
        paths.append(PREBUILT / "llvm")
    if host:
        directory(Path("staging_dir"))
        paths.append(Path("staging_dir/host"))
    result = {}
    for path in paths:
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            result[str(path)] = prebuilt_tree(path)
        elif stat.S_ISREG(mode):
            result[str(path)] = sha256(path)
        else:
            raise ValueError("Unexpected prebuilt node: {}".format(path))
    return result


SOURCE_INPUTS = GIT_DIR / "routerfw-source-inputs.json"
SOURCE_REFRESH = GIT_DIR / "routerfw-source-refresh.json"
SOURCE_SAVED_PREFIX = "routerfw-source-saved-"
# Только каталоги продуктов компиляции; feeds, исходники и входы сюда не входят.
SOURCE_GENERATED = ("bin", "build_dir", "staging_dir", "tmp", ".routerfw-prebuilt-build")
SOURCE_GENERATED_STATE = "routerfw-generated.json"
SOURCE_ARCHIVE_PAYLOAD = "worktree"


def native_source_metadata(path):
    """GNU find внутри контейнера; последнее поле отделено NUL."""
    digest = hashlib.sha256()
    env = dict(os.environ, LC_ALL="C")
    # Имя может содержать '|', но все шесть полей справа числовые;
    # поэтому запись однозначна, а NUL не может быть частью имени.
    fmt = r"%P|%D|%i|%m|%s|%T@|%C@\0"
    with subprocess.Popen(["find", str(path), "-xdev", "-mindepth", "1", "-printf", fmt],
                          stdout=subprocess.PIPE, env=env) as scan:
        try:
            order = subprocess.Popen(["sort", "-z"], stdin=scan.stdout, stdout=subprocess.PIPE, env=env)
        finally:
            scan.stdout.close()
        with order:
            for chunk in iter(lambda: order.stdout.read(1024 * 1024), b""):
                digest.update(chunk)
            if order.wait() != 0:
                raise ValueError("Cannot sort workdir metadata")
        if scan.wait() != 0:
            raise ValueError("Cannot read workdir metadata")
    return digest.hexdigest()


def portable_source_metadata(path):
    # Test seam used by native Windows; shipping launcher executes in Linux.
    digest = hashlib.sha256()
    for current, dirs, files in os.walk(str(path), onerror=_raise_walk_error):
        dirs.sort()
        for entry in sorted(dirs + files):
            item = Path(current) / entry
            meta = item.lstat()
            row = (str(item.relative_to(path)), meta.st_dev, meta.st_ino,
                   meta.st_mode, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)
            digest.update(json.dumps(row).encode("ascii") + b"\n")
    return digest.hexdigest()


def source_generated(paths, names=SOURCE_GENERATED):
    result = {}
    for name in names:
        path = paths / name
        if not path.is_symlink() and path.is_dir() and not source_has_mount(path):
            info = path.stat()
            native = sys.platform == "linux"
            checksum = native_source_metadata(path) if native else portable_source_metadata(path)
            version = "native-v1" if native else "portable-v1"
            result[name] = [version, info.st_dev, info.st_ino, checksum]
    return result


def source_protected(hook, patches, existing=True):
    # Не принимаем за свои существующие каталоги, а также результаты,
    # в которые профилю явно разрешено писать через произвольный hook.
    if hook is not None:
        return list(SOURCE_GENERATED)
    return [name for name in SOURCE_GENERATED
            if (existing and present(Path(name))) or present(Path(patches) / name)]


def source_has_mount(path):
    if sys.platform != "linux":
        return False
    root = os.fsencode(os.path.abspath(str(path)))
    # mountinfo экранирует пробелы, обратные слеши и управляющие символы.
    for row in Path("/proc/self/mountinfo").read_bytes().splitlines():
        mount = re.sub(rb"\\([0-7]{3})", lambda token: bytes([int(token[1], 8)]), row.split()[4])
        if mount == root or mount.startswith(root + b"/"):
            return True
    return False


def source_inputs_seal():
    state = read_json(SOURCE_INPUTS)
    if not state.get("seal_generation"):
        return
    names = [name for name in SOURCE_GENERATED if name not in state["protected"]]
    try:
        state["generated"] = source_generated(Path("."), names)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        state["generated"] = {}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print("[SOURCE WARNING] " + stamp + " " + operator_text("Sb_WorkdirReceiptFailed", error),
              file=sys.stderr)
    state["seal_generation"] = False
    write_json(SOURCE_INPUTS, state)
    for archive in GIT_DIR.glob(SOURCE_SAVED_PREFIX + "*"):
        if archive.is_symlink() or not archive.is_dir():
            continue
        receipt = archive / SOURCE_GENERATED_STATE
        if not present(receipt):
            continue
        try:
            old = read_json(receipt)
            if not isinstance(old, dict):
                raise ValueError("Invalid generated directory receipt")
            payload = archive / SOURCE_ARCHIVE_PAYLOAD
            directory(payload)
            names = [item for item in SOURCE_GENERATED if item in old]
            for name, metadata in source_generated(payload, names).items():
                if old.get(name) == metadata and not source_has_mount(payload / name):
                    # Только после публикации нового результата и только ранее
                    # запечатанные каталоги, принадлежащие сборщику.
                    shutil.rmtree(str(payload / name))
            receipt.unlink()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            # Прошивка уже опубликована. Сохраняем остаток и квитанцию для
            # ручной проверки, не выдавая ошибку уборки за ошибку сборки.
            timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            print("[SOURCE WARNING] " + timestamp + " " + operator_text("Sb_WorkdirCleanupFailed", archive, error),
                  file=sys.stderr)



def source_input_digest(hook, patches):
    hook, patches = Path(hook), Path(patches)
    hook_hash = None
    if present(hook):
        if hook.is_symlink() or not hook.is_file():
            raise ValueError("Invalid source hook")
        hook_hash = sha256(hook)
    patch_hash = None
    if present(patches):
        directory(patches)
        # Пустые каталоги не меняют входы сборки.
        if any(files or any((Path(parent) / name).is_symlink() for name in dirs)
               for parent, dirs, files in os.walk(str(patches), onerror=_raise_walk_error)):
            patch_hash = prebuilt_tree(patches)
    return [hook_hash, patch_hash]


def source_inputs_verify(hook, patches):
    if read_json(SOURCE_INPUTS)["inputs"] != source_input_digest(hook, patches):
        raise ValueError("Source hook or patch changed during build; repeat the original profile")


def source_refresh_user_feeds(previous, patches):
    """Не теряем пользовательский feeds.conf и не наследуем управляемый."""
    feeds = Path("feeds.conf")
    if not present(feeds):
        return None
    if feeds.is_symlink() or not feeds.is_file():
        raise ValueError("Cannot identify a non-regular feeds.conf")
    content = sha256(feeds)
    owned = Path(".routerfw_patch_owned_v1")
    if present(owned):
        if owned.is_symlink() or not owned.is_file():
            raise ValueError("Invalid patch ownership state for feeds.conf")
        data = owned.read_bytes()
        fields = data.split(b"\0")
        if fields[-1] != b"" or len(fields) % 2 != 1:
            raise ValueError("Incomplete patch ownership state for feeds.conf")
        for digest, path in zip(fields[0:-1:2], fields[1:-1:2]):
            if not re.fullmatch(rb"[0-9a-f]{64}", digest):
                raise ValueError("Invalid patch ownership hash for feeds.conf")
            if path == b"feeds.conf":
                if digest.decode("ascii") != content:
                    raise ValueError("Managed feeds.conf was manually changed")
                return None
    if git("ls-tree", "HEAD", "--", "feeds.conf"):
        if git("diff", "HEAD", "--", "feeds.conf"):
            raise ValueError("Tracked feeds.conf was manually changed")
        return None  # Восстановится из точного checkout.
    if previous and previous["inputs"][0] is not None:
        if previous.get("user_feeds") != content:
            raise ValueError("Ambiguous ownership of feeds.conf after running a shell hook")
    if present(Path(patches) / "feeds.conf"):
        raise ValueError("A source patch would overwrite user feeds.conf")
    return content


def source_inputs(hook, patches, *args):
    """Пересоздаём рабочее дерево при смене патчей, не удаляя старые файлы."""
    check_space = bool(args and args[0] == "workdir-50-gib")
    if check_space:
        args = args[1:]
    identity = prebuilt_identity(args)
    current = source_input_digest(hook, patches)
    if present(SOURCE_REFRESH):
        pending = read_json(SOURCE_REFRESH)
        if pending["identity"] != identity:
            raise ValueError("Interrupted source refresh belongs to another checkout")
        archive_name = pending["archive"]
        if not re.fullmatch(SOURCE_SAVED_PREFIX + r"[A-Za-z0-9_]+", archive_name):
            raise ValueError("Invalid source refresh archive name")
        archive = GIT_DIR / archive_name
        directory(archive)
        user_feeds = pending["user_feeds"]
    else:
        previous = read_json(SOURCE_INPUTS) if present(SOURCE_INPUTS) else None
        if previous is not None and previous["identity"] != identity:
            # При обычном обновлении ветки идентичность самого prebuilt проверяется отдельно.
            if previous["identity"][:-1] != identity[:-1] and present(PREBUILT):
                raise ValueError("Prepared source identity changed")
        interrupted = False
        if present(PREBUILT):
            directory(PREBUILT)
            if present(PREBUILT_RUNNING):
                running = read_json(PREBUILT_RUNNING)
                if running["identity"] != identity or not isinstance(running["files"], dict) or not running["files"]:
                    raise ValueError("Interrupted prebuilt workdir identity cannot be verified")
                # Проверяем происхождение, не состояние исполняемых файлов:
                # после прерванного запуска они не участвуют в повторе.
                if present(PREBUILT_READY) and read_json(PREBUILT_READY)["identity"] != identity:
                    raise ValueError("Conflicting prebuilt publication state")
                interrupted = True
            elif not present(PREBUILT_READY) and present(PREBUILT_CLAIM):
                if read_json(PREBUILT_CLAIM) != {"identity": identity, "phase": "fresh"}:
                    raise ValueError("Unpublished prebuilt workdir identity cannot be verified")
                interrupted = True
            else:
                # Старые опубликованные prebuilt-деревья допустимы только без хуков/патчей.
                prebuilt_state("prebuilt-check", args)
        if not interrupted and current == (previous["inputs"] if previous is not None else [None, None]):
            if previous is None or previous.get("seal_generation"):
                # Legacy entry / retry of the first build: any already-present
                # generated-name directory may have acquired unmanaged files.
                write_json(SOURCE_INPUTS, {"identity": identity, "inputs": current,
                                           "user_feeds": (previous or {}).get("user_feeds"),
                                           "seal_generation": True,
                                           "protected": source_protected(current[0], patches)})
            # Обычный тёплый проход не сканирует и не выдаёт старым результатам
            # новое право на очистку: изменившееся содержимое останется в архиве.

            print("reuse")
            return
        # Docker/Podman проверяют лимит отдельно на входе builder; дополнительная
        # проверка непосредственно рабочего тома до сохранения старого дерева.
        if check_space and shutil.disk_usage(".").free < 50 * 1024 ** 3:
            raise ValueError("Source refresh requires 50 GiB free on the workdir volume")
        user_feeds = source_refresh_user_feeds(previous, patches)
        keep = {".git", "dl"}
        if user_feeds is not None:
            keep.add("feeds.conf")
        if any(source_has_mount(path) for path in Path(".").iterdir() if path.name not in keep):
            raise ValueError("Source refresh cannot move mounted worktree contents")
        archive = Path(tempfile.mkdtemp(prefix=SOURCE_SAVED_PREFIX, dir=str(GIT_DIR)))
        (archive / SOURCE_ARCHIVE_PAYLOAD).mkdir()
        if previous is not None and previous.get("generated"):
            write_json(archive / SOURCE_GENERATED_STATE, previous["generated"])
        write_json(SOURCE_REFRESH, {"identity": identity, "archive": archive.name, "user_feeds": user_feeds})

    # dl — отдельный mount, /ccache расположен снаружи; .git остаётся для checkout.
    # Переименование сохраняет и неизвестные локальные файлы, не разыменовывая ссылки.
    payload = archive / SOURCE_ARCHIVE_PAYLOAD
    directory(payload)
    keep = {".git", "dl"}
    if user_feeds is not None:
        feeds = Path("feeds.conf")
        if feeds.is_symlink() or not feeds.is_file() or sha256(feeds) != user_feeds:
            raise ValueError("User feeds.conf changed during source refresh")
        keep.add(feeds.name)
    entries = [path for path in Path(".").iterdir() if path.name not in keep]
    if any(source_has_mount(path) for path in entries):
        raise ValueError("Source refresh cannot move mounted worktree contents")
    if any(present(payload / path.name) for path in entries):
        raise ValueError("Source refresh archive already contains a live entry")
    for path in entries:
        path.rename(payload / path.name)
    write_json(SOURCE_INPUTS, {"identity": identity, "inputs": current, "user_feeds": user_feeds,
                               "seal_generation": True, "protected": source_protected(current[0], patches, existing=False)})
    SOURCE_REFRESH.unlink()
    print("[SOURCE] " + operator_text("Sb_WorkdirSaved", archive), file=sys.stderr)
    print("refresh")


def prebuilt_state(action, args):
    if action == "prebuilt-claim":
        if present(PREBUILT):
            raise ValueError("Do not claim an existing prebuilt directory")
        with tempfile.TemporaryDirectory(prefix=".routerfw-prebuilt-claim-", dir=".") as name:
            tree = Path(name) / "prepared"
            tree.mkdir()
            write_json(tree / PREBUILT_CLAIM.name, {"identity": prebuilt_identity(args), "phase": "fresh"})
            # Каталог появляется сразу со штампом. Его нельзя открыть для
            # повторного использования до отдельной публикации прошивки.
            tree.rename(PREBUILT)
        return
    directory(PREBUILT)
    if action == "prebuilt-select":
        write_json(PREBUILT_SELECTION, args)
        prebuilt_components()
    elif action == "prebuilt-components":
        print("\n".join(prebuilt_components()))
    elif action in ("prebuilt-check", "prebuilt-begin"):
        old = read_json(PREBUILT_READY)
        if present(PREBUILT_RUNNING) or old["identity"] != prebuilt_identity(args):
            raise ValueError("Prebuilt workdir identity changed or previous run was interrupted")
        if action == "prebuilt-begin":
            if old["files"] != prebuilt_fingerprint():
                raise ValueError("Prepared prebuilt files changed")
            # Расходуем штамп после успешной проверки Git, до checkout.
            PREBUILT_READY.rename(PREBUILT_RUNNING)
    elif action == "prebuilt-resume":
        old = read_json(PREBUILT_RUNNING)
        if old["identity"] != prebuilt_identity(args):
            raise ValueError("Source commit changed; keep the old workdir and use a fresh one")
    elif action == "prebuilt-publish":
        if present(PREBUILT_READY):
            raise ValueError("Do not replace an unused prebuilt completion stamp")
        identity = prebuilt_identity(args)
        evidence = {"identity": identity, "files": prebuilt_fingerprint()}
        if present(PREBUILT_RUNNING):
            started = read_json(PREBUILT_RUNNING)
            if started["identity"] != identity:
                raise ValueError("Cannot seal a different prebuilt identity")
        elif present(PREBUILT_CLAIM):
            claimed = read_json(PREBUILT_CLAIM)
            if claimed != {"identity": identity, "phase": "fresh"}:
                raise ValueError("Cannot publish an unverified fresh prebuilt directory")
        write_json(PREBUILT_READY, evidence)
        if present(PREBUILT_RUNNING):
            PREBUILT_RUNNING.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("menu", "record", "sync", "prebuilt-select", "prebuilt-components",
                                          "prebuilt-check", "prebuilt-claim", "prebuilt-begin", "prebuilt-publish", "prebuilt-resume",
                                          "source-inputs", "source-inputs-init", "source-inputs-seal",
                                          "source-inputs-verify"))
    parser.add_argument("args", nargs="*")
    opts = parser.parse_args()
    try:
        if opts.action == "menu":
            menu_checkout(*opts.args)
        elif opts.action == "record":
            record(*opts.args)
        elif opts.action == "sync":
            synchronize(Path(*opts.args))
        elif opts.action == "source-inputs":
            source_inputs(*opts.args)
        elif opts.action == "source-inputs-init":
            hook, patches, *identity = opts.args
            if present(SOURCE_INPUTS) or present(SOURCE_REFRESH):
                raise ValueError("Source input state already exists")
            captured = source_input_digest(hook, patches)
            write_json(SOURCE_INPUTS, {"identity": prebuilt_identity(identity), "inputs": captured,
                                       "seal_generation": True,
                                       "protected": source_protected(captured[0], patches)})
        elif opts.action == "source-inputs-verify":
            source_inputs_verify(*opts.args)
        elif opts.action == "source-inputs-seal":
            source_inputs_seal()
        else:
            prebuilt_state(opts.action, opts.args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print("[SOURCE SAFETY] {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
# checksum:MD5=9ddf458da8860486582276b64f3d82cd