<p align="center"><a href="09-file-permissions.md">🇷🇺 Русский</a> | <a href="09-file-permissions.en.md">🇺🇸 English</a> | <a href="09-file-permissions.fa.md">فارسی</a> | <b>简体中文</b></p>

<a name="lesson-9-custom_files-permission-policy-ib--sb"></a>
# 第 9 课：`custom_files` 权限策略（IB / SB）

<a name="purpose"></a>
## 用途

Windows/NTFS 绑定挂载经常把文件和目录显示为 `0777`。以往 Image Builder 的 `cp -a` 和 Source Builder 的 `rsync -a` 可能把这些权限带入 SquashFS。现在 IB 和 SB 共用 `system/overlay_permissions.sh` 中的**同一策略**，并在 `make image` 或写入 SB 的 `files/` 前**仅处理 `custom_files/<profile>` 的临时暂存副本**，不修改宿主机原文件。如果权限策略无效，SB 在删除持久工作目录中以往受管理的文件**之前**就会停止。

| 最终 rootfs 中的路径或用途 | 默认权限 |
|---|---|
| 普通文件（包括位于非可执行目录中的 `.sh`） | `0644` |
| 普通目录 | `0755` |
| `/root` | `0750` |
| `/root/.ssh/`、`/etc/dropbear/`、`/etc/ssl/private/`、`/etc/wireguard/` 及其子目录 | `0700` |
| SSH 私钥、`authorized_keys`、Dropbear 主机密钥、`/etc/shadow`、`/etc/gshadow`、PPP 密钥和私有目录内的文件 | `0600` |
| 公钥 `/root/.ssh/*.pub` | `0644` |
| `/etc/uci-defaults/*`、`/etc/hotplug.d/*` | `0644`（OpenWrt 用 source 读取这些脚本，无须执行位） |
| `/etc/init.d/*`、`/etc/rc.button/*`、`/etc/rc.local`，以及 `/bin`、`/sbin`、`/usr/bin`、`/usr/sbin` 下的程序 | `0755` |

**不能仅凭 `.sh` 扩展名就赋予执行权限。**OpenWrt 既有可执行脚本，也有由 shell 读取的脚本。策略不会对上游 OpenWrt 文件及 `.apk` 或 `.ipk` 的内容递归执行 chmod。

<a name="explicit-overrides"></a>
## 显式覆盖权限

需要不同权限时，创建 UTF-8 文本文件 `custom_files/<profile>/.routerfw-permissions`（支持 LF 和 CRLF）：

```text
# MODE /absolute/path/in/router/rootfs
0600 /etc/config/my-private-service
0750 /etc/my-private-service
0755 /opt/my-app/launch.sh
0640 /etc/routerfw/with space.txt
```

每行指定 `custom_files` 中**已有的、精确匹配的路径**。开头的 `/` 可省略。权限必须用四位八进制表示，不得含特殊位或全局写权限。目录必须允许属主读取和遍历，普通文件必须允许属主读取。重复项、`..`、链接、缺失路径及格式错误都会使构建失败，不会被静默忽略。`.routerfw-permissions` 和 `hooks.sh` 不进入固件。`0777` 不被接受。

* 即便文件内容未变，仅权限发生变化，也会在下一次 SB 增量构建时生效。
* 不要把机密嵌入公开分发的固件。`0600` 限制无特权用户在设备上的访问，但**任何拿到固件镜像的人仍可读取原始字节**。
* 普通 `custom_files` 中不允许符号链接、FIFO、套接字和设备节点。需要用正规软件包来封装这些文件。
* 独立执行的 `hooks.sh` 可在权限规范化之后创建或修改 `files/` 下的路径。**此策略不管钩子生成的文件**，钩子必须自行设置合适的权限。
* OpenWrt 的常规镜像构建按惯例分配 `root:root` 属主。此策略只设置权限位，不运行 `chown`。

<a name="verification"></a>
## 验证

检查 `sysupgrade.itb` 中实际的 SquashFS：`/etc/routerfw/overlay-probe.txt` 应为 `0644`，`/etc/routerfw/` 应为 `0755`，`/etc/uci-defaults/99-permissions.sh` 应为 `0644`。对已有固件必须重新构建才会生效。验证 SB 从启用到停用（ON → OFF）及从 v1 到 v2 的增量行为时，请保留持久 Docker 卷。

离线测试：`python3 -B -m unittest tests.test_overlay_permissions` 和 `bash tests/test_src_builder_lifecycle.sh`。`_packer.sh` 与 `_packer.bat` 都会把共享策略模块和本文档打进所分发的 `_unpacker` 资源中。
# checksum:MD5=a0706b14c1fcd04a8cc40ae05156667a