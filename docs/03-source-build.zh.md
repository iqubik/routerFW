# file docs\03-source-build.zh.md

<p align="center">
  <a href="03-source-build.md"><b>🇷🇺 Русский</b></a> | <a href="03-source-build.en.md"><b>🇺🇸 English</b></a> | <a href="03-source-build.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-3-building-from-source-maximum-control"></a>
# 第 3 课：从源代码构建，完全掌控固件

**目标：**以开发者推荐的配置为基础，掌握使用 `Source Builder` 从源代码构建的方法。

本课将演示适用于复杂场景的构建方法，例如使用 ImmortalWrt 等 OpenWrt 分支，或者需要特定内核配置时。

<a name="short-algorithm-7-steps"></a>
### 流程速览：七个步骤

1. **配置：**通过配置向导（`.bat` 或 `.sh` 菜单）创建针对设备的配置。
2. **Git：**在配置文件中指定仓库 URL（例如 immortalwrt-mt798x）和分支。
3. **基础配置：**将作者提供的 defconfig 保存为 `firmware_output/sourcebuilder/<id>/manual_config`。
4. **Menuconfig：**用菜单选项启动可视化软件包配置。
5. **构建：**启动构建，取得生成的 `.bin` 文件。
6. **高级构建：**添加自己的 IPK/APK 或源码包，让它们随固件一同构建（见[第 4 课](04-adv-source-build.zh.md)）。
7. **钩子：**使用 Vermagic 调整、补丁和附加 feeds（见[第 4 课](04-adv-source-build.zh.md)和[第 5 课](05-patch-sys.zh.md)）。

以下以 RAX3000M 为例，详细解释每一步。

---

<a name="when-is-this-needed"></a>
### 什么时候需要这样做？

深度修改固件时需要 `Source Builder`。适用情形包括：
*   你要从非标准仓库（分支项目）构建固件。
*   直接构建时遇到依赖错误。
*   你想采用源码作者提供的全部建议和优化设置。

**一般原则：**目标设备及其构建产物由配置和 OpenWrt 决定，routerFW 不要求特定的引导程序或文件名。`make` 完成后，会导出所选 `target/subtarget` 中可用的文件，但不包括 `packages/`。增量构建可能保留之前的产物，所以更改配置后要检查文件是否为本次生成。

<a name="practical-example-building-for-rax3000m-from-a-custom-repository"></a>
### 实例：从自定义仓库构建 RAX3000M 固件

我们分析 `debug.md` 所记录的一个实例：使用 `padavanonly` 仓库为 `rax3000m` 构建固件。

<a name="step-1-profile-creation-and-configuration"></a>
#### 第 1 步：建立并修改配置

1.  **用向导创建基础配置。** 不必从头编写配置。和第 2 课一样，运行 `_Builder.bat`，选择 **[W] 配置向导**，为你的设备创建基础配置。例如，将它命名为 `rax3000m_source_build`。
    *这会生成 `profiles/rax3000m_source_build.conf`，已经预填基本参数。*

2.  **配置源码构建。** 打开刚创建的文件，编辑 `Sourcebuilder` 区块，为目标设备填写正确的仓库和分支：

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

**重新构建及上游变动。** 每个配置都有独立的工作目录、`dl` 和 CCache。多个配置可以复用 `firmware_output/.sb-download-cache/` 中的归档。如果某配置构建过，再修改 `SRC_REPO` 时，构建将停止，以防把不同仓库混在一起。验证新 URL 后，用 Source Builder 清理向导重置**仅该配置的 `src-workdir`**，然后重新构建；保留其他配置和缓存。变更 `SRC_BRANCH` 不等于清理，未跟踪的文件可能保留下来。若工作目录中已有预编译工具，构建器会先检查其与新提交的兼容性。即便主仓库提交未变化，默认也至少每 24 小时刷新一次 feeds；设定 `SRC_FEEDS_MAX_AGE_HOURS=0` 可在每次运行时强制刷新。这不会锁定外部 feed 的版本，不能单独保证可复现构建。

<a name="step-2-finding-and-preparing-the-base-config"></a>
#### 第 2 步：查找并准备基础配置

分支项目的作者经常提供基础 `defconfig` 文件，作为配置的骨架。

1.  在仓库中找出这类文件。本例使用仓库中的 `defconfig/mt7981-ax3000.config`。
    *为什么选它？[rax3000m 维基页面](https://openwrt.org/toh/cmcc/rax3000m)上列出的处理器是 MediaTek MT7981B，所以应选 7981！*
2.  下载文件内容并保存到电脑，暂时取名为 `rax3000m_base.config` 等。

<a name="step-3-initialization-and-config-swapping"></a>
#### 第 3 步：初始化并替换配置

这是关键的一步。

1.  在构建器菜单中**切换到 `SOURCE BUILDER` 模式**（按 `M`）。
2.  为新配置 `rax3000m_source_build` 选择 **[K] Menuconfig**。
3.  构建器开始下载源代码。等到蓝色的 `menuconfig` 窗口出现，不必改动其中的选项，直接选择 `< Exit >` 并保存配置。
4.  打开 `firmware_output/sourcebuilder/rax3000m_source_build/`。其中有一个名为 `manual_config` 的文件。用第 2 步取得的 `rax3000m_base.config` 文件内容**完整替换**它。

<a name="step-4-expanding-the-config-and-final-setup"></a>
#### 第 4 步：展开配置并完成设置

1.  在构建器菜单中为同一个配置再次选择 **[K] Menuconfig**。
2.  OpenWrt 现在会识别替换后的最小配置，并**自动计算和补齐所需依赖**。
3.  蓝色的 `menuconfig` 窗口会再次出现，这次显示完整、展开后的配置。需要时可以做最后调整（例如经由 `LuCI -> Applications` 添加软件包）。不过在测试和首次启动阶段，最好暂不修改，只运行 Menuconfig 并退出。
4.  退出时将配置保存到默认的 `.config` 文件（先选 `< Save >`，再选 `< Exit >`）。

<a name="step-5-final-build"></a>
#### 第 5 步：最终构建

现在已经准备好完整的 `.config`。在主菜单中选择配置的编号，启动正式构建。
第一次编译要花较长时间，请耐心等待。

向导为预构建组件设置的默认值是 `SRC_PREBUILT=off`。启用方法和兼容性限制见[第 4 课](04-adv-source-build.zh.md#-prebuilt-source-builder-components-src_prebuilt)。

<a name="why-padavanonly-for-mtk-rax3000m-and-similar"></a>
### 为什么 MTK 设备（RAX3000M 等）使用 Padavanonly？

本课使用 **padavanonly** 并非偶然。对于 MediaTek 设备（RAX3000M、Filogic），它提供了原版 OpenWrt 不具备的功能：

*   **MTK 专有 Wi‑Fi 驱动：**与开放的 mt76 驱动栈不同，支持稳定的 160 MHz、波束成形和 MU-MIMO。
*   **硬件卸载（HWNAT + WED）：**流量处理可以从 CPU 卸载，路由器在 CPU 占用 2–5% 时就能实现千兆转发。
*   **构建中的 Vermagic：**配置或钩子可尝试使 vermagic 与官方软件源一致。这可能改善与匹配的 `kmod-*` 包的兼容性，但内核、配置或 ABI 不一致时并不能保证兼容。
*   **eMMC 上的 Overlay：**在 eMMC 型号上可以正确挂载 overlay 分区。

如果需要其他型号或原版 OpenWrt 的预制镜像，请参阅 4pda 讨论及 [Releases](https://github.com/iqubik/routerFW/releases)。要自行定制，请使用构建器，并在配置中指定合适的仓库。

<a name="source-builder-profiling"></a>
### Source Builder 性能分析

每次运行 Source Builder 都会报告主要阶段的耗时、总构建时间、最慢的五个阶段，以及 `make download` 和编译期间 CCache 计数器的差值。CCache 统计值是累积的，不会清零；日志显示的是两次采样之间的变化。

产物校验器会独立检查构建快照和镜像完整性，不受之后编辑配置的影响。当前配置与快照有差异时默认只警告；使用 `--strict-profile` 可将其视为失败。

如需另外统计 `target/linux/compile`、`target/linux/install` 和 `target/imagebuilder/install` 各 Make 目标的用时，启动构建器前开启 GNU Make 跟踪：

```powershell
$env:ROUTERFW_SRC_PROFILE = "1"
```

在 `cmd.exe` 中：

```bat
set ROUTERFW_SRC_PROFILE=1
```

然后照常运行 BAT 或 SH 构建器。额外跟踪只改变 GNU Make 的诊断输出，不会拆分或重新排列构建目标。

<a name="inspecting-firmware-contents"></a>
### 检查固件内容

启动交互式审计菜单：

```powershell
& .\tools\runtime\python313\python.exe -B .\scripts\audit_firmware.py
```

在自动化流水线中，向检查工具传递镜像路径和 `--non-interactive`，并使用其退出码作为步骤结果。

如果要一步完成构建和审计，用带 `-B` 的 Python 运行 `scripts/build_and_audit.py ib <profile>` 或 `scripts/build_and_audit.py src <profile>`，其中配置名使用不带扩展名的文件名。审计通过构建运行 ID 定位产物集合。同一配置每次只运行一项构建，因为容器和缓存是共享的。镜像无法唯一确定时，传递 `--image <filename>`。

在 WSL 上，该命令使用可用的 Docker CLI；没有原生 Docker 时，可以通过 `docker.exe` 使用 Docker Desktop，并将绑定挂载路径转换为 Windows 格式。

审计要求 Docker 守护进程已运行，命令会在构建前检查这一点。产物发布到输出目录后，可在菜单中选择镜像。使用 CLI 且候选镜像不止一个时，请指定 `--image`。

在 Windows 上，无参数运行 `scripts\build_and_audit.bat`、`scripts\validate_build.bat`、`scripts\audit_firmware.bat` 或 `scripts\acceptance.bat` 即可进入各自菜单；加 `--help` 查看 CLI 用法。TestGate 和源码打包菜单分别用 `scripts/testgate.bat --menu` 和 `scripts/package_source_zip.bat --menu` 打开。

Git 工作副本的主菜单有两个开发者快捷键。发行包不包含这两个启动脚本。若缺少对应脚本，Builder 会提示输入无效。

* `T` 运行 `scripts/testgate.bat`，执行 BAT 和 WSL 两套检查，不构建固件。从 WSL 启动时需要 `cmd.exe`，且工作副本必须位于 Windows 驱动器上。日志保存在 `artifacts/testgate/`。运行 `scripts/testgate.bat --verbose` 可在终端查看详情。在原生 Linux 上，请单独运行 `bash ./scripts/tester.sh`，这只执行 Linux 检查。
* `Z` 打开 `scripts/firmware-check.bat` 或 `scripts/firmware-check.sh`（SH 启动脚本需要 Python 3.10 或更高版本）。选项 `1` 只将构建产物的元数据与配置文件进行比对，不解包镜像。选项 `2` 通过 Docker 审计所选镜像。`UNVERIFIED` 表示证据不足，不代表检查通过。

也可以通过 CLI 指定构建产物集合、镜像和配置：

```powershell
& .\tools\runtime\python313\python.exe -B .\scripts\validate_build.py `
  firmware_output\sourcebuilder\<profile>\<build> --profile <profile> --rootfs-audit
```

`audit_firmware.py` 在 Docker 中打开所选 sysupgrade 镜像。检查工具支持 FIT/U-Boot 封装、Sercomm 工厂镜像、SquashFS、ext4、EROFS、JFFS2、UBI/UBIFS、tar/cpio，以及 gzip/xz/zstd 压缩的变体。解包在容器的临时文件系统中进行，不写入项目树，并限制内存、CPU、运行时间和解压后大小。报告和完整的 rootfs JSON 快照会保存到 `artifacts/firmware_audit/`。解包错误在 JSON 报告中记为 FAIL，依赖解包结果的检查记为 UNVERIFIED。

审计将实际生效的 overlay 文件与 rootfs 对比，将已安装软件包与构建清单对比，并校验模块的 vermagic 是否与内核版本或包匹配。还会记录 rootfs 的路径、类型、权限、属主、大小、散列和符号链接目标。额外检查用 readelf 读取 ELF 的 PT_INTERP 和 DT_NEEDED，不执行固件中的二进制；随后验证符号链接能否解析，以及到加载器或库所在路径的每一级目录权限。系统运行库必须能被无特权进程访问和读取，但单个 ELF 应用不必对所有用户可执行，因此允许合法的 root 专用程序。对于静态链接固件，动态加载器检查记为不适用。若快照记录了外部 GCC 工具链，则对使用 APK 的发行版交叉检查 APK 数据库、`libgcc1.list` 和实际运行时文件；使用 OPKG 的发行版将这项 APK 专用约束记为不适用。Source Builder 的快照会记录钩子成功执行的情况及钩子执行后最终的 overlay；Image Builder 不运行钩子。若构建缺少快照，来源验证会记为 FAIL，但仍执行能完成的固件和 rootfs 检查。要核验来源，请用当前构建器重新构建。

---

**总结：**你已使用 `make defconfig` 和源码编译走完 Source Builder 流程。它让 OpenWrt 构建系统自动解析配置依赖，但不能保证任意第三方软件包或修改都兼容。与只修改 `SRC_EXTRA_CONFIG` 相比，这是更完整的操作流程。

下一节进阶课将介绍如何在源码构建中嵌入自己的文件，以及怎样处理构建文件和 Vermagic。
# checksum:MD5=07045d83effa8aaa31e119c77c1213db