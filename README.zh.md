<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-timeline-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-timeline.svg">
  <img alt="发布历史时间线（标签与日期）" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-timeline.svg">
</picture>

# 语言
[🇷🇺 Русский](README.md) | [🇺🇸 English](README.en.md) | [فارسی](README.fa.md) | **简体中文**

# 🚀 OpenWrtFW Builder v4.80+（镜像与源码）+ IPK/APK 注入

你或许也想要一个带完整配置和自定义软件包的 OpenWrt 路由器固件。不是简单备份，而是可以直接通过干净的 `.bin` 文件回滚到指定版本！

项目已发展为一款**通用一体化工具**，同时支持快速组装（**ImageBuilder**）和完整编译（**SourceBuilder**）。

从 3.0 开始，项目进行了**整体重构**：旧的 `_Image_Builder.bat` 和 `_Source_Builder.bat` 被同一个 `_Builder` 取代，由它管理两种模式。

---

## 📥 安装与下载

整个项目包含在**一个自解压文件** `_unpacker` 中。无需另行下载 ZIP 或克隆仓库。

* **准备：** 安装受支持的容器运行时 `Docker` 或 `Podman`。构建器默认使用 `ROUTERFW_RUNTIME=auto`。

### 选择下载方式：
*   **[下载 _unpacker.bat (Windows, main)](https://github.com/iqubik/routerFW/raw/main/_unpacker.bat)**
*   **[下载 _unpacker.sh (Linux, main)](https://github.com/iqubik/routerFW/raw/main/_unpacker.sh)**
* 📦 **[发布页面](https://github.com/iqubik/routerFW/releases)**：经过验证的版本及变更记录。

> **安装与运行 4.80**
>
> * **全新安装：**将解包器放入空目录，例如 `C:\OpenWrtBuilder`。解包器会安装完整的预设配置。
> * **升级：**等待构建结束，关闭 Builder，然后在可识别的旧版安装目录内直接运行新解包器。用 BAT 升级 BAT 版，用 SH 升级 SH 版。
> * **运行方式：**Windows 先运行 `_unpacker.bat`，再运行 `_Builder.bat`。Linux 先运行 `bash ./_unpacker.sh`，再运行 `bash ./_Builder.sh`。
> * 如需指定运行时，使用 `--runtime=docker`、`--runtime=podman` 或环境变量 `ROUTERFW_RUNTIME`。

请启动 Docker 或 Podman，并确保 Compose 可用。Git 和 `src_workdir.py` 在容器内运行；BAT 无需系统 Python。在 Linux/WSL 上，使用原生 `docker` 且已有 `config.json` 时，启动脚本会调用本机 `python3` 处理客户端配置。参见[故障排查](docs/07-troubleshooting-faq.zh.md)。

**升级时**，解包器会先备份程序文件，再进行替换。如发现被修改的程序文件，会列出冲突：按 `B` 备份并替换，按 `Enter` 或 `0` 取消。发行包里的预设不会覆盖现有配置，也不会还原已删除的配置。解包器仅向现有配置追加缺少的 `SRC_PREBUILT*` 设置。缓存、数据卷和已有固件保持原样。若升级中断，请重新运行同一个新解包器。详见[第 1 课](docs/01-introduction.zh.md)，其中也说明了同版本修复。

## 🖥 界面

> **界面：主窗口**
<img width="1435" height="1060" alt="界面截图" src="https://github.com/user-attachments/assets/697f34e3-c634-4203-b699-124b87152ead" />

> **界面：多配置构建**
<img width="1477" height="998" alt="界面截图" src="https://github.com/user-attachments/assets/16299ec8-0435-4e67-a6ef-1c3a600091c3" />

---

### 📊 配置状态指示器
主菜单使用资源状态栏 **`[F P S M H X | OI OS]`**，便于快速了解每个配置的情况：
* **F（Files）**：检测到文件覆盖层（`custom_files`）。
* **P（Packages）**：存在外部 `.ipk` / `.apk` 软件包。
* **S（Source）**：检测到软件包源码（`src_packages`）。
* **M（Manual Config）**：检测到生效的 Menuconfig 差异文件。
* **H（Hooks）**：检测到自动化脚本 `hooks.sh`。
* **X（Patches）**：检测到源码补丁（`custom_patches/<profile>`）。
* **OI / OS**：存在已构建的固件（Image Builder / Source Builder）。

---

### 🛡️ APK 扫描器（v4.70+）
内置扫描器会在 Image Builder 模式构建前自动验证和重命名 `.apk` 文件。

* **原因：** 文件名与内部版本不符时，Image Builder 会拒绝软件包（例如 `luci-i18n-podkop-ru` 问题）。扫描器使用选定的 Docker 或 Podman 运行时执行 `apk adbdump`，并可根据包元数据修正文件名。
* **noarch/all：** 通用架构的软件包（脚本、LuCI、配置）现在可用于任何设备。
* **自动启动：** 在 IB 模式下，如果 `custom_packages/` 中存在 `.apk` 文件，会在选定的 Compose 运行时启动前执行扫描。
* **手动启动：** 在主菜单选择 **`[S] APK Scanner`**，选择配置，执行扫描并查看报告。
* Image Builder 的 **[S] → [A]** 检查所有配置，不重命名文件。Source Builder 的 **[I] → [A]** 逐项确认导入 IPK/APK。两项操作结束后均按配置和软件包汇总。

👉 **[第 8 课：在 Image Builder 中嵌入 APK/IPK](docs/08-ib-apk-import-embed.zh.md)**：逐步操作说明、实际问题和常见问答。

---

## ⌨️ 命令行界面（CLI）

可以带参数运行构建器，**无需进入交互菜单**（Windows：`_Builder.bat`；Linux：`_Builder.sh`）。

### 界面语言
* **`--lang=RU`**、**`--lang=EN`**、**`--lang=FA`**、**`--lang=ZH`** 或 **`-l RU`**、**`-l EN`**、**`-l FA`**、**`-l ZH`** 可在两个启动器的命令行任意位置强制选择俄文、英文、波斯文或简体中文。未指定时根据系统语言自动选择。

### 受信任的配置和软件包
* `profiles/*.conf` 文件属于**受信任输入**：构建器读取配置及相关 shell 资源中的值。不要在未审阅的情况下运行第三方 `.conf`、`hooks.sh`、补丁或软件包。
* 通过 `CUSTOM_REPOS` / `CUSTOM_KEYS` 启用外部仓库及签名密钥，表示你明确选择信任这些来源。
* 目前 Image Builder 调用 make 时会关闭 APK 签名检查，以接受本地未签名的软件包；同一次构建中的网络 APK 也不做签名验证。APK 扫描器只验证元数据和文件名，不能证明软件包在密码学意义上的真实性。请只使用可信的仓库和软件包。

### 构建模式（Image Builder / Source Builder）
* **命令前缀：** `ib` 或 `image` 表示 Image Builder；`src` 或 `source` 表示 Source Builder。无前缀时默认使用 **Image Builder**。
* **用 IB 构建配置 1：** `_Builder.bat build 1` 或 `_Builder.bat ib build 1`
* **从源码构建配置 1：** `_Builder.bat src build 1`
* **构建全部：** 仅 Image Builder 支持 `_Builder.bat ib build-all`。Source Builder 会拒绝 `build-all`。

### 主要命令

| 命令 | 简写 | 参数 | 操作 |
|--------|--------|-----------|--------|
| `build` | `b` | 配置编号或名称 | 构建一个配置 |
| `build-all` | `a`、`all` | — | 构建所有 Image Builder 配置；Bash 并行执行，Windows 命令行顺序执行；两个菜单的 **A** 均询问并行数（默认 6 或 `ROUTERFW_JOBS`）；输入超过配置总数时会同时启动全部配置。工作进程退出后补上下一项，无独立窗口或提示；各配置的日志保存在 `firmware_output/.build_logs`。如果一个构建镜像准备失败，使用另一个镜像的配置仍会继续构建 |
| `edit` | `e` | [id] | 配置编辑器 |
| `menuconfig` | `k` | \<id\> | Menuconfig（仅 Source） |
| `import` | `i` | \<id\> | 导入 IPK/APK（仅 Source） |
| `wizard` | `w` | — | 配置创建向导 |
| `clean` | `c` | [type] [target] | 清理（SRC 类型 1–6 / IMG 类型 1–3）；禁用全局 prune 选项 9 |
| `state` | `s` | — | 带状态标记（F,P,S,M,H,X,OI,OS）的配置表 |
| `check` | — | `<id>` | 添加或更新 profiles/ID.conf 的校验和 |
| `check-all` | — | — | 添加或更新所有解包器文件的 checksum:MD5 |
| `check-clear` | — | `[<id>]` | 清除全部文件或单个配置的 checksum:MD5 |
| `help` | `-h`、`--help` | — | 显示帮助并退出 |

设置 `ROUTERFW_STATE_PROFILE=1` 可对 `state`/`s` 计时：标准错误会显示每个配置的 `arch`、`inputs`、`outputs` 耗时及扫描总耗时。默认不计时。

**位置参数：** `_Builder.bat 2` 表示构建配置 2（默认模式为 IB）。命令不区分大小写。

**示例：** `_Builder.bat --lang=EN build 1`、`_Builder.bat ib build-all`、`_Builder.bat clean 2 3`、`_Builder.bat --help`。不支持 `src build-all`。

详见[架构图：命令行章节](docs/ARCHITECTURE_diagram_zh.md#command-line-interface-windows)。

---

## 📖 文档与教程

项目配有完整的知识库，覆盖从入门到进阶的用法。

👉 **[打开完整简体中文文档](docs/index.zh.md)**

**文档包括：**
* **第 1–5 课：** 基础、配置、源码构建、补丁和高级自定义。
* **第 6 课：** 刷写 RAX3000M eMMC（手动 GPT、bootenv、覆盖层故障排除）。
* **第 7 课（FAQ）：** 故障排除和限制（zapret/nfqws、设备提示）。
* **第 8 课：** 在 Image Builder 中嵌入 APK/IPK（自动扫描器、noarch/all、文件名验证）。
* **第 9 课：** 文件权限和固件覆盖层。
* **[项目架构与流程图](docs/ARCHITECTURE_zh.md)**：覆盖整个构建器的流程。

特定设备的现成镜像请参考 4pda 讨论及[发布页面](https://github.com/iqubik/routerFW/releases)。

---

## ⚡ 关于项目

构建在隔离的 **Docker 或 Podman 容器**中运行。工作数据和缓存位于持久化命名卷中，删除项目目录不会清除这些卷。请使用按配置清理的 `[C] CLEAN` 向导删除项目数据；全局 prune 已禁用。

### 两种工作模式

#### 1. 🐇 Image Builder（快速）
* **速度：** 视配置和缓存状态而定，参见后文 RAX3000M 基准测试。
* **用途：** 添加软件包（`luci`、`vpn`），嵌入 Wi-Fi/PPPoE 配置。
* **特性：** **原子下载**（防止网络故障造成不完整文件）、智能缓存、集成第三方 `.ipk` / `.apk`（来自 `custom_packages`），以及构建前自动验证和重命名软件包的 **APK 扫描器**。

#### 2. 🐢 Source Builder（功能强大）
* **速度：** 视配置与 **CCache** 状态而定，参见后文 RAX3000M 基准测试。
* **用途：** 16 MB 改造、内核补丁及从源码编译程序。
* **特性：**
    * **Vermagic Hack：** 尝试将 vermagic 与官方仓库对齐，可能提高对匹配的 `kmod-*` 软件包的兼容性；不保证适用于每种内核、配置或 ABI。
    * **持久化：** 每个配置都有独立的目录和缓存。
    * **二进制导入源码构建：** 可在没有源码的情况下将现成的 `.ipk` / `.apk` 嵌入从源码编译的固件。
    * 支持任意 Git 分支和派生项目（ImmortalWrt、Padavan）。

### RAX3000M 配置基准测试（合计四次构建）

每行列出首次构建及重复构建耗时；启动器的顺序为 BAT → SH 或 SH → BAT。结果取决于配置、环境及缓存状态。

| 构建 | 首次 | 重复 |
| --- | ---: | ---: |
| IB: BAT → SH | 281 s | 50 s |
| SB: SH → BAT | 2563 s | 182 s |

---

### 📦 本地 Image Builder 与配置更新（v4.40+）

可以从**自己的** Image Builder 镜像构建固件，无需每次从互联网下载。

* **配置中的本地路径：** 可以将 `IMAGEBUILDER_URL` 从网址换成磁盘上的归档路径，例如源码模式刚完成的产物。构建器使用 `firmware_output` 中的镜像，无需下载。

**下载 ImageBuilder。** 如果官方源连续 35 秒低于 256 KiB/s，构建器会尝试备用源：OpenWrt 使用归档服务器，ImmortalWrt 使用 NJU、USTC 和 PKU 镜像。下载结果会使用 `IMAGEBUILDER_SHA256` 或官方发布的 `sha256sums` 校验。普通构建通过 `firmware_output/.ib-archive-cache` 复用已校验的归档；指定验收运行 ID 时不使用此共享缓存。在配置中设置 `IMAGEBUILDER_MIN_KIB_S=0` 可禁用因速度不足而切换来源。每个源的默认超时为 1800 秒，可用 `IMAGEBUILDER_DOWNLOAD_MAX_SECONDS` 修改。使用自定义 HTTPS 镜像时，请设置 `IMAGEBUILDER_MIRROR_URL` 并固定 SHA-256。 ImmortalWrt 的校验和取自官方发布源，而不是镜像。对于内容会变化的快照，每次都会刷新校验和列表。
* **提示更新配置：** Source Builder 成功后，程序会在输出目录中查找新的 Image Builder 文件（`.tar.zst`），并询问是否将路径写入 `.conf`。接受后，下次默认使用该本地镜像。

> **💡 工作流程：** 从源码构建固件 → 在输出目录得到自己的 Image Builder → 下次运行时程序提示加入配置 → 随后快速构建使用本地镜像。

---

## 🧹 维护模式（清理）

**[C] CLEAN** 打开分项清理向导：

| 选项 | 说明 | 使用场景 |
| :--- | :--- | :--- |
| **软清理** | 执行 `make clean`。 | 遇到软件包链接错误。 |
| **硬重置** | 删除 `src-workdir`，保留 `dl`。 | 工具链或 Git 工作树损坏。 |
| **清理下载缓存** | 删除选定配置的 `src-dl-cache` 卷。 | 释放磁盘空间。 |
| **清理 CCache** | 重置编译器缓存。 | 更换架构或 GCC 版本。 |
| **清理 tmp（包索引）** | 清空包索引缓存。 | 处理软件包版本卡住的情况。 |
| **完全重置** | 删除所选配置在当前模式下的构建卷和输出，保留 `.conf` 文件。 | 先备份需要的镜像和 `manual_config`。 |

---

### 🧙 配置向导

长列表按终端大小分页。用 `N` 和 `P` 翻页，条目编号保持不变。`?编号` 可查看设备的精确 ID。

不记得路由器的架构，或担心写错语法？请使用菜单中的 **[W] Profile Wizard**。

* **分步选择：** 从列表中选择发行版、平台和路由器型号。
* **智能设置：** 直接按 **Enter** 选择标准值（LuCI、系统名称）。
* **验证：** 向导会自动处理名称中的空格，避免意外覆盖文件。
* **可直接使用：** 输出整洁的 `.conf`，附带有用的注释和优化示例。

<img width="1483" height="348" alt="界面截图" src="https://github.com/user-attachments/assets/5cf2537a-7886-4bed-bce8-43b0b2787926" />

---

## 📂 目录结构

* `docs/`：知识库的离线副本。
* `profiles/`：通用 `.conf` 配置。
* `custom_files/<id>/`：文件覆盖层。该目录顶层的 `hooks.sh` 是 Source Builder 脚本，不用于安装到路由器上。
* `custom_packages/profile_name/`：`.ipk/apk` 软件包目录；**ImageBuilder** 可直接集成并自动扫描，**SourceBuilder** 可从此处导入。
* `src_packages/profile_name/`：源码目录；存放 GitHub 上的第三方源码包，也是导入器处理 `.ipk` / `.apk` 后的**输出目录**。
* `firmware_output/`：固件产物和构建日志。
* `system/`：构建器引擎、Dockerfile、Docker/Podman Compose 文件、脚本、本地化与版本元数据。

---

## ⚙️ 源码补丁系统（v4.3+）

此功能支持在编译前直接修改 OpenWrt 源码，采用**镜像覆盖层**机制。放入 `custom_patches/<PROFILE_ID>/` 的文件会按相同路径替换原文件，既适合替换 `Makefiles`，也适合**原生应用** `.patch` 文件。只要放入正确目录，构建系统便会自动发现内核或软件包补丁，大多数情况下**不再需要 `hooks.sh`**。

> **删除了补丁？** 重新构建同一配置。复用工作树时，构建器会检查此前添加文件的 SHA-256，清理未被修改的残留文件，遇到冲突则停止。`auto` 模式下，补丁或钩子变化会重新准备工作树。不要预先重置卷，请先查看日志并备份自己的修改。

系统**自动将 Windows 行尾（CRLF）转为 Unix 行尾（LF）**，因此可以使用任意文本编辑器，无需担心行尾破坏构建。

👉 参见[源码补丁进阶指南](docs/05-patch-sys.zh.md)。

---

## ⚙️ 通用配置（.conf）

无需为每种构建模式分别配置，整个流程共用**一个配置文件**：

* **共用软件包列表：** 两种模式的所有软件包（VPN、AdGuard、LuCI）均可在一行中管理。
* **灵活管理：** 路由器型号、构建 CPU 核数、分区大小都集中设置。
* **易于组织：** 一个文件对应一台设备，便于修改及分享。

👉 想了解配置结构并逐步写出理想配方，请读 **[第 2 课：路由器设置的数字孪生](docs/02-digital-twin.zh.md)**。

---

## 🎛️ 资源管理（Source Builder 的 SRC_CORES）

配置文件（`.conf`）中的 CPU 负载选项：

* **`SRC_CORES="safe"`**：使用全部核心减一（$N-1$），保持系统响应。
* **不设置（默认）**：使用全部可用核心（$N$），速度最快。
* **`SRC_CORES="4"`**：固定构建线程数。
* **`SRC_CORES="debug"`**：强制单线程编译并开启详细输出（`make -j1 V=s`），适合排查问题。

```bash
# Example: leave one core free
SRC_CORES="safe"
```

---

## 🪝 智能 Hooks 与 Vermagic Hack

项目包含 `scripts/hooks.sh` 模板。要为某个配置启用它，请复制到 `custom_files/your_profile/hooks.sh`。Source Builder 在 `make defconfig` 前运行它，脚本可以修改源码树。

> **执行顺序：** Source Builder 先把受管理的 `custom_files` 覆盖层复制到 `files/`（**不使用 `--delete`**），再运行 hooks 并跟踪新建文件。运行 hooks 后不会再进行破坏性同步。镜像和引导程序由上游 OpenWrt 决定，而不是 routerFW 的设备列表。

1. **首次启动时自动启用 Wi-Fi：** 模板可以创建 `uci-defaults` 脚本，在首次启动时启用检测到的无线电；请确认它适合你的设备和最终覆盖层。
2. **安全地对 Git 工作树应用补丁：** 在构建前修改源码。支持修改 DTS 和 Makefile（例如 16 MB 改造），自动备份保护选定的修改。
3. **Vermagic Hack（仓库兼容性）：**
    * **问题：** 自己用 SourceBuilder 编译的内核，其“指纹”（vermagic）通常与官方版本不同，导致无法安装官方仓库的 `kmod-*`（驱动）软件包。
    * **处理：** 脚本尝试获取所选 OpenWrt 版本的官方 manifest，把匹配的哈希用于构建逻辑。
    * **结果：** 可能提高对相应官方内核模块的兼容性，但对不同内核、配置和 ABI 不作保证。

### 🛡️ 可靠性架构（v4.09+）

从 4.09 起，构建器架构经大幅调整，重点改善可预测性和稳定性。

* **Vermagic 检查:** 添加或移除配置中的 `hooks.sh` 或显式 `include/kernel-defaults.mk` 补丁，即可启用或停用 Vermagic 修改。Source Builder 使用当前检出的源码和提供的补丁，不会用旧的 `.bak` 覆盖源码。在 `off` 模式下，生效文件改变时仅清理内核构建产物并保留 CCache；停用钩子时归档可识别的状态文件。

在 `auto` 模式下，添加、更改或移除钩子或补丁时会重新准备工作树，并保留 `dl` 和 CCache。对于不使用 `hooks.sh` 的受限声明式用法，将精确源码版本的**完整文件**放入 `custom_patches/<profile>/include/kernel-defaults.mk`，仅将写入 `.vermagic` 的那一行中的 `$(MKHASH) md5` 替换为 `echo <32位vermagic>`。随后经正常的目标配置及存档检查，可复用兼容的官方 GCC。此规则不适用于主机工具或 LLVM。其他补丁和任意 `hooks.sh` 在 `auto` 模式下仍可使用，但会回退到从源码构建工具；`required` 不会回退。 旧工作树中未识别的文件保存在恢复档案中，日志会显示其路径；正常的增量构建不会为清理而扫描旧产物，但仍会按常规验证预构建工具。

* **WSL/Linux 容器存储：** 持久卷和 WSL/Docker/Podman 虚拟磁盘需要正常的底层存储及足够空间。遇到 `EROFS`、`EIO` 或磁盘写满时，重试 `make` 无法修复；应先检查运行时、卷、文件系统及宿主磁盘。

---

## 🎛️ 交互式配置（Menuconfig）

从 3.3 起，可以通过标准 OpenWrt 图形菜单（`make menuconfig`）精细配置内核及软件包。此功能仅限 **Source Builder** 模式。

### 使用方法

1. **启动菜单：** 在主菜单选择 `[K] MENUCONFIG`。
2. **配置：** 首次运行完成准备后，会打开经典的蓝色 Linux Kernel Configuration 界面。选择需要的内核模块、驱动或包。
3. **保存：** 选择 `<Save>`（保留文件名 `.config`），再选择 `<Exit>`。
4. **结果：** 脚本会获取配置，并将其作为**主配置文件**保存到以下路径：
    `firmware_output/sourcebuilder/<profile_name>/manual_config`

<img width="1154" height="548" alt="{055C8650-7708-43DD-A94A-ABD3DE48A368}" src="https://github.com/user-attachments/assets/d09999ad-cf46-4ab4-bc3c-01a190d860a1" />

### ⚠️ 配置优先级（Manual Config）

构建系统会自动选择配置策略：

* **自动模式（默认）：** 如果固件输出目录中没有 `manual_config`，构建器根据配置变量（`SRC_PACKAGES`、`SRC_EXTRA_CONFIG`、`COMMON_LIST`）现场生成 `.config`。
* **手动模式（优先）：** `manual_config` 取代配置文件中的软件包列表和内核选项。构建器对工作副本 `.config` 应用自身设置，运行 `make defconfig`，并按需调整预编译工具的设置。常规构建不会修改 `manual_config` 本身。

> **怎样恢复自动构建？** 删除或重命名 `firmware_output` 中的 `manual_config` 即可。

## 🎛️ 交互式调整和同步（v4.03）
**Source Builder** 模式（`[K] MENUCONFIG`）实现了**完整的同步流程**：
1. **修改：** 在标准 OpenWrt 图形界面中更改设置。
2. **同步：** 退出时，脚本会询问是否将更改**直接写入配置文件（`.conf`）**。
3. **规范语法：** 参数以多行格式存入 `SRC_EXTRA_CONFIG`，支持 `# ... is not set` 注释并避免解析错误。
4. **历史：** 原始差异会以时间戳归档为 `applied_config_*.bak`。

---

### Source Builder 的预构建组件

仓库的 22 个配置使用 `SRC_PREBUILT=auto`；两个向导仍生成 `SRC_PREBUILT=off`。如需在单次构建中跳过预构建组件查找，请设置 `ROUTERFW_SRC_PREBUILT=off`。参见[第 4 课](docs/04-adv-source-build.zh.md#-prebuilt-source-builder-components-src_prebuilt)。

### ⚡ Source Builder 快速上手（冷启动）

如果使用自带一套驱动的特定仓库（例如 MT798x），请采用 **manual_config** 策略：

1. **初始化：** 配置 `SRC_REPO`，运行 **[K] Menuconfig**，让系统创建目录结构。
2. **替换：** 从源码作者处取得精简的 `defconfig`（约 15 KB），改名为 `manual_config`，放入配置的输出目录。
3. **部署：** 再运行 **[K] Menuconfig**，系统会解析依赖，将文件扩展为完整的 `.config`（约 400 KB）。

👉 深入配置及自定义内核的详细说明：**[第 4 课](docs/04-adv-source-build.zh.md)**。

---

### ⚙️ 自动导入 `.ipk` / `.apk`（二进制转源码构建）

这是 `Source Builder` v3.8+ 的**关键功能**之一，解决如何在**没有源码**的情况下将现成的 `.ipk` / `.apk` 软件包嵌入固件。

**问题：**
在 `Source` 构建中加入软件包，通常要编写复杂的 `Makefile`。如果手头只有二进制 `.ipk` / `.apk`（例如闭源驱动或旧程序），就得手工解包、指定路径、修正权限，还得防止构建系统破坏文件。

**构建器的解决方案：全自动**
无需手工处理，直接使用内置导入器：

1. **放置 `.ipk` / `.apk`：** 将其放入 `custom_packages/your_profile_name/`。
2. 在 Source Builder 中选择 **[I]**，再选择某个配置或 **[A]**。检查软件包列表后确认导入。
3. **完成！**

脚本自动完成以下工作：
* **生成 Makefile 包装：** 无需手写。
* **保留符号链接和权限：** 在 Linux 容器中解包，避免文件系统兼容问题。
* **保护二进制文件：** 禁用 `strip` 和 `patchelf`，以免构建系统修改文件。
* **检查架构：** 尝试在 `aarch64` 构建中导入 `mips` 软件包时会告警。
* **集成到 Menuconfig：** 导入后，可在 `menuconfig` 的 `Custom-Packages` 分类中找到此包，并选择将其加入固件。

这个功能将复杂的闭源软件集成工作变成三个简单步骤。

---

## 🛠 常见问题、技巧与故障排除

### ❓ ImageBuilder 与 SourceBuilder 应该选哪个？
> **按目标选择：**
> * **ImageBuilder：**（1–3 分钟）适合添加 LuCI、VPN、设置 Wi-Fi 或调整软件包集合。
> * **SourceBuilder：**（20–60 分钟或以上）适合深度改造，例如为 4 MB 闪存生成压缩固件、改内核设置、集成特定驱动，或使用非标准分区大小（如 16 MB 改造）。

### ❓ 并行构建多个配置安全吗？
> BAT 和 SH 的 **A** 菜单会询问 IB 并发数，按 Enter 使用 `ROUTERFW_JOBS` 或默认值 6，输入 `0` 返回。数字超过配置数量时会同时启动全部配置，请注意内存和磁盘空间。命令行 `ib build-all` 在 Windows 上顺序执行，在 Bash 中并行执行。
> 队列先分别准备所需的构建镜像（modern/legacy），每种一次。一种镜像准备失败不影响另一种。已验证的 ImageBuilder 归档可从共享缓存复用。准备日志、每个配置的日志及 `profiles.tsv` 均位于 `firmware_output/.build_logs/`。

### ❓ 网络出错（wget error 4）怎么办？
> **智能重试**机制帮助应对不稳定的连接：
> * ImageBuilder 归档下载有时间和速度限制。通用 `wgetrc` 设为五次尝试，专用归档下载器有自己的限制。
> * Image Builder 最多执行两次 `make image`。Source Builder 会详细输出并重试 `make download`；并行编译失败后会尝试一次 `make -j1 V=s`。不会自动把完整构建重启三次。

---

### 🔍 快速排查

* **遇到 `Package not found`？**
    * 确认所需 `.ipk` / `.apk` 在 `custom_packages` 中，并检查 `.conf` 中包名的拼写。
* **如何检查 Vermagic Hack 是否生效？**
    * 使用标准 `hooks.sh` 时，请在 Source Builder 日志中核对官方哈希和 `Makefile` 修改成功的消息。安装软件包不能证明补丁已应用，也不能证明模块与内核兼容。
* **依赖冲突（例如 dnsmasq）？**
    * 安装扩展版（full/crypto）时请先移除基础版。
    * **配置示例：** `-dnsmasq dnsmasq-full`。
* **遇到 `The system cannot find the drive specified`？**
    * 通常是项目路径包含空格或特殊字符。建议将项目放在靠近盘符根目录的位置，例如 `C:\OpenWrt_Build\`。

---

## 🔧 实用脚本（`/scripts`）

* `hooks.sh`：补丁和 Vermagic 模板。
* `diag.sh`：生成供 AI 辅助排查路由器故障的报告。
* `upgrade.sh`：批量升级路由器上的软件包。
* `packager.sh`：生成仅包括用户安装软件包的精简列表。
* `show_pkgs.sh`：教程中介绍的另一种获取软件包列表的方法。
* Windows 仓库测试和本地工具使用 `tools/runtime/python313` 中的独立 Python 3.13；WSL/Linux 使用原生 Python。运行时均使用 `-B`，避免生成 `__pycache__`。
* `scripts/etc/uci-defaults/99-permissions.sh`：修复选定的文件权限（Dropbear/SSH）。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-tree-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-tree.svg">
  <img alt="按日期显示的发布带状图" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-tree.svg">
</picture>

Git 活跃度图：

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/github-contribution-grid-snake-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/github-contribution-grid-snake.svg">
  <img alt="GitHub 贡献网格贪吃蛇动画" src="https://raw.githubusercontent.com/iqubik/routerFW/output/github-contribution-grid-snake.svg">
</picture>

发布可视化（CHANGELOG）：时间线、热图、活动河流图、脉冲条形图及统计信息：

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-river-v3-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-river-v3.svg">
  <img alt="变更量随时间变化" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-river-v3.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-bars-v3-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-bars-v3.svg">
  <img alt="发布规模（变更条目数）" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-bars-v3.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-stats-v3-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-stats-v3.svg">
  <img alt="发布统计及迷你趋势图" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-stats-v3.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-heatmap-v3-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/release-heatmap-v3.svg">
  <img alt="按周统计的发布活动热图" src="https://raw.githubusercontent.com/iqubik/routerFW/output/release-heatmap-v3.svg">
</picture>

---

[项目审计](docs/audit.zh.md)
# checksum:MD5=40041a0b4d3b7c0ff8aa368e79b46df0