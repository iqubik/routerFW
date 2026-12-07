<p align="center">
  <a href="index.md">🇷🇺 Русский</a> | <a href="index.en.md">🇺🇸 English</a> | <a href="index.fa.md" lang="fa">فارسی</a> | <b lang="zh-Hans">简体中文</b>
</p>

---

# OpenWrt 通用构建器教程

本系列从基础入门到进阶技巧，帮助你掌握通用构建器。

## 目录

1. [**第 1 课：构建器入门**](./01-introduction.zh.md)：了解工具的用途、解决的问题和主要优点。
2. [**第 2 课：路由器设置的数字孪生**](./02-digital-twin.zh.md)：实际演示如何把路由器配置整理成可复用的配置和固件构建。
3. [**第 3 课：从源码构建，获得最大控制权**](./03-source-build.zh.md)：通过实际案例掌握 `Source Builder` 模式，使用 `defconfig` 和 `menuconfig` 处理复杂构建。
4. [**第 4 课：进阶源码模式：补丁、调整和自定义软件包**](./04-adv-source-build.zh.md)：处理 `vermagic`、应用补丁、从源码加入第三方程序并管理 feeds。
5. [**第 5 课：进阶源码补丁系统**](./05-patch-sys.zh.md)：使用镜像覆盖层直接修改 OpenWrt 源码，自定义构建。
6. [**第 6 课：刷写 RAX3000M eMMC**](./06-rax3000m-emmc-flash.zh.md)：手动布置 GPT、配置 bootenv、通过 SSH 写入分区，以及排查 overlay 和 U-Boot 问题。
7. [**第 7 课：故障排除与常见问题**](./07-troubleshooting-faq.zh.md)：构建限制（zapret/nfqws）、设备提示与相关课程。
8. [**第 8 课：在 Image Builder 中嵌入 APK/IPK**](./08-ib-apk-import-embed.zh.md)：在 IB 模式下加入自定义软件包，自动验证 APK 文件名，处理 noarch/all 架构，并使用 APK 扫描器。
9. [**第 9 课：文件权限**](./09-file-permissions.zh.md)：管理固件覆盖层及容器中的文件权限。

## 项目架构

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg">
  <img alt="版本俄罗斯方块：架构模块随发布日期演变" src="https://raw.githubusercontent.com/iqubik/routerFW/output/architecture-tetris.svg" width="800" height="160">
</picture>

* [**架构与流程**](./ARCHITECTURE_zh.md)：涵盖所有构建阶段的文本图。
* [**Mermaid 流程图**](./ARCHITECTURE_diagram_zh.md)：启动、菜单、构建、清理和 Menuconfig 流程。
* [**项目发展地图**](./map.zh.md)：根据 CHANGELOG 整理的历史阶段、版本和增长图。

---

[**项目审计**](audit.zh.md)：仓库状况、约定和风险。
# checksum:MD5=4529569b88f112a9264b59d0a3ddabc1