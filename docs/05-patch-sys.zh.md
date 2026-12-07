# file: docs\05-patch-sys.zh.md

<p align="center">
  <a href="05-patch-sys.md"><b>🇷🇺 Русский</b></a> | <a href="05-patch-sys.en.md"><b>🇺🇸 English</b></a> | <a href="05-patch-sys.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="-guide-source-code-patching-system"></a>
# 🛠 第 5 课：源码补丁系统指南

<a name="1-introduction"></a>
## 1. 简介

从 **4.33** 版本起，构建器提供了新的 OpenWrt 源码修改机制，用于解决固件构建中一个棘手的问题：**如何改动项目的源码，同时在重建容器后保留这些修改？**

过去要在 `hooks.sh` 中编写复杂脚本，或手动编辑 Docker/Podman 容器内的文件。现在这一过程可自动执行，且易于理解。

<a name="what-is-this-for"></a>
### 可以用来做什么？
*   **修改构建：**更改 `Makefile`，启用未公开的编译选项。
*   **支持硬件：**为新设备添加 `.dts`，或应用内核补丁。
*   **修复缺陷：**给软件包或系统应用 `.patch` 文件。
*   **定制：**替换源码树中的默认配置。

---

<a name="2-key-concept-mirror-overlay"></a>
## 2. 核心概念：镜像 overlay

该系统按**镜像**方式运作。电脑上的 `custom_patches/<PROFILE_ID>/` 对应容器中的 OpenWrt 源码根目录（`/home/build/openwrt/`）。

> **规则：**放在 `custom_patches` 中的文件会按原目录结构复制到源码树，并覆盖原始文件。

<a name="-automatic-crlf-fix-windows-fix"></a>
### 🛡 自动转换 Windows 的 CRLF 换行
Windows 的 CRLF 行尾可能让 Linux 上的构建失败，这是在 Windows 上开发时常见的问题。
**系统会自动处理：**
应用补丁前，`dos2unix` 会递归处理补丁目录中的文件。因此不要把二进制资源放在此目录：二进制文件不能执行行尾转换。文本文件的 CRLF 会转换为 LF。

---

<a name="3-how-it-works-lifecycle"></a>
## 3. 工作流程

1.  **准备：**在 `custom_patches/<PROFILE_ID>/` 中创建目录结构，使其与目标文件在源码中的路径一致。
2.  **检测：**`_Builder.bat` 启动时检查补丁；如果存在，菜单中相应配置旁的 **X**（补丁）就会亮起。
3.  **隔离：**将补丁目录挂载到所选 Docker 或 Podman 容器内的 `/patches`。
4.  **应用：**
    *   脚本将文件转换为 Unix 文本格式。
    *   `rsync` 把修改后的文件覆盖到 OpenWrt 源码。
5.  **构建：**对修改后的代码运行编译（`make`）。

> **增量构建：**Source Builder 在源码工作树内用 `.routerfw_patch_owned_v1` 和 `.routerfw_files_owned_v1` 记录 routerFW 管理的**未跟踪**文件。只有 SHA256 仍匹配时才移除以前管理的文件；若内容被本地修改，则显示 `[LIFECYCLE SAFETY]`，而不是删除。Git 跟踪的文件由正常的 `git reset --hard` 恢复。
>
> **升级后首次运行：**旧 overlay 中逐字节相同的文件可以纳入管理。不会靠猜测来删除有冲突的文件或旧构建留下的未知文件。请手动解决冲突，或通过清理向导仅清理当前配置的 `src-workdir`。
>
> **操作顺序：**先应用 `custom_patches`，然后把 `custom_files` 复制到 `files/`（**不使用 `--delete`**），最后运行 `hooks.sh`。钩子在 `files/` 下生成的新文件会保留，并记录供下次构建处理。钩子在 OpenWrt 源码树其他位置所作的修改无法自动回滚。为防止路径遍历，源码 overlay 不接受符号链接。

---

<a name="4-practical-examples"></a>
## 4. 操作示例

<a name="example-1-replacing-a-file-makefile"></a>
### 示例 1：替换文件（Makefile）
**任务：**修改 `hostapd` 包的编译选项。
**方法：**完整替换对应文件。

1.  文件在 OpenWrt 中的路径为：`package/network/services/hostapd/Makefile`。
2.  在本地创建相同目录结构：
    ```text
    custom_patches/
    └── my_profile/               <-- Your profile's name
        └── package/
            └── network/
                └── services/
                    └── hostapd/
                        └── Makefile  <-- Your modified file
    ```
**结果：**构建时，你的 Makefile 将覆盖原始文件。

---

<a name="example-2-native-kernel-patching-recommended-method-"></a>
### 示例 2：用原生机制为内核打补丁（推荐）🔥
**任务：**给 Linux 内核添加对一款新闪存芯片的支持。
**方法：**使用 OpenWrt 内置构建机制，不必写脚本。

OpenWrt 会自动在 `target/linux` 下的 `patches-x.x` 目录查找 `.patch`。只需把文件放进去即可。

1.  确认架构（例如 `ramips`）和内核版本（例如 `5.10`）。
2.  在源码树中，目标目录为 `target/linux/ramips/patches-5.10/`。
3.  创建以下目录结构：
    ```text
    custom_patches/
    └── my_profile/
        └── target/
            └── linux/
                └── ramips/
                    └── patches-5.10/
                        └── 999-add-new-flash.patch
    ```
**结果：**准备内核时，OpenWrt 构建系统会识别该文件，并用标准工具（`quilt` 或 `patch`）应用补丁。

---

<a name="example-3-applying-a-patch-via-hooks-advanced-scenario"></a>
### 示例 3：通过钩子应用补丁（进阶场景）
**任务：**在系统源码根目录应用需要特殊逻辑的复杂补丁，或者绕开 OpenWrt 的默认目录约定。

1.  将补丁放到该配置的补丁目录根部：
    ```text
    custom_patches/
    └── my_profile/
        └── 001-complex-fix.patch
    ```
2.  构建开始后，补丁会出现在 OpenWrt 源码根目录：`/home/build/openwrt/001-complex-fix.patch`。
3.  用 `custom_files/my_profile/hooks.sh` 应用补丁：
    ```bash
    #!/bin/bash
    # hooks.sh is executed in the /home/build/openwrt root directory
    echo "Applying manual patch..."
    patch -p1 < 001-complex-fix.patch
    ```

---

<a name="5-frequently-asked-questions-faq"></a>
## 5. 常见问题

**问：`custom_files` 与 `custom_patches` 有什么区别？**
*   **`custom_files`** 中的文件将进入**最终固件镜像**，例如路由器上的 `/etc/config/network`。这些文件在 `hooks.sh` 之前覆盖到目标位置；钩子还可生成其他固件文件。
*   **`custom_patches`** 用来更改 OpenWrt 的**源代码**，例如 C/C++ 源文件和 Makefile。这些文件在开始编译*之前*覆盖到源码树。

**问：修改补丁后要运行 `make clean` 吗？**
*   建议这样做。更改内核补丁或核心软件包后，可以执行**软清理**（菜单 → 维护 → 软清理），让 OpenWrt 重新构建修改过的组件。

**问：如何给补丁文件命名？**
*   示例 2 的原生打补丁机制很看重文件名。OpenWrt 按字母顺序应用补丁：
    *   `0xx-`：OpenWrt 开发者提供的补丁。
    *   `9xx-`：用户自定义补丁。建议用 `999-my-fix.patch` 这类前缀，让它最后应用。

**问：带补丁构建时遇到 `mkdir: cannot create directory '/tmp_patches': Permission denied` 怎么办？**
*   新版构建器已经修复这个问题，并以正确权限应用补丁。请从 [Releases](https://github.com/iqubik/routerFW/releases) 或项目仓库更新到最新版本。
# checksum:MD5=57ae56a6b83fcd3e269c1068fe3ee152