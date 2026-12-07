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
    *   **可靠性：**部分网络和构建步骤支持有限次数的重试。Vermagic 钩子可以尝试改善内核模块的兼容性；没有该钩子时，构建器也能针对受支持的 Vermagic 状态执行有限回滚。这不是适用于任意错误或存储故障的通用恢复机制。

<a name="preparation"></a>
## 准备工作

只需准备两样东西：

1.  **容器运行环境：Docker 或 Podman。** 为你的操作系统安装一个受支持的运行环境。
    *   [Windows 版 Docker Desktop](https://docs.docker.com/desktop/install/windows-install/)使用 WSL2 后端。
    *   [Windows 版 Podman Desktop](https://podman-desktop.io/docs/installation/windows-install)负责管理 Linux 环境或 WSL 虚拟机。
    *   [在 Linux 上安装 Podman](https://podman.io/docs/installation)。Linux 也可以安装 Docker Engine 和 Docker Compose，详见[官方安装指南](https://docs.docker.com/engine/install/)。
    *   在 Windows 上，确保所选运行环境和 Compose 提供程序可从命令行调用。WSL 下的 Bash 在原生 Linux 命令不可用时，也能调用 `docker.exe` 或 `podman.exe`。

> [从微软获取最新版 WSL](https://github.com/microsoft/WSL)

2.  **构建器本身：**从项目根目录的 README 或 Releases 页面下载 Windows 版 `_unpacker.bat` 或 Linux 版 `_unpacker.sh`。将其放入空目录并运行，即可还原项目目录结构。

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
# checksum:MD5=4e8da50a4f28306956b1fd0c8bd18753