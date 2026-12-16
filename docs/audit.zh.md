[Русский](audit.md#аудит-проекта-routerfw) | [English](audit.md#routerfw-project-audit) | [فارسی](audit.fa.md) | **简体中文**

# routerFW 项目审计

**快照版本：** `system/version.env` 中的 `4.71`\
**审计日期：** 2026-11-11\
**范围：** 根目录源码、文档、代理规则以及当时的 CI 工作流。未检查私有目录 `custom_*`、`src_packages` 和 `firmware_output` 的内容。

本文是特定日期的验证快照，并不保证仓库没有缺陷。当前行为以源码和 `.github/workflows/tests.yml` 为准，历史变更见 `CHANGELOG.md`。

## 一致性检查

| 范围 | 观察结果 | 状态 |
|---|---|---|
| 版本 | `system/version.env` 定义 4.71；两个宿主构建器及 README 均已同步 | 通过 |
| 平台 | Windows 使用 Batch/PowerShell 宿主层；Linux 使用 Bash；耗时的构建任务在容器内运行 | 通过 |
| 容器运行时 | Docker 和 Podman；支持 `auto`、`--runtime`、`-r` 及 WSL `.exe` 桥接 | 通过 |
| Image Builder 镜像 | 现代版 Ubuntu 24.04；旧版 Ubuntu 20.04 | 已核对 Dockerfile |
| Source Builder 镜像 | 现代版 Ubuntu 24.04；旧版 Ubuntu 18.04 | 已核对 Dockerfile |
| Compose | Docker Compose 基础文件，加上 IB/SB 各自独立的 Podman 覆盖文件 | 通过 |
| 批量构建 | `build-all` 仅支持 IB；Bash 并行，Windows 命令行顺序执行，菜单 A 最多并行六项；SB 拒绝此命令 | 已核对两个构建器 |
| 清理 | 菜单和 CLI 均禁用 Docker/Podman 全局 prune | 通过 |
| 配置 | 共用 `.conf` 模型；支持迁移旧字段 `PKGS` / `EXTRA_IMAGE_NAME` | 通过 |
| 私有数据 | `custom_files`、`custom_packages`、`src_packages`、`custom_patches` 不纳入日常 AI 分析 | 规则保留 |
| 文档 | README、架构、流程图、项目地图、审计、发布草稿和代理说明均已更新至 4.71 | 本快照 |

## 当时的 CI 覆盖范围

来源：`.github/workflows/tests.yml`。

**Linux 作业：** 检查构建器、打包器、解包器、测试器、`system/*.sh` 和自定义 shell 脚本的 Bash 语法；运行 ShellCheck；检查俄文与英文的本地化键、版本、BOM、禁止全局 prune、Linux 打包确定性、完整的 `scripts/tester.sh` 以及 Linux 解包器冒烟测试。

**Windows 作业：** Windows 打包器冒烟与确定性检查、完整的 `scripts/tester.bat`、Windows 解包器冒烟，以及拒绝损坏载荷的冒烟测试。

**边界：** 当时的工作流不构建真实设备固件，也没有单独的 Docker/Podman 容器构建冒烟作业。CI 通过只证明上述检查通过。

4.71 版本记录了 53 项通过的 Windows 测试。测试覆盖 Docker/Podman × Compose 插件/独立程序的 16 种组合，验证参数传经 `CALL` 仍保持不变，但不启动容器。

## 文档必须保留的技术限制

- Source Builder 使用持久化工作目录、下载缓存和 CCache。这能加速重复构建，也使状态清理和同步变得重要。
- 受管理的 `custom_patches` 根据所有权清单同步：可以清除已从覆盖层移除、且未被修改的文件；未知文件或用户修改过的文件受到保护。
- `custom_files` 覆盖层在运行 hooks **之前**应用到 `files/`，不使用 `--delete`。hooks 写入 `files/` 的输出会保留，并在支持的所有权范围内跟踪。
- Source Builder 在下载和编译前探测存储，确认 `EROFS`/`EIO` 时会中止。其他并行编译错误会触发一次诊断性的 `make -j1 V=s` 重试（除非已选择 `debug`）；重试无法修复存储故障。
- 为允许本地未签名的 APK，Image Builder 在调用 make 时禁用 APK 签名检查；这一设置也影响从网络获取的 APK。
- feeds 根据仓库、提交和配置身份及 TTL 刷新（默认 24 小时）。这是新鲜度策略，不会严格锁定外部 feed 的提交。

## 本快照中的文档检查

- 移除了代理说明和审计中已过时的版本信息。
- 更正了 IB/SB 基础镜像说明。
- 更正了 `build-all` 和已禁用全局 prune 的说明。
- 对支持 Docker/Podman 的部分，不再只写 Docker。
- 更新了 APK 扫描器说明和课程链接。
- 同步了俄文/英文文档与 Mermaid 流程图。
- 两个打包器均包含 README 和索引所链接的 `docs/` 下全部 25 个 Markdown 文件。
- 打包往返测试改为验证教程、架构、流程图、项目地图和审计是否正确还原。
- 已检查更改文件的相对链接和校验和页脚。

**本审计未测试：** 真实固件构建、Windows 本地运行时、Docker/Podman 实际运行及本地 ShellCheck。构建器源码变更不属于本文范围。
# checksum:MD5=e2577fcff4a7c1c1db0b2ecf0c89d016