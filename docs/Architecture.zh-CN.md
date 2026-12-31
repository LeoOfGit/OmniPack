# OmniPack 架构与开发指南 (Architecture & AI Dev Guide)

本文档是一份详尽的系统架构说明。**如果你是正在协助人类开发者 AI 编程助手**，在进行任何代码重构或功能添加之前，请**务必仔细阅读本文件**，以理解项目的核心设计哲学和代码边界。

## 1. 核心设计原则

1. **薄窗口模式 (Thin Shell)**：主程序 `OmniPack.pyw` 仅作为最高层容器，处理标签页切换、UI 主题、以及全局状态恢复。它绝不能包含特定包管理器的业务逻辑。暴露 `--de-elevate` 供提权子进程秒级降权复用。
2. **环境中心化 (Environment-Centric)**：所有的包管理逻辑均围绕“环境”展开。
   - **Python (Pip)**：管理系统 Python 环境和用户定义的虚拟环境 (venv)。内置虚拟环境破损诊断（`is_broken`）与三合一迁移修复向导。
   - **NPM (Node)**：管理全局环境 (Global) 和用户定义的项目环境 (Local Projects)。支持 npm 与 pnpm 双后端，全局包混合扫描纳管与操作路由。
   - **WinGet (Windows)**：管理 Windows 操作系统的应用程序（合并为统一环境展示，支持系统级与用户级 Scope 标记与混合纳管）。
3. **架构对称性与环境大一统 (Symmetry & Unification)**：Pip、NPM 与 WinGet 模块在代码结构、逻辑流、数据模型和 UI 表现上必须保持高度对称。
   - **命名规范**: 遵循 `Subsystem -> Manager -> Panel -> Card` 的命名链路。
   - **环境同权**: 所有自动发现或手动添加的环境在配置文件中均作为等价项处理。程序仅在首次启动时推荐环境。用户拥有对所有环境（包括自动扫描出的）进行重命名、排序和永久删除的绝对权力。
   - **内核自管与双后端支持 (Engine Self-Management & Multi-Backend)**: 为了实现“零依赖”运行，程序采用级联式的 `uv` 与 `pnpm` 引擎寻找策略（用户指定 > bin > 系统 PATH > 常见应用路径），并通过异步 Worker 实现全自动安装部署与一键更新。
   - **更新语义分离 (Update Semantics Separation)**: “包更新”与“运行时更新”必须是两条独立链路。`⇧` 仅用于包更新，解释器/Node Runtime/WinGet 自身更新必须通过独立动作触发（如 Python 的 `Py`、Node 的 `Nd` 以及 WinGet 的 `Wg` / 运行时升级拦截）。
   - **版本来源一致性 (Version Source Consistency)**: Python 虚拟环境显示版本优先读取 `pyvenv.cfg`（`version` / `version_info`），避免系统解释器补丁升级后导致卡片误显示。Node.js 引入严格的 SemVer 2.0.0 规范比对与 dist-tags 动态感知。
   - **逻辑归一与工厂化**: 为了降低维护成本，复杂的 UI 交互逻辑（如环境管理页）采用工厂函数 (`_build_env_tab`) 配合**底层的元数据映射驱动 (Metadata-driven logic)**。通过 `_get_env_map` 模式将 Pip 与 NPM 的 Load、Sync、Remove、Process 操作彻底抽象归一。
   - **体验归一**: 用户在任何包管理标签页下的操作直觉应该是完全一致的（如：Outdated Only 过滤器、直接拖拽排序、右键快速管理、自适应任务监控浮窗）。
   - **设置页归一化与快捷操作**: 所有的设置项均通过统一的窗口管理。同时为了操作的高效性，主界面列表提供了底部的快速添加（➕ Add Environment）、环境卡片拖拽重排与右键菜单快速删除/编辑，设置页与主界面在此类操作上使用同一套底层的配置管理器逻辑，确保视觉平衡与交互动作的高度对称。
4. **提权卸载保障与双层调度体系 (De-elevation & Clean Uninstallation)**：
   - **管理员上下文冲突解决**：解决 WinGet 1.29+ 在提权（Administrator）运行时禁止卸载用户级程序的机制性障碍（错误码 `0x8A15007D`）。
   - **一级保障（ARP 原生卸载器解析）**：优先扫描 HKLM/HKCU 注册表，调用厂商原生卸载可执行文件（自动转译 MSI `/X`、适配静默开关、包裹 `start "" /wait` 终端同步），实现磁盘文件与注册表项的彻底清理。
   - **二级保障（Windows 令牌降权执行器 `core/de_elevate.py`）**：针对无注册表项的便携版应用，复制标准用户主令牌（`TokenLinkedToken` / `explorer.exe`），调用 `CreateProcessWithTokenW` 以普通权限执行 `winget uninstall`。
   - **UWP/MSIX 卸载重构**：自动调度 PowerShell `Remove-AppxPackage` 精准卸载用户级 UWP 应用。
5. **批量更新并发预下载流水线 (Concurrent Pre-Download)**：
   - 批量更新前通过 `WingetConcurrentDownloadWorker` 多线程并发预下载安装包与清单，后续在终端中以 `--manifest <path>` 本地清单模式静默执行，消除网络串行等待。
6. **运行宿主进程保护原则 (Self-Hosting Guard)**：
   - 源码模式运行时，通过 `is_self_hosting_env` 精确匹配正在托管 OmniPack 的虚拟环境并标注 `[当前宿主]`。更新宿主环境中的包或 Python 运行时时，先启动平台原生更新器，再退出 OmniPack；更新器等待进程结束后执行更新，并在成功后重新启动程序。其他可能覆盖或删除当前占用文件的操作仍会给出风险确认。
7. **跨平台原生倾向与运行时自愈 (Platform Agnostic & Auto-Setup)**：
   - **路径中立**: 禁止硬编码 `Scripts` 或 `python.exe`，必须通过 `core/utils.py` 的工具函数进行动态拼接（适配 `bin/python`）。
   - **跨平台运行时安装自愈**: 内置多平台运行时自动下载与静默/交互式部署逻辑。Windows 下支持通过 PowerShell 自动拉取 WinGet 及其安全依赖包；Linux 下支持使用 `uv` 极速安装 Python 并自动配置 Node.js 物理路径软链接；macOS 下支持下载官方 `.pkg` 安装包并流式拉起 GUI 安装器，实现运行环境的无感搭建。启动时后台异步自检并自动补齐缺损的 uv 与 pnpm 后端。
   - **执行安全**: 调用 subprocess 时必须手动处理 `creationflags`，确保在 Unix 下不会因为 Windows 特有常量导致 `AttributeError`。
   - **配置合规**:
     - Linux 优先遵循 `XDG_CONFIG_HOME`，缺省回退到 `~/.config/OmniPack`。
     - macOS 使用 `~/Library/Application Support/OmniPack`。
     - Windows：
       - **开发模式**：源码运行（.pyw）时配置写入工程根目录（仅 Windows）。
       - **便携模式** (Frozen)：默认写入 EXE 同级目录。
       - **安装模式** (Frozen)：若位于 `Program Files` 则自动切到 `AppData\Roaming`。
       - 可通过 `OMNIPACK_PORTABLE_CONFIG=1/0` 强制覆盖 Frozen 运行状态下的落点。
8. **基类驱动 (Base-Driven Inheritance)**：
   - **UI 层**: 继承 `ui/panels/base_panel.py`，由基类统一提供标准工具栏与自适应任务监控浮动面板（`TaskMonitorWidget`）。
   - **逻辑层**: 继承 `core/manager_base.py`，保持数据模型一致。共享 `managers/base_worker.py` 的异步指令执行逻辑。

---

## 2. 完整目录结构与职责说明

### /core - 数据模型与基础抽象
- `core/config.py` - 全局配置管理器。通过 `ConfigManager` 加载/保存 `AppConfig`，支持 `use_pnpm`、`pnpm_path`、`auto_install_missing_backends` 等持久化配置。
- `core/utils.py` - **跨平台工具函数集**。提供 `get_app_root()`、`is_admin()`、`get_persistent_root()`、`get_uv_path()`、`get_pnpm_path()`、`is_self_hosting_env()`、`extract_json_from_output()` 等基础能力。
- `core/backend_installer.py` - **后端全自动安装器**。支持通过官方脚本或 GitHub Releases 静默安装并配置 `uv` 和 `pnpm`。
- `core/de_elevate.py` - **Windows 令牌降权执行器**。基于 Win32 API（`GetTokenInformation` + `TokenLinkedToken` + `CreateProcessWithTokenW`）实现管理员提权进程下的非提权降级执行。
- `core/env_detector.py` - **环境探测引擎**。负责 Python/NPM 环境的智能识别、跨平台路径修正（`Scripts` vs `bin`）及环境名称生成。
- `core/manager_base.py` - **核心协议层**。定义了 `Environment`（含 `is_broken` 与 `broken_reason` 标记）、`Package`、`DepRequirement` 等标准数据模型以及 `PackageManager` 基类。
- `core/runtime_update.py` - **运行时版本与多平台安装层**。封装 Python/Node 的版本解析、同周期最新补丁检测，优化本地系统 Python 探测直接调用升级，避免强依赖外部 `py` 启动器。
- `core/self_update.py` - **源码宿主环境延迟更新器**。生成待执行任务并启动 Windows PowerShell 或 POSIX shell 更新脚本，在主进程退出后更新宿主环境，成功后重启 OmniPack。
- `core/dep_resolver.py` - **依赖拓扑解析引擎**。构建完整依赖图（requires/required_by），针对同名多重路径依赖进行树重构与就近路由。
- `core/network_proxy.py` - **代理路由与注入层**。提供 `urlopen()` 自定义 opener 以及将全局代理配置注入子进程与内置 PTY 的逻辑。
- `core/winget_helpers.py` - **WinGet 本地化解析与 ARP 扫描器**。提供等宽表格分割、HKLM/HKCU ARP 注册表深度扫描、原生卸载命令行解析（`parse_uninstall_string`）与构建（`build_native_uninstall_command`）、以及下载清单文件检索。
- `core/terminal/command_renderer.py` - **跨 Shell 命令渲染器**。深度兼容 `start "" /wait` 在 cmd、PowerShell 与 POSIX 下的转译与多命令连接。
- `core/terminal/shells.py` - **Windows 默认 Shell 探测**。按 PowerShell 7、Windows PowerShell、`cmd.exe` 的顺序选择可用 Shell。
- `core/terminal/` - **真实 PTY 交互终端引擎**。支持跨平台（Windows `pywinpty` 与 Unix `pty`）的后端接入，底层集成 `pyte` 虚拟屏幕解析 ANSI 颜色与文件标记检测；关闭时清理 Windows 进程树或 Unix 进程组，并回收退出前的缓冲输出。
- `core/pypi_cache.py` - **PyPI 缓存层**。负责离线搜索索引，确保 `AddPackageDialog` 快速无网查询。

### /managers - 业务逻辑执行引擎
- `managers/pip_manager.py` - Pip 业务实现。支持双路径并发扫描、无管理员特权 Fallback、虚拟环境破损诊断与修复、**Wheel 批量离线下载 (`DownloadWheelsWorker`)** 与 **Wheel 直链批量导出 (`ExportWhlUrlsWorker`)**。
- `managers/npm_manager.py` - NPM/pnpm 业务实现。集成 **pnpm 双后端支持**、全局 npm 与 pnpm 混合扫描纳管、**严格 SemVer 2.0.0 规范版本比对**、**HTTP 直连高速 dist-tags 查询**与 10 类渠道智能感知。
- `managers/winget_manager.py` - WinGet 业务实现。实现提权下用户级卸载双层调度、**多线程并发预下载 (`WingetConcurrentDownloadWorker`)** 与本地清单离线批量安装、包管理器自升级拦截、UWP 备置（Staged）应用离线重注册与系统核心应用防护。
- `managers/base_worker.py` - **共享 Worker 核心**。封装 QThread 的通用逻辑，处理 stdout/stderr 流拦截、ANSI 染色解析和进度状态上报。

### /ui - 图形界面组件

#### /ui/panels - 宏观面板
- `ui/panels/base_panel.py` - **界面基类**。负责渲染双栏布局，提供标准工具栏，常驻集成 **自适应任务监控浮动面板 (`TaskMonitorWidget`)**。
- `ui/panels/pip_panel.py`、`ui/panels/npm_panel.py` & `ui/panels/winget_panel.py` - 业务面板。负责环境卡片容器渲染、动态变更监控、运行环境引导组件、宿主保护拦截与任务监控信号联动。
- `ui/panels/settings_dialog.py` - 统一设置页。管理 `uv` 与 `pnpm` 后端引擎（含一键安装、版本检测与在线更新）、异步系统源探测（`SystemUrlDetectThread`）、离线缓存和代理。

#### /ui/widgets - 颗粒化卡片
- `ui/widgets/pip_env_card.py`、`ui/widgets/npm_env_card.py` & `ui/widgets/winget_env_card.py` - 镜像化的环境管理卡片。Pip 卡片集成破损修复按钮与宿主标识，Npm 卡片支持运行时快速安装与频道配置。
- `ui/widgets/package_card.py` - 通用包条目。支持 `[sys]`、`[user]`、`[pnpm]` 等多源徽章展示，精确解析多类型 action target。
- `ui/widgets/query_status.py` - **异步查询状态组件**。统一展示包配置对话框中的查询中、成功及失败状态。
- `ui/widgets/task_monitor_widget.py` - **自适应任务监控组件 (`TaskMonitorWidget`)**。支持宽/窄模式自适应、多步骤进度条、瞬时速率/ETA 汇报与 Escape 直达。
- `ui/widgets/env_repair_dialog.py` - **虚拟环境修复向导 (`EnvRepairDialog`)**。为破损环境提供重装、迁移与手动执行三合一修复策略。
- `ui/widgets/terminal_panel.py` - **真实 PTY 交互终端组件 (`RealTerminalPanel`)**。支持全按键劫持与 Shell 动态转译。
- `ui/widgets/runtime_setup_widget.py` - **缺失环境引导组件 (`RuntimeSetupWidget`)**。用于无环境可用时自动渲染并提供一键式引导安装入口。
- `ui/widgets/add_package_dialog.py` - **包搜索与添加对话框 (`AddPackageDialog`)**。内置 `PackageItemDelegate` 原生轻量委托绘制，支持 npm、pip、winget 在线搜索与本地缓存检索，集成防抖定时器、异步竞态序号隔离与双击直达安装。

---

## 3. UI 交互一致性标准

1. **标准过滤器 (Standard Filters)**：Search 过滤与 Outdated 过滤行为在各面板层面对齐。
2. **环境管理 (Environment Management)**：
   - **快速入口与多通道导入**: 底部常驻“➕ Add Environment”按钮，支持文件夹选择、文件选择、手动输入与 Batch Paste 批量路径粘贴。
   - **主界面拖拽排序 (UI Drag-and-Drop)**: 环境卡片支持鼠标拖动重新排序，指示线渲染，并同步更新配置文件。
   - **右键快速管理 (重命名/编辑/修复/下载 Wheels)**: 卡片 Header 提供右键上下文菜单，支持快速重命名、定位并编辑设置、一键删除，以及 Pip 环境专属的 Wheel 下载与导出。
3. **批量操作 (Batch Operations)**：统一提供一键批量更新 Outdated 包的交互，WinGet 自动前置并发预下载。
4. **运行时更新 (Runtime Update)**：包更新与运行时更新按钮（`Py`/`Nd`/`Wg`）严格解耦、并行存在。
5. **列表与委托轻量化设计 (Lightweight Item Delegates)**：对于多结果高频刷新的列表（如包搜索列表），必须使用 `QStyledItemDelegate` 进行数据驱动绘制，严禁使用 `setItemWidget` 挂载含有事件拦截的重量级子部件，确保鼠标点击、双击、按键切换 100% 原生响应。

---

## 4. 面向 AI 的修改范式 (For AI Assistant)

- 所有的包管理器查版本等 IO 密集行为**严禁阻塞主线程**，必须通过 `BaseWorker` 异步派生。
- 修改 NPM 相关逻辑时，优先检查 Pip 侧是否已有类似实现，并尽量复用或抽象。
- `Package` 对象的 `has_update` 属性是控制 UI 高亮和过滤的唯一事实来源。
- 保证配置文件的落盘原子性，任何修改配置落盘的行为必须遵循 `ConfigManager` 的双缓冲原子写盘策略。
- 修改 Windows 提权相关功能时，优先测试普通权限与提权权限两种上下文，确保降权回退链路畅通。
