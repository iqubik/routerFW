# file docs\06-rax3000m-emmc-flash.zh.md

<p align="center">
  <a href="06-rax3000m-emmc-flash.md"><b>🇷🇺 Русский</b></a> | <a href="06-rax3000m-emmc-flash.en.md"><b>🇺🇸 English</b></a> | <a href="06-rax3000m-emmc-flash.fa.md"><b>فارسی</b></a> | <b>简体中文</b>
</p>

---

<a name="lesson-6-flashing-rax3000m-emmc-manual-partitioning"></a>
# 第 6 课：刷入 RAX3000M eMMC（手动分区）

**目标：**标准 sysupgrade 无法使用时，逐步为 RAX3000M eMMC 型号安装固件，包括 Padavanonly 固件。将设置合适的 GPT 分区布局和 U-Boot 环境，并通过 SSH 把数据写到分区。

> **警告：**使用 `dd` 对 eMMC 执行的任何操作都有风险。写错一个数字就可能导致设备变砖。手动安装前请备份，并准备好 UART 访问方式。

---

<a name="when-this-is-needed"></a>
## 何时需要手动安装？

*   设备没有所需的自定义 GPT 布局（例如仍运行原版 OpenWrt 或 Keenetic），因此 sysupgrade 拒绝安装镜像。
*   从其他固件（OpenWrt、ImmortalWrt、Keenetic）切换到 Padavanonly 或需要专用分区布局的其他构建。

**Keenetic → Padavanonly：**先按官方指南安装原版 OpenWrt，再按下面的步骤安装到 eMMC。

---

<a name="limitations-and-risks"></a>
## 限制和风险

*   **eMMC：**数据直接写入非易失存储器。偏移或分区选错都可能损坏设备。
*   **`dd`：**反复核对设备（`lsblk`）、文件名以及 `seek` 和 `count` 的值。
*   **UART：**首次手动安装时，建议保证能访问 U-Boot 控制台，以便故障时恢复环境变量。
*   **备份：**如果条件允许，保存完整的 eMMC 镜像，至少也要备份包含 Wi‑Fi 校准数据的 `factory` 分区。

---

<a name="required-files"></a>
## 所需文件

准备以下文件，并上传到路由器的 `/tmp`（例如使用 WinSCP）：

*   **GPT：**可选择标准分区表或带 2 GB swap 的分区表。可从 4pda 讨论获取文件，也可用 [bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) 生成。下面命令以带 swap 的 `gpt-rax3000m-emmc-swap.bin` 为例；不带 swap 的文件名不同（例如 `gpt-rax3000m-emmc.bin`），dd 命令中的 `seek` 值不变。
*   **引导程序（FIP）：**`u-boot.fip`，来自自行构建的产物或 [bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) 仓库。
*   **内核和 rootfs：**`kernel.bin` 和 `rootfs.bin`，用 7z 等归档工具从 sysupgrade 镜像提取。

确认系统将 eMMC 识别为 `mmcblk0`：

```bash
lsblk
```

---

<a name="step-0-bootenv-u-boot-setup"></a>
## 第 0 步：设置 U-Boot 环境

`bootargs` 或 `bootcmd` 不正确时，路由器无法启动新固件。

<a name="install-tools"></a>
### 安装工具

```bash
opkg update
opkg install uboot-envtools
```

<a name="fw_env-configuration"></a>
### 配置 fw_env

告诉工具 U-Boot 环境的存储位置：

```bash
echo "/dev/mmcblk0p1 0x0 0x80000" > /etc/fw_env.config
```

检查：

```bash
fw_printenv
```

能输出环境变量后，再进行写入。

<a name="set-boot-variables"></a>
### 设置引导变量

```bash
fw_setenv bootargs "console=ttyS0,115200 root=/dev/mmcblk0p5 rootwait"
fw_setenv bootcmd 'mmc dev 0; gpt setenv mmc 0 kernel; mmc read ${loadaddr} ${gpt_part_addr} ${gpt_part_size}; bootm ${loadaddr}'
```

核验：

```bash
fw_printenv bootargs
fw_printenv bootcmd
```

输出应显示正确的字符串，包括 `${loadaddr}`，且不得有空字段。

---

<a name="step-1-writing-data"></a>
## 第 1 步：写入数据

文件名和 `seek` 值必须与你的 GPT 及置顶说明一致。以下是 RAX3000M eMMC 的常用值。

**写入分区表（GPT）：**

```bash
dd if=/tmp/gpt-rax3000m-emmc-swap.bin of=/dev/mmcblk0 bs=512 count=34 conv=notrunc
```

**写入引导程序（U-Boot / FIP）：**

```bash
dd if=/tmp/u-boot.fip of=/dev/mmcblk0 bs=512 seek=13312 conv=notrunc
```

**写入内核：**

```bash
dd if=/tmp/kernel.bin of=/dev/mmcblk0 bs=512 seek=21504 conv=notrunc
```

**写入 rootfs：**

```bash
dd if=/tmp/rootfs.bin of=/dev/mmcblk0 bs=512 seek=152576 conv=notrunc
```

---

<a name="step-2-finalization"></a>
## 第 2 步：收尾

同步写入并重启：

```bash
sync
```

等待数秒。如果使用带 swap 的布局：

```bash
mkswap /dev/mmcblk0p7
```

然后：

```bash
reboot
```

首次启动可能较慢，因为系统要初始化分区。成功启动后，建议用完整版固件归档中实际的 sysupgrade 镜像再升级，以使用匹配的 vermagic 和镜像组合。

---

<a name="troubleshooting"></a>
## 故障排查

<a name="settings-do-not-persist-overlay-not-mounted"></a>
### 设置无法保留（overlay 未挂载）

如果每次重启后设置都被重置，overlay 分区（`/dev/mmcblk0p6`）的文件系统大小可能与新的 GPT 不匹配。系统不会挂载无效分区。

**“破坏法”**（无法进入 Failsafe 时）：清空分区头，让系统下次启动时将其视为空分区并重新格式化。

通过 SSH 执行：

```bash
dd if=/dev/zero of=/dev/mmcblk0p6 bs=4096 count=100 conv=notrunc
reboot -f
```

启动后会重新建立 overlay。如果 GPT 带 swap，还要重新配置 swap：

```bash
mkswap /dev/mmcblk0p7
uci set fstab.@swap[-1]=swap
uci set fstab.@swap[-1].device='/dev/mmcblk0p7'
uci set fstab.@swap[-1].enabled='1'
uci commit fstab
/etc/init.d/fstab boot
```

<a name="router-does-not-boot-u-boot-console-available-uart"></a>
### 路由器无法启动，但可用 UART 访问 U-Boot

如果引导配置丢失，在 U-Boot 中手动设置参数：

```
setenv bootargs "console=ttyS0,115200 root=/dev/mmcblk0p5 rootwait"
setenv bootcmd "mmc dev 0; gpt setenv mmc 0 kernel; mmc read ${loadaddr} ${gpt_part_addr} ${gpt_part_size}; bootm ${loadaddr}"
saveenv
reset
```

<a name="useful-commands"></a>
### 常用命令

**从完整备份提取 `factory` 分区（校准数据）：**

```bash
zcat full_backup.img.gz | dd of=factory.bin bs=512 skip=$((0x2400)) count=$((0x1000)) status=progress
```

**比较文件与分区的散列值（以 factory 为例）：**

```bash
sha256sum /tmp/factory.bin
dd if=/dev/mmcblk0p2 bs=2M count=1 | sha256sum
```

---

<a name="see-also"></a>
## 延伸阅读

*   **GPT 生成器：**[bl-mt798x-dhcpd](https://github.com/Yuzhii0718/bl-mt798x-dhcpd) 可生成自定义布局，包括带 swap 的布局。
*   **预制镜像与构建：**请看 4pda 讨论和 [Releases](https://github.com/iqubik/routerFW/releases)。要定制，请使用 [RouterFW 构建器](https://github.com/iqubik/routerFW)并参阅[第 3 课](03-source-build.zh.md)。

返回[教程目录](index.zh.md)。
# checksum:MD5=c1ae0f7be617e37d8fb6d118f438a32e