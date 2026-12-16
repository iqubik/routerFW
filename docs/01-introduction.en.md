# file docs\01-introduction.en.md

<p align="center">
  <a href="01-introduction.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b>
</p>

---

# Lesson 1: Introduction to the Universal Builder

## The Problem: Is Custom Firmware Too Complex?

Have you ever wanted to have a firmware for your router that already has all your settings, favorite programs, and important files built-in? Not just a backup that can be restored later, but a full-fledged `.bin` file for flashing "from scratch," after which the router is immediately ready for work.

Many people, after opening the official OpenWrt build instructions, put the idea aside, saying "not today." Installing Linux, working in the command line, managing dependencies — all of this creates a high barrier to entry.

**The Universal Builder was created to solve exactly this problem.**

## Builder Philosophy: Simplicity on Windows and Linux

The project makes it possible to build custom OpenWrt firmware on Windows or Linux without turning the host into a full OpenWrt development machine. Windows uses a Batch host wrapper; Linux uses Bash. The heavy build work runs in containers.

*   **Why Docker or Podman?**\
    Compilers and build dependencies live inside a container instead of being installed manually on the host. This isolates most build tooling and makes the environment more predictable. Full reproducibility still depends on the SDK/source revision, repositories, packages, and external inputs.

*   **Why `.bat` scripts?**  
    For maximum simplicity. You don't need to install Python, MSYS2, or other tools on your system. You download one file, run it, and everything works "out of the box." This is a native and intuitive way for Windows users.

*   **Why is this better than following the official manual?**  
    The Builder is not a replacement, but a **smart automation** of official OpenWrt tools. It handles all the complex and routine work for you:
    *   **Speed:** depends on the build mode, profile, and cache state. Exact measurements for the RAX3000M baseline test profile are in the [README](../README.en.md).
    *   **Convenience:** A user-friendly menu instead of dozens of console commands.
    *   **Recovery:** some network and build stages have bounded retries. After changing a Vermagic hook or patch, run the usual build. See [lesson 4](04-adv-source-build.en.md) for mode differences and conflict handling.

## Preparation

To work with the Builder, you only need two things:

1.  **A container runtime — Docker or Podman.** Install one supported runtime for your operating system.
    *   [Docker Desktop for Windows](https://docs.docker.com/desktop/install/windows-install/) uses a WSL2 backend.

The SH profile wizard needs `curl` and `jq`; applying Menuconfig settings to a profile needs `perl` on SH. `ROUTERFW_NO_UPDATE=1` disables GitHub tag checks at menu startup in both BAT and SH.
    *   [Podman Desktop for Windows](https://podman-desktop.io/docs/installation/windows-install) manages a Linux environment/WSL machine.
    *   [Install Podman on Linux](https://podman.io/docs/installation). Docker Engine and Docker Compose are also available for Linux in the [official installation guide](https://docs.docker.com/engine/install/).
    *   On Windows, make sure the selected runtime and Compose provider are available from the command line. Bash under WSL can also use `docker.exe` / `podman.exe` when the native Linux command is unavailable.

> [Always up-to-date WSL directly from Microsoft](https://github.com/microsoft/WSL)

2.  **Builder itself:** download `_unpacker.bat` for Windows or `_unpacker.sh` for Linux. For a fresh install, run it in an empty folder to install the full set of files and profiles.

### Updating and repairing an installation

1. Let builds finish and close Builder. Put the new unpacker in the existing installation's folder and run it: `_unpacker.bat` for BAT or `bash ./_unpacker.sh` for SH. Do not remove `system/version.env` or `profiles/personal.flag`. The unpacker detects the installed version and does not downgrade. Use a clean folder if an older installation without a version marker cannot be identified or if the folder mixes BAT and SH.
2. The upgrade replaces Builder program files. Previous versions of replaced files go into a backup folder under `.routerfw-update/`. If conflicts appear, run the unpacker in a normal terminal: `B` backs up and confirms replacement; `Enter` or `0` cancels. The unpacker prints the backup location when it finishes.
3. Your profiles, overlay files, packages, hooks, patches and `manual_config` stay in place. For existing readable profiles, the unpacker appends only missing keys: `SRC_PREBUILT="off"` and `SRC_PREBUILT_HOST_TOOLS`, `SRC_PREBUILT_TOOLCHAIN` and `SRC_PREBUILT_LLVM` set to `"auto"`. A profile that cannot safely be read as a declarative config is skipped. Removed profiles stay removed; existing settings keep their values. Profiles with a legacy `SRC_PREBUILT_SOURCE_COMMIT` pin and missing component settings are skipped to preserve their behavior.
4. If the upgrade is interrupted, do not start Builder. First rerun the same new unpacker. It uses its journal to finish or roll back the interrupted file changes. If files changed after the interruption and recovery stops, save them and their backups. Do not delete the journal.

**Same release.** An ordinary rerun restores missing program files. `ROUTERFW_REPAIR=1` also lets the unpacker replace changed program files from that release. With `profiles/personal.flag` present, bundled profiles are skipped, so removed profiles stay removed and custom profiles stay in place.

After `ROLLED_BACK`, the previous version remains installed. Run the unpacker again to upgrade. Upgrades leave local guides and script templates alone; you can extract fresh copies into a separate folder.

**Moving into a clean folder.** Copy only the profiles and inputs you need: `custom_files/<id>`, `custom_packages/<id>`, `src_packages/<id>`, `custom_patches/<id>` and, if used, `firmware_output/sourcebuilder/<id>/manual_config`. Check local ImageBuilder paths. Do not overwrite the new launchers or `system/` with older copies.

**The upgrade and its rollback leave caches, volumes and existing firmware untouched.** On the same engine, identical IDs in two directories use the same `build_<id>` and `srcbuild_<id>` projects. Do not build the same profile from both installations at once. For an independent test, use a different ID and matching input directory names.

### Running Bash under WSL

`--runtime=podman` chooses the engine, not the server. The Linux `podman` command takes precedence over `podman.exe` when present. Compare `podman info` with `podman.exe info`: a local WSL engine and the Podman Desktop machine may have separate images and volumes. Parallel IB via `podman.exe` needs `podman-compose.exe` directly or via `podman.exe compose`, not the Docker Compose provider.

Ready-made builds (from the forum, keeneticported, etc.) are a "set and forget" option: the firmware is pre-built, but you cannot change the package set or embed your configs into the image. The Builder gives you full control: you build the firmware for yourself — your packages, settings, and updates when you need them.

## Two Operating Modes

The Builder combines two approaches to firmware assembly:

#### 1. Image Builder (Fast Mode)

This is the default mode. It can be compared to packing a suitcase: you take ready-made "items" (pre-compiled packages) and neatly pack them together with your settings.
*   **Pros:** Extremely fast (subsequent builds ~2 minutes).
*   **Ideal for:** Adding programs and embedding configuration files.

#### 2. Source Builder (Powerful Mode)

This can be compared to tailoring clothes from scratch. The process is long, but you control every "stitch."
*   **Pros:** Full control over the firmware, including the kernel and drivers.
*   **Ideal for:** Deep modifications that are impossible to perform in the Fast Mode.

---

In the next lesson, we will move on to practice and create your first "cemented" backup.
# checksum:MD5=77ffcb90d662395eb23650b5ed4fd7c7