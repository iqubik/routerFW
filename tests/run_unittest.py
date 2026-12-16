#!/usr/bin/env python3
# file: tests/run_unittest.py
"""Run the Python checks with per-test timings on Python 3.10 and newer."""

from collections import Counter
from pathlib import Path
import os
import tempfile
from time import perf_counter
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
(REPO / "tmp").mkdir(parents=True, exist_ok=True)
sys.dont_write_bytecode = True
# -B действует только в текущем интерпретаторе. Передаём правило подпроцессам.
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args):
        super().__init__(*args)
        self.timings = []
        self.saw_pass = False

    def addSuccess(self, test):
        super().addSuccess(test)
        self.saw_pass = True

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is None:
            self.saw_pass = True

    def startTest(self, test):
        super().startTest(test)
        self.started = perf_counter()

    def stopTest(self, test):
        milliseconds = round((perf_counter() - self.started) * 1000)
        self.timings.append((milliseconds, test.id()))
        if self.stream is not None:
            self.stream.writeln(f"[UNIT TIME] {milliseconds} ms | {test.id()}")
        super().stopTest(test)


# Только модули, где запуск идёт в личной временной директории, а общий
# репозиторий доступен только на чтение. Не дробим class/module fixtures.
# Тяжёлые модули идут первыми: в двух нативных BAT-прогонах меню профилей
# занимало 31–35 секунд и в конце очереди оставляло три слота без работы.
# Сценарии с реальными гонками, таймаутами и собственными пулами остаются
# последовательными. Каждый разрешённый модуль по-прежнему запускается целиком.
ISOLATED = (
    "test_cli_surface", "test_profile_pickers", "test_locale_launchers",
    "test_packer_publish", "test_update_install_windows", "test_src_workdir",
    "test_wizard_contract", "test_src_prebuilt", "test_ib_batch_supervisor", "test_windows_full_reset",
    "test_src_builder_ccache", "test_worktree_tree", "test_bat_checksum_io",
    "test_dialogue_helpers", "test_acceptance", "test_update_install_sh",
    "test_import_transaction", "test_update_status", "test_batch_wait",
    "test_firmware_checker_launch", "test_build_queue", "test_testgate",
    "test_tester_parity", "test_show_pkgs", "test_catalog_migration",
    "test_validate_build", "test_firmware_audit", "test_apk_bulk_mode",
    "test_builder_interactive_tty", "test_profile_state", "test_helper_locales",
    "test_single_build_log",
    "test_dialogue_launchers", "test_menuconfig_persistence",
    "test_ib_artifact_export", "test_cli_operator_locales", "test_checker_tree_locales",
    "test_apk_case_windows", "test_ib_package_staging", "test_apk_interactive",
    "test_package_source_zip", "test_ib_make_retry", "test_profile_zebra",
)
TEST_DIR = Path(__file__).resolve().parent


def cases(suite):
    if isinstance(suite, unittest.TestSuite):
        for part in suite:
            yield from cases(part)
    else:
        yield suite


class Description(str):
    """Фикстуры, subTest и локальные классы нельзя передавать через pickle."""

    def shortDescription(self):
        return None  # Полное описание уже подготовлено в дочернем процессе.


def run_module(name, ids, tmp, nested):
    tempfile.tempdir = tmp
    os.environ["ROUTERFW_TEST_JOBS"] = str(nested)
    suite = unittest.TestLoader().discover(str(TEST_DIR), pattern=f"{name}.py")
    if [case.id() for case in cases(suite)] != ids:
        raise RuntimeError(f"Python test inventory changed: {name}")
    result = TimedResult(None, True, 0)
    suite.run(result)
    outcomes = {}
    for kind in ("errors", "failures", "skipped", "expectedFailures"):
        outcomes[kind] = [(Description(result.getDescription(test)), info)
                          for test, info in getattr(result, kind)]
    outcomes["unexpectedSuccesses"] = [Description(result.getDescription(test))
                                       for test in result.unexpectedSuccesses]
    return result.testsRun, result.saw_pass, result.timings, outcomes


def scheduled_results(pool, modules, jobs, native_done=None):
    from collections import deque
    from concurrent.futures import FIRST_COMPLETED, wait

    # Две параллельные команды в CLI окупаются при запуске BAT и Bash вместе.
    # Важно вернуть второй слот сразу после CLI, а не в конце всей очереди.
    pending = deque(name for name in ISOLATED if name in modules)
    active = {}
    while pending or active:
        # Два слота заняты нативными проверками BAT до их контрольной точки.
        budget = max(1, jobs - 2) if native_done is not None and not native_done.is_file() else jobs
        while pending:
            name = pending[0]
            nested = (name == "test_cli_surface" and budget >= 4
                      or name == "test_batch_wait" and budget >= 2)
            cost = 2 if os.name == "nt" and nested else 1
            if sum(active.values()) + cost > budget:
                break
            pending.popleft()
            active[pool.submit(run_module, name, modules[name], tempfile.tempdir, cost)] = cost
        done, _ = wait(active, return_when=FIRST_COMPLETED)
        for task in done:
            del active[task]
            yield task.result()


class ScheduledSuite(unittest.TestSuite):
    def __init__(self, suite, jobs, native_done=None):
        super().__init__()
        self.parallel = {}
        self.jobs = jobs
        self.native_done = native_done
        for group in suite:
            tests = list(cases(group))
            names = {test.__class__.__module__ for test in tests}
            if len(names) == 1 and (name := names.pop()) in ISOLATED and name not in self.parallel:
                self.parallel[name] = [test.id() for test in tests]
            else:
                self.addTest(group)

    def run(self, result, debug=False):
        from concurrent.futures import ProcessPoolExecutor
        import multiprocessing

        # Планировщик управляет процессами, а не потоками: cwd, окружение,
        # mocks и tempdir разных тестов не должны влиять друг на друга.
        limit = min(len(self.parallel), self.jobs)
        if limit:
            with ProcessPoolExecutor(limit, mp_context=multiprocessing.get_context("spawn")) as pool:
                results = scheduled_results(pool, self.parallel, self.jobs, self.native_done)
                for count, passed, timings, outcomes in results:
                    result.testsRun += count
                    result.saw_pass |= passed
                    result.timings.extend(timings)
                    for kind, entries in outcomes.items():
                        getattr(result, kind).extend(entries)
                    for ms, name in timings:
                        result.stream.writeln(f"[UNIT TIME] {ms} ms | {name}")
        return super().run(result, debug)


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(TEST_DIR))
    discovered = Counter(test.id() for test in cases(suite))
    try:
        jobs = min(int(os.environ.get("ROUTERFW_TEST_JOBS", "1")), os.cpu_count() or 1, 8)
    except ValueError:
        jobs = 1
    # Квитанция относится только к этому запуску, не к тестовым подпроцессам.
    native_done = os.environ.pop("ROUTERFW_TEST_NATIVE_DONE", "")
    if jobs > 1:
        suite = ScheduledSuite(suite, jobs, Path(native_done) if native_done else None)
    result = unittest.TextTestRunner(verbosity=0, resultclass=TimedResult).run(suite)
    print("Slowest Python tests (up to 5):")
    for milliseconds, name in sorted(result.timings, reverse=True)[:5]:
        print(f"[UNIT TOP] {milliseconds} ms | {name}")
    if not result.wasSuccessful():
        return 1
    # В unittest пустой discovery и полностью пропущенная серия формально успешны.
    # Число skip включает также классы и subTest, его нельзя вычитать из testsRun.
    if not result.saw_pass:
        print("[FAIL] Python regression suite: no passing tests", file=sys.stderr)
        return 1
    # Счётчик, а не множество: повторы не могут заместить потерянный тест.
    finished = Counter(name for _, name in result.timings)
    if finished != discovered or result.testsRun != sum(discovered.values()):
        print(f"[FAIL] Python regression suite inventory mismatch: "
              f"missing={dict(discovered - finished)}, extra={dict(finished - discovered)}, "
              f"started={result.testsRun}, expected={sum(discovered.values())}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
