# file docs\04-adv-source-build.zh.md

<p align="center">
  <a href="04-adv-source-build.md"><b>🇷🇺 Русский</b></a> | <a href="04-adv-source-build.en.md"><b>🇺🇸 English</b></a> | <a href="04-adv-source-build.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-4-advanced-source-mode-sync-hooks-and-indicators"></a>
# 第 4 课：源码模式进阶：同步、钩子与状态指示

**学习目标：**掌握 `Source Builder` 的进阶工具：自动同步设置、查看资源状态、通过钩子为内核打补丁，以及用“二进制转源码”机制导入 IPK/APK。

---

<a name="-1-resource-monitoring-indicator-system"></a>
### 📊 1. 查看资源状态（指示系统）

版本 **4.33** 在主菜单引入资源面板 **`[F P S M H X | OI OS]`**，让你一眼看出配置的准备情况：

*   **F（文件）**：在 `custom_files/%ID%` 中发现文件 overlay。
*   **P（软件包）**：在 `custom_packages/%ID%` 中发现可导入的预编译 `.ipk` 软件包。
*   **S（源码）**：在 `src_packages/%ID%` 中发现第三方软件包源码。
*   **M（手动配置）**：发现正在使用的 `manual_config`，即尚未同步的 Menuconfig 结果。
*   **H（钩子）**：在自定义文件目录中发现自动化脚本 `hooks.sh`。
*   **X（补丁）**：在 `custom_patches/%ID%` 中发现用于覆盖 OpenWrt 源码树的文件。
*   **OI / OS**：发现构建完成的固件，分别对应 **Image Builder** 和 **Source Builder**。

---

<a name="-2-new-configuration-sync-auto-sync"></a>
### 🔄 2. 配置自动同步（Auto-Sync）

自 **v4.33** 起，构建器可在交互式配置界面和文本配置之间同步：

1.  **启动：**选择 **[K] Menuconfig**。
2.  **修改：**在 OpenWrt 标准界面更改所需设置。
3.  退出 Menuconfig 后，选择是否将设置写入配置的 `SRC_EXTRA_CONFIG`。输入 **Y** 应用；输入 **N** 或直接按 **Enter** 保留原配置。无论选择哪项，都会保留配置备份。
4.  **确认：**选择 **Y** 后，构建器会将设置转换为精简的差异，并写入 `profiles/%ID%.conf` 的 `SRC_EXTRA_CONFIG` 变量。

> **结果：**以 `.conf` 文件为唯一配置依据，并将原始配置另存为 `applied_config_*.bak`，以便恢复。

---

<a name="-3-binary-to-source-ipkapk-import"></a>
### 📦 3. “二进制转源码”导入 IPK/APK

**问题：**只有二进制软件包，没有源代码。请根据该固件的包管理器选择格式：opkg 使用 `.ipk`，apk 使用 `.apk`。
**解决办法：**“二进制转源码”机制可以把 `.ipk` 或 `.apk` 封装成 `Source Builder` 当作源码包处理的软件包。

> **APK 支持（自 v4.50 起）：**从 4.50 开始，Source Builder 完整支持导入和管理 APK 软件包，显著扩展了新版 OpenWrt 的固件定制选项。

<a name="a-workflow"></a>
#### A. 操作流程
1.  **放置：**把 `.ipk` 或 `.apk` 文件放进 `custom_packages/%ID%/`。
2.  **启动：**在主菜单中选择 **[I]（导入 IPK/APK）**。
3.  **处理：**导入脚本（Windows 上是 `system/import_ipk.ps1`，Linux 上是 `system/import_ipk.sh`）会：
    *   **软件包数据：**对于 IPK，导入器读取 `control` 并复制 `data.tar.gz`。对于 APK，它通过 `apk adbdump` 读取元数据，并把原软件包复制为 `data.apk`。
    *   **检查架构：**将软件包架构与配置中的 `SRC_ARCH` 比较。`all` 和 `noarch` 并不保证依赖兼容。
    *   **依赖：**导入器会替换部分过时的 IPK 依赖名称。构建前请检查生成的 `Makefile`。
    *   **替换：**导入器首先在同一文件系统的 `tmp/` 下创建独立目录并准备数据和 `Makefile`。如果替换失败，会尝试还原原目录。若还原也失败，则显示备份路径。恢复前请勿删除备份。
    *   **生成 Makefile：**在 `src_packages/%ID%/%package_name%/` 中生成专用 `Makefile`。

<a name="b-what-happens-under-the-hood"></a>
#### B. 内部是如何处理的？
*   **保留文件结构：**不在 Windows 上解包 `data.tar.gz`。归档原样复制，仅在 Linux 容器内解包，由此**保留 Windows 直接解包可能丢失的符号链接和权限**。
*   **保护二进制：**`STRIP:=:` 和 `PATCHELF:=:` 等设置防止构建系统“优化”并破坏预编译二进制。
*   **软件包脚本：**导入器不会为 `postinst` 添加 `IPKG_INSTROOT` 检查。请在构建前检查 IPK 脚本，因为它们可能在创建固件镜像时执行。

---

<a name="-4-automation-via-hooks--the-vermagic-hack"></a>
### 🪝 4. 用钩子自动化与 Vermagic 调整

`custom_files/%ID%/hooks.sh`（指示符 **H**）在容器内、`make defconfig` 之前运行，可以修改构建树。模板 `scripts/hooks.sh` 中有示例。Source Builder 先把受管理的 `custom_files` overlay 复制到 `files/`，**不使用 `--delete`**，再运行钩子，并记录它在 `files/` 内新建的文件。之后不做可能删除这些文件的 overlay 同步。

*   **自动启用 Wi-Fi：**模板可以生成 `uci-defaults` 脚本，在首次启动时启用检测到的无线设备。请确认适合目标设备；钩子写入 `files/` 的文件按受支持的归属规则跟踪。
*   **添加 feeds：**用 `add_feed` 函数接入 OpenWrt 源码默认未包含的软件包仓库。
    ```bash
    # Example: Adds the repository containing the amneziawg package
    add_feed "amneziawg" "https://github.com/amnezia-vpn/amneziawg-openwrt.git"
    ```
*   **打补丁：**用 `patch -p1` 应用自定义代码修改。
*   **Vermagic 调整：**钩子尝试识别 OpenWrt 分支、获取对应官方清单并应用匹配的 vermagic 散列值。这可能改善与匹配的 `kmod-*` 包的兼容性，但内核、配置或 ABI 不一致时并不保证兼容。

<a name="-supported-vermagic-rollback-introduced-in-v409"></a>
#### 🛡️ Vermagic 检查

添加或移除配置中的 `hooks.sh` 或显式 `include/kernel-defaults.mk` 补丁，即可启用或停用 Vermagic 修改。Source Builder 使用当前检出的源码和提供的补丁，不会用旧的 `.bak` 覆盖源码。在 `off` 模式下，生效文件改变时仅清理内核构建产物并保留 CCache；停用钩子时归档可识别的状态文件。

在 `auto` 模式下，添加、更改或移除钩子或补丁时会重新准备工作树，并保留 `dl` 和 CCache。对于不使用 `hooks.sh` 的受限声明式用法，将精确源码版本的**完整文件**放入 `custom_patches/<profile>/include/kernel-defaults.mk`，仅将写入 `.vermagic` 的那一行中的 `$(MKHASH) md5` 替换为 `echo <32位vermagic>`。随后经正常的目标配置及存档检查，可复用兼容的官方 GCC。此规则不适用于主机工具或 LLVM。其他补丁和任意 `hooks.sh` 在 `auto` 模式下仍可使用，但会回退到从源码构建工具；`required` 不会回退。 旧工作树中未识别的文件保存在恢复档案中，日志会显示其路径；正常的增量构建不会为清理而扫描旧产物，但仍会按常规验证预构建工具。

无法识别的标记、符号链接或无法验证的修改会阻止构建。请先保存重要数据，再通过清理向导仅重置该配置的 `src-workdir` 并重新构建。第三方钩子的其他副作用不会自动撤销。

---

<a name="-5-build-resource-management-src_cores"></a>
### 🎛️ 5. 管理构建资源（SRC_CORES）

通过 `.conf` 中的 `SRC_CORES` 变量控制 CPU 负载：

*   **`SRC_CORES="safe"`（推荐）：**使用 `N-1` 个核心。构建期间系统仍有资源可用于浏览网页。
*   **未指定（默认）：**使用可用的**全部** CPU 核心（`N`），以求最快。
*   **`SRC_CORES="4"`：**严格限制为 4 个线程，有助于控制笔记本电脑温度。
*   **`SRC_CORES="debug"`：**强制使用单线程并开启详细输出（`make -j1 V=s`），方便排查构建错误。

---

<a name="-prebuilt-source-builder-components-src_prebuilt"></a>
### 🧰 Source Builder 的预构建组件（SRC_PREBUILT）

BAT 和 SH 向导创建的新配置使用 `off`；仓库现有配置和随发行包提供的示例使用 `auto`。总开关不为 `off` 时，各组件的选项才生效：

```bash
SRC_PREBUILT="off"             # off, auto, required
SRC_PREBUILT_HOST_TOOLS="auto"  # auto or off
SRC_PREBUILT_TOOLCHAIN="auto"   # auto or off
SRC_PREBUILT_LLVM="auto"        # auto or off
```

构建器先检查总开关，再读取各组件的选项：

| `SRC_PREBUILT` | 构建器行为 |
| --- | --- |
| `off` | 禁用所有预构建组件，忽略三个组件选项。用于不采用预构建组件的标准构建。 |
| `auto` | 尝试准备选项为 `auto` 且与发行版、目标及配置兼容的组件。如果在干净的工作卷中准备失败，回退到源码树内的工具。 |
| `required` | 每个选中的组件都必须通过验证并准备成功；任何一项失败均会停止构建。 |

组件选项设为 `auto` 即尝试发现该组件，设为 `off` 则排除它。要发现 LLVM，解析后的 Kconfig 必须要求 BPF 工具链，并选中源码构建或预构建的 LLVM。

非空的 `ROUTERFW_SRC_PREBUILT*` 环境变量会覆盖相应配置项。未设置的环境变量继续使用配置值。

解析器从所选配置读取发行系列、版本、目标和子目标，对照相应官方仓库中的准确标签校验源码，然后据此构造目标索引 URL。OpenWrt 的 `sha256sums` 索引用 OpenWrt GPG 密钥校验，ImmortalWrt 的索引使用 Ed25519/usign 签名，并用锁定的上游密钥环校验。工具链文件名由发行系列、版本及目标／子目标确定；LLVM 根据生效的 Kconfig 选择。SHA256 仅来自验证过的索引，且产物名称必须唯一。此机制适用于有版本号的官方发行版，前提是所选目标提供匹配产物，且该源码版本支持相应接入方式。

在确认 OCI 产物来源及发布版本的兼容性前，预构建宿主工具处于禁用状态。使用 `required` 试验时，请设定 `SRC_PREBUILT_HOST_TOOLS=off`。分支项目、快照和任意开发分支在 `auto` 下走标准构建流程。

做实验验收时应只选一个预构建组件并设置 `SRC_PREBUILT=required`，以防准备未经验证或失败后悄悄回退。A1（仅 LLVM）使用 `SRC_PREBUILT_HOST_TOOLS=off`、`SRC_PREBUILT_TOOLCHAIN=off`、`SRC_PREBUILT_LLVM=auto`，同时保持 `CONFIG_IB=y`。B1（仅 GCC）使用 `SRC_PREBUILT_HOST_TOOLS=off`、`SRC_PREBUILT_TOOLCHAIN=auto`、`SRC_PREBUILT_LLVM=off`，并关闭 IB、SDK 和工具链导出。每次独立实验都使用新的 `src-workdir`。

成功发布后，日常构建可以复用兼容的工作目录，并增删软件包或 overlay 文件。在 `auto` 模式下，改动钩子或补丁前无需重置卷。若构建器无法确认工作树的兼容性（如更改模式或 ABI 后），请先备份重要数据，再通过 Source 模式的 **[C] → [2]** 重置 `src-workdir`。不要手动删除标记，也不必清空下载卷和 CCache 卷。

`src-dl-cache` 中的归档会重新校验。解包前校验归档结构、条目类型、链接和权限：拒绝 setuid、setgid、sticky 位及组或全局写权限，文件和目录必须保持对属主可访问。解包在权限为 `0700` 的私有目录内进行，保留已校验的文件权限，但不恢复归档中的属主。解包后检查实际类型和权限、硬链接，以及符号链接是否指向范围内。使用外部 GCC 时，OpenWrt 根据 `CONFIG_LIBGCC_FILE_SPEC` 生成 `libgcc1`；routerFW 仅保留有版本号的运行库 `libgcc_s.so.N`。无版本号的 `libgcc_s.so` 是链接时脚本，不进入 rootfs。固件审计会检查 ELF 解释器和库，以及符号链接解析路径上的每一级目录。系统运行库必须允许无特权进程访问，应用程序则可以合法地限定为仅 root 可运行。静态构建的动态加载器检查记为不适用。特定于 APK 的 `libgcc1.list` 约束只在 APK 发行版上检查，在 OPKG 上不适用。快照会记录准备情况，但实际使用组件的验收状态仍为 `UNVERIFIED`。

仅对一次 BAT 或 SH 调用生效时，可使用对应的环境变量：`ROUTERFW_SRC_PREBUILT`、`ROUTERFW_SRC_PREBUILT_HOST_TOOLS`、`ROUTERFW_SRC_PREBUILT_TOOLCHAIN` 和 `ROUTERFW_SRC_PREBUILT_LLVM`。环境变量优先于配置值。

---

<a name="-6-cache-management--maintenance-clean"></a>
### 🧹 6. 缓存管理和维护（CLEAN）

**哪些内容可以跨配置复用？** 每个配置在所选引擎上各自拥有 `src-workdir`、`src-dl-cache` 和 `src-ccache` 卷。此外，BAT 和 SH 的普通 `src build` 还会使用共享目录 `firmware_output/.sb-download-cache/`：

* `source-v1/`：源码。每个 `.tar.gz` 中只有一个 `source.bundle` 文件，里面是 Git 对象，而不是展开的工作树。缓存键由仓库 URL 和精确提交决定。分支或标签会先向远端查询。日志中的 `[SOURCE CACHE] STORE` 表示已保存，`HIT` 表示已复用，`REPAIR` 表示尝试修复。若本地工作树已有该提交，可以不读取归档。软件源单独更新。
* `prebuilt-v1/`：经过验证的预构建归档，可供需要相同组件的配置复用。
* `v1/`：兼容的 `download.pl` 下载使用的独立缓存，需设置 `ROUTERFW_SB_SHARED_DL=1`。`source-v1` 不需要此选项。

清理配置卷不会删除此共享目录。Menuconfig 不使用源码归档。设置了 `ROUTERFW_BUILD_RUN_ID` 或 `ROUTERFW_ACCEPTANCE_FEEDS_LOCK` 的运行会绕过这些共享缓存。

构建失败或行为异常时，请用 `SOURCE BUILDER` 模式下的 **[C] CLEAN** 菜单。不支持清理整个容器运行环境：

1.  **[1] 软清理（make clean）：**删除该配置已编译的文件。适合构建中途失败时使用。
2.  **[2] 硬重置（删除 src-workdir）：**删除整个源码目录。可以从头开始，又不丢失已下载的归档。
3.  **[3] 清理源码下载缓存（dl）：**删除已下载的 `.tar.gz` 包归档，释放磁盘空间。
4.  **[4] 清空 CCACHE：**重置编译器缓存。怀疑出现编译缓存错误时可用。
5.  **[5] 清理 tmp（包索引）：**删除源码树中的 `tmp/`。适用于依赖更新失败或更改 feeds 后。
6.  **[6] 完全重置：**最彻底的选项。删除源码、`dl` 缓存和 `ccache`。 SH 和 BAT 完全重置都会删除 `firmware_output/sourcebuilder` 中所选目标的构建产物，并保留 ImageBuilder 的产物。确认清理前请核对屏幕上的操作与目标。
*   **[9] 全局清理：**菜单项不会执行任何清理。菜单和 CLI 都禁用了 Docker/Podman 全局清理，以免影响其他项目的资源。

---

<a name="-7-local-image-builder-after-source-v440"></a>
### 📦 7. 源码构建后使用本地 Image Builder（v4.40+）

**Source Builder** 成功运行后，宿主构建器会对比运行前后的输出目录名称。只有**恰好新增一个目录**、其中的 `build.config` 包含 `CONFIG_IB=y`，并且存在 `*imagebuilder*.tar.zst` 归档，才会提议更新 `IMAGEBUILDER_URL`。否则不会提示或修改配置；缺少可选归档是正常的。如果配置中已设置 `IMAGEBUILDER_SHA256`，即使选择 **Y**，地址和校验值也不会更改。要使用本地归档，请手动将 `IMAGEBUILDER_URL` 设为该归档的路径，将 `IMAGEBUILDER_SHA256` 设为该归档的 SHA-256 校验值。未设置校验值时，选择 **Y** 即可保存路径，后续使用 **Image Builder** 构建时无须重新编译内核。目录是新发布的，并不表示增量 `make` 刚刚生成了目录中的每个文件。

**步骤：**从源码构建固件 → 结束时出现“此配置要使用本地 ImageBuilder 吗？[y/N]”提示 → 输入 **Y** → 按 **M** 切换到 Image Builder → 选择配置并构建。此后可用快速 IB 改动软件包和设置，直到需要再次更改内核或 defconfig。

**实测示例：**对于 `cmcc_rax3000m_25126_ow_full` 配置，Image Builder 使用 Source Builder 生成的归档，耗时 **26 秒**。输出目录为 `firmware_output/imagebuilder/cmcc_rax3000m_25126_ow_full/121126-034419`。这是一次实测结果；构建时间取决于软件包组合和宿主机性能。

---

<a name="-8-life-hack-cold-start-example-rax3000m"></a>
### 💡 8. 冷启动技巧（以 RAX3000M 为例）

**场景：“一次源码构建，后续 IB 只需 1–2 分钟”。**不要把所有软件包都塞进 Source Builder。用 menuconfig 只选需要的 `kmod-` 和最小软件包组合，同时在 menuconfig 中启用 Image Builder 导出。构建后接受用本地 IB 更新配置，按 **M** 切换至 Image Builder，之后可用任意适合的软件包和配置在 1–2 分钟内组装固件。完整源码构建有缓存时约需 10 分钟，首次运行则需 30 分钟以上。

如何使用第三方开发者提供的复杂 `defconfig` 构建固件：

1.  **设置：**在你的 `.conf` 中指定正确的仓库和分支。
2.  **初始化：**运行一次 **Menuconfig** 建立目录，然后退出。
3.  **替换：**将开发者的配置文件复制到：  
    `firmware_output\sourcebuilder\%ID%\manual_config`
4.  **展开：**再次运行 **Menuconfig**。系统识别最小配置文件（例如 11KB），**自动展开**为完整的 `.config`（约 400KB），解析全部依赖。
5.  **完成：**退出时选择 **Y** 更新配置。构建器会把设置压缩为精简差异，保存到你的 `.conf` 中。

---

<a name="-9-advanced-package-compilation"></a>
### 🛠️ 9. 高级软件包编译

本节面向需要在 OpenWrt 构建系统中手动编译或重新编译指定软件包的高级用户。

*   **`package/<package_name>/compile`：**这个 `make` 目标让 OpenWrt 构建系统编译指定软件包。将 `<package_name>` 替换为它在 `openwrt/buildroot/package/` 中的实际目录名。
*   **`V=s`：**让构建输出更详细，适合排查故障。

**示例：**

如要重新编译 `luci-app-samba4` 软件包，请执行：

```bash
make package/luci-app-samba4/compile V=s
```

如果只想清理软件包的构建缓存，可以执行：

```bash
make package/<package_name>/clean V=s
```
# checksum:MD5=de936775762ea8bf4bfa6ce4ae944813