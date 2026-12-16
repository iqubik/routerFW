# file docs\04-adv-source-build.en.md

<p align="center">
  <a href="04-adv-source-build.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b>
</p>

---

# Lesson 4: Advanced Source Mode: Sync, Hooks, and Indicators

**Lesson Goal:** Master professional `Source Builder` tools: automatic settings synchronization, resource monitoring, advanced kernel patching via hooks, and the "Binary-to-Source" IPK/APK import mechanism.

---

### 📊 1. Resource Monitoring (Indicator System)

Version **4.33** introduced the main-menu resource panel **`[F P S M H X | OI OS]`**. This allows you to instantly assess your profile's readiness:

*   **F (Files)**: File overlay detected in `custom_files/%ID%`.
*   **P (Packages)**: Pre-compiled `.ipk` packages found in `custom_packages/%ID%` (ready for import).
*   **S (Source)**: Third-party package source code found in `src_packages/%ID%`.
*   **M (Manual Config)**: Active `manual_config` detected (unsynced Menuconfig results).
*   **H (Hooks)**: Automation script `hooks.sh` detected in the custom files folder.
*   **X (Patches)**: Patch files in `custom_patches/%ID%` for overlaying onto the OpenWrt source tree.
*   **OI / OS**: Finished firmware detected (**Image Builder** or **Source Builder**).

---

### 🔄 2. New Configuration Sync (Auto-Sync)

Since **v4.33**, the builder has provided a synchronization cycle between the interactive GUI and your text-based profile:

1.  **Launch**: Select **[K] Menuconfig**.
2.  **Modify**: Change settings in the standard OpenWrt interface.
3.  On leaving Menuconfig, choose whether to save the settings to the profile’s `SRC_EXTRA_CONFIG`. **Y** applies the settings; **N** or **Enter** leaves the profile unchanged. A backup of the configuration is kept either way.
4.  **Finalize**: If you select **Y**, the settings are converted into a clean diff and written directly to your `profiles/%ID%.conf` under the `SRC_EXTRA_CONFIG` variable.

> **Result:** Your `.conf` file becomes the "single source of truth." The raw config is archived as `applied_config_*.bak` for safety.

---

### 📦 3. Binary-to-Source IPK/APK Import

**The problem:** You have a binary package but no source code. Choose the format for the package manager used by your build: `.ipk` for opkg or `.apk` for apk.
**The Solution:** The "Binary-to-Source" mechanism allows you to "wrap" an `.ipk`/`.apk` into a package that `Source Builder` treats as source code.

> **APK Support (starting from v4.50):** Starting from version 4.50, the builder fully supports importing and managing APK packages for Source Builder. This significantly expands firmware customization options for modern OpenWrt versions.

#### A. Workflow:
1.  **Placement**: Put `.ipk` or `.apk` files in `custom_packages/%ID%/`.
2.  **Launch**: Select **[I] (Import IPK/APK)** from the main menu.
3.  **Processing**: The import script (`system/import_ipk.ps1` for Windows or `system/import_ipk.sh` for Linux) performs the following:
    *   **Package data:** For IPK, the importer reads `control` and copies `data.tar.gz`. For APK it reads metadata via `apk adbdump` and copies the original package as `data.apk`.
    *   **Architecture:** Checks the package against the profile’s `SRC_ARCH`. The `all` and `noarch` labels do not guarantee compatible dependencies.
    *   **Dependencies:** The importer remaps some obsolete IPK dependencies. Check the generated `Makefile` before building.
    *   **Replacement:** The importer first prepares the data and `Makefile` in a separate directory under `tmp/` on the same filesystem. If replacement fails, it tries to restore the previous directory. If restoration fails, it reports the backup path. Keep that backup until recovery is complete.
    *   **Makefile Generation**: Creates a specialized `Makefile` in `src_packages/%ID%/%package_name%/`.

#### B. What happens "under the hood":
*   **Structure Preservation**: The `data.tar.gz` is **not unpacked on Windows**. It is copied as-is and unpacked only inside the Linux container. This **preserves symbolic links and file permissions** that Windows would otherwise destroy.
*   **Binary Protection**: Commands like `STRIP:=:` and `PATCHELF:=:` prevent the build system from "optimizing" (and breaking) the pre-compiled binaries.
*   **Package scripts:** The importer does not add an `IPKG_INSTROOT` check to `postinst`. Review IPK scripts before building: they may run during image creation.

---

### 🪝 4. Automation via Hooks & The "Vermagic Hack"

The `custom_files/%ID%/hooks.sh` script (indicator **H**) runs inside the container before `make defconfig` and can modify the build tree. The `scripts/hooks.sh` template includes examples. Source Builder first copies the managed `custom_files` overlay into `files/` **without `--delete`**, then runs hooks and records newly created files under `files/`. There is no destructive overlay sync after hooks.

*   **Auto-Enable Wi-Fi:** the template can create a `uci-defaults` script to enable detected radios on first boot. Verify that it applies to the target device; hook-created files under `files/` are tracked by the supported ownership rules.
*   **Add Feeds**: Use the `add_feed` function to connect external package repositories that are not included in the default OpenWrt source.
    ```bash
    # Example: Adds the repository containing the amneziawg package
    add_feed "amneziawg" "https://github.com/amnezia-vpn/amneziawg-openwrt.git"
    ```
*   **Patching**: Apply custom code modifications using `patch -p1`.
*   **The Vermagic Hack:** the hook attempts to identify the OpenWrt branch, retrieve the corresponding official manifest, and apply the matching vermagic hash. This can improve compatibility with matching `kmod-*` packages, but cannot guarantee compatibility when kernel, configuration, or ABI differ.

#### 🛡️ Vermagic check

Enable or remove the Vermagic override by adding or removing `hooks.sh` or the explicit `include/kernel-defaults.mk` patch in the profile. Source Builder uses the current checkout and the supplied patch, never a stale `.bak`. In `off`, if the effective file changes, it cleans kernel build outputs, keeps CCache, and archives recognized bookkeeping files when the hook is removed.

In `auto`, adding, changing, or removing a hook or patch prepares a fresh worktree while keeping `dl` and CCache. For the narrow declarative case without `hooks.sh`, place the **full** file from the exact source version at `custom_patches/<profile>/include/kernel-defaults.mk` and replace only `$(MKHASH) md5` on the line that writes `.vermagic` with `echo <32-character vermagic>`. A compatible official GCC can then be reused after the usual target-configuration and archive checks. This rule does not extend to host tools or LLVM. Arbitrary `hooks.sh` and other patches still work in `auto` by falling back to building the tools from source; `required` does not fall back. Unrecognized files from the previous worktree remain in a recovery archive whose path is logged; a normal warm build does not scan the previous outputs for cleanup, but still verifies prebuilt tools as usual.

An unrecognized marker, a symlink, or an unexplained modification stops the build. Save any valuable data, reset only this profile’s `src-workdir` in the Cleanup Wizard and rebuild. Arbitrary side effects of third-party hooks are not automatically reverted.

---

### 🎛️ 5. Build Resource Management (SRC_CORES)

Control CPU load via the `SRC_CORES` variable in your `.conf` file:

*   **`SRC_CORES="safe"` (Recommended)**: Uses `N-1` cores. The system remains responsive for web browsing while building.
*   **Not specified (Default)**: Uses **all** available CPU cores (`N`) for maximum speed.
*   **`SRC_CORES="4"`**: Strictly limits the build to 4 threads (useful for laptop thermal management).
*   **`SRC_CORES="debug"`**: Forces a single-threaded, verbose build (`make -j1 V=s`), which is essential for diagnosing build failures.

---

### 🧰 Prebuilt Source Builder components (SRC_PREBUILT)

The BAT and SH wizards create new profiles with the prebuilt switch set to `off`. Existing repository profiles and the bundled examples use `auto`. Component selectors take effect when the master switch is not `off`:

```bash
SRC_PREBUILT="off"             # off, auto, required
SRC_PREBUILT_HOST_TOOLS="auto"  # auto or off
SRC_PREBUILT_TOOLCHAIN="auto"   # auto or off
SRC_PREBUILT_LLVM="auto"        # auto or off
```

The builder checks the master mode first, then the component selectors:

| `SRC_PREBUILT` | Builder behavior |
| --- | --- |
| `off` | Disables all prebuilt components. The three selector values are ignored; use it for the standard build without prebuilt components. |
| `auto` | Tries components whose selector is `auto`, when compatible with the release, target, and configuration. If preparation fails in a clean work volume, the build falls back to the in-tree tools. |
| `required` | Requires every selected component to pass verification and preparation. A failure stops the build. |

The component selector `auto` enables discovery, while `off` excludes the component. LLVM discovery requires resolved Kconfig to request a BPF toolchain and select source-built or prebuilt LLVM.

Non-empty `ROUTERFW_SRC_PREBUILT*` environment variables override the matching profile values. Any variable not set in the environment continues to use its profile value.

The resolver reads the family, version, target, and subtarget from the selected profile, verifies the checkout against the exact tag in the matching official repository, and builds the target-index URL from that identity. OpenWrt `sha256sums` indexes are verified with the OpenWrt GPG key; ImmortalWrt indexes use an Ed25519/usign signature verified with a key from the pinned upstream keyring. The toolchain filename is selected by family, release, and target/subtarget; LLVM is selected from the effective Kconfig. SHA256 values come only from the verified index, and the artifact name must be unique. This works for numbered official releases when the selected target publishes a matching artifact and that source version supports the corresponding integration method.

Prebuilt host tools are disabled until OCI producer provenance and release compatibility are established. Set `SRC_PREBUILT_HOST_TOOLS=off` for `required` trials. Forks, snapshots and arbitrary branches use the standard build in `auto`.

For experimental acceptance, select exactly one prebuilt component and set `SRC_PREBUILT=required`, so an unverified or failed preparation cannot silently fall back. For A1 (LLVM-only), use `SRC_PREBUILT_HOST_TOOLS=off`, `SRC_PREBUILT_TOOLCHAIN=off`, and `SRC_PREBUILT_LLVM=auto`, while keeping `CONFIG_IB=y`. For B1 (GCC-only), use `SRC_PREBUILT_HOST_TOOLS=off`, `SRC_PREBUILT_TOOLCHAIN=auto`, and `SRC_PREBUILT_LLVM=off`; IB/SDK/toolchain export are disabled for B1. Use a fresh `src-workdir` for each independent experiment.

A compatible workdir can be reused after a successful publication: packages and overlay files can be added and removed. In `auto`, do not reset the volume just to change a hook or patch. If the builder cannot verify worktree compatibility (e.g. after changing mode or ABI), back up your data before resetting `src-workdir` with **[C] → [2]** in Source mode. Do not remove state markers by hand. Keep the download and CCache volumes.

Archives in `src-dl-cache` are verified again. Before extraction, the builder validates archive structure, entry types, links, and permissions: setuid/setgid/sticky bits and group/world write are rejected, and directories and files must remain accessible to their owner. Extraction takes place in a private `0700` directory: verified file modes are preserved, while archive ownership is not restored. After extraction, the builder checks actual entry types and modes, hardlinks, and symlink containment. For external GCC, OpenWrt builds `libgcc1` from `CONFIG_LIBGCC_FILE_SPEC`; routerFW keeps only the versioned `libgcc_s.so.N` runtime. The unversioned `libgcc_s.so` is a link-time linker script and is excluded from rootfs. Firmware audit checks ELF interpreters and libraries, including every directory traversed on symlink paths. System runtime libraries must be accessible to unprivileged processes, while intentionally root-only applications are allowed. Static builds report dynamic-loader checking as not applicable. The APK-specific `libgcc1.list` contract is checked for APK releases and is not applicable to OPKG. The snapshot records preparation, while consumption acceptance remains `UNVERIFIED`.

For a single BAT or SH invocation, use the corresponding environment variables: `ROUTERFW_SRC_PREBUILT`, `ROUTERFW_SRC_PREBUILT_HOST_TOOLS`, `ROUTERFW_SRC_PREBUILT_TOOLCHAIN`, and `ROUTERFW_SRC_PREBUILT_LLVM`. Environment values override the profile.

---

### 🧹 6. Cache Management & Maintenance (CLEAN)

**What can profiles share?** Each profile has its own `src-workdir`, `src-dl-cache` and `src-ccache` volumes on the selected engine. Ordinary BAT and SH `src build` runs also use `firmware_output/.sb-download-cache/`:

* `source-v1/` — sources. Each `.tar.gz` contains a single `source.bundle` file with Git objects, not a checked-out tree. The key combines the repository URL and exact commit. Branches and tags are resolved against the remote first. Look for `[SOURCE CACHE] STORE` (saved), `HIT` (reused) or `REPAIR` (recovery attempted). A warm tree may use its local commit without reading the archive. Feeds refresh separately.
* `prebuilt-v1/` — verified prebuilt archives, reusable for matching components.
* `v1/` — a separate cache for compatible `download.pl` calls, enabled with `ROUTERFW_SB_SHARED_DL=1`. This setting is not needed for `source-v1`.

Profile volume cleanup does not clear this shared directory. Menuconfig does not use the source archive. Runs with `ROUTERFW_BUILD_RUN_ID` or `ROUTERFW_ACCEPTANCE_FEEDS_LOCK` bypass these shared caches.

If a build fails or acts strangely, use the **[C] CLEAN** menu in `SOURCE BUILDER` mode. Global runtime-wide cleanup is not available:

1.  **[1] SOFT CLEAN (make clean)**: Deletes compiled files for the profile. Use if the build crashed midway.
2.  **[2] HARD RESET (Remove src-workdir)**: Deletes the entire source folder. Use for a "clean slate" without losing downloaded archives.
3.  **[3] Clean Source Cache (dl)**: Deletes all downloaded `.tar.gz` package archives to free up disk space.
4.  **[4] Clear CCACHE**: Resets the compiler cache. Use if you suspect compiler errors.
5.  **[5] Clean tmp (Package Index)**: Removes the `tmp/` folder in the source tree (package index). Use when dependency updates fail or after changing feeds.
6.  **[6] FULL FACTORY RESET**: The "nuclear option." Deletes sources, `dl` cache, and `ccache`. In both SH and BAT, a full reset also removes the selected outputs from `firmware_output/sourcebuilder`; ImageBuilder outputs are kept. Review the action and target shown before destructive cleanup.
*   **[9] Global prune**: this menu item is a safe no-op. Global Docker/Podman cleanup is disabled in both the menu and CLI because it could affect resources belonging to other projects.

---

### 📦 7. Local Image Builder After Source (v4.40+)

After a successful **Source Builder** run, the host builder compares output directory names before and after the run. Only when **exactly one new directory** appears, its `build.config` contains `CONFIG_IB=y`, and an `*imagebuilder*.tar.zst` archive exists there, does it offer to update `IMAGEBUILDER_URL`. Otherwise no prompt or profile change occurs; an absent optional archive is normal. If the profile defines `IMAGEBUILDER_SHA256`, even **Y** leaves the URL and checksum unchanged. To use the local archive, set `IMAGEBUILDER_URL` to its path and `IMAGEBUILDER_SHA256` to its SHA-256 digest manually. Otherwise, **Y** saves the path for subsequent **Image Builder** runs without recompiling the kernel. A newly published directory does not prove every archived file was freshly generated by incremental `make`.

**Steps:** build firmware from source → at the end you get «Use the local ImageBuilder for this profile? [y/N]» → **Y** → switch to **M** (Image Builder) → select the profile and build. Further package and config changes are done via fast IB until you need to change the kernel or defconfig again.

**Measured example:** for profile `cmcc_rax3000m_25126_ow_full`, Image Builder using an archive produced by Source Builder completed in **26 seconds**. Output directory: `firmware_output/imagebuilder/cmcc_rax3000m_25126_ow_full/121126-034419`. This is a single-run result; build time depends on the package set and host performance.

---

### 💡 8. Life Hack: "Cold Start" (Example: Rax3000M)

**Scenario “one Source build — then IB in 1–2 minutes”:** do not pack the Source Builder with every package. In menuconfig include only the needed `kmod-` and a minimal set; at the end of the build enable Image Builder output (in menuconfig), accept updating the profile with the local IB, switch to Image Builder mode (**M**), and then build firmwares with any set of packages and configs in 1–2 minutes. A full source rebuild takes from 10 minutes with cache to 30+ on the first run.

How to build firmware using a complex `defconfig` from a third-party developer:

1.  **Setup**: Configure your `.conf` with the correct repository and branch.
2.  **Initialize**: Run **Menuconfig** once to create the folders, then exit.
3.  **Replace**: Copy the developer's configuration file to:  
    `firmware_output\sourcebuilder\%ID%\manual_config`
4.  **Expand**: Run **Menuconfig** again. The system detects the minimalist file (e.g., 11KB) and **automatically expands it** into a full `.config` (~400KB), resolving all dependencies.
5.  **Finalize**: Upon exit, select **Y** to update the profile. The Builder will compress the settings back into a clean diff and save them into your `.conf`.

---

### 🛠️ 9. Advanced Package Compilation

This section covers commands for advanced users who need to manually compile or recompile specific packages within the OpenWrt build system.

*   **`package/<package_name>/compile`**: This `make` target instructs the OpenWrt build system to compile a specific package. Replace `<package_name>` with the actual directory name of the package in `openwrt/buildroot/package/`.
*   **`V=s`**: This flag makes the build output more verbose, which is very useful for debugging if something goes wrong.

**Example:**

If you want to recompile the `luci-app-samba4` package, the command would be:

```bash
make package/luci-app-samba4/compile V=s
```

If you just want to clean cache of package, you can use:

```bash
make package/<package_name>/clean V=s
```
# checksum:MD5=8d02a0137abc17ba27b0c012f0fe87b7