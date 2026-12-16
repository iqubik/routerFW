# file: docs\ARCHITECTURE_en.md
<p align="center">
  <a href="ARCHITECTURE_ru.md">🇷🇺 Русский</a> | <b>🇺🇸 English</b> | <a href="ARCHITECTURE_fa.md">فارسی</a> | <a href="ARCHITECTURE_zh.md">简体中文</a>
</p>

---

# routerFW — Architecture & Process Flow

> Version: 4.80. Last updated: 2026-12.

---

## 1. Top-Level Entry Points

```
User
 ├── Windows → _Builder.bat   (PowerShell/Batch, interactive menu or CLI)
 └── Linux   → _Builder.sh    (Bash, interactive menu + parallel builds, or CLI)
```

Both entry points are **feature-parity** wrappers: same menus, same logic, different shell syntax. They also accept **CLI arguments** for non-interactive use — for scripts and CI.

**CLI commands (case-insensitive).** Optional first argument sets build mode: `ib` / `image` → Image Builder, `src` / `source` → Source Builder. Then command and arguments:

| Command (aliases) | Arguments | Description |
|-------------------|-----------|-------------|
| `build`, `b` | `<id>` | Build selected profile (id = number or name). |
| `build-all`, `a`, `all` | — | Image Builder only; Bash runs in parallel (`ROUTERFW_JOBS`, default 6), the Windows CLI runs sequentially, and menu **A** asks for a concurrency limit (default six). Rejected in Source Builder. |
| `edit`, `e` | `[id]` | Edit profile in $EDITOR; without id → interactive choice. |
| `menuconfig`, `k` | `<id>` | Run menuconfig (Source Builder only). |
| `import`, `i` | `<id>` | Import .ipk/.apk into profile tree (Source Builder only, APK support since v4.50). |
| `wizard`, `w` | — | Create new profile wizard. |
| `clean`, `c` | `[type] [id\|A]` | Clean: type 1–6 (Source) or 1–3 (Image); id or A = all. |
| `state`, `s` | — | Show profile flags (F/P/S/M/H/X/OI/OS — files, packages, builds). |
| `check` | `<id>` | Add/update checksum in profiles/ID.conf. |
| `check-all` | — | Add/update checksum:MD5 in all files from unpacker. |
| `check-clear` | `[<id>]` | Clear checksum:MD5 from all files or one profile. |
| `help`, `-h`, `--help` | — | Print CLI usage. |
| *(positional)* | `<id>` | Single number = build profile with that index. |

Shell ImageBuilder bulk builds run each profile without input. The read-only APK preflight does not rename packages and reports a failure for that profile only. Set `ROUTERFW_IB_TIMEOUT_SECONDS` to change the per-profile 2700-second default. Each completed job tears down only its own Compose containers and network, keeping volumes. Use the `daemon_id` in the `[ROUTERFW_RUNTIME]` log record to identify the Docker engine.

**Container runtime selection:** `--runtime=auto|docker|podman`, short form `-r auto|docker|podman`, or the `ROUTERFW_RUNTIME` environment variable. In `auto` mode, an interactive launch asks the user when both Docker and Podman are available; non-interactive commands choose an available runtime without opening a menu. In WSL, the Bash version can fall back to `docker.exe` / `podman.exe` when native Linux CLIs are missing.

**IB/SB file permissions:** see [Lesson 9](09-file-permissions.en.md) for the shared `custom_files` permission policy, safe exceptions and staging validation.

**Local checks and CI.** GitHub Actions runs `scripts/tester.sh` on `ubuntu-24.04`. Two `scripts/tester.bat` shards run on `windows-2025`: `--ci-native-only` and `"Python Regression Suite"`. The `windows-tests` result requires both. Separate container jobs use the Docker BuildKit cache and rootfs format fixtures, or `.github/scripts/podman-smoke.sh` with its own Podman layer cache.

- Windows: `scripts/tester.bat` runs the full Windows suite. `ROUTERFW_TEST_SKIP_PACKER=1` explicitly skips packaging and means an incomplete run.
- Linux: `bash ./scripts/tester.sh` runs checks without starting containers; `bash ./scripts/tester.sh --ci` runs the entire suite, including Docker and Podman.
- Individual container checks: `bash ./scripts/tester.sh "Docker Smoke"` and `bash ./scripts/tester.sh "Podman Smoke"`. The corresponding CI jobs use these exact commands.

Smoke tests build the builder images and check IB/SRC volume writes, user permissions, and glibc compatibility. They require working runtimes, Compose, Python 3, and network access; a missing dependency fails the selected check. Each test uses its own Compose project and removes only its own containers, volumes, and output files. These checks do not build firmware or open Menuconfig. Use a separate fresh working copy to reproduce clean-checkout behavior. Logs: `tmp/tester_log_win.md` / `tmp/tester_log_lin.md`; CI uploads them even on failure.

---

## 2. Startup Sequence (both platforms)

```
START
  │
  ├─ [1] Bash: trap EXIT → cleanup_runtime; SIGINT/SIGTERM → cleanup_interrupt
  │
  ├─ [2] Language Detector (weighted scoring: LANG env +4, locale +3, timezone +2; in WSL +5 for Get-WinSystemLocale)
  │        └─ loads system/lang/{ru|en|fa|zh}.env  →  sets L_* / H_* variables
  │
  ├─ [3] Runtime parse: ROUTERFW_RUNTIME / --runtime / -r → auto, docker, or podman
  │
  ├─ [4] resolve_runtime:
  │        Docker: docker compose / docker-compose / docker.exe compose
  │        Podman: podman compose / podman-compose / podman.exe compose
  │        auto: if both engines are available, ask the interactive user
  │
  ├─ [5] Bash + native Docker: temporary DOCKER_CONFIG; preserve context and TLS
  │        existing config.json: host python3 strips auths, credsStore and credHelpers
  │        docker.exe uses Windows configuration without this step
  │
  ├─ [6] Selective unpack (_unpacker.sh / _unpacker.bat):
  │        at bootstrap, with ROUTERFW_REPAIR=1, or when key files are missing.
  │        To upgrade, the user closes Builder and runs the new unpacker directly.
  │        The unpacker identifies the version, backs up program files, and journals
  │        changes under .routerfw-update/. Conflicts require B; Enter/0 cancels.
  │        Only missing SRC_PREBUILT* settings are added to existing profiles.
  │        Deleted profiles, caches and build volumes stay untouched.
  │
  ├─ [7] Init dirs (profiles/, custom_files/, firmware_output/, custom_packages/,
  │                  src_packages/, custom_patches/;
  │                  firmware_output/imagebuilder/ and firmware_output/sourcebuilder/,
  │                  plus per-profile subdirs imagebuilder/<profile>, sourcebuilder/<profile> — both platforms since 4.45)
  │
  ├─ [8] Profile variable migration  PKGS→IMAGE_PKGS, EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME
  │        (idempotent, runs on every startup)
  │
  └─ [9] Architecture mapping  SRC_ARCH auto-fill from SRC_TARGET/SRC_SUBTARGET
          only for profiles where SRC_ARCH is missing
```

**Localization (step [2]):** UI strings are in dictionaries `system/lang/ru.env`, `system/lang/fa.env`, `system/lang/zh.env` and `system/lang/en.env` (unified pseudo-format: `KEY={C_VAL}text{C_RST}`, no quotes; `#` = comment). Two separate loaders substitute color placeholders (`{C_VAL}`, `{C_RST}`, `{C_ERR}`, etc.) and set `L_*` / `H_*` variables:
- **_Builder.sh** — `load_lang()`: line-by-line read, placeholder replacement via `${val//\{C_VAL\}/$C_VAL}` etc., `printf -v "$key"` to set variables.
- **_Builder.bat** — `for /f` loop over the file: `tokens=1,* delims==`, then delayed substitution `!_v:{C_VAL}=%C_VAL%!` etc. (requires `setlocal enabledelayedexpansion`). If the chosen language file is missing, `system/lang/en.env` is used.

---

## 3. Interactive Menu Commands

```
Main Menu
  ├─ [number]     Build selected profile
  ├─ [M]          Switch build mode: IMAGE ↔ SOURCE
  ├─ [E]          Editor: open profile folder and profile in $EDITOR
  ├─ [A]          Build all profiles in IMAGE mode only
  │               Bash: parallel (`ROUTERFW_JOBS`, default 6); Windows: CLI sequential, menu A asks for a limit (default six)
  │               SOURCE build-all is rejected by both host builders
  ├─ [K]          Menuconfig (Source Builder only)
  ├─ [C]          Cleanup Wizard (cache, volumes, full reset)
  ├─ [W]          Create new profile wizard  →  system/create_profile.sh / .ps1  (exit: 0, same as main menu)
  ├─ [I]          Import .ipk/.apk packages  →  system/import_ipk.sh / .ps1 (APK support since v4.50)
  │               [I] → [A]  Import all profiles, confirmations per profile
  │                         → Profile and package summary
  ├─ [S]          APK Scanner — validate & rename .apk  →  system/apk_scanner.sh / .ps1 (since v4.70)
  │               [S] → [A]  All profiles: check only, no renames
  ├─ [F]          Check All — update checksum:MD5 in all unpacker files
  ├─ [P]          Run _packer.bat / _packer.sh (resource packaging)
  ├─ [T]          TestGate → scripts/testgate.bat (Windows / WSL)
  ├─ [Z]          Firmware checker → scripts/firmware-check.bat / .sh
  └─ [0]          Quit
```

**Hidden actions.** `F` updates MD5 footers for files listed in the unpacker; it does not check firmware. `P` needs the matching packer at the root. `T` and `Z` need launchers under `scripts/`; missing launchers make the action invalid. These development tools are not in the regular package. On WSL, `T` calls Windows TestGate via `cmd.exe`; on native Linux use `bash ./scripts/tester.sh` from the repository.

### Profile Indicator System `[F P S M H X | OI OS]`

The main menu displays a "surgical" resource panel for instant profile assessment:

| Indicator | Description |
|-----------|-------------|
| **F** (Files) | File overlay present (`custom_files/%ID%/`). Contains configs and files to be placed in router's root. |
| **P** (Packages) | Third-party `.ipk` or `.apk` packages found in `custom_packages/%ID%/` for import. |
| **S** (Source) | Source code packages present (`src_packages/%ID%/`). |
| **M** (Manual Config) | Active `manual_config` file detected — saved result from Menuconfig session. |
| **H** (Hooks) | Automation script `hooks.sh` detected in `custom_files/%ID%/`. |
| **X** (Patches) | Source code patches detected (`custom_patches/%ID%/`). |
| **OI** | Image Builder firmware present (`firmware_output/imagebuilder/%ID%/`). |
| **OS** | Source Builder firmware present (`firmware_output/sourcebuilder/%ID%/`). |

---

## 4. APK Scanner — Package Validation (Image Builder)

```
system/apk_scanner.sh / system/apk_scanner.ps1  (v1.0, since v4.70)
  │
  ├─ Launch: AUTO (before running the selected compose runtime in IB mode,
  │                when .apk files exist in custom_packages/)
  │           or MANUAL ([S] button in main menu → profile selection)
  │
  ├─ Parameters:  $1 = PROFILE_ID,  $2 = TARGET_ARCH,  env: APK_SCANNER_LANG=RU|EN|FA|ZH
  │        (PowerShell: -ProfileId, -TargetArch, -Lang)
  │        [S] → [A]: --check-only (SH) / -CheckOnly (BAT) → Profile and package summary
  │
  ├─ [1] Search *.apk in custom_packages/<profile>/
  │        └─ No files → exit 0 (silent)
  │
  ├─ [2] For each APK:
  │        Docker / Podman: alpine:latest → apk adbdump
  │        │
  │        ├─ Read-only /data mount; WSL with .exe: stdin → /tmp/routerfw-scan.apk
  │        ├─ Read fields line by line: name, version, arch
  │        └─ Read failure → next APK; final exit code 1
  │
  ├─ [3] Architecture validation:
  │        ├─ pkg_arch == "all" || "noarch"  →  UNIVERSAL (skip, OK)
  │        ├─ pkg_arch == target_arch        →  MATCH (OK)
  │        └─ pkg_arch ≠ target_arch        →  WARNING (non-blocking)
  │
  ├─ [4] Filename vs metadata comparison:
  │        Expected format:  <name>-<version>.apk
  │        ├─ Matches  →  "Name matches" (OK)
  │        ├─ With [S] → [A], a filename mismatch produces a warning without a prompt
  │        └─ Mismatch → Prompt: "Rename? [Y/n]"
  │              ├─ Y  →  mv / Rename-Item  →  "✓ Renamed"
  │              └─ n  →  "Skipped" (warning)
  │
  └─ [5] Summary:  "DONE: N scanned, M renamed, W warnings"
          ├─ Successful renames    →  exit 0 (NOT counted as warnings)
          ├─ Refused rename        →  exit 1 (warning)
          └─ Arch mismatch         →  exit 1 (warning)
```

**Integration into build_routine():**
```
build_routine(profile.conf)  [IB mode]
  │
  ├─ Extract SRC_ARCH from profile config
  │
  ├─ If custom_packages/<profile>/*.apk exist:
  │     ├─ Run apk_scanner.sh / .ps1
  │     │     APK_SCANNER_LANG="$SYS_LANG"  (sh)   or   -Lang "!SYS_LANG!"  (bat)
  │     ├─ exit 0 → continue build
  │     └─ exit 1 → prompt: "Continue build? [Y/n]"
  │           ├─ Y → continue
  │           └─ n → abort
  │
  └─ run_compose up  →  standard IB process through Docker or Podman
```

**Why `alpine:latest` is not removed:** It's a service image for scanning. `run --rm` cleans up containers but the image stays for repeated runs. Takes ~7 MB.

**Dependencies:** selected container runtime (Docker or Podman) for `apk adbdump`, access to `alpine:latest` (pulled on first run). Does not require `unzip`, `jq` or other utilities — everything runs inside the Alpine container.

---

## 5. Build Flow — IMAGE BUILDER mode

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ Reads profile vars: IMAGEBUILDER_URL, IMAGE_PKGS, IMAGE_EXTRA_NAME,
  │                       ROOTFS_SIZE, KERNEL_SIZE, CUSTOM_REPOS, CUSTOM_KEYS,
  │                       DISABLED_SERVICES
  │
  ├─ Legacy check: URL contains /17. /18. /19.  → builder-oldwrt (Ubuntu 20.04)
  │                 else                          → builder-openwrt (Ubuntu 24.04)
  │
  ├─ Export env vars: SELECTED_CONF, HOST_FILES_DIR, HOST_PKGS_DIR, HOST_OUTPUT_DIR
  │
  ├─ run_compose -f system/docker-compose.yaml up --build
  │     (for Podman, system/podman-compose.yaml is added;
  │      mount suffix: :z / :ro,z; .exe bridge uses --env-file)
  │     │
  │     │  Volume mounts:
  │     │    imagebuilder-cache:/cache
  │     │    ipk-cache:/builder_workspace/dl
  │     │    custom_packages/<profile>:/input_packages     ← .ipk/.apk files [PRIVATE]
  │     │    custom_files/<profile>:/overlay_files         ← file overlay [PRIVATE]
  │     │    firmware_output:/output
  │     │    profiles:/profiles
  │     │
  │     └─ runs: /bin/bash /ib_builder.sh
  │
  │  APK signature verification is off by default, including network APKs.
  │  VERIFY_APK_SIGNATURES=1 enables it; the metadata scanner does not replace it.
  │               │
  │               ├─ [1] Normalize profile (strip BOM, strip \r)
  │               ├─ [2] Clean workspace without deleting dl/ and download/cache ImageBuilder (.tar.zst or .tar.xz)
  │               │        URL → ib_download.py → /cache/ + /output/.ib-archive-cache/v1
  │               │        Local path  → firmware_output/... → /cache/
  │               ├─ [3] Extract ImageBuilder (tar -I zstd or tar -xJf, --strip-components=1)
  │               ├─ [4] OpenSSL fix (copy openssl.cnf for legacy SSL)
  │               ├─ [5] Copy custom .ipk/.apk → packages/ and clean local package indexes carefully
  │               ├─ [6] Set ROOTFS_SIZE / KERNEL_SIZE in .config
  │               ├─ [7] Download signing keys (CUSTOM_KEYS)
  │               ├─ [8] Add custom repos (CUSTOM_REPOS → repositories.conf)
  │               ├─ [9] Prepare overlay (/tmp/clean_overlay, strip hooks.sh/README.md)
  │               ├─[10] make image  (2 attempts; on official package-index download failure,
  │               │        the first retry redirects only OpenWrt feeds to archive.openwrt.org)
  │               └─[11] Copy artifacts → firmware_output/imagebuilder/<profile>/<timestamp>/
  │
  └─ Runtime-aware output permission fix to host user UID
```

**IB artifact export.** The collection remains flat, excludes `packages/`, and is published only after copying and writing the build snapshot and `sha256sums` succeeds. Metadata or packages alone do not count as firmware. Duplicate filenames stop the export instead of overwriting results.

---

## 6. Build Flow — SOURCE BUILDER mode

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ Reads profile vars: SRC_REPO, SRC_BRANCH, SRC_TARGET, SRC_SUBTARGET,
  │                       SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                       ROOTFS_SIZE, KERNEL_SIZE, optional SRC_PREBUILT*
  │
  ├─ Legacy check: branch contains 19.07 / 18.06  → builder-src-oldwrt (Ubuntu 18.04)
  │                 else                            → builder-src-openwrt (Ubuntu 24.04)
  │
  ├─ run_compose -f system/docker-compose-src.yaml up --build
  │     (for Podman, system/podman-compose-src.yaml is added;
  │      SourceBuilder uses keep-id uid/gid for the build user)
  │     │
  │     │  Volume mounts (persistent named runtime volumes):
  │     │    src-workdir:/home/build/openwrt        ← OpenWrt source tree
  │     │    src-dl-cache:/home/build/openwrt/dl    ← downloaded tarballs cache (mounted even on first run)
  │     │    src-ccache:/ccache                      ← compiler cache (20 GB)
  │     │    profiles:/profiles
  │     │    src_packages/<profile>:/input_packages  ← source pkgs [PRIVATE]
  │     │    custom_patches/<profile>:/patches        ← patches [PRIVATE]
  │     │    custom_files/<profile>:/overlay_files   ← file overlay [PRIVATE]
  │     │    firmware_output/sourcebuilder/<profile>:/output
  │     │    firmware_output/.sb-download-cache:/sb-download-cache
  │     │
  │     └─ runs: /bin/bash /src_builder.sh  (as root, then sudo -u build)
  │               │
  │               ├─ [1] flock src-workdir → source_fix_permissions (find … -exec chown -h build:build …)
  │               ├─ [2] Validate SRC_REPO/branch, fetch and verify HEAD == FETCH_HEAD commit
  │               │        upstream switch in populated workdir fails without deleting data
  │               │        /src_workdir.py sync /input_packages → package/custom-imports/
  │               ├─ [3] Mirror standard feeds (git.openwrt.org → github.com)
  │               ├─ [4] Feeds update/install: config SHA256 + repository/branch/commit
  │               │        + 24h TTL (SRC_FEEDS_MAX_AGE_HOURS); failed refresh is never cached
  │               ├─ [5] Patches (/patches → source; SHA256 ownership state for added untracked files)
  │               ├─ [6] Sync /overlay_files → files/ without --delete, excluding hooks.sh
  │               │        and empty source directories; track newly created directories in a NUL manifest
  │               │        and remove only empty owned directories with rmdir. Unknown legacy dirs stay.
  │               ├─ [7] Validate include/kernel-defaults.mk and Vermagic markers;
  │               │        run hooks.sh when provided. Use the current checkout and profile
  │               │        patch as the baseline, not a stale .bak
  │               ├─ [8] Track new hook-generated files and directories; generate .config from profile vars
  │               │        (or use manual_config if present)
  │               ├─ [9] make defconfig → reconcile Vermagic
  │               ├─[10] Optional prebuilt tools (SRC_PREBUILT=off|auto|required)
  │               │        profiles: auto; wizard: off; verify commit, target and Kconfig
  │               │        OpenWrt GPG / ImmortalWrt usign index; SHA-256; record in snapshot
  │               │        auto: validate reuse or prepare afresh;
  │               │        required: no fallback to in-tree tools on failure
  │               ├─[11] make download (with retry)
  │               ├─[12] For external GCC: make toolchain/install
  │               ├─[13] make -j<SRC_CORES> → one make -j1 V=s retry after parallel failure
  │               │        (unless SRC_CORES=debug initially); fallback does not repair EROFS/EIO
  │               └─[14] Non-destructive artifact export (rsync -a, not mv) → firmware_output/sourcebuilder/<profile>/<timestamp>/
  │
  ├─ Runtime-aware output permission fix to host UID, same as Image Builder
  ├─ Post-build: one new output + CONFIG_IB=y + archive → offer to update IMAGEBUILDER_URL in profile
  └─ Post-build: offer interactive shell (run_compose run --rm -it /bin/bash)
```

Shipped profiles use `SRC_PREBUILT=auto`; the wizards still generate `off`. In `auto` mode, toolchain and LLVM discovery uses the official release identity and verified checksum index. OCI host tools await producer provenance. After a successful build, a compatible tree can be reused. In `auto`, changing a hook or patch prepares a fresh tree without clearing `dl` or CCache. Unknown state is not overwritten. Shared source, prebuilt and download caches are separate from profile volumes. See [Lesson 4](04-adv-source-build.en.md#-prebuilt-source-builder-components-src_prebuilt).

---


**SB artifact export (shared by BAT and SH):** after successful `make`, the exporter copies the firmware tree under `bin/targets/<target>/<subtarget>/`, **excluding only the top-level `packages/`**. All other nested paths, arbitrary extensions, and empty directories are retained. Relative paths are retained; identical basenames in different subdirectories are not collisions. The export uses non-destructive `rsync -a` with `/packages` excluded, preserving build artifacts and caches. Before atomically publishing a timestamped directory, it checks byte-for-byte equality for regular files, safe relative symlinks, directories, entry counts, and a recursive SHA256 manifest. The upstream `sha256sums` is preserved as `.routerfw-upstream.sha256sums`; the published `sha256sums` covers all regular files (including `build.config`). Absolute, dangling, or escaping symlinks, unknown file types, reserved-name collisions, I/O failures, and existing timestamps cause a safe failure. Metadata-only and `packages/`-only trees are not treated as successful firmware results.

**Guarantee boundary:** this verifies lossless transfer of **all files that exist in the selected BIN_DIR after `make`, except the intentionally excluded build packages in `packages/`**. It cannot prove that upstream generated every expected device image or that unchanged incremental artifacts are fresh. Do not clear `bin/targets` automatically: doing so could invalidate incremental build stamps and break workflows. `bin/packages/<architecture>/` lies outside the selected BIN_DIR and is not included in this snapshot.


## 7. Menuconfig Flow (Source Builder only)

```
Menu [K]  →  run_menuconfig(profile.conf)
  │
  ├─ Generates firmware_output/sourcebuilder/<profile>/_menuconfig_runner.sh
  ├─ run_compose run --rm -it builder-src-openwrt /bin/bash
  │     │
  │     └─ src_builder.sh --menuconfig → _menuconfig_runner.sh:
  │           ├─ /src_workdir.py menu: verify origin and checkout, refresh incomplete feeds
  │           ├─ src_packages → package/custom-imports/; ./scripts/feeds install -a
  │           ├─ prepare .config from profile vars
  │           ├─ make menuconfig  (interactive TUI)
  │           ├─ make defconfig → diffconfig.sh → /output/manual_config
  │           └─ optional: stay in container (/bin/bash)
  │
  └─ Post-menuconfig: offer to apply manual_config → SRC_EXTRA_CONFIG in profile
        (perl regex replaces existing SRC_EXTRA_CONFIG block, or appends)
```

Menuconfig holds the same `src-workdir` lock as the SB build for that profile in the same runtime and refuses to initialize an unknown nonempty worktree. If application fails, it does not report a successful profile update and retains `manual_config`.

---

## 8. scripts/hooks.sh — Pre-build Hook (Source Builder)

```
hooks.sh  (HOOKS_VERSION=1.7, runs inside container before make defconfig)
  │
  ├─ 1: file edit example; 1.1–1.4: Wi-Fi and conditional flash, Rust and libxcrypt fixes
  ├─ 2: additional feed configuration
  └─ 3: attempt to align Vermagic with the release
        ├─ look up the official hash if available for the chosen branch
        └─ when applied, patch include/kernel-defaults.mk and write .last_vermagic
Source Builder reconciles the result after defconfig. The template does not guarantee kmod compatibility.
```

---

## 9. Profile System

```
profiles/*.conf  (shared between Image Builder and Source Builder)
  │
  ├─ Image Builder vars:  IMAGEBUILDER_URL, IMAGE_PKGS, IMAGE_EXTRA_NAME,
  │                        CUSTOM_REPOS, CUSTOM_KEYS, DISABLED_SERVICES
  ├─ Source Builder vars: SRC_REPO, SRC_BRANCH, SRC_TARGET, SRC_SUBTARGET,
  │                        SRC_ARCH, SRC_CORES, SRC_PACKAGES, SRC_EXTRA_CONFIG,
  │                        TARGET_PROFILE, PROFILE_NAME
  └─ Shared vars:         ROOTFS_SIZE, KERNEL_SIZE
```

---

## 10. Container Images and Compose

```
Image Builder:
  system/dockerfile         → Ubuntu 24.04  (builder-openwrt)
  system/dockerfile.legacy  → Ubuntu 20.04  (builder-oldwrt)

Source Builder:
  system/src.dockerfile         → Ubuntu 24.04  (builder-src-openwrt)
  system/src.dockerfile.legacy  → Ubuntu 18.04  (builder-src-oldwrt)

Compose:
  system/docker-compose.yaml      → base Image Builder compose
  system/docker-compose-src.yaml  → base Source Builder compose
  system/podman-compose.yaml      → Podman override for Image Builder
  system/podman-compose-src.yaml  → Podman override for Source Builder
```

---

## 11. Gitignored (Private) Directories

```
custom_files/     ← SSH keys, passwords, /etc/shadow, private configs — NEVER commit
custom_packages/  ← .ipk binaries, licensed/restricted packages — NEVER commit
src_packages/     ← source packages — NEVER commit
custom_patches/   ← proprietary patches — NEVER commit
firmware_output/  ← compiled firmware (10+ GB) — NEVER commit
nl_test/ nw_test/ ← test unpack dirs (distribution snapshots); not source of truth
```

---

## 12. Packer / Distribution / Generated Artifacts

```
_packer.sh / _packer.bat  (v2.7MT)
  └─ Packs project into self-extracting single-file distribution
        _unpacker.sh  (Linux)   ← DO NOT READ (huge base64 payload)
        _unpacker.bat (Windows) ← DO NOT READ (huge base64 payload)

```

On Linux and Windows, the test creates an isolated archive, runs the unpacker, and checks the restored content and MD5 footer. It checks that cancellation, an encoder failure (Linux), a missing hash or chunk (Windows), or an archive creation failure leaves the previous unpacker intact. This does not establish reproducibility of the full distribution or rejection of every kind of archive corruption.

---

## 13. Full Process Map (Mermaid)

See [ARCHITECTURE_diagram_en.md](ARCHITECTURE_diagram_en.md): **§1** Startup · **§2** Main menu (all choices) · **§3** Build routine + post-actions · **§4** Cleanup Wizard · **§5** Menuconfig flow + legend. RU diagrams: [ARCHITECTURE_diagram_ru.md](ARCHITECTURE_diagram_ru.md).
# checksum:MD5=f11efc6b26e468958b77284c6b0b7376