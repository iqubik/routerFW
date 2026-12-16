# file docs\07-troubleshooting-faq.zh.md

<p align="center">
  <a href="07-troubleshooting-faq.md"><b>🇷🇺 Русский</b></a> | <a href="07-troubleshooting-faq.en.md"><b>🇺🇸 English</b></a> | <a href="07-troubleshooting-faq.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="troubleshooting-and-faq"></a>
# 第 7 课：故障排查与常见问题

本课介绍使用构建器或第三方构建时，固件构建和使用过程中常见的问题和限制。

---

<a name="build-limitations"></a>
## 构建限制

### Bash：`[ROUTERFW_RUNTIME] error=docker-config`

此错误发生在构建前。启动脚本为原生 `docker` 客户端生成不含镜像仓库凭据的临时配置。若 `${DOCKER_CONFIG:-$HOME/.docker}/config.json` 存在，请用 `command -v python3` 检查本机 Python，并确认配置可读且为合法 JSON 对象。确认 `${TMPDIR:-/tmp}` 可写。请勿删除或公开原始配置。在 WSL 下使用 `docker.exe` 时会跳过此步骤；该错误与构建容器内的 Python 无关。

<a name="source-builder-storage-failure-vs-compilation-error"></a>
### Source Builder：区分存储故障和编译错误

**症状：**出现 `make ... Error 1` 后，日志中还有 `Read-only file system`、`No space left on device`、`Input/output error`、无法写入 `/tmp` 或 Git 报错。仅凭 `Error 1` **不能**判定存储故障，也不能认定配置有误。

**Source Builder 的保护机制：**在 `make download`、编译之前，以及 `make` 失败后，构建器尝试在源码工作树、独立的 `dl` 卷、`/ccache`、`/tmp` 和 `/output` 中创建并删除临时文件。如果发现异常，会输出 `[BUILD INFRA]` 以及 `STORAGE_READONLY`、`STORAGE_NO_SPACE`、`STORAGE_IO_ERROR`、`PERMISSION_ERROR`、`STORAGE_PATH_MISSING` 或 `STORAGE_WRITE_ERROR`，一并附上 `df` 信息，**不做无效重试**。存储正常时仍保留常规的 `make -j1 V=s` 回退。不要用探测结果代替最初的 OpenWrt 日志：硬件或文件系统的瞬时故障不一定能在探测中重现。

**第一步：**保存完整日志，尤其是第一次失败**之前**的几百行。在宿主机上查看 `docker system df -v`（或 Podman 等效命令）、物理磁盘剩余空间，以及系统消息中是否出现 `I/O error`、`EXT4-fs error` 或 `Remounting filesystem read-only`。使用 Docker Desktop/WSL2 时也要检查 VHDX 存储。收集证据前不要运行 `docker compose down -v`、全局 `prune` 或 Docker Desktop 恢复出厂设置，否则可能丢失持久卷数据。只有剩余空间充足，不能排除文件系统受损。

<a name="sysupgradefactory-not-built-only-initramfs-and-other-devices-images-in-output"></a>
### 未生成 sysupgrade/factory：仅有 initramfs 及其他设备的镜像

**症状：**源码构建顺利结束，但结果目录没有你的设备对应的 `*-squashfs-sysupgrade.bin` 或 `*-squashfs-factory.bin`，只有 `*-initramfs-kernel.bin` 和元数据（manifest、buildinfo、sha256sums 等）。还可能出现**其他设备**（如 8dev_carambola2）的镜像，它们不该出现在单配置构建中。

**常见原因（8 MB 闪存）：**镜像（内核 + rootfs）超过设备容量限制。`mktplinkfw` 会打印类似 `[mktplinkfw] *** error: images are too big by 31811 bytes` 的信息，且不生成镜像文件。Makefile 将错误标记为 `(ignored)`，所以 `make` 不会失败，构建继续进行，但不会生成 sysupgrade/factory。

**如何排查：**构建结束后留在容器内，进入 `/home/build/openwrt` 并运行：
```bash
make target/linux/install -j1 V=s 2>&1 | tee /tmp/image_build.log
```
在日志里搜索 `mktplinkfw`、`too big`、`error`。提示中的超出字节数（“too big by X bytes”）就是至少需要缩减的大小。

**解决办法：**减少配置中的软件包，使镜像不超出闪存容量。例如 8 MB 设备可以将 luci 换成 luci-light、wpad-openssl 换成 wpad-basic-mbedtls，删去 USB／存储功能和较大的 LuCI 应用，刷机后或启用 extroot 后再安装 DOH 等扩展包。有 ccache 时，重复源码试构建较快。基础固件只放必需组件；如果使用 extroot，不必把所有软件塞进镜像，挂载 extroot 后再用 opkg 安装即可。

**如果产物中有其他设备的镜像（carambola 等）：**说明构建不限于你的配置。检查构建器版本（记录在 `system/version.env`），确认只选择了一个配置，并且配置只指向一台设备。正确的单配置构建只应包含该设备的 initramfs、factory 和 sysupgrade 镜像。

---

<a name="zapret--nfqws-does-not-work-on-custom-firmware"></a>
### Zapret / nfqws 无法在定制固件上运行

有些定制固件（包括使用非标准内核或软件包的构建）与 **zapret**（nfqws）不兼容：可能缺少 nfqueue 所需的软件包和 iptables 模块，也可能是它们与当前构建不兼容。因此，基于 zapret 的拦截功能无法工作。

**解决办法：**如果需要 zapret/nfqws，请用原版 OpenWrt，或者用构建器构建包含所需软件包和内核配置的固件。确认镜像中的 iptables、nfqueue 相关包及其版本正确。

---

<a name="device-tips"></a>
## 设备提示

<a name="rax3000m-emmc-faster-wifi-boot-30-s"></a>
### RAX3000M eMMC：缩短 Wi‑Fi 启动时间（约 30 秒）

一些构建（如 Padavanonly）可以加快 Wi‑Fi 就绪：手动指定 **Wi‑Fi 信道**，而不是选“自动”，驱动启动时只初始化一次，不再扫描 DFS 信道。启动时间可能从约 50 秒降到约 30 秒。有需要时可选用。

---

<a name="see-also"></a>
## 延伸阅读

*   应用补丁时遇到 **`/tmp_patches`: Permission denied**：见[第 5 课的常见问题](05-patch-sys.zh.md)。
*   选择预制固件还是构建器：见[第 1 课](01-introduction.zh.md)。
*   RAX3000M eMMC 安装及 overlay／U-Boot 问题：见[第 6 课](06-rax3000m-emmc-flash.zh.md)。

返回[教程目录](index.zh.md)。
# checksum:MD5=4529984f0586e4f252d484d22906f652