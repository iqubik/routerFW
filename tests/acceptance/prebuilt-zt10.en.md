# Source Builder prebuilt: ZT10

## Compiler observer and exit status

For `auto`/`required`, Acceptance Lab mounts a diagnostic wrapper into the isolated Source Builder. The builder still runs normally. The observer starts in the same PID namespace as user `build`, without privileged mode, `CAP_SYS_PTRACE`, or changes to compiler permissions. It reports readiness, record counts, and read errors. Historical reports are not modified.

The report's `compiler_observation` records `wrapper_exit_code`, `observer_exit_code`, and the digest and row count of a valid TSV. `CAPTURED` means a trace is available for inspection, not that the requested compilers produced the intended targets. An empty trace neither fails a successful build nor promotes prebuilt status. Compiler arguments can contain local paths; review a trace before sharing it outside the project.

Run `bash tests/test_compiler_observer.sh` in Linux/WSL in an isolated environment with no concurrent compilation. To test separate UIDs, run the same test as root in Compose, with `ROUTERFW_OBSERVER_USER` pointing to an unprivileged user in the container. The test only runs short fixture processes and does not compile firmware.

## Reading acceptance evidence

Source Builder Kconfig verification uses the complete `build.config` bound to a snapshot SHA256, not the abbreviated `config.buildinfo`. A `# CONFIG_X is not set` line is an explicit `n`; other missing symbols are not equivalent to `n`. A known disabled IB/SDK export symbol can be absent only when the corresponding archive is absent from the audited collection.

Historical C1 was not rebuilt. Its canonical inventory digest matched the original audit. Five entries differ from A1, with no additions or removals. The retained comparison confirms the matching `tc` section but does not establish BTF/CO-RE or `libelf` ABI equivalence. Both old traces are empty; neither CCache nor effective configuration replaces compiler traces. The production gate remains `UNVERIFIED`.

## Next stage: workdir lifecycle

Reusing a prepared mutable workdir remains prohibited. Do not remove its marker to bypass protection. Verify the digest-addressed archives separately from the workdir. Before allowing warm reuse, require a success receipt published only after a successful build and artifact publication, a lock covering the run, and verification of source commit, ABI, feed identities, configuration, and actual component contents. Unknown or interrupted workdirs cannot be reused; a different identity gets a separate workdir without deleting the old one. Package changes require a separate check that stale output is not published. P07–P10 must verify archive corruption, network fallback, warm rebuild, and mode/identity changes through real entrypoints. Offline cache and rollback tests do not replace these runs.
