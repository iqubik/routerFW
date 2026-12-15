# file docs\08-ib-apk-import-embed.en.md

<p align="center">
  <a href="08-ib-apk-import-embed.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b>
</p>

---

# Lesson 8: Embedding APK/IPK Packages in Image Builder

**Goal:** Learn how to add custom packages to Image Builder (IB) mode — from simple copying to automatic validation and filename correction.

> **Who needs this:** if you want to include a third-party `.apk`/`.ipk` (LuCI theme, plugin, driver) in your firmware without building from source.

---

## 1. Two Builder Modes and Where Packages Live

| Mode | Packages folder | What the builder does |
|------|----------------|----------------------|
| **Image Builder (IB)** | `custom_packages/` | Copies `.apk` directly into the IB container — installed as pre-built binaries |
| **Source Builder (SB)** | `src_packages/` | Extracts metadata, generates a Makefile, and builds from source |

**This lesson focuses on Image Builder mode** — the fastest way to get a firmware with additional packages.

---

## 2. Basic Method: "Drop and Build"

The simplest approach is to copy `.apk` files into the `custom_packages/` folder:

```
custom_packages/
└── <PROFILE_ID>/
    ├── luci-app-samba4.apk
    ├── luci-theme-argon.apk
    └── my-custom-package.apk
```

> **Where to find PROFILE_ID?** It's your profile name without `.conf`. For example, if the profile is `giga_24105_main_full.conf` — the folder is `custom_packages/giga_24105_main_full/`.

After running `_Builder.bat` (or `./_Builder.sh`), packages are automatically picked up by the Image Builder container and installed into the final firmware.

**But that's where problems start...**

---

## 3. Real-World Pain: Why Packages Don't Install

### 3.1. Problem #1: Name Mismatch (the `luci-i18n-podkop-ru` bug)

**Scenario (from issue #44):** A user downloaded `luci-i18n-podkop-ru-0.260124.35205.apk`, but the actual version inside the package is `0.7.14-r1`. Image Builder compares the filename against internal metadata and **refuses to install** a package with a mismatched name.

**What happens:**
```
Installed: luci-i18n-podkop-ru = 0.7.14-r1
Filename:  luci-i18n-podkop-ru-0.260124.35205.apk  ← MISMATCH
Result:    ERROR — unable to satisfy dependencies
```

**Solution:** Rename the file to match the internal version:
```
luci-i18n-podkop-ru-0.260124.35205.apk  →  luci-i18n-podkop-ru-0.7.14-r1.apk
```

The APK scanner reads the version from the package metadata, not from its filename.

---

### 3.2. Problem #2: `noarch` Architecture Rejected

**Scenario (from issue #44):** A user with a `radxa_rock_5t` device (arch `aarch64_generic`) tried to import packages with architecture `noarch`. The builder incorrectly flagged them as incompatible and rejected them.

**What `noarch` and `all` mean:** These are **universal** architectures — packages without machine code (LuCI scripts, Lua files, configs).

**Solution (introduced in v4.70):** The builder recognizes `noarch` and `all` as architecture-independent package labels. This does not guarantee that a package’s dependencies or ABI are compatible with every device.

---

## 4. APK Scanner: Automatic Validation and Correction

Introduced in **v4.70**, the builder includes an **APK Scanner** — a utility that checks and fixes your `.apk` files before the build.

### What It Does

> **Security boundary:** APK Scanner reads package metadata and checks filename/architecture; it does not verify the package’s cryptographic signature. The current Image Builder make invocation disables APK signature checking to allow local unsigned APKs, and this also affects network APKs. Use only trusted repositories and packages.


1. **Extracts metadata** through the selected Docker or Podman runtime:
   ```bash
   docker run --rm -i --network none alpine:latest sh -c 'cat > /tmp/routerfw-scan.apk && exec apk adbdump /tmp/routerfw-scan.apk' < ./package.apk
   ```
   Bash example: replace `./package.apk` with your file. For Podman, replace `docker` with `podman`. The scanner reads `name`, `version` and `arch` line by line from the output of `apk adbdump`.

2. **Compares the filename** against internal metadata (`<name>-<version>.apk`).

3. **Validates the package architecture** against the profile's target architecture.

4. **Offers to rename** a mismatched file when you select one profile. Press **Enter** to accept.

### When It Runs

- **Automatically:** before Compose starts in IB mode, if `.apk` files are present in `custom_packages/`. The selected runtime is used.
- **Manually:** via the **`[S] APK Scanner`** button in the builder's main menu.
- **All profiles:** in the `[S]` profile picker, press `[A]` for a read-only scan. To import IPK/APK for all profiles, switch to Source Builder and choose `[I]` → `[A]`. Import retains the usual per-profile confirmations; an error in one profile does not stop the rest.

### Example Output

```
==========================================================
  APK SCANNER v1.0 [aarch64_generic] [EN]
==========================================================
Scanning APKs in... custom_packages/radxa_rock_5t_25122_ow_full

----------------------------------------------------------
PACKAGE: luci-i18n-podkop-ru-0.260124.35205.apk
  ⚠ NAME MISMATCH
  Filename   : luci-i18n-podkop-ru-0.260124.35205.apk
  Internal   : luci-i18n-podkop-ru-0.7.14-r1
  Rename the file using its APK metadata? [Y/n]: Y
  ✓ Renamed to luci-i18n-podkop-ru-0.7.14-r1.apk
----------------------------------------------------------

----------------------------------------------------------
PACKAGE: luci-theme-argon-2.4.3-r20250722.apk
  ✓ Name matches
  Architecture: noarch (Universal) — OK
----------------------------------------------------------

==========================================================
  DONE: 7 scanned, 1 renamed, 0 warnings
==========================================================
```

### Scanner Language

When launched from the menu, the scanner uses the builder’s language: RU, EN, FA or ZH.

---

## 5. Step-by-Step: Adding Packages to IB

### Step 1: Create the Profile Folder

```bash
mkdir -p custom_packages/my_profile
```

### Step 2: Copy APK Files

Copy the `.apk` files you need into this folder.

### Step 3: Run the Builder

```bash
_Builder.bat     # Windows
./_Builder.sh    # Linux
```

In **Image Builder** mode, enter the profile number and press **Enter**. If the profile folder contains `.apk` files, the scanner runs before the build.

### Step 4 (Optional): Validate Manually

If you want to validate packages without building — press **`S`** in the main menu.

---

## 6. Frequently Asked Questions (FAQ)

**Q: Is renaming files mandatory?**  
If a filename differs from the metadata, use `[S]` and select one profile to confirm a rename. `[S]` → `[A]` only reports discrepancies.

**Q: What if the scanner can't read metadata?**  
If `apk adbdump` cannot read the metadata, check that the file is an OpenWrt APK, not a renamed `.ipk` or `.deb`. Make sure the selected runtime can access `alpine:latest`.

**Q: Does `noarch` guarantee compatibility?**\
`noarch`/`all` mean the package metadata is not tied to a specific CPU architecture. Dependencies, system APIs, ABI, and OpenWrt-version requirements must still be compatible.

**Q: Can I disable the auto-scanner?**  
Automatic scans run only in IB mode when `.apk` files are present. The time needed depends on package count and availability of `alpine:latest`.

**Q: Scanner says "Arch MISMATCH" for a package with my architecture**  
This warns that the architecture differs: for example, the package targets `x86_64` but the profile uses `aarch64_generic`. Cancel the build and replace the APK with a compatible one. Continuing does not fix the architecture or exclude the package automatically.

**Q: Where is the `alpine:latest` image stored, can I delete it?**  
`alpine:latest` is a service image for scanning. You may delete it; the runtime will pull it again on the next scan. It is needed only while validating APK files.

---

## 7. Under the Hood: How the Scanner Works

```
custom_packages/<profile>/*.apk
  ↓ Docker / Podman · alpine:latest · apk adbdump
  ├─ name + version → <name>-<version>.apk
  │    ├─ [S] → 1…N : confirm before renaming
  │    └─ [S] → [A] : read-only scan
  └─ arch → SRC_ARCH (except all / noarch)
exit 0 : no issues
exit 1 : errors or warnings
```

---

## See Also

*   **Importing packages in Source Builder** — [Lesson 4](04-adv-source-build.en.md).
*   **Source Code Patching System** — [Lesson 5](05-patch-sys.en.md).
*   **Building from Source: Maximum Control** — [Lesson 3](03-source-build.en.md).
*   **Troubleshooting and FAQ** — [Lesson 7](07-troubleshooting-faq.en.md).

Back to [lessons index](index.en.md).
# checksum:MD5=22e1cdd722f6587d7eb88bb800a887cb