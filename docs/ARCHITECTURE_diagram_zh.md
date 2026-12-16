# file: docs/ARCHITECTURE_diagram_zh.md
<p align="center">
  <a href="ARCHITECTURE_diagram_ru.md">🇷🇺 Русский</a> | <a href="ARCHITECTURE_diagram_en.md">🇺🇸 English</a> | <a href="ARCHITECTURE_diagram_fa.md">فارسی</a> | <b>简体中文</b>
</p>

---

# routerFW：流程图

> 版本：4.80。简体中文图集。
>
> 文本说明：[简体中文架构](ARCHITECTURE_zh.md)；[俄文流程图](ARCHITECTURE_diagram_ru.md)。

---

## 1. 启动顺序

> **平台：** 展示 _Builder.sh / _Builder.bat 共用流程。Bash 使用清理 trap；Windows 使用 _unpacker.bat 和 PowerShell 辅助工具。运行时逻辑共用：`auto`、`docker`、`podman`。

```mermaid
flowchart TD
    START([_Builder.sh / _Builder.bat]) --> TRAP["Bash: trap EXIT → cleanup_runtime\nSIGINT / SIGTERM → cleanup_interrupt"]
    TRAP --> COLORS[ANSI 颜色\nC_KEY, C_LBL, C_ERR, C_RST...]
    COLORS --> LANG_DET[语言检测\n识别 FA/ZH 本地化标识；RU 加权\nWSL：Get-WinSystemLocale → SYS_LANG]
    LANG_DET --> LOAD_LANG["system/lang: ru.env, en.env, fa.env, zh.env → L_*, H_*"]
    LOAD_LANG --> LANG_OUT[打印识别结果\n分数与判定]
    LANG_OUT --> RUNTIME_PARSE[解析运行时\nROUTERFW_RUNTIME / --runtime / -r\nauto, docker, podman]
    RUNTIME_PARSE --> RUNTIME_RESOLVE{resolve_runtime\nDocker 或 Podman Compose？}
    RUNTIME_RESOLVE --> |否| EXIT_RUNTIME[运行时错误\nread, exit 1]
    RUNTIME_RESOLVE --> |是| DOCKER_CFG{运行时是 Docker？}
    DOCKER_CFG --> |是| DOCKER_FIX["Bash + 原生 Docker：临时 DOCKER_CONFIG\n已有 config.json：主机 python3 去除 auths、credsStore、credHelpers"]
    DOCKER_CFG --> |否| UNPACK_NEED{需要解包？\n首次启动 / 修复 / 缺少核心文件}
    DOCKER_FIX --> UNPACK_NEED
    UNPACK_NEED --> |是| RUN_UNPACK["_unpacker.sh / _unpacker.bat<br/>由解包器选择模式"]
    MANUAL_UNPACK["直接运行新解包器"] --> UNPACK_ROUTE{"识别安装"}
    UNPACK_ROUTE --> |未安装| UNPACK_FRESH["安装完整发行包"]
    UNPACK_ROUTE --> |同一版本| UNPACK_REPAIR["补齐程序文件<br/>personal.flag 保留已有配置"]
    UNPACK_ROUTE --> |可识别的旧版| UNPACK_UPGRADE["列出程序文件更新计划<br/>有冲突：B 备份并替换，或取消"]
    UNPACK_UPGRADE --> |无冲突或按 B| UNPACK_APPLY["备份并记录更改<br/>仅追加缺少的 SRC_PREBUILT*"]
    UNPACK_UPGRADE --> |取消| UNPACK_CANCEL["不作更改"]
    UNPACK_ROUTE --> |升级未完成| UNPACK_RECOVER["按事务日志完成或回退"]
    UNPACK_ROUTE --> |无法识别安装或已是较新版本| UNPACK_REJECT["保持安装原样"]
    UNPACK_NEED --> |否| INIT_DIRS
    RUN_UNPACK --> INIT_DIRS["check_dir\nprofiles, custom_files, firmware_output\ncustom_packages, src_packages, custom_patches\n+ imagebuilder/, sourcebuilder/\n+ imagebuilder/<id>, sourcebuilder/<id>"]
    INIT_DIRS --> PATCH_ARCH[patch_architectures\n仅处理缺少 SRC_ARCH 的配置]
    PATCH_ARCH --> MIGRATE[migrate_profile_vars\nPKGS→IMAGE_PKGS\nEXTRA_IMAGE_NAME→IMAGE_EXTRA_NAME]
    MIGRATE --> MENU_LOOP[while true：绘制菜单]
```

---

## 2. 主菜单的所有选项

```mermaid
flowchart TD
    MENU([主菜单\n表格：配置和 F,P,S,M,H,X,OI,OS\n重绘时初始化各配置目录\ncreate_perms_script])
    MENU --> CHOICE{用户输入}

    CHOICE --> |0| EXIT[退出确认\nY/n, sleep 3, exit 0]
    CHOICE --> |M| SWITCH[BUILD_MODE =\nIMAGE ↔ SOURCE]
    SWITCH --> MENU

    CHOICE --> |E| E_LIST[编辑：按编号列出配置]
    E_LIST --> E_ID{编号 1..N 或 0}
    E_ID --> |0| MENU
    E_ID --> |1..N| E_ANALYZE[分析 custom_files\ncustom_packages、src_packages\n及 SB/IB 输出]
    E_ANALYZE --> E_EDIT["$EDITOR (nano)\nprofiles/<id>.conf"]
    E_EDIT --> MENU

    CHOICE --> |A| A_MODE{是否为 IMAGE 模式？}
    A_MODE --> |否| A_BLOCKED[Source 禁用 build-all\n返回菜单]
    A_MODE --> |是| A_RUN["BAT / SH：并发数<br/>Enter → ROUTERFW_JOBS 或 6；0 → 返回"]
    A_RUN --> |0| MENU
    A_RUN --> |1…N| A_PREP["准备 modern / legacy 镜像<br/>firmware_output/.build_logs/"]
    A_PREP --> A_WAIT["构建中、排队中、每项结果和用时<br/>profiles.tsv"]
    A_WAIT --> MENU

    CHOICE --> |K| K_CHECK{是否为 SOURCE 模式？}
    K_CHECK --> |否| MENU
    K_CHECK --> |是| K_LIST[Menuconfig：列出配置]
    K_LIST --> K_ID{编号或 0}
    K_ID --> |0| MENU
    K_ID --> |1..N| K_MC[run_menuconfig\n是否应用 manual_config？]
    K_MC --> MENU

    CHOICE --> |I| I_CHECK{是否为 SOURCE？}
    I_CHECK --> |否| MENU
    I_CHECK --> |是| I_LIST[导入 IPK/APK：列出配置]
    I_LIST --> I_ID{ID}
    I_ID --> |0| MENU
    I_ID --> |1..N| I_RUN[import_ipk: .sh p_id p_arch / .ps1 -ProfileID -TargetArch\ncustom_packages → src_packages]
    I_ID --> |A| I_ALL["为所有配置导入软件包，逐个配置确认"]
    I_ALL --> PACKAGE_TOTALS["汇总配置与软件包结果"]
    PACKAGE_TOTALS --> MENU
    I_RUN --> MENU

    CHOICE --> |W| W_RUN[create_profile.sh / .ps1\n向导生成 profiles/name.conf\n0 退出]
    W_RUN --> MENU

    CHOICE --> |C| CLEAN_WIZ[清理向导\n见图 4]
    CLEAN_WIZ --> MENU

    CHOICE --> |F| F_RUN[检查全部\n更新解包器文件的 checksum:MD5]
    F_RUN --> MENU

    CHOICE --> |P| P_RUN["_packer.bat / _packer.sh"]
    P_RUN --> MENU
    CHOICE --> |T| T_RUN["scripts/testgate.bat (Windows / WSL)"]
    CHOICE --> |Z| Z_RUN["scripts/firmware-check.bat / .sh"]
    T_RUN & Z_RUN --> MENU
    T_RUN & Z_RUN --> |启动脚本缺失| TOOL_MISSING["无效操作"]
    TOOL_MISSING --> MENU

    CHOICE --> |S| S_CHECK2{是否为 IMAGE 模式？}
    S_CHECK2 --> |否| MENU
    S_CHECK2 --> |是| S_LIST2[APK 扫描器：列出配置]
    S_LIST2 --> S_ID2{ID}
    S_ID2 --> |0| MENU
    S_ID2 --> |A| S_ALL2["所有配置：只读检查，不重命名"]
    S_ALL2 --> PACKAGE_TOTALS
    S_ID2 --> |1..N| S_RUN2[apk_scanner: .sh p_id p_arch / .ps1 -ProfileID -TargetArch -Lang\n验证并重命名]
    S_RUN2 --> MENU

    CHOICE --> |有效编号 1..N| BUILD[build_routine\n配置 N\n参见图 3]
    BUILD --> MENU

    CHOICE --> |无效输入| ERR[L_ERR_INPUT\nsleep 1]
    ERR --> MENU
```

<a name="command-line-interface-windows"></a>

### 命令行界面（Windows）

带参数运行时，在初始化及生成配置列表后直接执行操作，不进入交互菜单。

**构建模式（Image Builder / Source Builder）：**
- **命令前可选前缀：** `ib` 或 `image` 表示 Image Builder，`src` 或 `source` 表示 Source Builder；无前缀默认使用 **Image Builder**。
- **IB 构建配置 1：** `_Builder.bat ib build 1` 或 `_Builder.bat build 1`（默认 IB）。Linux 上以 `./_Builder.sh` 替换 `_Builder.bat`。
- **从源码构建配置 1：** `_Builder.bat src build 1`。
- **构建全部配置：** 仅支持 `_Builder.bat ib build-all`，拒绝 `src build-all`。
使用 `ib`/`src` 前缀在单条命令中选择模式。模式切换键 **M** 仅用于交互菜单。

**运行时：** `--runtime=auto|docker|podman`、`-r auto|docker|podman` 或 `ROUTERFW_RUNTIME`。`auto` 下如果 Docker 和 Podman 均可用，交互启动时会询问用户。WSL 上没有原生 CLI 时，Bash 可改用 `docker.exe` / `podman.exe`。

**界面语言：** `--lang=RU`、`--lang=EN`、`--lang=FA`、`--lang=ZH` 或 `-l RU`、`-l EN`、`-l FA`、`-l ZH`（命令行任意位置）。不传参数时自动识别。

| 命令 | 简写 | 参数 | 操作 |
|--------|--------|-----------|--------|
| `build` | `b` | \<id\>：编号或配置名 | 构建一个配置 |
| `build-all` | `a`、`all` | — | 仅 Image Builder；Bash 并行、Windows 命令行顺序执行，菜单 A 询问并行数（默认 6）；Source Builder 拒绝 |
| `edit` | `e` | [id] | 配置编辑器（无 id 时交互选择） |
| `menuconfig` | `k` | \<id\> | Menuconfig（仅 SOURCE） |
| `import` | `i` | \<id\> | 导入 IPK/APK（仅 SOURCE，自 v4.50 支持 APK） |
| `wizard` | `w` | — | 配置创建向导 |
| `clean` | `c` | [type] [target] | 清理：SRC 类型 1–6，IMG 类型 1–3；禁用全局 prune；目标为编号或 A |
| `state` | `s` | — | 配置状态表（F,P,S,M,H,X,OI,OS） |
| `check` | — | `<id>` | 添加或更新 profiles/ID.conf 的校验和 |
| `check-all` | — | — | 添加或更新所有解包器文件的 checksum:MD5 |
| `check-clear` | — | `[<id>]` | 清除全部文件或指定配置的 checksum:MD5 |
| `help` | `-h`、`--help` | — | 显示帮助并退出 |

**位置参数：** `_Builder.bat 2` 等同于 `build 2`（默认模式为 IB）。命令不区分大小写。

**示例：** `_Builder.bat build 1`、`_Builder.bat ib build 1`、`_Builder.bat src build 1`、`_Builder.bat ib build-all`、`_Builder.bat clean 2 3`、`_Builder.bat check 1`、`_Builder.bat check-all`、`_Builder.bat edit myrouter`、`_Builder.bat --help`。

**CLI 测试脚本：** `scripts/tester.bat` / `scripts/tester.sh` 带参数运行构建器并核对退出码和输出。只做安全检查，不执行真实构建、清理或 menuconfig。日志由 `.gitignore` 排除。

---

## 2.5. APK 扫描器：验证与重命名

```mermaid
flowchart TD
    S_START([APK 扫描器\napk_scanner.sh / .ps1])
    S_START --> S_LANG[语言：APK_SCANNER_LANG=RU/EN/FA/ZH\n或 -Lang 参数]
    S_LANG --> S_PARAMS[输入：PROFILE_ID、TARGET_ARCH]
    S_PARAMS --> S_SCAN{"custom_packages/<profile>/ 下有 *.apk？"}
    S_SCAN --> |否| S_EXIT_OK[静默退出，返回 0]
    S_SCAN --> |是| S_FOR[处理每个 APK]

    S_FOR --> S_DUMP["Docker / Podman: apk adbdump\n/data · WSL .exe: stdin"]
    S_DUMP --> S_PARSE{成功读取元数据？}
    S_PARSE --> |否| S_ERR["无法读取元数据"]
    S_PARSE --> |是| S_EXTRACT["name, version, arch"]

    S_EXTRACT --> S_ARCH{检查架构}
    S_ARCH --> |noarch/all| S_ARCH_UNIV["通用 → 正常"]
    S_ARCH --> |匹配| S_ARCH_OK["匹配 → 正常"]
    S_ARCH --> |不匹配| S_ARCH_WARN["告警\n不阻断"]

    S_ARCH_UNIV & S_ARCH_OK & S_ARCH_WARN --> S_NAME{文件名与元数据一致？}
    S_NAME --> |一致| S_NAME_OK["名称匹配 → 正常"]
    S_NAME --> |否| S_READ_ONLY{只读检查？}
    S_READ_ONLY --> |是| S_SKIP
    S_READ_ONLY --> |否| S_PROMPT["是否重命名？\nY/n"]
    S_PROMPT --> S_YES{Y?}
    S_YES --> |是| S_REN[mv / Rename-Item\n✓ 已重命名]
    S_YES --> |否| S_SKIP["已跳过\n→ 告警"]

    S_NAME_OK & S_REN & S_SKIP & S_ARCH_WARN & S_ERR --> S_SUMMARY["摘要：扫描 N 个\n重命名 M 个，告警 W 个"]
    S_SUMMARY --> S_EXIT{有告警或错误？}
    S_EXIT --> |否| S_EXIT_OK
    S_EXIT --> |是| S_EXIT_WARN[exit 1]
```

### 与 build_routine 集成（IB 模式）

```mermaid
flowchart TD
    BR_IB([build_routine\nIB 模式])
    BR_IB --> BR_ARCH["从 profiles/<id>.conf 提取 SRC_ARCH"]
    BR_ARCH --> BR_APK{"custom_packages/<profile>/ 中有 .apk 文件？"}
    BR_APK --> |否| BR_COMPOSE[run_compose up\n标准 IB 流程]
    BR_APK --> |是| BR_SCAN[运行 apk_scanner\nAPK_SCANNER_LANG=$SYS_LANG  sh\n-Lang !SYS_LANG!  bat]
    BR_SCAN --> BR_SCAN_EXIT{退出码？}
    BR_SCAN_EXIT --> |0| BR_COMPOSE
    BR_SCAN_EXIT --> |1| BR_PROMPT["继续构建？\nY/n"]
    BR_PROMPT --> BR_CONT{Y?}
    BR_CONT --> |是| BR_COMPOSE
    BR_CONT --> |否| BR_ABORT[中止，返回菜单]
```

### 主菜单 [S] 键

```mermaid
flowchart TD
    MENU([主菜单])
    MENU --> CHOICE{输入}
    CHOICE --> |S| S_CHECK{是否为 IMAGE 模式？}
    S_CHECK --> |否| S_NOAPK["扫描器只在 IB 模式下工作"]
    S_NOAPK --> MENU
    S_CHECK --> |是| S_LIST["列表中选择配置编号"]
    S_LIST --> S_ID{ID}
    S_ID --> |0| MENU
    S_ID --> |A| S_ALL["所有配置：只读检查，不重命名\n--check-only / -CheckOnly"]
    S_ALL --> S_TOTALS["汇总配置与软件包结果"]
    S_TOTALS --> MENU
    S_ID --> |1..N| S_RUN["apk_scanner: .sh p_id p_arch / .ps1 -ProfileID -TargetArch -Lang\ncustom_packages/<profile>/*.apk"]
    S_RUN --> S_RESULT{"退出码为 0 或 1？\n显示摘要"}
    S_RESULT --> MENU
```

---

## 3. 构建过程及收尾操作

```mermaid
flowchart TD
    BR([build_routine\nprofile.conf])
    BR --> READ_PROFILE["读取 IMAGE 或 SRC 配置变量"]
    READ_PROFILE --> LEGACY{"旧版检查：URL 含 17/18/19，或分支含 19.07/18.06？"}
    LEGACY --> |旧版 img| OLD_IMG["builder-oldwrt\nUbuntu 20.04"]
    LEGACY --> |现代 img| NEW_IMG["builder-openwrt\nUbuntu 24.04"]
    LEGACY --> |旧版 src| OLD_SRC["builder-src-oldwrt\nUbuntu 18.04"]
    LEGACY --> |现代 src| NEW_SRC["builder-src-openwrt\nUbuntu 24.04"]

    OLD_IMG & NEW_IMG --> IB["ib_builder.sh\n卷：cache、ipk-cache\noverlay_files、input_packages"]
    IB --> IB_STEPS["下载或缓存 ImageBuilder\n解压并修正 OpenSSL\n复制 .ipk / .apk，设置 ROOTFS/KERNEL\nCUSTOM_KEYS、CUSTOM_REPOS\nmake image 最多两次"]
    IB_STEPS --> IB_OUT["复制至\nfirmware_output/imagebuilder/<id>/<ts>"]
    IB_OUT --> IB_CHOWN["根据运行时修复所有权\nHOST_OUTPUT_DIR"]
    IB_CHOWN --> BR_END([返回])

    OLD_SRC & NEW_SRC --> SB["src_builder.sh\n卷：workdir、dl-cache、ccache\npatches、overlay_files"]
    SB --> SB_CHECK["检查工作树和输入<br/>auto 模式切换钩子或补丁：准备新工作树，保留 dl 和 CCache"]
    SB_CHECK --> SB_GIT["Git: source-v1 / origin → checkout<br/>src_workdir.py sync → package/custom-imports/<br/>feeds → patches → files/ → hooks.sh"]
    SB_GIT --> SB_STEPS["make defconfig → Vermagic<br/>SRC_PREBUILT：预设配置 auto，向导 off<br/>按条件检查和准备 GCC / LLVM<br/>required：失败即停止，不回退<br/>make download → make -jN / debug: make -j1 V=s"]
    SB_STEPS --> SB_OUT["复制至\nfirmware_output/sourcebuilder/<id>/<ts>"]
    SB_OUT --> SB_CHOWN["根据运行时修复所有权\nHOST_OUTPUT_DIR"]
    SB_CHOWN --> SB_OK{"构建成功？"}
    SB_OK --> |否| SB_FATAL["L_BUILD_FATAL"]
    SB_FATAL --> SB_SHELL_Q2
    SB_OK --> |是| IB_TAR{"仅一个新输出？\nCONFIG_IB=y 且存在 ImageBuilder 归档？"}
    IB_TAR --> |是| SB_Q1["是否更新 IMAGEBUILDER_URL？y/N"]
    SB_Q1 --> SB_UPDATE{"Y?"}
    SB_UPDATE --> |是| SB_WRITE["编辑 profiles/<id>.conf\n添加或注释 IMAGEBUILDER_URL"]
    SB_UPDATE --> |否| SB_SHELL_Q2
    SB_WRITE --> SB_SHELL_Q2["留在容器内？Y/n"]
    IB_TAR --> |否| SB_SHELL_Q2
    SB_SHELL_Q2 --> SB_STAY{"Y?"}
    SB_STAY --> |是| SB_RUN["run_compose run\n--rm -it /bin/bash"]
    SB_STAY --> |否| BR_END
    SB_RUN --> BR_END
```

---

## 4. 清理向导

```mermaid
flowchart TD
    CW([cleanup_wizard\nBUILD_MODE])
    CW --> CW_MODE{BUILD_MODE?}
    CW_MODE --> |SOURCE| SRC_MENU[1=make clean\n2=src-workdir\n3=src-dl-cache\n4=src-ccache\n5=rm tmp\n6=完全重置\n9=禁用全局 prune\n0=返回]
    CW_MODE --> |IMAGE| IMG_MENU[1=imagebuilder-cache\n2=ipk-cache\n3=完全重置\n9=禁用全局 prune\n0=返回]

    SRC_MENU --> C_SEL[选择 1–6、9 或 0]
    IMG_MENU --> C_SEL
    C_SEL --> |0| CW_BACK([返回菜单])
    C_SEL --> |9| PRUNE[全局 prune 已禁用\n安全返回]
    PRUNE --> CW_BACK
    C_SEL --> |1–6 或 1–3| T_SEL[目标：配置编号\n或 A = 全部]
    T_SEL --> REL[release_locks\ntarget_id]
    REL --> ALL_OK{是否选择全部？}
    ALL_OK --> |是且选 1 或 5| SOFT_ERR[L_CLEAN_SOFT_ALL_ERR\n只支持单个配置]
    SOFT_ERR --> CW_BACK
    ALL_OK --> |否或选 2、3、4、6| EXEC
    T_SEL --> EXEC{操作}

    EXEC --> |SRC 1| SRC_SOFT[run_compose run\nmake clean]
    EXEC --> |SRC 2| SRC_WORK[cleanup_logic\nsrc-workdir]
    EXEC --> |SRC 3| SRC_DL[cleanup_logic\nsrc-dl-cache]
    EXEC --> |SRC 4| SRC_CC[cleanup_logic\nsrc-ccache]
    EXEC --> |SRC 5| SRC_TMP[run_compose run\nrm -rf tmp/]
    EXEC --> |SRC 6| SRC_FULL[workdir+dl+ccache\nrm firmware_output/sourcebuilder/id]
    EXEC --> |IMG 1| IMG_SDK[cleanup_logic\nimagebuilder-cache]
    EXEC --> |IMG 2| IMG_IPK[cleanup_logic\nipk/apk-cache]
    EXEC --> |IMG 3| IMG_FULL[两个缓存\nrm firmware_output/imagebuilder/id]

    SRC_SOFT & SRC_WORK & SRC_DL & SRC_CC & SRC_TMP & SRC_FULL --> DONE[按 Enter]
    IMG_SDK & IMG_IPK & IMG_FULL --> DONE
    DONE --> CW_BACK
```

---

## 5. Menuconfig 流程

```mermaid
flowchart TD
    K_START([K → run_menuconfig\n配置])
    K_START --> K_GEN[在 firmware_output/sourcebuilder/id/\n生成 _menuconfig_runner.sh]
    K_GEN --> K_RUN[run_compose run\n--rm -it\n运行脚本]
    K_RUN --> K_RUNNER["src_workdir.py menu → package/custom-imports/<br/>feeds install -a → .config → make menuconfig<br/>make defconfig → diffconfig.sh → manual_config"]
    K_RUNNER --> K_OUT[退出容器]
    K_OUT --> K_HAVE{存在 manual_config？}
    K_HAVE --> |否| K_CLEAN[rm _menuconfig_runner.sh\n按 Enter]
    K_HAVE --> |是| K_APPLY[是否应用到配置？Y/n]
    K_APPLY --> K_YES{Y?}
    K_YES --> |是| K_PERL[SH: Perl / BAT: PowerShell — 用 替换配置中的 SRC_EXTRA_CONFIG\nmv manual_config → applied_config_ts.bak]
    K_YES --> |否| K_DISC[mv manual_config\n→ discarded_config_ts.bak]
    K_PERL --> K_CLEAN
    K_DISC --> K_CLEAN
    K_CLEAN --> K_END([返回主菜单])
```

---

## 图例（菜单状态表）

| 标记 | 含义 |
|--------|---------|
| F | custom_files/<id> 非空 |
| P | custom_packages/<id> 非空 |
| S | src_packages/<id> 非空 |
| M | 存在 manual_config（sourcebuilder/<id>） |
| H | custom_files/<id> 中存在 hooks.sh |
| X | custom_patches/<id> 非空 |
| OI | firmware_output/imagebuilder/<id> 中存在文件 |
| OS | firmware_output/sourcebuilder/<id> 中存在文件 |
# checksum:MD5=eee4c8c30100d348f67220997ff49ea7