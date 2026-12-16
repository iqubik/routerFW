# file: docs/ARCHITECTURE_zh.md
<p align="center">
  <a href="ARCHITECTURE_ru.md">🇷🇺 Русский</a> | <a href="ARCHITECTURE_en.md">🇺🇸 English</a> | <a href="ARCHITECTURE_fa.md">فارسی</a> | <b>简体中文</b>
</p>

---

# routerFW：架构与流程

> 版本：4.80。原文最近更新时间：2026-12。

---

## 1. 顶层入口

```
用户
 ├── Windows → _Builder.bat   （PowerShell/Batch，交互菜单或 CLI）
 └── Linux   → _Builder.sh    （Bash，交互菜单与并行构建，或 CLI）
```

两个入口的**功能对等**：菜单和逻辑相同，脚本语法不同。两者都接受 **CLI 参数**，供脚本及 CI 以非交互方式运行。

**CLI 命令不区分大小写。** 可选首参指定构建模式：`ib` / `image` → Image Builder，`src` / `source` → Source Builder，随后是命令及参数：

| 命令（别名） | 参数 | 说明 |
|-------------------|-----------|-------------|
| `build`、`b` | `<id>` | 构建指定配置，id 为编号或名称。 |
| `build-all`、`a`、`all` | — | 仅 Image Builder；Bash 并行（`ROUTERFW_JOBS`，默认 6），Windows 命令行顺序执行，菜单 A 询问并行数（默认 6）；Source Builder 拒绝此命令。 |
| `edit`、`e` | `[id]` | 在 $EDITOR 中编辑配置；不传 id 时交互选择。 |
| `menuconfig`、`k` | `<id>` | 运行 menuconfig（仅 Source Builder）。 |
| `import`、`i` | `<id>` | 向配置目录导入 .ipk/.apk（仅 Source Builder，自 v4.50 支持 APK）。 |
| `wizard`、`w` | — | 新配置创建向导。 |
| `clean`、`c` | `[type] [id\|A]` | 清理：Source 类型 1–6，Image 类型 1–3；id 指配置，A 表示全部。 |
| `state`、`s` | — | 显示配置状态标记（F/P/S/M/H/X/OI/OS：文件、包、产物）。 |
| `check` | `<id>` | 添加或更新 profiles/ID.conf 的校验和。 |
| `check-all` | — | 添加或更新所有解包器文件的 checksum:MD5。 |
| `check-clear` | `[<id>]` | 清除全部文件或指定配置的 checksum:MD5。 |
| `help`、`-h`、`--help` | — | 显示 CLI 用法。 |
| *（位置参数）* | `<id>` | 只传一个数字时，构建该编号的配置。 |

SH 的 ImageBuilder 批量构建不读取交互输入。APK 预检只读、不重命名文件，验证失败只停止对应配置。`ROUTERFW_IB_TIMEOUT_SECONDS` 设置每项构建的时限，默认 2700 秒。完成后仅清理本 Compose 项目的容器和网络，保留卷。Docker 引擎的标识记录在 `[ROUTERFW_RUNTIME]` 中。

**选择容器运行时：** `--runtime=auto|docker|podman`、简写 `-r auto|docker|podman`，或环境变量 `ROUTERFW_RUNTIME`。在 `auto` 模式下，如果 Docker 和 Podman 均可用，交互启动会询问用户；非交互命令直接选择可用运行时，不打开菜单。在 WSL 中，如果原生 Linux CLI 不存在，Bash 版可以使用 `docker.exe` / `podman.exe`。

**IB/SB 文件权限：** 参见[第 9 课](09-file-permissions.zh.md)，了解共用的 `custom_files` 权限策略、安全例外及暂存验证。

**本地检查与 CI。** GitHub Actions 在 `ubuntu-24.04` 上运行 `scripts/tester.sh`，在 `windows-2025` 上分两组运行 `scripts/tester.bat`：`--ci-native-only` 和 `"Python Regression Suite"`。两组均通过才算 `windows-tests` 成功。容器测试单独进行：Docker 使用 BuildKit 缓存并通过测试样本验证多种 rootfs 格式；Podman 通过 `.github/scripts/podman-smoke.sh` 运行，使用独立的层缓存。

- Windows：`scripts/tester.bat` 运行完整 Windows 套件；`ROUTERFW_TEST_SKIP_PACKER=1` 明确跳过打包，因此不是完整运行。
- Linux：`bash ./scripts/tester.sh` 不启动容器；`bash ./scripts/tester.sh --ci` 则运行全套检查，包括 Docker 和 Podman。
- 单独的容器检查：`bash ./scripts/tester.sh "Docker Smoke"` 及 `bash ./scripts/tester.sh "Podman Smoke"`。对应的 CI 作业使用完全相同的命令。

冒烟测试构建构建器镜像，并检查 IB/SRC 卷写入、用户权限及 glibc 兼容性。需要可用的容器运行时、Compose、Python 3 及网络；依赖缺失会使所选检查失败。每项测试使用独立 Compose 项目，仅清除属于该项目的容器、卷和输出。它们不生成固件，也不打开 Menuconfig。请在独立的新工作副本中复现干净检出的行为。日志为 `tmp/tester_log_win.md` / `tmp/tester_log_lin.md`；CI 即使失败也会上传。

---

## 2. 启动顺序（两个平台）

```
启动
  │
  ├─ [1] Bash: trap EXIT → cleanup_runtime; SIGINT/SIGTERM → cleanup_interrupt
  │
  ├─ [2] 语言选择：FA/ZH 使用明确的本地化标识；RU 保留原加权逻辑
  │        └─ 加载 system/lang/{ru|en|fa|zh}.env，设置 L_* / H_* 变量
  │
  ├─ [3] 解析运行时：ROUTERFW_RUNTIME / --runtime / -r → auto、docker 或 podman
  │
  ├─ [4] resolve_runtime:
  │        Docker: docker compose / docker-compose / docker.exe compose
  │        Podman: podman compose / podman-compose / podman.exe compose
  │        auto：两种引擎均可用时，交互询问用户
  │
  ├─ [5] Bash + 原生 Docker：临时 DOCKER_CONFIG，保留上下文和 TLS
  │        若已有 config.json，则用主机 python3 去除 auths、credsStore 和 credHelpers
  │        docker.exe 使用 Windows 配置，跳过此步骤
  │
  ├─ [6] 选择性解包（_unpacker.sh / _unpacker.bat）：
  │        首次启动、ROUTERFW_REPAIR=1 或缺少关键文件时运行。
  │        升级时，用户先关闭 Builder，再直接运行新解包器。
  │        解包器识别版本并备份程序文件，将事务记录保存在 .routerfw-update/。
  │        有冲突时按 B 确认替换；Enter/0 取消。现有配置仅追加缺少的
  │        SRC_PREBUILT*；不会恢复已删除配置，也不改变缓存和构建卷。
  │
  ├─ [7] 初始化目录（profiles/、custom_files/、firmware_output/、custom_packages/、
  │                  src_packages/, custom_patches/;
  │                  firmware_output/imagebuilder/ 和 firmware_output/sourcebuilder/，
  │                  以及各配置子目录 imagebuilder/<profile>、sourcebuilder/<profile>；4.45 起两平台均支持）
  │
  ├─ [8] 迁移配置变量 PKGS→IMAGE_PKGS、EXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME
  │        （幂等，每次启动时运行）
  │
  └─ [9] 架构映射：根据 SRC_TARGET/SRC_SUBTARGET 自动填写 SRC_ARCH
          仅处理缺少 SRC_ARCH 的配置
```

**本地化（第 [2] 步）：** 界面字串存放在 `system/lang/ru.env`、`en.env`、`fa.env` 和 `zh.env`（统一格式：`KEY={C_VAL}text{C_RST}`；不加引号，`#` 表示注释）。两个加载器分别替换颜色占位符（`{C_VAL}`、`{C_RST}`、`{C_ERR}` 等）并设置 `L_*` / `H_*` 变量：
- **_Builder.sh：** `load_lang()` 逐行读取，经 `${val//\{C_VAL\}/$C_VAL}` 等替换占位符，再由 `printf -v "$key"` 设置变量。
- **_Builder.bat：** 用 `for /f` 及 `tokens=1,* delims==` 读取，再进行 `!_v:{C_VAL}=%C_VAL%!` 等延迟替换（需要 `setlocal enabledelayedexpansion`）。缺少所选词典时回退到 `system/lang/en.env`。

---

## 3. 交互菜单命令

```
主菜单
  ├─ [number]     构建所选配置
  ├─ [M]          切换构建模式：IMAGE ↔ SOURCE
  ├─ [E]          编辑：打开配置目录，并在 $EDITOR 中打开配置
  ├─ [A]          仅 IMAGE 模式可构建全部配置
  │               Bash 并行（ROUTERFW_JOBS，默认 6）；Windows 命令行顺序执行，菜单 A 询问并行数（默认 6）
  │               两个宿主加载器都会拒绝 SOURCE build-all
  ├─ [K]          Menuconfig（仅 Source Builder）
  ├─ [C]          清理向导（缓存、卷、完全重置）
  ├─ [W]          新配置向导 → system/create_profile.sh / .ps1（0 退出，与主菜单相同）
  ├─ [I]          导入 .ipk/.apk → system/import_ipk.sh / .ps1（v4.50 起支持 APK）
  │               [I] → [A]  为所有配置导入软件包，逐个配置确认
  │                         → 汇总配置与软件包结果
  ├─ [S]          APK 扫描器：验证和重命名 .apk → system/apk_scanner.sh / .ps1（自 v4.70）
  │               [S] → [A]  所有配置：只读检查，不重命名
  ├─ [F]          检查全部：更新解包器中所有文件的 checksum:MD5
  ├─ [P]          运行 _packer.bat / _packer.sh（资源打包）
  ├─ [T]          TestGate → scripts/testgate.bat (Windows / WSL)
  ├─ [Z]          固件检查 → scripts/firmware-check.bat / .sh
  └─ [0]          退出
```

**隐藏操作。** `F` 更新解包器清单所列文件的 MD5 尾注，并不检查固件。`P` 需要根目录中的对应打包器。`T` 和 `Z` 需要 `scripts/` 中的启动脚本，缺少相应脚本时输入无效。普通发行包不含这些开发工具。在 WSL 下，`T` 通过 `cmd.exe` 调用 Windows TestGate；原生 Linux 请在仓库中运行 `bash ./scripts/tester.sh`。

### 配置指示器 `[F P S M H X | OI OS]`

主菜单通过资源面板快速显示各配置的状态：

| 指示器 | 说明 |
|-----------|-------------|
| **F**（文件） | 有文件覆盖层（`custom_files/%ID%/`），其内容会进入路由器的根目录。 |
| **P**（软件包） | 在 `custom_packages/%ID%/` 中检测到可导入的第三方 `.ipk` 或 `.apk`。 |
| **S**（源码） | 有源码软件包（`src_packages/%ID%/`）。 |
| **M**（手动配置） | 检测到生效的 `manual_config`，即 Menuconfig 保存的结果。 |
| **H**（Hooks） | `custom_files/%ID%/` 中有自动化脚本 `hooks.sh`。 |
| **X**（补丁） | 检测到源码补丁（`custom_patches/%ID%/`）。 |
| **OI** | 存在 Image Builder 固件（`firmware_output/imagebuilder/%ID%/`）。 |
| **OS** | 存在 Source Builder 固件（`firmware_output/sourcebuilder/%ID%/`）。 |

---

## 4. APK 扫描器：验证软件包（Image Builder）

```
system/apk_scanner.sh / system/apk_scanner.ps1  (v1.0, since v4.70)
  │
  ├─ 自动启动：IB 模式下，如 custom_packages/ 存在 .apk，
  │             则在所选 Compose 运行前启动
  │     或手动启动：主菜单 [S] → 选择配置
  │
  ├─ 参数：$1 = PROFILE_ID，$2 = TARGET_ARCH，环境变量 APK_SCANNER_LANG=RU|EN|FA|ZH
  │        (PowerShell: -ProfileId, -TargetArch, -Lang)
  │        [S] → [A]: --check-only (SH) / -CheckOnly (BAT) → 汇总配置与软件包结果
  │
  ├─ [1] 在 custom_packages/<profile>/ 中查找 *.apk
  │        └─ 无文件 → 静默退出，返回 0
  │
  ├─ [2] 对每个 APK 执行：
  │        Docker / Podman: alpine:latest → apk adbdump
  │        │
  │        ├─ 只读挂载 /data；WSL 通过 .exe 调用时：stdin → /tmp/routerfw-scan.apk
  │        ├─ 逐行读取 name、version、arch
  │        └─ 读取失败时继续下一个 APK；最终退出码为 1
  │
  ├─ [3] 架构验证：
  │        ├─ pkg_arch == "all" || "noarch"  → 通用（跳过，正常）
  │        ├─ pkg_arch == target_arch        → 匹配（正常）
  │        └─ pkg_arch ≠ target_arch         → 告警（不阻止继续）
  │
  ├─ [4] 对比文件名与元数据：
  │        期望格式：<name>-<version>.apk
  │        ├─ 相符 → 正常
  │        ├─ [S] → [A] 模式下，文件名不匹配只告警，不询问
  │        └─ 不符 → 提示：是否重命名？[Y/n]
  │              ├─ Y → mv / Rename-Item → ✓ 已重命名
  │              └─ n → 跳过（告警）
  │
  └─ [5] 摘要：扫描 N 个，重命名 M 个，告警 W 个
          ├─ 重命名成功 → 返回 0（不计入告警）
          ├─ 拒绝重命名 → 返回 1（告警）
          └─ 架构不匹配 → 返回 1（告警）
```

**与 build_routine() 的集成：**
```
build_routine(profile.conf)  [IB 模式]
  │
  ├─ 从配置中读取 SRC_ARCH
  │
  ├─ 若存在 custom_packages/<profile>/*.apk：
  │     ├─ 运行 apk_scanner.sh / .ps1
  │     │     APK_SCANNER_LANG="$SYS_LANG"  (sh)   or   -Lang "!SYS_LANG!"  (bat)
  │     ├─ 返回 0 → 继续构建
  │     └─ 返回 1 → 询问：是否继续构建？[Y/n]
  │           ├─ Y → 继续
  │           └─ n → 中止
  │
  └─ run_compose up → 通过 Docker 或 Podman 执行标准 IB 流程
```

**为何不删除 `alpine:latest`：** 它是扫描服务镜像。`run --rm` 清除容器，但保留约 7 MB 的镜像供后续使用。

**依赖：** 需要选定容器运行时（Docker 或 Podman）运行 `apk adbdump`，以及可访问 `alpine:latest`（首次运行时拉取）。不需要 `unzip`、`jq` 等工具，操作均在 Alpine 容器内完成。

---

## 5. 构建流程：IMAGE BUILDER 模式

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ 读取配置变量：IMAGEBUILDER_URL、IMAGE_PKGS、IMAGE_EXTRA_NAME、
  │                       ROOTFS_SIZE, KERNEL_SIZE, CUSTOM_REPOS, CUSTOM_KEYS,
  │                       DISABLED_SERVICES
  │
  ├─ 旧版判断：URL 包含 /17. /18. /19. → builder-oldwrt（Ubuntu 20.04）
  │                 否则                → builder-openwrt（Ubuntu 24.04）
  │
  ├─ 导出环境变量：SELECTED_CONF、HOST_FILES_DIR、HOST_PKGS_DIR、HOST_OUTPUT_DIR
  │
  ├─ run_compose -f system/docker-compose.yaml up --build
  │     （Podman 追加 system/podman-compose.yaml；
  │       挂载后缀 :z / :ro,z；.exe 桥接使用 --env-file）
  │     │
  │     │  卷挂载：
  │     │    imagebuilder-cache:/cache
  │     │    ipk-cache:/builder_workspace/dl
  │     │    custom_packages/<profile>:/input_packages     ← .ipk/.apk 文件 [私有]
  │     │    custom_files/<profile>:/overlay_files         ← 文件覆盖层 [私有]
  │     │    firmware_output:/output
  │     │    profiles:/profiles
  │     │
  │     └─ 运行：/bin/bash /ib_builder.sh
  │
  │  默认不验证 APK 签名，包括网络 APK。
  │  VERIFY_APK_SIGNATURES=1 启用验证，元数据扫描不能替代签名验证。
  │               │
  │               ├─ [1] 规范化配置（去除 BOM 及 \r）
  │               ├─ [2] 清理工作空间，不删除 dl/；下载或缓存 ImageBuilder（.tar.zst 或 .tar.xz）
  │               │        URL → ib_download.py → /cache/ + /output/.ib-archive-cache/v1
  │               │        本地路径 → firmware_output/... → /cache/
  │               ├─ [3] 解压 ImageBuilder（tar -I zstd 或 tar -xJf，--strip-components=1）
  │               ├─ [4] 修正 OpenSSL（为旧版 SSL 复制 openssl.cnf）
  │               ├─ [5] 将自定义 .ipk/.apk 复制到 packages/，谨慎清理本地包索引
  │               ├─ [6] 在 .config 中设置 ROOTFS_SIZE / KERNEL_SIZE
  │               ├─ [7] 下载签名密钥（CUSTOM_KEYS）
  │               ├─ [8] 添加自定义仓库（CUSTOM_REPOS → repositories.conf）
  │               ├─ [9] 准备覆盖层（/tmp/clean_overlay，去除 hooks.sh/README.md）
  │               ├─[10] make image（两次尝试；如果官方软件包索引下载失败，
  │               │        首次重试仅把 OpenWrt feeds 指向 archive.openwrt.org）
  │               └─[11] 复制产物 → firmware_output/imagebuilder/<profile>/<timestamp>/
  │
  └─ 根据运行时修复输出权限，匹配宿主用户 UID
```

**IB 产物导出。** 产物保持平铺结构，不含 `packages/`；复制成功且写入构建快照和 `sha256sums` 后才发布。仅有元数据或软件包不算生成了固件。文件名重复会中止导出，不会覆盖产物。

---

## 6. 构建流程：SOURCE BUILDER 模式

```
_Builder.sh/bat  →  build_routine(profile.conf)
  │
  ├─ 读取配置变量：SRC_REPO、SRC_BRANCH、SRC_TARGET、SRC_SUBTARGET、
  │                 SRC_ARCH、SRC_CORES、SRC_PACKAGES、SRC_EXTRA_CONFIG、
  │                 ROOTFS_SIZE、KERNEL_SIZE、可选的 SRC_PREBUILT*
  │
  ├─ 旧版判断：分支包含 19.07 / 18.06 → builder-src-oldwrt（Ubuntu 18.04）
  │                否则               → builder-src-openwrt（Ubuntu 24.04）
  │
  ├─ run_compose -f system/docker-compose-src.yaml up --build
  │     （Podman 追加 system/podman-compose-src.yaml；
  │       SourceBuilder 通过 keep-id 保留构建用户 uid/gid）
  │     │
  │     │  卷挂载（持久化命名卷）：
  │     │    src-workdir:/home/build/openwrt        ← OpenWrt 源码树
  │     │    src-dl-cache:/home/build/openwrt/dl    ← 下载归档缓存（首次也挂载）
  │     │    src-ccache:/ccache                      ← 编译缓存（20 GB）
  │     │    profiles:/profiles
  │     │    src_packages/<profile>:/input_packages  ← 源码包 [私有]
  │     │    custom_patches/<profile>:/patches        ← 补丁 [私有]
  │     │    custom_files/<profile>:/overlay_files   ← 文件覆盖层 [私有]
  │     │    firmware_output/sourcebuilder/<profile>:/output
  │     │    firmware_output/.sb-download-cache:/sb-download-cache
  │     │
  │     └─ 运行：/bin/bash /src_builder.sh（先 root，再 sudo -u build）
  │               │
  │               ├─ [1] flock src-workdir → source_fix_permissions (find … -exec chown -h build:build …)
  │               ├─ [2] 验证 SRC_REPO/分支，拉取并确认 HEAD == FETCH_HEAD 的提交
  │               │        工作目录有数据时不允许切换上游，不会删除现有数据
  │               │        /src_workdir.py sync /input_packages → package/custom-imports/
  │               ├─ [3] 使用标准 feed 镜像源（git.openwrt.org → github.com）
  │               ├─ [4] 更新和安装 feeds：配置 SHA256 + 仓库/分支/提交
  │               │        + 24 小时 TTL（SRC_FEEDS_MAX_AGE_HOURS）；不缓存刷新失败
  │               ├─ [5] 应用补丁（/patches → 源码；用 SHA256 记录新建未跟踪文件的所有权）
  │               ├─ [6] 同步 /overlay_files → files/，不使用 --delete，排除 hooks.sh
  │               │        和源端空目录；在以 NUL 分隔的清单中跟踪新目录，
  │               │        仅用 rmdir 删除自有的空目录；不删除来源不明的旧目录
  │               ├─ [7] 检查 include/kernel-defaults.mk 和 Vermagic 标记；
  │               │        按需执行 hooks.sh。以当前检出版本及配置补丁为准，
  │               │        不使用过期的 .bak
  │               ├─ [8] 跟踪 hooks 新生成的文件与目录；从配置变量生成 .config
  │               │        （存在 manual_config 时使用该文件）
  │               ├─ [9] make defconfig → 核对 Vermagic
  │               ├─[10] 可选预构建工具（SRC_PREBUILT=off|auto|required）
  │               │        预设配置为 auto，向导为 off；核对提交、目标和 Kconfig
  │               │        OpenWrt GPG / ImmortalWrt usign 索引；SHA-256；写入快照
  │               │        auto：验证能否复用，或重新准备；
  │               │        required：出错时不回退到源码树内的工具
  │               ├─[11] make download（带重试）
  │               ├─[12] 使用外部 GCC 时： make toolchain/install
  │               ├─[13] make -j<SRC_CORES>；并行失败后重试一次 make -j1 V=s
  │               │        （初始 SRC_CORES=debug 时除外）；重试无法修复 EROFS/EIO
  │               └─[14] 非破坏性导出产物（rsync -a 而非 mv） → firmware_output/sourcebuilder/<profile>/<timestamp>/
  │
  ├─ 根据运行时修复输出权限以匹配宿主 UID，与 Image Builder 相同
  ├─ 构建后：仅一个新输出 + CONFIG_IB=y + 归档 → 提示更新配置中的 IMAGEBUILDER_URL
  └─ 构建后：询问是否进入交互 shell（run_compose run --rm -it /bin/bash）
```

发布配置使用 `SRC_PREBUILT=auto`；向导仍生成 `off`。在 `auto` 模式下，通过官方发布标识与经过验证的校验和索引查找工具链和 LLVM。OCI 宿主工具仍需验证产物来源。成功构建后可复用兼容的工作树。在 `auto` 模式下，改变钩子或补丁会重新准备工作树，保留 `dl` 和 CCache。不会覆盖未知状态。源码、预构建组件和下载的共享缓存独立于配置卷。参见[第 4 课](04-adv-source-build.zh.md#-prebuilt-source-builder-components-src_prebuilt)。

---


**SB 产物导出（BAT 和 SH 共用）：** `make` 成功后，导出器复制 `bin/targets/<target>/<subtarget>/` 下的固件树，**只排除顶层的 `packages/`**。保留其他嵌套路径、任意扩展名和空目录，并保留相对路径；不同子目录中同名文件不冲突。导出使用排除 `/packages` 的非破坏性 `rsync -a`，保留产物和缓存。原子发布带时间戳的目录前，会检查普通文件逐字节相同、相对符号链接安全、目录和条目数量一致，并验证递归 SHA256 清单。上游 `sha256sums` 保留为 `.routerfw-upstream.sha256sums`；公布的 `sha256sums` 涵盖全部普通文件（包括 `build.config`）。绝对、悬空或指向外部的符号链接、未知文件类型、保留名称冲突、I/O 失败及已存在的时间戳都会导致安全失败。只含元数据或 `packages/` 的工作树不视为成功的固件产物。

**保证范围：** 这仅验证 **`make` 之后选定 BIN_DIR 中实际存在的全部文件都无损传输，明确排除的 `packages/` 构建包除外**。无法证明上游生成了所有预期设备镜像，也不能证明未变化的增量产物是新鲜的。不要自动清空 `bin/targets`：该操作可能使增量构建标记失效，破坏工作流程。`bin/packages/<architecture>/` 在选定 BIN_DIR 之外，不属于此快照。


## 7. Menuconfig 流程（仅 Source Builder）

```
菜单 [K] → run_menuconfig(profile.conf)
  │
  ├─ 生成 firmware_output/sourcebuilder/<profile>/_menuconfig_runner.sh
  ├─ run_compose run --rm -it builder-src-openwrt /bin/bash
  │     │
  │     └─ src_builder.sh --menuconfig → _menuconfig_runner.sh:
  │           ├─ /src_workdir.py menu：检查 origin 和检出状态，刷新不完整的软件源
  │           ├─ src_packages → package/custom-imports/; ./scripts/feeds install -a
  │           ├─ 从配置变量准备 .config
  │           ├─ make menuconfig（交互式终端界面）
  │           ├─ make defconfig → diffconfig.sh → /output/manual_config
  │           └─ 可选：留在容器内（/bin/bash）
  │
  └─ 结束后：询问是否将 manual_config 应用到配置中的 SRC_EXTRA_CONFIG
        （Perl 正则替换现有 SRC_EXTRA_CONFIG 块，或追加新块）
```

在相同运行时中，Menuconfig 与同一配置的 SB 使用同一把 `src-workdir` 锁，并拒绝初始化未知的非空工作树。如果应用设置失败，不会报告配置更新成功，并保留 `manual_config`。

---

## 8. scripts/hooks.sh：构建前 Hook（Source Builder）

```
hooks.sh（HOOKS_VERSION=1.7；在容器中、make defconfig 之前运行）
  │
  ├─ 1：文件修改示例；1.1–1.4：Wi-Fi 及按条件应用的闪存、Rust、libxcrypt 修复
  ├─ 2：配置额外的软件源
  └─ 3：尝试让 Vermagic 与发行版一致
        ├─ 若所选分支可用，则查询官方哈希值
        └─ 应用时修改 include/kernel-defaults.mk 并写入 .last_vermagic
执行 defconfig 后，Source Builder 会核对结果。模板不能保证 kmod 兼容性。
```

---

## 9. 配置系统

```
profiles/*.conf（Image Builder 与 Source Builder 共用）
  │
  ├─ Image Builder 变量：IMAGEBUILDER_URL、IMAGE_PKGS、IMAGE_EXTRA_NAME、
  │                      CUSTOM_REPOS、CUSTOM_KEYS、DISABLED_SERVICES
  ├─ Source Builder 变量：SRC_REPO、SRC_BRANCH、SRC_TARGET、SRC_SUBTARGET、
  │                       SRC_ARCH、SRC_CORES、SRC_PACKAGES、SRC_EXTRA_CONFIG、
  │                       TARGET_PROFILE、PROFILE_NAME
  └─ 共用变量：ROOTFS_SIZE、KERNEL_SIZE
```

---

## 10. 容器镜像与 Compose

```
Image Builder:
  system/dockerfile         → Ubuntu 24.04  (builder-openwrt)
  system/dockerfile.legacy  → Ubuntu 20.04  (builder-oldwrt)

Source Builder:
  system/src.dockerfile         → Ubuntu 24.04  (builder-src-openwrt)
  system/src.dockerfile.legacy  → Ubuntu 18.04  (builder-src-oldwrt)

Compose:
  system/docker-compose.yaml      → Image Builder 基础 Compose
  system/docker-compose-src.yaml  → Source Builder 基础 Compose
  system/podman-compose.yaml      → Image Builder 的 Podman 覆盖
  system/podman-compose-src.yaml  → Source Builder 的 Podman 覆盖
```

---

## 11. Git 忽略的私有目录

```
custom_files/     ← SSH 密钥、密码、/etc/shadow、私有配置；切勿提交
custom_packages/  ← .ipk 二进制、授权受限的包；切勿提交
src_packages/     ← 源码软件包；切勿提交
custom_patches/   ← 专有补丁；切勿提交
firmware_output/  ← 编译好的固件（10 GB 以上）；切勿提交
nl_test/ nw_test/ ← 解包测试目录（分发版快照），不是权威来源
```

---

## 12. 打包器、分发及生成的产物

```
_packer.sh / _packer.bat  (v2.7MT)
  └─ 将项目打包成自解压的单文件分发版
        _unpacker.sh  （Linux）  ← 不要读作源码（包含大型 Base64 载荷）
        _unpacker.bat （Windows）← 不要读作源码（包含大型 Base64 载荷）

```

在 Linux 和 Windows 上，测试会在隔离目录中创建归档，运行解包器，并核对还原的内容和文件末尾的 MD5 校验行。测试还会确认取消操作、编码失败（Linux）、缺少哈希值或数据块（Windows）或创建归档失败时，原有解包器保持不变。这些测试不能证明完整发行包可重复构建，也不能保证所有损坏的归档都会被拒绝。

---

## 13. 完整流程图（Mermaid）

见[简体中文流程图](ARCHITECTURE_diagram_zh.md)：**§1** 启动、**§2** 主菜单（全部选项）、**§3** 构建及收尾、**§4** 清理向导、**§5** Menuconfig 和图例。俄文版见[俄文流程图](ARCHITECTURE_diagram_ru.md)。
# checksum:MD5=d0ac88dba946c93d39d7279c6c06babd