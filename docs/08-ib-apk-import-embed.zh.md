# file docs\08-ib-apk-import-embed.zh.md

<p align="center">
  <a href="08-ib-apk-import-embed.md"><b>🇷🇺 Русский</b></a> | <a href="08-ib-apk-import-embed.en.md"><b>🇺🇸 English</b></a> | <a href="08-ib-apk-import-embed.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-8-embedding-apkipk-packages-in-image-builder"></a>
# 第 8 课：在 Image Builder 固件中嵌入 APK/IPK 包

**目标：**了解如何在 Image Builder（IB）模式中添加自定义包，从直接复制到自动验证和修正文件名。

> **适用场景：**不从源码构建，直接把第三方 `.apk` 或 `.ipk`（LuCI 主题、插件、驱动等）放进固件。

---

<a name="1-two-builder-modes-and-where-packages-live"></a>
## 1. 两种构建模式与软件包目录

| 模式 | 软件包目录 | 构建器的操作 |
|------|----------------|----------------------|
| **Image Builder（IB）** | `custom_packages/` | 把 `.apk` 直接复制到 IB 容器，作为预编译二进制软件包安装 |
| **Source Builder（SB）** | `src_packages/` | 提取元数据、生成 Makefile，再从源码构建 |

**本课重点介绍 Image Builder 模式。**这是快速获得带额外软件包固件的方法。

---

<a name="2-basic-method-drop-and-build"></a>
## 2. 基本方法：放入文件后构建

最简单的办法是将 `.apk` 文件复制到 `custom_packages/` 目录：

```
custom_packages/
└── <PROFILE_ID>/
    ├── luci-app-samba4.apk
    ├── luci-theme-argon.apk
    └── my-custom-package.apk
```

> **PROFILE_ID 在哪儿？**它就是不带 `.conf` 的配置名。例如配置文件为 `giga_24105_main_full.conf`，目录就是 `custom_packages/giga_24105_main_full/`。

运行 `_Builder.bat` 或 `./_Builder.sh` 后，Image Builder 容器会自动拾取这些包，并将其安装到最终固件。

**但问题可能就出在这一步。**

---

<a name="3-real-world-pain-why-packages-dont-install"></a>
## 3. 常见实战问题：软件包为什么装不上？

<a name="31-problem-1-name-mismatch-the-luci-i18n-podkop-ru-bug"></a>
### 3.1 问题 1：文件名不匹配（`luci-i18n-podkop-ru`）

**实例（issue #44）：**用户下载了 `luci-i18n-podkop-ru-0.260124.35205.apk`，但包内实际版本为 `0.7.14-r1`。Image Builder 会对比文件名和内部元数据，二者不一致时**拒绝安装**。

**表现：**
```
Installed: luci-i18n-podkop-ru = 0.7.14-r1
Filename:  luci-i18n-podkop-ru-0.260124.35205.apk  ← MISMATCH
Result:    ERROR — unable to satisfy dependencies
```

**解决办法：**把文件改为与内部版本一致的名称：
```
luci-i18n-podkop-ru-0.260124.35205.apk  →  luci-i18n-podkop-ru-0.7.14-r1.apk
```

APK 扫描器从软件包本身的元数据中读取版本，不依赖文件名。

---

<a name="32-problem-2-noarch-architecture-rejected"></a>
### 3.2 问题 2：拒绝 `noarch` 架构的包

**实例（issue #44）：**一位使用 `radxa_rock_5t`（架构 `aarch64_generic`）的用户尝试导入 `noarch` 包，构建器误报不兼容并拒绝。

**`noarch` 和 `all` 的含义：**它们是与 CPU 架构无关的标签，用于不含机器代码的包（如 LuCI 脚本、Lua 文件、配置文件），不限定设备的 CPU 架构。

**解决办法（v4.70 引入）：**构建器把 `noarch` 和 `all` 当作与架构无关的软件包标签。不过，这不保证软件包的依赖或 ABI 能兼容所有设备。

---

<a name="4-apk-scanner-automatic-validation-and-correction"></a>
## 4. APK 扫描器：自动验证与修正

从 **v4.70** 起，构建器提供 **APK 扫描器**，在构建前检查、修正 `.apk` 文件。

<a name="what-it-does"></a>
### 它会做什么？

> **安全边界：**APK 扫描器读取包的元数据，检查文件名和架构，**不验证**软件包的密码学签名。目前 Image Builder 调用 make 时，为了允许本地未签名的 APK，关闭了 APK 签名检查，网络获取的 APK 也会受到影响。只使用可信的仓库和软件包。


1. **提取元数据：**通过所选 Docker 或 Podman 运行环境执行：
   ```bash
   docker run --rm -i --network none alpine:latest sh -c 'cat > /tmp/routerfw-scan.apk && exec apk adbdump /tmp/routerfw-scan.apk' < ./package.apk
   ```
   这是 Bash 示例。请将 `./package.apk` 换成实际文件路径。使用 Podman 时，把 `docker` 换成 `podman`。扫描器逐行读取 `apk adbdump` 输出的 `name`、`version` 和 `arch` 字段。

2. **比较文件名：**与内部元数据对照（`<name>-<version>.apk`）。

3. **验证软件包架构：**将它和配置的目标架构比对。

4. **提示重命名：**选择单个配置时，若文件名不匹配，按 **Enter** 即可确认重命名。

<a name="when-it-runs"></a>
### 何时运行？

- **自动：**在 IB 模式下，若 `custom_packages/` 中存在 `.apk`，就在启动 Compose 前使用所选运行环境扫描。
- **手动：**在构建器主菜单中选择 **`[S] APK 扫描器`**。
- **所有配置：**在 `[S]` 的配置选择界面按 `[A]` 进行只读扫描。在 Source Builder 模式下，选择 `[I]` → `[A]` 为所有配置导入 IPK/APK。导入仍按配置分别确认；一个配置出错不会中断其他配置。

<a name="example-output"></a>
### 示例输出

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
  是否按 APK 元数据重命名文件？[Y/n]: Y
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

<a name="scanner-language"></a>
### 扫描器语言

扫描器沿用构建器选定的界面语言（`SYS_LANG=RU`、`SYS_LANG=EN`、`SYS_LANG=FA` 或 `SYS_LANG=ZH`）。手动打开扫描器时同样按构建器的语言设置显示。

---

<a name="5-step-by-step-adding-packages-to-ib"></a>
## 5. 操作步骤：为 IB 添加软件包

<a name="step-1-create-the-profile-folder"></a>
### 第 1 步：创建配置对应的目录

```bash
mkdir -p custom_packages/my_profile
```

<a name="step-2-copy-apk-files"></a>
### 第 2 步：复制 APK 文件

将所需的 `.apk` 文件复制到该目录。

<a name="step-3-run-the-builder"></a>
### 第 3 步：运行构建器

```bash
_Builder.bat     # Windows
./_Builder.sh    # Linux
```

在 **Image Builder** 模式下，输入配置编号并按 **Enter**。如果该配置目录有 `.apk` 文件，扫描器会在构建前运行。

<a name="step-4-optional-validate-manually"></a>
### 第 4 步（可选）：手动验证

如果只想验证软件包而不构建，在主菜单中按 **`S`**。

---

<a name="6-frequently-asked-questions-faq"></a>
## 6. 常见问题

**问：必须改文件名吗？**  
如果文件名与元数据不符，请在 `[S]` 中选择单个配置并确认重命名。`[S]` → `[A]` 仅报告差异。

**问：扫描器读不出元数据怎么办？**  
如果 `apk adbdump` 无法读取元数据，请确认这是 OpenWrt 的 APK 文件，不是改了后缀的 `.ipk` 或 `.deb`，并检查所选运行环境能否访问 `alpine:latest` 镜像。

**问：`noarch` 能保证兼容吗？**\
不能。`noarch` 和 `all` 只表示包的元数据不限定 CPU 架构。依赖、系统 API、ABI 和 OpenWrt 版本要求仍须兼容。

**问：可以关闭自动扫描吗？**  
只有在 IB 模式下存在 `.apk` 文件时才会自动扫描。耗时取决于软件包数量以及 `alpine:latest` 镜像是否可用。

**问：扫描器对看似同架构的包显示“Arch MISMATCH”，怎么办？**  
这表示架构不匹配。例如，包面向 `x86_64`，但配置使用 `aarch64_generic`。建议取消构建并换成兼容的 APK。继续构建不会修正架构，也不会自动排除此包。

**问：`alpine:latest` 镜像存在哪里？能删除吗？**  
`alpine:latest` 是扫描服务用的镜像。你可以删除，下次扫描时运行环境会重新拉取。只有验证 APK 文件时才需要它。

---

<a name="7-under-the-hood-how-the-scanner-works"></a>
## 7. 工作原理：扫描器内部流程

```
custom_packages/<profile>/*.apk
  ↓ Docker / Podman · alpine:latest · apk adbdump
  ├─ name + version → <name>-<version>.apk
  │    ├─ [S] → 1…N : 确认后重命名
  │    └─ [S] → [A] : 只读扫描
  └─ arch → SRC_ARCH (all / noarch 除外)
exit 0 : 没有问题
exit 1 : 出现错误或警告
```

---

<a name="see-also"></a>
## 延伸阅读

*   **在 Source Builder 中导入软件包**：[第 4 课](04-adv-source-build.zh.md)。
*   **源码补丁系统**：[第 5 课](05-patch-sys.zh.md)。
*   **从源码构建，完全掌控固件**：[第 3 课](03-source-build.zh.md)。
*   **故障排查与常见问题**：[第 7 课](07-troubleshooting-faq.zh.md)。

返回[教程目录](index.zh.md)。
# checksum:MD5=dcccb932e5a1291cb7754aea2276f9fa