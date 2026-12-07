# file docs\02-digital-twin.zh.md

<p align="center">
  <a href="02-digital-twin.md"><b>🇷🇺 Русский</b></a> | <a href="02-digital-twin.en.md"><b>🇺🇸 English</b></a> | <a href="02-digital-twin.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-2-cemented-backup-of-your-settings"></a>
# 第 2 课：把当前设置固化进新固件

**目标：**构建新的固件，把当前路由器中的软件和设置全部固化进去。

这是构建器最实用的场景。我们分两步做：先试构建，确认流程无误；再使用真实数据做最终构建。

---

<a name="step-0-creating-the-settings-archive"></a>
### 第 0 步：创建设置备份

1.  打开路由器的网页管理界面，地址通常为 `192.168.1.1`。
2.  进入 **系统 → 备份／刷写固件**（System → Backup / Flash Firmware）。
3.  点击**生成备份**（Generate archive），将文件（例如 `backup-OpenWrt-2026-01-07.tar.gz`）保存到电脑。

<a name="step-1-creating-a-base-profile-using-the-wizard"></a>
### 第 1 步：用向导创建基础配置

现在需要一份针对你的路由器型号的“干净”构建配置。用配置向导（`create_profile.ps1`）创建它，所需信息都可以从官方固件文件名中找到。

**1. 解析固件文件名**

在 [OpenWrt 官方固件选择器](https://firmware-selector.openwrt.org/)或所用分支（如 ImmortalWrt）的发布页面上找到升级固件（`sysupgrade`）。文件名就是线索。

以这个文件名为例：`immortalwrt-mediatek-filogic-cmcc_rax3000m-nand-mtk-squashfs-sysupgrade.bin`。

-   `immortalwrt`：**发行版或版本**（也可能是 `openwrt-23.05.2`）。
-   `mediatek-filogic`：**目标平台（Target）**和**子目标（Subtarget）**。向导可能让你先选 `mediatek`，再选 `filogic`。
-   `cmcc_rax3000m-nand-mtk`：**配置标识（Profile）**，即设备的具体型号。

**2. 运行向导并输入参数**

取得这些信息之后：

1.  在构建器的主菜单中选择 **[W] 配置向导**。
2.  向导将依次询问刚刚确认的参数：**发行版、目标平台和配置标识**。按文件名分析的结果填写。
3.  问到要添加的软件包时，暂时**什么都不填**，直接按 Enter。

随后，`profiles/` 目录下会出现名为 `your_model_name.conf` 的文件，里边已经填好了正确的技术参数。

<a name="step-2-test-build"></a>
### 第 2 步：试构建

这是验证基础配置和构建环境是否正常的关键步骤。

1.  再次运行 `_Builder.bat`。菜单中会出现新配置，输入它的编号并按 Enter。
2.  等待构建完成。如果顺利结束并生成固件文件，就说明流程正常。
可以从 `firmware_output/imagebuilder/` 目录删除这份测试固件，再继续操作。

<a name="-anatomy-of-a-universal-profile"></a>
### ⚙️ 通用配置的结构

正式修改前，先看看构建器内部如何组织配置。两种构建模式共用一个文件。如果用向导创建了配置，打开 `profiles/your_profile.conf`，可以看到以下几个逻辑区块：

```bash
PROFILE_NAME="my_router"
TARGET_PROFILE="xiaomi_mi-router-4a-gigabit"

# Common package list for both modes
COMMON_LIST="luci uhttpd htop -wpad-basic wpad-mbedtls"

# IMAGE BUILDER BLOCK (Fast assembly from pre-compiled packages)
IMAGEBUILDER_URL="https://downloads.openwrt.org/..."
IMAGE_PKGS="$COMMON_LIST" # You can add or exclude packages using the '-' prefix

# SOURCE BUILDER BLOCK (Full compilation from source code)
SRC_REPO="https://github.com/openwrt/openwrt.git"
SRC_BRANCH="v24.10.0"
SRC_TARGET="ramips"
SRC_SUBTARGET="mt7621"
SRC_PACKAGES="$COMMON_LIST"

SRC_ARCH="aarch64_cortex-a53"

# Resource and Hardware Settings (Source Builder)
# Number of cores: "safe", "debug", or a number
SRC_CORES="safe"
# Master switch: off | auto | required
SRC_PREBUILT="off"
# The selectors below only take effect when SRC_PREBUILT=auto|required:
# auto = use when compatible; off = exclude the component.
SRC_PREBUILT_HOST_TOOLS="auto"
SRC_PREBUILT_TOOLCHAIN="auto"
SRC_PREBUILT_LLVM="auto"
SRC_EXTRA_CONFIG="
CONFIG_TARGET_KERNEL_PARTSIZE=64
CONFIG_TARGET_ROOTFS_PARTSIZE=256
"

```

**这样有什么好处？** 不用分别维护两份软件包列表。只须编辑 `COMMON_LIST`，修改就会同时作用于 Image Builder 快速构建和 Source Builder 源码构建。

---

<a name="where-to-insert"></a>
### 插入位置
在完成**第 2 步**后插入本节，即放在 `### Step 3: Adding Your Data`（第 3 步：加入自己的数据）之前。

<a name="why-this-is-important-for-this-lesson"></a>
### 这一节为何重要
1. **区分设置：**读者可以马上看出快速构建和完整构建各用哪些参数。
2. **`COMMON_LIST` 变量：**第 3 步会用到它；通过前面的说明，读者已经知道这个变量的含义和作用。
3. **SRC_CORES 和限制：**介绍源码构建中的硬件资源设置。
4. **SRC_PREBUILT：**随项目提供的配置和向导生成的配置均默认使用 `off`；需显式设为 `auto` 或 `required` 才会启用。

---

<a name="step-3-adding-your-data"></a>
### 第 3 步：加入自己的数据

现在来给干净的基础配置加入自己的内容。

1.  **设置：**打开 `custom_files/`，找到与**配置名称完全相同**的新目录。将第 0 步得到的 `backup.tar.gz` 备份解压到此处；这是个性化的第一部分。
2.  **软件：**打开 `profiles/**.conf`，找到 `COMMON_LIST=""`，将下面取得的软件包列表写在引号之间。

<a name="obtaining-the-program-package-list"></a>
### 获取软件包列表

要让新固件包含自己安装的软件（如 AdGuard、VPN 客户端等），必须复制这些软件包的列表。

1.  通过 SSH 连接路由器。
2.  执行以下命令并复制结果。它会自动整理额外安装的软件包列表：
    ```bash
    wget -qO- https://raw.githubusercontent.com/iqubik/routerFW/main/scripts/show_pkgs.sh | sh
    ```
    > 命令输出示例：
    ```
    root@OpenWrt2:~# wget -qO- https://raw.githubusercontent.com/iqubik/routerFW/main/scripts/show_pkgs.sh | sh
    -----------------------v0.1 (Hardcoded Filter)-------------------
    arp-scan arp-scan-database
    -----------------------------------------------------------------

    -----------------------v0.2 (Smart ROM Diff)---------------------
    ethtool-full
    -----------------------end---------------------------------------    
    ```
    这里用了两种筛选方法：

    **第一段输出：**列出不是由系统自动安装的软件包，也就是并非其他软件包依赖项的包。

    **第二段输出：**把当前安装的软件包与系统开箱时的软件包列表进行比较，找出差异。
    
    目前还不能完全自动生成准确的列表，这也是后续可以改进的方向。

3.  将列表保存到配置文件的 `COMMON_LIST=""` 变量中。这是个性化构建配置的第二部分。
4.  确定实际需要哪些包是最需要斟酌的部分。可以把得到的列表交给 ChatGPT 等工具，请它帮助筛选和整理。

<a name="step-4-final-cementing-build"></a>
### 第 4 步：最终构建，将设置固化到固件

1.  再次运行 `_Builder.bat`。
2.  仍选择同一个配置开始构建。
3.  等待构建完成。

**完成！** `firmware_output` 目录里现在有一份固件，你的软件包和设置都已嵌入其中。安装之后，路由器就会直接按你熟悉的方式工作。
# checksum:MD5=6d1d3d881f5f26548d660f4d4983ef8e