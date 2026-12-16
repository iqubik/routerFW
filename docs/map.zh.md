<p align="center">
  <a href="map.md">🇷🇺 Русский</a> | <a href="map.en.md">🇺🇸 English</a> | <a href="map.fa.md">فارسی</a> | <b>简体中文</b>
</p>

---

# routerFW 项目发展地图

依据 CHANGELOG.md（发布标签）和源码树整理。地图更新日期：2026-11-11。快照版本：4.71。

![增长与发展：阶段及版本分支](https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-growth-dark.svg)

*可视化：各阶段由显示关键功能与日期的版本单元组成。由 `system/architecture-tetris.ps1` 生成。*

---

## 1. 时间线（按主要版本）

| 阶段 | 版本 | 时间 | 阶段概述 |
|---|---|---|---|
| **I** | 1.0 | 2025-12-25 | 首个完整的构建器（Image Builder） |
| **II** | 2.0 – 2.51 | 2025-12-27 – 29 | Source Builder、通用配置、hooks、Vermagic、解包器 |
| **III** | 3.2 – 3.9 | 2026-01-02 – 09 | 统一 _Builder、向导、IPK/APK 流程、RU/EN、独立 system/ |
| **IV** | 4.0 – 4.43 | 2026-01-11 – 02-18 | Linux（Bash）、本地化、补丁、本地 IB、变量迁移、统一词典 |
| **V** | 4.50 – 4.71 | 2026-03 – 11-09 | APK 扫描器、Docker/Podman 运行时、CI/CD、Image Builder 批量构建、打包和解包加固、Windows CALL 回归修复 |

---

## 2. 开发阶段

### 第一阶段：奠基（1.0）
- 用 Image Builder 快速自定义现成的 OpenWrt 镜像。
- 单一构建模式，单一平台脚本。

### 第二阶段：通用组合（2.0 – 2.51）
- **2.0：** Source Builder（旧版 18.04 / 现代版 22.04）、持久缓存、IB 与 Source 共用的 `.conf`、GitHub 镜像源及独立的输出目录。
- **2.1：** `SRC_EXTRA_CONFIG`、支持 ImmortalWrt 等派生版本、将资源移入 `_unpacker.bat`。
- **2.4：** 用 `SRC_EXTRA_CONFIG` 精调、RAX3000M 的 ImmortalWrt 配置、模块化解包器、Packer v1.5。
- **2.5：** 智能 Hooks（`hooks.sh`）、Vermagic Hack、智能清理缓存。
- **2.51：** 打包器及解包器支持 UTF-8，修复 IB 的 hooks，重构 docker-compose。

### 第三阶段：平台与易用性（3.2 – 3.9）
- **3.2：** 统一的 `_Builder.bat`（IMAGE/SOURCE 共用菜单）、并行构建 `[A]`、取消嵌套 CMD 括号；加入配置向导、清理菜单 `[C]`、原子下载 SDK、wget/opkg 重试；Source 模式支持 CCache 和自恢复；hooks.sh Vermagic v1.3.1、ImmortalWrt。
- **3.3：** Menuconfig `[K]`、手动配置 `manual_config`、智能初始化；切换 subtarget 时收集产物；Docker 中处理 CRLF 和权限。
- **3.4：** mt79/RAX3000M eMMC 构建（中国版 Wi‑Fi）、`SRC_CORES` 核数控制、修复配置向导 BOM。
- **3.5：** 数据保护：支持 `personal.flag`，重置时排除 profiles、scripts、firmware_output；向导自动导入 DEFAULT_PACKAGES。
- **3.51：** 配置向导 v2：ImmortalWrt、镜像源（KyaruCloud）、Z/Q 导航、状态机。
- **3.54：** 向导 v2.2：智能输入、自动命名、防止覆盖。
- **3.6：** 重构：系统代码集中于 `system/`；新增 docs/（索引和第 1–4 课）；重写 README。
- **3.8：** IPK/APK 流程：二进制软件包包装、每个配置独立的沙箱、架构检查、Windows 二进制完整性及配置目录监测。
- **3.9：** RU/EN 加权语言检测；本地化 _Builder.bat 和向导；英文 Wi-Fi 补丁；Linux Alpha。

### 第四阶段：跨平台与成熟（4.0 – 4.43）
- **4.0：** Bash 移植：`_Builder.sh`、`_packer.sh`、`_unpacker.sh`；路线图 1–6（包括双语版本）。
- **4.02：** 同步 BAT/SH；将 Menuconfig 设置写入 `.conf`；M（手动配置）指示器；英文解包器；为配置备份加上时间戳。
- **4.04_hotfix：** H/M 指示器，搜索任意产物；修复下载“无限”等待；向导自动处理 SRC_EXTRA_CONFIG；无 BOM 的 UTF-8；NanoPi R3S。
- **4.09：** `ib_builder.sh` / `src_builder.sh` 编排器；配置模板；docs/audit.md、LICENSE.en；wget/git 重试；修复 credsStore、CRLF；依据产物判断成功。
- **4.1：** 自恢复、改善配置解析；hooks.sh 智能清理、自动 Wi-Fi；提高 WSL 稳定性。
- **4.11：** Ubuntu 24.04/WSL2 的 GCC（seccomp）热修复；旧版 18.04 改用 old-releases；处理 git dubious ownership；调整向导中的 SRC_EXTRA_CONFIG 格式。
- **4.12：** 重做 Menuconfig 保存（BAT/SH）；配置包含完整 SRC_EXTRA_CONFIG；移除 seccomp；旧版 Dockerfile 改用官方仓库；更新打包配置。
- **4.20：** 修复 Docker 卷占用（删除前停止容器）；BAT/SH 对等；调整产物所有权和 WSL 绝对路径；彩色输出、[A] 显示耗时、[E] 前显示摘要；处理带连字符的设备名；import_ipk libopenssl1.1→libopenssl；Ctrl+C。
- **4.22：** RAX3000M eMMC 使用单一 target cmcc_rax3000m-emmc-mtk；CONFIG_VERSIONOPT、元数据；磁盘和调制解调器软件包；Vermagic Hack 2.0、哈希镜像源；“留在容器内”。
- **4.3：** `custom_patches/<profile>` 补丁系统（镜像覆盖层）、X 指示器；05-patch-sys 双语文档。
- **4.31：** CHANGELOG 没有发布说明。
- **4.32：** 在 .sh 中支持 custom_patches 和 HOST_PATCHES_DIR；留在容器内、清理包索引、智能设备检测；Image Builder 支持 .zst/.xz，修复 URL 和查询参数；CUSTOM_REPOS；hooks.sh 支持 libxcrypt/GCC 13+；Git LFS；更新 rax3000m_emmc。
- **4.40：** 配置支持本地 Image Builder（归档路径）；源码构建后提供自动更新配置；快速重开 Menuconfig；修正 create_profile 的仓库 URL（ARCH）；列出构建产物；修复解包、仓库和补丁。
- **4.41：** PKGS→IMAGE_PKGS、EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME；_Builder.bat 自动迁移配置；ib_builder.sh 向后兼容；更新模板和文档。
- **4.42：** _Builder.sh 增加 migrate_profile_vars()；菜单不区分大小写；退出时 Enter 表示确认；避免 Docker 凭据错误（复制不含 credsStore 的配置）；_Builder.sh 全面本地化（L_*，40 多个键）；create_profile.sh 改用 IMAGE_*、fantastic-packages/$ARCH；create_profile.ps1 使用 UTF-8 BOM；.dockerignore（firmware_output 等）、.gitattributes；.sh 使用 docker compose up；hooks 和向导集成 ImmortalWrt 镜像源；配置使用 tr -d '\r'。
- **4.43：** 统一 ru.env/en.env 词典及 {C_*} 占位符；BAT/SH 加载器；file-header.mdc 约定；hooks.sh v1.7：vermagic 镜像链，openwrt-24.10-6.6 分支只提供 kmods；create_profile 为 ImmortalWrt 提供四种 IB 下载源。

### 第五阶段：运行时可移植性与 CI/CD（4.50 – 4.71）
- **4.50+：** Image Builder 支持 APK 软件包和 APK 扫描器；准备新版 OpenWrt/ImmortalWrt 分支配置。
- **4.70：** 从 `system/version.env` 读取版本；菜单显示当前模式和所选 Docker 或 Podman 引擎。
- **4.70：** `--runtime=auto|docker|podman`、`-r` 和 `ROUTERFW_RUNTIME`；WSL 回退到 `docker.exe` / `podman.exe`；封装 `docker compose`、`docker-compose`、`podman compose`、`podman-compose` 和 `.exe` 桥接。
- **4.70：** Podman Compose 覆盖、SELinux 绑定后缀 `:z/:ro,z`、SourceBuilder keep-id、Windows CLI 从 Bash 传递 env-file。
- **4.70：** 启动时选择性解包，不再每次执行冗长的恢复检查；`ROUTERFW_REPAIR=1` 强制修复。
- **4.70：** Bash Image Builder 的 `build-all` 默认 `ROUTERFW_JOBS=6`，日志在 `firmware_output/.build_logs/`。Source Builder 不支持 `build-all`。
- **4.70：** `_packer.bat` 和 `_packer.sh` 更新到 `2.7MT`：严格验证 Base64/MD5、保证确定性和正确报告失败；Windows 使用 PowerShell worker。
- **4.70：** CI/CD 新增 Linux/Windows 测试器、打包和解包检查、全局 prune 防护。4.70 的工作流还包含 Docker/Podman 冒烟作业；不要假定它们始终存在，请查看当前工作流。
- **4.71（2026-11-09）：** 修复 Windows 中 Menuconfig 和配置编辑器启动 shell 时的 `CALL` 参数转义。为四条内嵌 shell 命令新增 Docker/Podman × Compose 插件/独立程序 16 种组合的回归覆盖；Windows 测试器 53 通过、0 失败。发布检查未执行真实固件构建。

---

## 3. 主要主题

| 主题 | 版本 | 概述 |
|---|---|---|
| **两种构建模式** | 2.0 → | Image Builder + Source Builder，共用 .conf |
| **缓存与速度** | 2.0, 3.2, 4.09 | 持久缓存、CCache、自恢复、wget/git 重试 |
| **Vermagic** | 2.5, 3.2, 4.22, 4.32, 4.43 | 替换内核哈希、镜像源、6.6 分支 |
| **Hooks 与补丁** | 2.5, 3.2, 4.3, 4.32 | hooks.sh、custom_patches、dos2unix |
| **配置与向导** | 2.0, 3.2, 3.5–3.54, 4.02–4.43 | create_profile、SRC_EXTRA_CONFIG、ImmortalWrt、IMAGE_* 迁移 |
| **IPK 与软件包** | 3.8, 3.9, 4.20 | 包装 .ipk/.apk、配置级沙箱、libopenssl |
| **统一启动器** | 3.2, 4.0 | _Builder.bat → _Builder.sh、M/E/A/C/K 菜单 |
| **本地化** | 3.9, 4.42, 4.43 | RU/EN、L_* 词典、ru.env/en.env、{C_*} |
| **运行时和系统** | 2.0–4.71 | Docker/Podman、WSL `.exe` 桥接、持久卷、SELinux 挂载后缀、IB Ubuntu 24/20、SB Ubuntu 24/18、seccomp、credsStore |
| **仓库结构** | 3.6, 4.09, 4.41, 4.42 | system/、docs/、.dockerignore、.gitattributes、变量迁移 |
| **CI/CD 与质量** | 4.70–4.71 | Linux/Windows 测试、ShellCheck、版本/本地化/BOM 检查、打包确定性、解包冒烟、Batch CALL 回归覆盖 |
| **分发** | 2.1–4.71 | `_packer` / `_unpacker`、严格检查校验和/Base64、`2.7MT`、个人安装与修复 |

---

## 4. 版本一览

| 标签 | 发布日期 | 重点 |
|---|---|---|
| 1.0 | 2025-12-25 | 首个构建器 |
| 2.0 | 2025-12-27 | Source Builder、通用配置 |
| 2.1 | 2025-12-28 | SRC_EXTRA_CONFIG、_unpacker |
| 2.4 | 2025-12-29 | 模块化解包器、ImmortalWrt 配置 |
| 2.5 | 2025-12-29 | hooks.sh、Vermagic Hack |
| 2.51 | 2025-12-29 | UTF-8、打包器和解包器修复 |
| 3.2 | 2026-01-02 | 统一 _Builder.bat、CCache、自恢复 |
| 3.3 | 2026-01-03 | Menuconfig [K]、manual_config |
| 3.4 | 2026-01-05 | RAX3000M eMMC mt79、SRC_CORES |
| 3.5 | 2026-01-05 | personal.flag、DEFAULT_PACKAGES |
| 3.51 | 2026-01-05 | 向导 v2、ImmortalWrt、镜像源 |
| 3.54 | 2026-01-05 | 向导 v2.2、自动命名 |
| 3.6 | 2026-01-07 | system/、docs/ |
| 3.8 | 2026-01-08 | IPK/APK 流程、沙箱 |
| 3.9 | 2026-01-09 | RU/EN、Linux Alpha |
| 4.0 | 2026-01-11 | _Builder.sh、跨平台 |
| 4.02 | 2026-01-12 | Menuconfig → .conf、M 指示器 |
| 4.04_hotfix | 2026-01-13 | SDK 下载、自动 SRC_EXTRA_CONFIG |
| 4.09 | 2026-01-14 | ib_builder.sh、src_builder.sh |
| 4.1 | 2026-01-16 | 自恢复、配置解析 |
| 4.11 | 2026-01-17 | Ubuntu 24.04、旧版 old-releases |
| 4.12 | 2026-01-19 | 保存 Menuconfig、安全改进 |
| 4.20 | 2026-01-20 | Docker 卷、BAT/SH 对等、WSL |
| 4.22 | 2026-02-05 | RAX3000M eMMC、Vermagic 2.0 |
| 4.3 | 2026-02-06 | custom_patches、X 指示器 |
| 4.31 | — | 无发布说明 |
| 4.32 | 2026-02-11 | .zst/.xz、GCC 13+、镜像源 |
| 4.40 | 2026-02-18 | 本地 IB、配置自动更新 |
| 4.41 | 2026-02-18 | IMAGE_PKGS / IMAGE_EXTRA_NAME、迁移 |
| 4.42 | 2026-02-18 | .sh 迁移、本地化及 docker up |
| 4.43 | 2026-02-18 | ru.env/en.env、file-header、vermagic 镜像源 |
| 4.70 | 2026-07-14 | Docker/Podman、CI/CD、packer 2.7MT、配置和批量构建 |
| 4.71 | 2026-11-09 | Windows CALL/Menuconfig 修复、53 项 Batch 测试、16 种运行时/Compose 参数组合 |

---

## 5. 4.71 版本快照

- **平台：** Windows（.bat、PowerShell）和 Linux（.sh）。
- **模式：** Image Builder（快速构建）和 Source Builder（完整编译）。
- **运行时：** Docker 或 Podman；支持 `auto`、显式 `--runtime` / `-r`，WSL 回退到 `.exe`。
- **当时的语言：** 俄文和英文（词典 `system/lang/ru.env`、`en.env`）。当前支持的语言请查看[简体中文 README](../README.zh.md)。
- **配置：** 通用 `.conf`（IMAGE_*、SRC_*、共用字段）；启动时迁移 PKGS/EXTRA_IMAGE_NAME。
- **自定义：** custom_files、custom_packages、src_packages、custom_patches、hooks.sh。
- **派生版本：** OpenWrt、ImmortalWrt（包括 mt798x 6.6 分支）、多个 IB 和 vermagic 镜像源。
- **质量：** 4.71 快照运行 Linux/Windows 测试器以及 Bash 语法、ShellCheck、本地化、版本、BOM 和打包检查。[当前 CI](https://github.com/iqubik/routerFW/blob/main/.github/workflows/tests.yml) 分别运行 Windows 原生和 Python、Linux、Docker 和 Podman 冒烟检查，不构建真实固件。

随着新标签、发布说明和 CHANGELOG 条目出现，项目地图可能更新。

## 4.80（开发中）

上文记录的是 4.71 发布时的情况。开发版请参阅[安装与迁移配置](01-introduction.zh.md)及 [Source Builder 设置](04-adv-source-build.zh.md)。

### Source Builder 共享源码缓存

BAT 和 SH 的 `src build` 使用 `firmware_output/.sb-download-cache/source-v1`。每个 `.tar.gz` 以远程仓库地址和准确的提交为键；分支和标签先向上游核实。Git 在容器中运行，无需在主机上安装。各配置共享缓存，但不共享工作目录、feeds、设置或补丁。Menuconfig 和验收运行不使用此缓存。清理单个配置不会删除缓存；如需释放空间，请停止构建后删除 `source-v1`。
# checksum:MD5=497481b41dd52a98532bfc5d0b1e7dab