# file docs\01-introduction.zh.md

<p align="center">
  <a href="01-introduction.md"><b>🇷🇺 Русский</b></a> | <a href="01-introduction.en.md"><b>🇺🇸 English</b></a> | <a href="01-introduction.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-1-introduction-to-the-universal-builder"></a>
# 第 1 课：通用构建器入门

<a name="the-problem-is-custom-firmware-too-complex"></a>
## 问题：定制固件是不是太复杂了？

你是否希望路由器固件预先包含自己的全部设置、常用程序和重要文件？这里说的不是刷机后再恢复的备份，而是可以从零刷入的完整 `.bin` 文件，刷完后路由器就能按你的需求工作。

很多人打开 OpenWrt 的官方构建指南，看看便打算以后再说。安装 Linux、操作命令行、管理依赖，确实抬高了入门门槛。

**通用构建器正是为了解决这个问题而设计的。**

<a name="builder-philosophy-simplicity-on-windows-and-linux"></a>
## 设计理念：让 Windows 和 Linux 用户都容易上手

这个项目让你能在 Windows 或 Linux 上构建定制的 OpenWrt 固件，而无须把宿主机配置成一台完整的 OpenWrt 开发机。Windows 使用 Batch 封装脚本，Linux 使用 Bash，繁重的构建任务则在容器内运行。

*   **为什么用 Docker 或 Podman？**\
    编译器和构建依赖放在容器中，无须在宿主机上手动安装。这样能隔离大部分构建工具，使环境更可预测。能否完整复现构建仍取决于 SDK 或源代码版本、软件源、软件包和其他外部输入。

*   **为什么使用 `.bat` 脚本？**  
    为了让 Windows 用户尽量少做准备。不必在系统上安装 Python、MSYS2 等其他工具，下载一个文件并运行即可。这也是 Windows 用户熟悉的原生方式。

*   **相比照着官方指南操作，有什么好处？**  
    构建器不是官方工具的替代品，而是对 OpenWrt 官方工具的**自动化封装**。它替你完成复杂、重复的工作：
    *   **速度：**取决于构建模式、配置和缓存状态。RAX3000M 基准测试配置的实测数据见 [README](../README.zh.md)。
    *   **易用性：**通过直观的菜单操作，不必逐条输入几十条控制台命令。
    *   **恢复：**部分网络和构建步骤支持有限次数的重试。更改 Vermagic 钩子或补丁后，请照常构建。模式差异和冲突处理请见[第 4 课](04-adv-source-build.zh.md)。

<a name="preparation"></a>
## 准备工作

只需准备两样东西：

1.  **容器运行环境：Docker 或 Podman。** 为你的操作系统安装一个受支持的运行环境。
    *   [Windows 版 Docker Desktop](https://docs.docker.com/desktop/install/windows-install/)使用 WSL2 后端。

SH 的配置向导需要 `curl` 和 `jq`，将 Menuconfig 设置写入配置文件需要 `perl`。设置 `ROUTERFW_NO_UPDATE=1` 可在 BAT 和 SH 打开菜单时禁用 GitHub 标签检查。
    *   [Windows 版 Podman Desktop](https://podman-desktop.io/docs/installation/windows-install)负责管理 Linux 环境或 WSL 虚拟机。
    *   [在 Linux 上安装 Podman](https://podman.io/docs/installation)。Linux 也可以安装 Docker Engine 和 Docker Compose，详见[官方安装指南](https://docs.docker.com/engine/install/)。
    *   在 Windows 上，确保所选运行环境和 Compose 提供程序可从命令行调用。WSL 下的 Bash 在原生 Linux 命令不可用时，也能调用 `docker.exe` 或 `podman.exe`。

> [从微软获取最新版 WSL](https://github.com/microsoft/WSL)

2.  **Builder 本体：**请下载 Windows 版 `_unpacker.bat` 或 Linux 版 `_unpacker.sh`。首次安装时，请在空目录中运行，解包器会安装完整的文件与预设配置。

### 升级与修复安装

1. 等待构建结束并关闭 Builder。把新解包器放入现有安装目录后运行：BAT 版运行 `_unpacker.bat`，SH 版运行 `bash ./_unpacker.sh`。不要删除 `system/version.env` 或 `profiles/personal.flag`。解包器识别已安装版本，不会降级。若无法识别没有版本标识的旧安装，或目录内混有 BAT 与 SH 两种安装，请改用空目录。
2. 升级会替换 Builder 程序文件，被替换文件的旧版会备份到 `.routerfw-update/` 下。如果出现冲突，请从普通终端运行解包器：按 `B` 备份并确认替换；按 `Enter` 或 `0` 取消。完成后会显示备份的位置。
3. 现有配置、覆盖文件、软件包、钩子、补丁与 `manual_config` 保持原样。解包器仅向可读取的现有配置追加缺少的键：`SRC_PREBUILT="off"`，以及设为 `"auto"` 的 `SRC_PREBUILT_HOST_TOOLS`、`SRC_PREBUILT_TOOLCHAIN` 和 `SRC_PREBUILT_LLVM`。不能安全解析为声明式配置的文件会跳过。已删除的配置不会恢复，已有设置不会改值。 如果旧配置通过 `SRC_PREBUILT_SOURCE_COMMIT` 固定工具且组件设置不完整，解包器会保留原样，避免改变行为。
4. 如果升级中断，不要启动 Builder。先重新运行同一个新解包器；它会根据日志完成或回退未结束的文件更改。若中断后文件有变动，导致恢复停止，请保留这些文件和备份，不要删除事务日志。

**修复同一版本。** 普通的重复解包会补齐缺少的程序文件。设定 `ROUTERFW_REPAIR=1` 后还可用同一发行包替换被修改的程序文件。若存在 `profiles/personal.flag`，则跳过预设配置：已删除的不会恢复，自定义配置也会保留。

出现 `ROLLED_BACK` 时仍是旧版本。请再次运行解包程序进行升级。升级不会替换本地文档或脚本模板，如需新副本，请解包到另一个文件夹。

**迁移到干净目录。** 仅复制需要的配置及其输入：`custom_files/<id>`、`custom_packages/<id>`、`src_packages/<id>`、`custom_patches/<id>`，以及正在使用的 `firmware_output/sourcebuilder/<id>/manual_config`。检查本地 ImageBuilder 路径。不要用旧启动脚本或旧 `system/` 覆盖新文件。

**升级及其回退不会改变缓存、数据卷或已生成的固件。** 在同一引擎上，两个目录中的相同配置 ID 会复用同一组 `build_<id>` 和 `srcbuild_<id>` 项目。不要从两套安装同时构建同一配置。若要独立测试，请用不同的 ID 和相应的输入目录名。

### 在 WSL 中运行 Bash

`--runtime=podman` 选择引擎类型，不指定服务器。若 Linux 中已安装 `podman`，则优先使用它而非 `podman.exe`。请比较 `podman info` 和 `podman.exe info`：WSL 本地引擎和 Podman Desktop 虚拟机可能有各自的镜像和卷。通过 `podman.exe` 并行构建 IB 时，必须直接或经 `podman.exe compose` 调用 `podman-compose.exe`，而不是 Docker Compose 提供程序。

论坛、keeneticported 等渠道的预制固件开箱可用，但软件包组合已经固定，也不能把自己的配置嵌入镜像。使用构建器，则可以自选软件包和设置，并在需要时自行更新。

<a name="two-operating-modes"></a>
## 两种工作模式

构建器提供两种组装固件的方案：

<a name="1-image-builder-fast-mode"></a>
#### 1. Image Builder（快速模式）

这是默认模式。它就像整理行李箱：把现成的物品（预编译软件包）和自己的设置一起装进去。
*   **优点：**速度很快，后续构建约需 2 分钟。
*   **适合：**添加软件和嵌入配置文件。

<a name="2-source-builder-powerful-mode"></a>
#### 2. Source Builder（源码模式）

这就像从头裁剪缝制衣服。耗时更长，但每一针都由你控制。
*   **优点：**可以完全控制固件，包括内核和驱动。
*   **适合：**快速模式无法实现的深度定制。

---

下一课我们开始动手，制作第一份把设置固化进固件的备份。
# checksum:MD5=33f332a66d9a3a4db461b136c9461c9c