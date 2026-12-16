# file docs\03-source-build.en.md

<p align="center">
  <a href="03-source-build.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b>
</p>

---

# Lesson 3: Building from Source: Maximum Control

**Goal:** To master the advanced method of building from source code (`Source Builder`), using a developer-recommended configuration as a basis.

This lesson will demonstrate a professional approach to building, which is necessary for complex cases, such as using OpenWrt forks (like ImmortalWrt) or when specific kernel configurations are required.

### Short Algorithm: 7 Steps

1. **Profile:** create a device profile via Profile Wizard (`.bat` / `.sh` menu).
2. **Git:** set the repository URL (e.g. immortalwrt-mt798x) and branch in the profile config.
3. **Base:** save the author’s defconfig as `firmware_output/sourcebuilder/<id>/manual_config`.
4. **Menuconfig:** run the visual package configuration with one menu option.
5. **Build:** start the build and get the resulting `.bin`.
6. **AdvBuild:** add your IPK/APK or source packages — they are built with the firmware (see [Lesson 4](04-adv-source-build.en.md)).
7. **Hooks:** vermagic hack, patching, extra feeds (see [Lesson 4](04-adv-source-build.en.md) and [Lesson 5](05-patch-sys.en.md)).

Details for each step are below, using the RAX3000M example.

---

### When Is This Needed?

You already know that `Source Builder` is required for deep modifications. This advanced method is needed if:
*   You are building firmware from a non-standard repository (a fork).
*   A simple "straightforward" build results in dependency errors.
*   You want to be certain that your build includes all recommendations and optimizations from the source code author.

**General rule:** the profile and OpenWrt determine the target device and its output artifacts; routerFW does not require any specific bootloader or filename. After `make`, available files from the selected `target/subtarget` are exported (except `packages/`). An incremental build can retain outputs from an earlier run, so verify freshness after changing configurations.

### Practical Example: Building for Rax3000m from a Custom Repository

We will analyze a real-world case described in `debug.md`: building firmware for the `rax3000m` from the `padavanonly` repository.

#### Step 1: Profile Creation and Configuration

1.  **Create a foundation via the Wizard.** To avoid writing a config from scratch, we'll use a trick. As in Lesson 2, run `_Builder.bat`, select **[W] Profile Wizard**, and create a base profile for your device. Name it, for example, `rax3000m_source_build`.
    *This will provide a ready-made `profiles/rax3000m_source_build.conf` file with the base parameters already filled in.*

2.  **Configure for Source Building.** Open the created file. Our task now is to edit the `Sourcebuilder` section, specifying the correct repository and branch for our target:

```conf
# The target device profile is already specified
TARGET_PROFILE="cmcc_rax3000m-emmc"

# --- Section for Sourcebuilder ---
# Specify the custom repository and branch (URL from the repo page on GitHub, append .git at the end)
SRC_REPO="https://github.com/padavanonly/immortalwrt-mt798x-6.6.git"
# The exact branch or tag name can also be found on the repository source page on GitHub.
SRC_BRANCH="openwrt-24.10-6.6"
SRC_TARGET="mediatek"
SRC_SUBTARGET="filogic"

# Leave this variable empty for now
SRC_EXTRA_CONFIG=''

```

**Rebuilds and upstream changes.** Each profile has its own worktree, `dl` directory and CCache. Profiles can reuse archives in `firmware_output/.sb-download-cache/`. If `SRC_REPO` changes after that profile has been built, the build stops to avoid mixing unrelated repositories. After verifying the new URL, reset **only that profile's `src-workdir`** using the Source Builder Cleanup Wizard, then rebuild; leave other profiles and caches intact. Changing `SRC_BRANCH` is not a clean build. Untracked files may remain. If the worktree already contains prebuilt tools, Builder checks compatibility with the new commit before reuse. Feeds are refreshed at least every 24 hours by default even if the main commit does not change; set `SRC_FEEDS_MAX_AGE_HOURS=0` in the profile to force refresh on every run. This does not pin external feed revisions for reproducible builds.

#### Step 2: Finding and Preparing the Base Config

Fork authors often provide base "defconfig" files — these are the skeleton of the configuration.

1.  Find such a file in the repository. For our example, it is located at `defconfig/mt7981-ax3000.config` in the repository.
    *Why was this specific file chosen? Based on the processor name from the [rax3000m wiki page](https://openwrt.org/toh/cmcc/rax3000m), which lists the MediaTek MT7981B — hence 7981!*
2.  Download its contents and save it to your PC, for now using a name like `rax3000m_base.config`.

#### Step 3: Initialization and "Config Swapping"

This is the key stage.

1.  In the Builder menu, **switch to `SOURCE BUILDER` mode** (press the `M` key).
2.  Select the **[K] Menuconfig** option for your new profile `rax3000m_source_build`.
3.  The Builder will begin downloading the source code. Wait for the blue `menuconfig` window to appear. Do not change anything in it; simply select `< Exit >` and save the configuration.
4.  Now, navigate to the folder `firmware_output/sourcebuilder/rax3000m_source_build/`. There, you will find a file named `manual_config`. **Completely replace its content** with the content of your `rax3000m_base.config` file from Step 2.

#### Step 4: Expanding the Config and Final Setup

1.  Again, select the **[K] Menuconfig** option in the Builder menu for the same profile.
2.  Now OpenWrt will recognize your "swapped" minimalist config and **automatically calculate and add all necessary dependencies**.
3.  You will see the blue `menuconfig` window again, but this time it will contain a full, expanded configuration. Here, you can make your final adjustments if needed (for example, adding packages via `LuCI -> Applications`). However, at the testing and initial launch stage, it is better not to change anything—just run Menuconfig and exit.
4.  Save the configuration upon exiting to the default `.config` file (`< Save >`, then `< Exit >`).

#### Step 5: Final Build

Now that you have a fully prepared and correct `.config`, select your profile by its number in the main menu to start the actual build.
Be patient — the first compilation will take a long time.

The wizard adds prebuilt settings with `SRC_PREBUILT=off`. See [Lesson 4](04-adv-source-build.en.md#-prebuilt-source-builder-components-src_prebuilt) for opt-in settings and compatibility limits.

### Why Padavanonly for MTK (RAX3000M and similar)

The **padavanonly** repository is used in this lesson for a reason. For MediaTek devices (RAX3000M, Filogic) it provides what vanilla OpenWrt does not:

*   **Proprietary MTK Wi‑Fi drivers:** stable 160 MHz, proper Beamforming and MU-MIMO, unlike the open mt76 stack.
*   **Hardware offload (HWNAT + WED):** traffic is offloaded from the CPU — the router can do gigabit with 2–5% CPU load.
*   **Vermagic in the build:** the profile/hook can attempt to align vermagic with the official repository. This may improve compatibility with matching `kmod-*` packages, but it cannot guarantee compatibility when the kernel, configuration, or ABI differs.
*   **Overlay on eMMC:** the overlay partition mounts correctly on eMMC variants.

For ready-made images for other models or vanilla OpenWrt, see the 4pda discussion and [Releases](https://github.com/iqubik/routerFW/releases); for your own customization, use the builder and the appropriate repository in the profile.

### Source Builder profiling

Every Source Builder run reports the duration of its main phases, total build time, the five slowest phases, and CCache counter deltas for `make download` and compilation. CCache statistics are cumulative and are not reset; the log reports the difference between samples.

The artifact validator checks the build snapshot and image integrity independently of later profile edits. Current-profile drift is a warning by default; `--strict-profile` promotes it to a failure.

To additionally time the `target/linux/compile`, `target/linux/install`, and `target/imagebuilder/install` make targets, enable GNU Make tracing before launching the builder:

```powershell
$env:ROUTERFW_SRC_PROFILE = "1"
```

In `cmd.exe`:

```bat
set ROUTERFW_SRC_PROFILE=1
```

Then run the usual BAT or SH builder. The extra tracing changes GNU Make diagnostics only; it does not split or reorder build targets.

### Inspecting firmware contents

Start the interactive audit menu:

```powershell
& .\tools\runtime\python313\python.exe -B .\scripts\audit_firmware.py
```

In an automated pipeline, pass the image path and `--non-interactive` to the inspector. Use its exit code as the step result.

To build and audit in one step, run `scripts/build_and_audit.py ib <profile>` or `scripts/build_and_audit.py src <profile>` through Python with `-B`. Use the profile filename stem. The audit uses the collection identified by its build run ID. Run one build per profile at a time because the container and caches are shared. If image selection is ambiguous, pass `--image <filename>`.

In WSL, the command uses the available Docker CLI. If native Docker is unavailable, it can use Docker Desktop through `docker.exe` and passes bind-mount paths in Windows format.

Auditing requires a running Docker daemon, which the command checks before building. The menu lets you choose an image after publication. In the CLI, specify `--image` when several candidates are available.

On Windows, run `scripts\build_and_audit.bat`, `scripts\validate_build.bat`, `scripts\audit_firmware.bat`, or `scripts\acceptance.bat` without arguments to open its menu. Add `--help` for CLI usage. Open the TestGate and source packager menus with `scripts/testgate.bat --menu` and `scripts/package_source_zip.bat --menu`.

The main menu in a Git checkout has two developer shortcuts. The release bundle omits both launchers. Without the matching script, Builder treats the key as invalid input.

* `T` runs `scripts/testgate.bat` to check BAT and WSL without building firmware. From WSL this requires `cmd.exe` and a checkout on a Windows drive. Logs go to `artifacts/testgate/`. Run `scripts/testgate.bat --verbose` for details in the terminal. On native Linux run `bash ./scripts/tester.sh` separately for Linux checks only.
* `Z` opens `scripts/firmware-check.bat` or `scripts/firmware-check.sh` (the SH launcher requires Python 3.10+). Option `1` checks collection metadata against the profile without unpacking the image. Option `2` audits the selected image using Docker. `UNVERIFIED` means insufficient evidence, not a pass.

Or pass a build collection, image and profile through the CLI:

```powershell
& .\tools\runtime\python313\python.exe -B .\scripts\validate_build.py `
  firmware_output\sourcebuilder\<profile>\<build> --profile <profile> --rootfs-audit
```

`audit_firmware.py` opens the selected sysupgrade image in Docker. The inspector recognizes FIT/U-Boot wrappers, Sercomm factory images, SquashFS, ext4, EROFS, JFFS2, UBI/UBIFS, tar/cpio, and gzip/xz/zstd-compressed variants; extraction runs in the container's temporary filesystem with memory, CPU, time, and decompressed-size limits, not in the project tree. The report and complete rootfs JSON snapshot are saved under `artifacts/firmware_audit/`. Extraction errors are written to the JSON report as FAIL, and dependent checks are marked UNVERIFIED.

The audit compares effective overlay files with rootfs, installed packages with the build manifest, module vermagic with the kernel release/package, and records rootfs paths, types, modes, owners, sizes, hashes and symlink targets. An additional check analyzes ELF PT_INTERP and DT_NEEDED metadata with readelf without executing firmware binaries, then verifies symlink resolution and permissions on every intermediate directory leading to the loader or a library. System runtime libraries must be readable and reachable by unprivileged processes; individual ELF applications need not be executable by every user, so valid root-only programs are allowed. Static firmware reports the dynamic-loader check as not applicable. When the snapshot records an external GCC toolchain, APK releases are cross-checked against the APK database, `libgcc1.list`, and actual runtime files; OPKG releases report this APK-specific contract as not applicable. Source Builder snapshots record successful hook execution and the overlay after hooks. Image Builder does not execute hooks. A build without a snapshot receives a provenance check FAIL, while available firmware and rootfs checks still run; rebuild it with the current builder to verify provenance.

---

**Summary:** You have completed a Source Builder workflow using `make defconfig` and a source compilation. It lets the OpenWrt build system resolve configuration dependencies, but it cannot guarantee compatibility of every third-party package or modification. This is a more complete workflow than simply editing `SRC_EXTRA_CONFIG`.

In the next advanced lesson, we will show you how to embed your own files into SourceBuild and how to work with build files and VerMagic.
# checksum:MD5=4240bdb9bc74bcfed9789b6d8cb983b4