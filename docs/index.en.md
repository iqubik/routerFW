# file: docs\index.en.md
<p align="center">
  <a href="index.md"><b>🇷🇺 Русский</b></a> | <b>🇺🇸 English</b> | <a href="index.fa.md"><b>فارسی</b></a> | <a href="index.zh.md"><b>简体中文</b></a>
</p>

---

# Universal OpenWrt Builder Tutorials

This is a series of lessons designed to help you master the Universal Builder, from the basics to advanced techniques.

## Table of Contents

1.  [**Lesson 1: Introduction to the Builder**](./01-introduction.en.md)
    *   *What is this tool, what problems does it solve, and what are its key advantages.*

2.  [**Lesson 2: Digital Twin of Your Router Settings**](./02-digital-twin.en.md)
    *   *A practical guide to capturing router configuration in a reusable profile and firmware build.*

3.  [**Lesson 3: Building from Source: Maximum Control**](./03-source-build.en.md)
    *   *Mastering the `Source Builder` mode using a real-world example: utilizing `defconfig` and `menuconfig` for complex builds.*

4.  [**Lesson 4: Advanced Source Mode: Patches, Hacks, and Custom Packages**](./04-adv-source-build.en.md)
    *   *Working with `vermagic`, applying patches, adding third-party programs from source, and managing feeds.*

5.  [**Lesson 5: Advanced: Source Code Patching System**](./05-patch-sys.en.md)
    *   *Customizing builds by directly modifying OpenWrt source code using the "mirror overlay" system.*

6.  [**Lesson 6: Flashing RAX3000M eMMC**](./06-rax3000m-emmc-flash.en.md)
    *   *Manual GPT layout, bootenv, partition writing over SSH, overlay and U-Boot troubleshooting.*

7.  [**Troubleshooting and FAQ**](./07-troubleshooting-faq.en.md)
    *   *Build limitations (zapret/nfqws), device tips, links to related lessons.*

8.  [**Lesson 8: Embedding APK/IPK in Image Builder**](./08-ib-apk-import-embed.en.md)
    *   *Adding custom packages in IB mode, automatic APK filename validation, handling noarch/all architectures, and the APK Scanner.*

9.  [**Lesson 9: File Permissions for IB and SB**](./09-file-permissions.en.md)
    *   *The shared permission policy for overlay files and safe exceptions.*

## Project Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg">
  <img alt="Version tetris: architecture modules, rhythm by release dates" src="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg" width="800" height="160">
</picture>

*   [**Architecture & Process Flow**](./ARCHITECTURE_en.md) — text diagrams of all build stages.
*   [**Mermaid Diagrams**](./ARCHITECTURE_diagram_en.md) — process flowcharts for startup, menu, build, cleanup, and Menuconfig.
*   [**Project development map**](./map.en.md) — release eras and versions from CHANGELOG, growth visualization.

---

[**Project audit**](audit.md#routerfw-project-audit) — repo state, conventions, risks.
# checksum:MD5=5872cf76ae4240ded050d51ebf35cb56