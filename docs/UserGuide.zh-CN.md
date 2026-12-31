# OmniPack 用户指南 (User Guide)

<img src="../resources/OmniPack.png" alt="OmniPack Logo" width="128px">

欢迎使用 **OmniPack**！愿本程序成为您管理 Python 虚拟环境、Node.js 项目依赖以及 Windows 系统包管理器 WinGet 的得力工具。

想要通过交互式 AI 了解本项目？👉 [![DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LeoOfGit/OmniPack)

本项目更新频繁，本文档的部分插图或描述可能已经过时，具体以实际程序为准。

---

## 目录
1. [界面布局全解析](#1-界面布局全解析)
   - 1.1 [顶层工具栏 (Global Toolbar)](#11-顶层工具栏-global-toolbar)
   - 1.2 [环境主体卡片 (Env Canvas)](#12-环境主体卡片-env-canvas)
   - 1.3 [集成伪终端与控制台](#13-集成伪终端与控制台-integrated-pty-terminal--live-console)
   - 1.4 [自适应任务监控浮动面板 (TaskMonitorWidget)](#14-自适应任务监控浮动面板-taskmonitorwidget)
   - 1.5 [状态栏反馈 (Status Bar)](#15-状态栏反馈-status-bar)
   - 1.6 [全局文本与包详情复制](#16-全局文本与包详情复制)
2. [环境管理 (Environments)](#2-环境管理)
   - 2.1 [统一导入流程 (Unified Intake)](#21-统一导入流程-unified-intake)
   - 2.2 [环境操作说明](#22-环境操作说明)
   - 2.3 [虚拟环境破损诊断与一键修复向导 (EnvRepairDialog)](#23-虚拟环境破损诊断与一键修复向导-envrepairdialog)
3. [Python (uv/pip) 深度管理](#3-python-uvpip-深度管理)
   - 3.1 [虚拟环境一键升级 (Venv Upgrade)](#31-虚拟环境一键升级-venv-upgrade)
   - 3.2 [用户目录与系统环境双轨隔离 (User Site-Packages)](#32-用户目录与系统环境双轨隔离-user-site-packages)
   - 3.3 [依赖约束智能拦截与安全升级](#33-依赖约束智能拦截与安全升级-constraint-aware-updates)
   - 3.4 [源码宿主环境退出后更新](#34-源码宿主环境退出后更新)
   - 3.5 [Python Wheel 批量离线下载与 URL 导出](#35-python-wheel-批量离线下载与-url-导出)
4. [Node.js (npm/pnpm) 现代包管理](#4-nodejs-npmpnpm-现代包管理)
   - 4.1 [pnpm 现代化后端接入与全局包混合纳管](#41-pnpm-现代化后端接入与全局包混合纳管)
   - 4.2 [SemVer 2.0.0 规范比对与全渠道 (Dist-Tags) 动态感知](#42-semver-200-规范比对与全渠道-dist-tags-动态感知)
   - 4.3 [项目深度溯源与在线搜索](#43-项目深度溯源与在线搜索)
   - 4.4 [Node.js 运行时补丁更新](#44-nodejs-运行时补丁更新)
5. [WinGet 系统包管理 (Windows 特有)](#5-winget-系统包管理-windows-特有)
   - 5.1 [统一的应用环境与 Scope 智能标记](#51-统一的应用环境与-scope-智能标记-unified-environment--scope-badging)
   - 5.2 [UWP 备置应用离线感知与重注册](#52-uwp-备置应用离线感知与重注册-uwp-provisioned-sync--registration)
   - 5.3 [精准管理与锁定更新](#53-精准管理与锁定更新-full-actions--pinning)
   - 5.4 [管理员权限下用户级程序卸载双层保障 (De-elevation & Native Uninstaller)](#54-管理员权限下用户级程序卸载双层保障-de-elevation--native-uninstaller)
   - 5.5 [WinGet 批量更新并发预下载流水线 (Concurrent Pre-Download)](#55-winget-批量更新并发预下载流水线-concurrent-pre-download)
6. [设置中心 (Settings Center)](#6-设置中心)
7. [高级配置与环境变量参考](#7-高级配置与环境变量参考)
8. [常见问题解答 (FAQ)](#8-常见问题解答-faq)

---

## 1. 界面布局全解析

OmniPack 的主界面经过精心设计，分为四个核心交互区域。

### 1.1 顶层工具栏 (Global Toolbar)
这是执行全局搜索、过滤与批量指令的指挥中心。
- **选择控制 (All/None)**：快速全选或全取消当前主界面中所有可见的包。
- **搜索框 (Search)**：实时过滤各个环境卡片中显示的包名，支持模糊匹配。
- **待更新过滤 (Only Show Outdated)**：一键隐藏所有已是最新版本的包，让您可以集中处理需要升级的项目。系统会智能评估每个更新的安全性：约束冲突（橙色 `⚠`）和构建变体切换（蓝色 `🔀`）的包不会被自动选中，但若是存在安全中间版本（蓝色 `🔒`）则会被自动选中。
- **全局刷新 (Refresh All)**：重新扫描所有配置环境的本地包列表，并查询云端最新版本。
- **批量更新 (Batch Update)**：对当前所有【已勾选】且【云端有新版本】的包发起并行升级指令（仅作用于包，不更新解释器/Node 运行时）。
- **批量卸载 (Batch Remove)**：对所有当前勾选的包发起卸载指令（会有二次确认弹窗）。
- **设置 (Settings)**：直接跳转至环境配置与系统设置页面。

### 1.2 环境主体卡片 (Env Canvas)
左侧区域，以卡片形式展示每一个 Python 虚拟环境或 Node.js 项目。
- **环境信息**：每张卡片顶部显示环境别名、路径、运行时版本；当检测到同周期补丁更新时，会显示 `当前 -> 最新`。
- **操作按钮**：
    - `↻`：刷新当前环境
    - `⇧`：仅更新当前环境内所有可更新的包
    - `Py` / `Nd`：更新环境运行时本体（Python/Node）
    - `+`：添加包
    - *右键点击卡片头部可以进行 **✏️ 重命名环境** 或 **⚙️ 编辑设置**（一键调起设置面板并自动高亮且滚动定位到该环境对应的行）。*
- **包列表**：列出当前环境下安装的所有包及其版本。

### 1.3 集成伪终端与控制台 (Integrated PTY Terminal & Live Console)

右侧区域是 OmniPack 的核心执行显示中心，支持两种互补的显示与交互模式（双控制台设计）：

- **交互式伪终端 (Real Terminal)**：
  - **实时深度交互**：这是一个真正的 PTY 终端 Shell（默认启用）。不仅可以实时流式呈现底层包管理命令的执行日志，还能接受您的全盘键盘输入。这意味着在遇到 `git clone` 账户密码输入、或安装中途需要输入 `y/n` 进行确认等高交互场景时，您可以直接在终端中打字并回车，彻底打破了以往“模拟控制台”容易产生进程死锁的硬伤。
  - **ANSI 丰富染色**：底层搭载了 `pyte` 色彩染色引擎，完美解析 ANSI 转义序列。这意味着 `uv`、`pip`、`npm` 在终端里绘制的**动态高色彩字符进度条**、或者带颜色的错误堆栈，均能在控制台内平滑流畅地流动展示，还原了极其丝滑的原生终端视觉体验。
  - **环境与目录静默同步 (Active Sync)**：终端与左侧的环境状态实现了深度联动。每当您切换或激活左侧的环境卡片时，主程序会静默且无感地发送 `cd` 改变目录或调用激活 `venv` 的指令，实现“界面点到哪，终端跟到哪”的顺畅同步。
  - **操作容器化与 UI 快刷**：在 PTY 终端模式下，面板按钮触发的“更新”、“安装”或“卸载”均会直接转化为 CLI 命令写进终端窗口中运行。命令末尾自动追加一个唯一的 UUID Marker（标记）。主程序后台捕捉该 Marker 以判定命令执行完毕，并立刻对环境进行**增量快速刷新 (Fast Refresh)**，大大减少了界面的重绘卡顿。
  - **键盘高级组合**：完美拦截 Tab 键命令补全、上下方向键回溯历史、`Ctrl+C` 强行中断子任务，以及 `Ctrl+V` 系统剪贴板文字粘贴。
  - **Shell 自动选择与清理**：Windows 默认优先选择 PowerShell 7，其次 Windows PowerShell，最后回退到 `cmd.exe`；macOS/Linux 使用 `$SHELL`，不可用时回退到 `/bin/sh`。关闭程序时会终止终端 Shell 及其子进程，并读取进程退出前的剩余输出。
- **只读模拟控制台 (Simulated Console)**：
  - 如果您在设置中将模式切换为只读模拟控制台，它将作为安全保底存在，被动地以富文本日志形式展示命令的 `stdout` 与 `stderr`，且提供基于正则表达式的 ANSI 字符剔除过滤。
  - 右键支持“清空控制台”、“复制选区”以及“打开日志文件所在目录”等通用功能。

### 1.4 自适应任务监控浮动面板 (TaskMonitorWidget)
常驻于右侧控制台与终端之间的智能进度仪表盘，具备动态自适应与精细化状态追踪能力：
- **自适应宽/窄屏布局**：根据可用宽度无感切换形态。在宽屏状态下采用 34px 高度的极简单行横向排版；在窄屏状态下自动扩展为 72px 双行详情布局，任务触发时自动分配高度（`_ensure_task_monitor_visible`），无需人工拖拽。
- **全流程多步骤状态流**：针对 Python/Node.js/WinGet 运行时下载部署等复合任务，提供清晰的四步流转指示（如：`获取源 -> 下载包 -> 校验签名 -> 系统安装`）。
- **实时传输指标监控**：精确度量已下载字节数与总大小、瞬时下载速率（如 `12.5 MB/s`）、剩余完成时间（ETA）与百分比进度条。
- **Escape 直达官网**：当网络受阻或需要查验版本时，浮窗右侧提供直接跳转至官方 Release 发布页的快捷按钮。

### 1.5 状态栏反馈 (Status Bar)
位于窗口最底部，提供实时的统计与全局功能入口。
- **左侧统计区**：`Envs: {n} | Packages: {m} ( {u} Outdated )`。实时反映当前扫描出的环境总数、包总数及待更新统计。
- **中间状态区**：显示当前正在执行的操作（如 "Ready", "Scanning...", "Installing..."）。
- **右侧切换区**：
    - **Python / Node.js / WinGet 按钮**：用于在不同的包管理面板之间快速切换（WinGet 面板仅在 Windows 系统下可见）。
    - **💡 Guide 按钮**：点击即可弹出本用户指南窗口。

### 1.6 全局文本与包详情复制
为了方便开发者排查问题和导出数据，主程序在交互细节上做了如下优化：
- **对话框文本可复制**：全局注入了事件过滤器。现在无论是提示升级、出错警告还是确认框，所有的 `QMessageBox` 和 `QDialog` 的提示标签文本均支持鼠标选择和键盘复制（Ctrl+C），便于复制具体的报错和路径信息。
- **包配置一键复制**：双击包卡片打开的包配置/安装详情对话框中，新增了 **“Copy Details”** 按钮。点击即可一键将当前包的名称、ID、源、已安装版本、最新可用版本和安装路径导出为格式化的文本到剪贴板。

> **注意**：若程序获得了管理员权限，**(Admin)** 标识会显示在窗口的**最上方标题栏**。

![Node.js 管理主界面](../resources/Node.js.png)


---

## 2. 环境管理

### 2.1 统一导入流程 (Unified Intake)
在 **Settings -> Python/NPM Environments** 中，您可以管理项目的生命周期。

- **Python 环境 (Pip/uv)**：
    - **Detect System**：扫描 PATH、注册表及桌面/用户目录下的 Python 解释器。
    - **Add Manually**：支持指向具体的 `python.exe` 解释器，或直接拖入包含 `.venv` 或 `venv` 的项目根目录。
- **Node.js 环境 (NPM)**：
    - **Add Manually**：支持指向 `package.json` 文件或其所在的任意父目录。OmniPack 会自动溯源至项目根节点并解析项目名。
- **Batch Paste (批量导入)**：您可以用Everything等搜索工具直接复制得到包含多个路径的多行文本，然后粘贴到输入框中，内置的 `env_detector` 引擎会自动执行去重、有效性验证和智能命名。。

![环境管理设置](../resources/Settings-Environments.png)

### 2.2 环境操作说明
- **拖拽重排**：在列表项上长按图标即可上下拖动，调整环境在主界面的首选顺序。
- **编辑环境**：双击任意项可修改显示别名或修正因移动文件夹导致的路径变化。在主界面的环境卡片头部点击右键即可快速进行重命名（✏️）或点击编辑设置（⚙️），一键高亮跳转定位到设置面板中修改路径。

### 2.3 运行环境引导与一键自愈 (Runtime Setup Guide & Auto-Setup)
当程序首次启动，或者在 Pip 面板、Npm 面板、WinGet 面板中没有检测到任何已加载或可用的运行时环境时，UI 界面底部会自动浮现出“运行环境安装引导”组件（`RuntimeSetupWidget`）。
- **Windows 一键部署 WinGet**：如果 Windows 系统下的 WinGet 包管理器缺失或损坏，该组件将通过 PowerShell 后台线程自动从官方 GitHub 获取最新包，并自动下载部署所需的 `VCLibs` 与 `UI.Xaml` 系统依赖。
- **跨平台运行时自动下载与配置 (macOS/Linux)**：
  - **Linux 自动极速部署**：如缺失 Python 环境，程序会直接通过 `uv` 引擎自动下载部署；若缺失 Node.js，则会自动下载对应架构的 Linux 官方二进制包，并将其解压到用户目录中，自动建立软链接至本地 bin 路径。
  - **macOS 流式图形化安装**：对于 macOS 系统，支持一键下载官方 `.pkg` 安装包并流式拉起系统 GUI 安装器，同步等待其安装完成。

---

## 3. Python (uv/pip) 深度管理

### 3.1 极速 uv 引擎
OmniPack 原生集成了一流的 [uv](https://github.com/astral-sh/uv) 引擎。
- **性能优势**：对于复杂的依赖解析和大规模包安装，由于 uv 采用 Rust 编写且具备高效缓存，其速度通常是 `pip` 的数十倍。
- **引擎更新**：在  `Settings` -> `Backend` 设置中，可以一键触发 `Check for Update` 异步检查并在线更新 `uv` 引擎，无需重装程序。

### 3.6 实时文件系统联动 (Real-time Sync)
OmniPack 内置了**目录监听引擎 (File System Watcher)**，无需任何配置即可生效。
- **脱机操作同步**：如果您在系统外部终端（如 `cmd.exe`）或 OmniPack 的内置 PTY 终端中直接运行了 `pip install xxx` 或 `uv pip install xxx`（NPM 面板则监听 `node_modules`），当命令结束后（无论成功或失败），OmniPack 会在静默 2 秒后**自动**抓取 `site-packages` / `node_modules` 目录的物理变化，并触发对应环境卡片的自动刷新。
- **多端协作无缝衔接**：该机制省去了频繁点击 `↻` 刷新按钮的繁琐步骤，实现了 UI 状态与硬盘物理状态的绝对实时一致。

#### 3.6.1 虚拟环境升级文件锁冲突防御 (File-Lock Protection)
在对 Python 虚拟环境执行 `python -m venv --upgrade` 升级时，如果由于 PyCharm、VSCode 或其他后台 Python 进程占用了虚拟环境的 `python.exe`，会导致文件复制失败。OmniPack 能够自动捕获并诊断此类锁定冲突，向用户抛出人性化的诊断提示：“虚拟环境更新部分失败：python.exe 被其他程序锁定。请关闭所有占用该环境的程序后再试。”，有效防止开发环境意外损坏。

![Python 管理主界面](../resources/Python.png)

### 3.2 依赖查询与依赖树
- **层级展开**：点击包名前的箭头，可无限向下展示该包引入的子依赖（Dependency Tree）。
- **顶层视图**：默认仅显示您主动安装的包，隐藏由于级联关系引入的被动安装包，极大减少视觉噪音。

![依赖树视图](../resources/DepTree.png)

### 3.3 本地缓存驱动的包搜索
- **秒开响应**：OmniPack 内置了超过 50 万笔热门 PyPI 包的数据缓存。在主界面或“添加包”对话框搜索时，其响应速度堪比本地文件搜索。
- **搜索增强**：搜索时支持对结果按版本范围进行筛选。

![添加 Python 包](../resources/SearchPyPI.png)

### 3.4 Python 运行时补丁更新（解释器本体）
- **显示逻辑**：Python 虚拟环境卡片优先读取 `pyvenv.cfg` 的版本元数据，避免系统 Python 小版本升级后导致显示偏差。
- **更新检测**：按同一 `major.minor` 周期检测最新补丁（例如 `3.14.3 -> 3.14.4`）。
- **更新入口**：当检测到可更新时，卡片显示 `Py` 按钮。点击后执行的是解释器/venv 升级流程，而非 `pip` 包升级。
- **语义隔离**：`Py` 与 `⇧` 独立，前者更新运行时，后者更新包。

### 3.5 风险感知更新 (Risk-Aware Updates)

当您开启工具栏的 **"Outdated"** 过滤时，并非所有可更新的包都会被自动选中。系统会对以下两类高风险更新进行**智能拦截**：

#### 约束冲突（橙色 ⚠ 标识）
如果一个包的依赖者对其设定了版本上限（如 `sympy` 依赖 `mpmath<1.4`），而最新版超过了该上限，那么该包：
- 不会被 `Outdated` 自动勾选
- 版本文本显示为橙黄色：`1.3.0 ➜ 1.4.1 ⚠`
- 鼠标悬停时提示："Latest version may break version constraints from: sympy"
- 点击 `⇧` 按钮时弹出确认对话框，告知具体的约束来源

#### 智能安全升级（蓝色 🔒 标识） (Safe Intermediate Update)
系统引入了更优雅的版本选择机制。若最新版被约束阻断，系统会自动扫描历史版本，**寻找约束范围内允许的最高可用版本**：
- 版本文本显示为亮蓝色：`1.3.0 ➜ 1.3.5 🔒 (最新 1.4.1)`
- 鼠标悬停时不仅显示冲突约束，还会特别提示 "可安全更新到 1.3.5"
- 升级按钮变为蓝色且**不需要二次确认**，点击即可丝滑更新到 1.3.5
- 此类型的受限包会被 `Outdated` **自动勾选**，便于您批量升级

#### 构建变体切换（蓝色 🔀 标识）
对于带有本地版本标识的包（如 `torchaudio 2.11.0.dev20260506+cu132`），当最新版不带该标识或标识不同时：
- 不会被 `Outdated` 自动勾选
- 版本文本显示为亮蓝色：`2.11.0.dev+cu132 ➜ 2.11.0 🔀`
- 鼠标悬停时提示："Build variant may change: +cu132 → (none)"
- 点击 `⇧` 按钮时弹出确认对话框，告知构建类型可能改变

> **手动操作不受限**：以上拦截仅针对 `Outdated` 过滤的自动选中行为。您仍可手动勾选这些包，或直接点击其 `⇧` 按钮并确认风险后进行更新。

![版本限制可视化](./resources/VersionLimits.png)

### 3.4 源码宿主环境退出后更新
源码运行时，OmniPack 会识别正在托管自身的 Python 环境，并在环境卡片上显示 **`[当前宿主]`** 徽章。更新该环境中的包或 Python 运行时时，程序会先请求确认，再启动系统自带的更新器并退出；更新器会等待 OmniPack 完全关闭后执行更新，成功后重新启动程序。Windows 使用 PowerShell，macOS/Linux 使用 `/bin/sh`，更新过程不需要加载 OmniPack 的第三方依赖。其他可能覆盖或删除正在使用文件的操作仍会提示风险。

打包后的独立客户端不会将自身标记为源码宿主环境。

### Python 包预发布版本更新
双击 Python 包打开配置，可按包启用 **Allow pre-release versions when updating**。启用后该包的更新命令会使用 pip 的 `--pre` 选项；未启用的包仍按稳定版本规则更新。

### 3.5 Python Wheel 批量离线下载与 URL 导出
针对离线部署、内网环境构建或网络分发场景，OmniPack 提供了深度的 Wheel 二进制包处理能力：
- **批量下载 Wheels (`Download Wheels`)**：右键点击虚拟环境卡片菜单，选择“下载更新包 Wheels”，即可指定本地目录，利用 `DownloadWheelsWorker` 将当前所有勾选或可更新的包批量下载为 `.whl` 文件。
- **批量导出 Wheel 直链 (`Export Wheel URLs`)**：结合 PyPI JSON API 与镜像源 Simple 索引，智能解析适配当前平台与 Python 版本的 `.whl` 下载直链，一键导出为文本列表（`.txt`），便于交由离线下载机或内网镜像服务使用。

---

## 4. Node.js (npm/pnpm) 现代包管理

### 4.1 项目深度溯源
当您向 OmniPack 提供一个含有 Node.js 模块的任意深层文件夹时，它能自动确定真正的项目根目录，并精准展示出本地安装的模块版本。


### 4.2 在线搜索与添加包 (Search & Add Package)
- **多源模糊搜索**：点击环境卡片的 `+` 按钮，弹出专用的搜索与添加对话框。支持从 npm 在线源、本地 PyPI 离线缓存或 WinGet 源中模糊检索匹配的依赖包。
- **轻量原生委托与极速交互**：列表采用原生 `PackageItemDelegate` 数据驱动渲染，鼠标在任意区域单击即可即时回显并锁定该项；支持直接**双击列表项**或按下键盘 **Enter 回车键**快速步入标签配置与安装流水线，交互丝滑毫无死角。
- **智能防抖与精确匹配**：内置 500ms 动态防抖与竞态序号隔离，点选时自动打断后台重复轮询；当输入关键词精确命中结果中的某一项时，系统将自动选中并高亮该条目。


![添加 NPM 包](../resources/SearchNodejs.png)

### 4.3 Dist-Tags 精准分发
OmniPack 将 NPM 的 `Dist-Tags` 机制进行了 GUI 封装。
- **标签切换**：在添加或更新包时，界面会整齐排列出所有远程 Release 通道（如 `latest`, `beta`, `next`, `lts`）。
- **一键更新**：点击对应标签卡片，系统会自动构造出如 `npm install lodash@beta` 这样的精准命令并执行。

![选择 NPM 标签](../resources/SelectTag.png)

### 4.4 Node.js 运行时补丁更新
- **版本展示**：Node 环境卡片会显示当前 Node 版本；若检测到同周期补丁更新，会展示 `当前 -> 最新`。
- **更新入口**：当可更新时显示 `Nd` 按钮，执行 Node 运行时升级。
- **注意区分**：`Nd` 更新 Node 运行时，`⇧` 更新 npm 包，二者互不替代。

---

## 5. WinGet 系统包管理 (Windows 特有)

在 Windows 10/11 操作系统下，OmniPack 会自动在状态栏右侧注册 **WinGet** 包管理面板。它能对您系统上通过 Microsoft Store、WinGet 源或本地安装的桌面应用程序进行统一纳管。

### 5.1 统一的应用环境与 Scope 智能标记 (Unified Environment & Scope Badging)
在主界面左侧提供一个统一的系统环境：
- **Applications**：显示系统内安装的所有桌面软件（对应 `winget://all`），包括传统 Win32 应用和 UWP/MSIX 现代应用。
- **Scope 智能标记**：每个软件项目右侧直接显示部署范围高亮标签：`[sys]`（系统级）或 `[user]`（用户级）。若同一个软件在双端同时被安装，系统会自动并列挂载这两个标签。
- **经典 Win32 软件智能去重 (ARP Deduplication)**：系统采用基于 GUID 与软件名称+版本校验的去重逻辑，完美消除因不同注册表路径别名导致的条目重复列出问题。

### 5.2 UWP 备置应用离线感知与重注册 (UWP Provisioned Sync & Registration)
- **离线状态感知**：即使当前用户未注册该 UWP 应用，OmniPack 也能离线扫描 Windows 注册表 `AppxAllUserStore` 及 `WindowsApps` 清单文件，发现系统已备置的安装包（以 Missing 状态并挂载 `[Staged]` 徽章展示）。
- **复合操作按钮（±）**：针对此类已备置但当前用户未激活的 UWP 软件，用户点击复合按钮可通过右键菜单选择 **“➕ Register for Current User”** 直接在用户账户下秒级注册安装，或选择卸载。

### 5.3 精准管理与锁定更新 (Full Actions & Pinning)
- **获取更新 (Upgrades)**：如果有可用更新，应用卡片上会显示 `⇧` 按钮。
- **配置与锁定 (Blocking Pin)**：
  - 点击应用卡片上的 **⚙ 配置按钮**，会弹出专属配置框。对已安装的软件，支持设置 **锁定更新 (winget blocking pin)**。勾选“忽略此应用的更新（winget 锁定 Pin）”后，该应用在卡片上会挂载 `[Pinned]` 徽章，同时不会被工具栏 "Outdated" 选项自动勾选。若软件处于未安装（Missing）状态，该选项将被自动置灰。
  - 在配置框中，您还可以直接查看该软件的**物理安装路径 (Uninstall Location)** 并进行一键鼠标选定与复制，极其方便定位软件根目录。
- **系统保护包卸载拦截 (Non-Removable Safeguards)**：
  - 自动发现具有 `NonRemovable` 属性的核心系统级应用（如 Microsoft Store, App Installer, Edge 浏览器等）。在列表中将这些应用的 `-`（卸载）按钮强制置灰禁用并提供悬停警告提示，保护系统核心组件不被误删。
- **版本异常警告 (⚠ Newer Badge)**：
  - 如果您从官网安装了比 WinGet 云端注册表更新的版本，系统会挂载 `[⚠ Newer]` 徽章警告，并阻止 `Outdated` 自动勾选它，防止误退级。
- **安装新包 (Install)**：
  - 点击卡片标题栏的 `+` 按钮，可以输入任意 WinGet 软件 ID（如 `Google.Chrome`）直接进行下载并静默或交互安装。
- **智能范围回退机制 (Scope Fallback)**：
  - 在 Machine 范围升级或安装大型软件如果遇到文件占用或写入权限问题而报错，OmniPack 会自动执行 Fallback，改为以 `--scope user` 尝试向用户范围下载安装，极大地提高了对软件版本自动更新的宽容度。
- **WinGet 自身升级与包细节优化**：
  - **WinGet 自身升级 (Wg 按钮)**：在 WinGet 卡片上，主程序会读取并显示 Winget 当前的具体版本号（如 `Winget v1.9.25200`）。若检测到 Winget 本体有更新，卡片头部会显示闪烁的 **`Wg`** 按钮，点击后可以一键自动升级本体。
  - **包架构后缀追加**：包名后会自动追加智能抓取到的架构信息（如 `(x64)`、`(x86)`、`(arm64)` 等），以防不同架构的同名应用在 UI 中发生混淆。
  - **应用类型标记**：包详细配置框和卡片上会根据包 ID 特征清晰显示该应用的来源是 `[Win32]` (经典注册表安装) 还是 `[MSIX]` (现代应用包)。

### 5.4 管理员权限下用户级程序卸载双层保障 (De-elevation & Native Uninstaller)
为了保障全局管理特权，OmniPack 默认以系统管理员身份启动。然而 WinGet 1.29+ 版本引入了安全限制机制：**当处于管理员权限上下文时，直接调用 `winget uninstall` 卸载用户级（User Scope）应用程序会被系统抛出错误 `0x8A15007D` 强行阻断**。
为了让用户既能享受免除 UAC 弹窗的丝滑体验，又能无障碍且彻底地卸载任意用户级应用，OmniPack 构建了**双层保障体系**：
- **一级保障：ARP 注册表原生卸载器直接调度（官方清理）**：
  - 深度检索 `HKLM` 与 `HKCU` 下 64/32 位注册表卸载键值，精准获取厂商官方卸载可执行文件（`UninstallString` / `QuietUninstallString`）。
  - 若为 MSI 安装包，自动重构为 `MsiExec.exe /X {GUID}`；若为静默模式，自动按厂商标准补齐 `/SILENT`、`/S`、`/qb` 等静默参数。
  - 通过跨平台命令渲染器包裹 `start "" /wait` 同步等待执行完毕，**真正调用官方卸载逻辑，彻底清理磁盘程序文件、快捷方式与注册表，杜绝残留垃圾**。
- **二级保障：Windows 令牌降权执行兜底 (`core/de_elevate.py`)**：
  - 针对便携版应用（Portable）或无注册表卸载器条目的纯清单包，自动激活底层降权模块。
  - 通过 `advapi32.GetTokenInformation` + `TokenLinkedToken` 获取当前 Windows 会话关联的 Medium Integrity 标准用户主令牌（或从 `explorer.exe` 桌面进程中提取），调用 `CreateProcessWithTokenW` 以标准普通用户身份无障碍启动 `winget uninstall`，完美绕过 WinGet 的提权拦截。
- **UWP/MSIX 卸载重构**：针对 `MSIX\...` 现代商店应用，自动转译为 PowerShell 原生 `Get-AppxPackage | Remove-AppxPackage` 流水线执行，保障卸载顺利达成。

### 5.5 WinGet 批量更新并发预下载流水线 (Concurrent Pre-Download)
以往 WinGet 在批量升级数十个应用程序时，受限于官方 CLI 的单线程设计，必须按顺序一个接一个地执行“下载 -> 校验 -> 安装”，一旦某个包遭遇网络抖动超时，整个批量更新进程就会卡死中断。
- **多线程并发预下载 (`WingetConcurrentDownloadWorker`)**：当您点击“批量更新”时，OmniPack 会首先启动基于线程池的并发预下载流水线，多线程并行向微软 CDN 与 GitHub 拉取待更新应用的完整安装包与清单文件。
- **本地清单离线批量部署**：自动从下载目录中嗅探定位 `<pkg_id>.installer.yaml` 安装清单，并在终端中直接以 `--manifest <path>` 本地清单模式顺序安装，将原本长达数十分钟的下载等待大幅压缩，提升了批量更新的成功率与鲁棒性。

![Winget 管理主界面](../resources/Winget.png)

---

## 6. 设置中心 (Settings Center)

设置对话框是 OmniPack 的后台核心，按功能划分为六个清晰的选项卡（在 Windows 下）：

1.  **Python/NPM Environments**：环境列表维护区，支持增删改查及排序。
2.  **Sources (注册表/镜像源)**：
    *   **Follow System**：尊重系统原有的配置。
    *   **Official**：使用官方源。
    *   **Custom Preset**：内置清华、阿里、华为等顶级镜像，一键切换。
    *   **独立性**：此处的设置仅针对 OmniPack 调用的命令生效，不会修改您的系统全局配置。

![镜像源设置](../resources/Settings-Sources.png)

3.  **Backend (核心引擎与缓存)**：
    *   **Python Backend (uv)**：支持手动配置 `uv` 路径、自动定位、在线版本检查升级，以及在缺失时**一键全自动安装 uv**（通过官方脚本或 GitHub Releases 静默安装）。
    *   **Node Backend (pnpm)**：新增现代化前端包管理器选项卡，支持勾选“使用 pnpm 作为包管理器”、自定义路径、自动重置、在线检查更新（Check & Update）以及**一键安装 pnpm**。
    *   **PyPI Cache 同步**：提供可视化的同步日志流。支持在程序运行期间静默同步几千万条记录，并可以随时随时暂停或取消。
    *   **异步系统源探测**：内嵌后台异步检测线程，打开设置页面时无感检测系统级 pip/npm/winget 镜像源，界面操作完全不卡顿。

![后端设置](../resources/Settings-Backend.png)

4.  **Proxy (代理配置)**：
    *   **协议分离**：支持独立的 HTTP 和 HTTPS 代理设置。后台命令多数情况会使用https，建议两个都填。
    *   **颗粒度控制**：可单独勾选哪些域名（PyPI / NPM / GitHub）需要通过代理服务器。
    *   **连通性测试**：一键执行 Direct vs Proxy 响应延迟对比。

![代理设置](../resources/Settings-Proxy.png)

5.  **WinGet (Windows 专属设置)**：
    *   **安装模式选择**：支持配置 winget 安装和升级的全局行为模式：静默模式 (`silent`)、交互模式 (`interactive`)、默认模式 (`default`)。
    *   ** winget.exe 路径**：支持自动探测系统 PATH 上的 winget 进程，也支持手动浏览定位自定义的 winget 绝对路径。
    *   **实时诊断状态**：在设置页面内建 Diagnostics 控制台，可实时探知 winget 引擎是否可用、系统物理绝对路径、运行版本以及已启用的注册表源数量与可能上报的源配置错误。
6.  **Terminal (终端与控制台配置)**：
    *   **控制台模式 (Console Mode)**：支持用户在线自由切换控制台模式。可选 `Simulated Console`（经典的只读日志流模式，安全保底）与 `Real Terminal`（PTY 交互终端模式，默认启用）。
    *   **默认 Shell 选择**：Windows 默认按 `pwsh.exe`、`powershell.exe`、`cmd.exe` 顺序自动探测；macOS/Linux 默认使用 `$SHELL`，不可用时回退到 `/bin/sh`。也可选择支持的平台 Shell 或指定自定义可执行文件路径。

---

## 7. 高级配置与环境变量参考

通过设置系统环境变量，您可以进一步解锁 OmniPack 的潜在功能：

| 变量名 | 描述 | 默认行为 | 备注 |
| :--- | :--- | :--- | :--- |
| `OMNIPACK_LIVE_RELOAD` | 启用样式的热重载 | 关 | 源码运行下修改 .qss 文件可即时生效 |
| `OMNIPACK_PORTABLE_CONFIG` | 强制使用便携模式 | 自动 | 优先级高于系统路径自动判定 |
| `OMNIPACK_TRACE_SELECTION` | 调试日志导出 | 关 | 将主界面所有的点击路径记录为 jsonl 文件 |
| `OMNIPACK_REQUIRE_ADMIN` | 提权申请策略 | 自动 | 设置为 0 可停止自动发起的 UAC 申请 |
| `OMNIPACK_SUPPRESS_QT_WARNINGS` | 屏蔽 Qt 重复警告 | 关 | 帮助保持终端/日志简洁 |

---

## 8. 常见问题解答 (FAQ)

**Q: 某些npm应用已经发布新版本，但程序未能检测到**
A: 很多npm的镜像源对nightly、preview等非正式版本的更新不及时，换用官方源即可。

**Q: 为什么“状态栏”中的统计数量和卡片中看到的不一致？**
A: 状态栏统计的是背景线程中所有已识别环境的总和，而卡片中显示的可能是经过“搜索框”过滤后的结果。

**Q: 如何让我的 Python 环境显示在 Settings 列表最前面？**
A: 在 Settings 对话框中，点击环境项左侧的拖拽手柄，将其移动到第一行并保存即可。

**Q: “控制台”显示更新失败，但包版本却变了？**
A: 这可能是由于底层工具（如 npm）在某些网络环境下报告了非零返回码。您可以点击对应卡片的“刷新”按钮查看环境的真实最新状态。

**Q: 为什么我看不到 `Py` / `Nd` 运行时更新按钮？**
A: 仅当检测到“同周期补丁可更新”时才显示该按钮。若当前已是最新补丁，或网络/源不可用导致暂时无法确认最新版本，按钮会隐藏。

**Q: `⇧` 和 `Py` / `Nd` 有什么区别？**
A: `⇧` 只更新环境内的包（pip/npm dependencies）；`Py` / `Nd` 更新的是解释器或 Node 运行时本体。

**Q: (Admin) 状态是什么触发的？**
A: 在 Windows 上以源码运行时，OmniPack 默认会自动请求管理员提权（可通过 `OMNIPACK_REQUIRE_ADMIN=0` 环境变量关闭）。提权成功后标题栏会显示 `(Admin)` 标记。打包发布版本则根据实际运行环境自动判断。

**Q: 为什么在 macOS 或 Linux 上我看不到 WinGet 选项卡或面板？**
A: WinGet 是 Windows 系统的内置包管理器，因此 OmniPack 仅在 Windows 操作系统下动态注册并显示 WinGet 面板和设置选项。

**Q: WinGet 更新时提示需要管理员权限怎么办？**
A: 升级系统全局应用（Machine 范围）通常需要写入 `C:\Program Files` 等系统敏感路径，这需要管理员特权。建议右键以管理员身份运行 OmniPack，或在系统提示时接受 UAC 提权请求。如果更新失败，OmniPack 会自动执行 Fallback，尝试以 `--scope user` 权限进行安装，最大程度保障部署成功。

**Q: 为什么集成终端里常常输出一些带有 `__OMNIPACK_OP_DONE_<uuid>__` 的字符串？**
A: 这是 OmniPack 为了实现“界面操作与真实终端完美联动”而设计的高性能标记（Marker）系统。目前，底层已经升级为更稳健的**临时文件标记机制**（在系统临时目录生成 `.done` 文件以捕获退出码），从而彻底避免了正则拦截输出在某些复杂终端环境下的偶发抖动。如果您在终端中看到残留的 UUID 字符串，通常是早前复制粘贴的旧命令尚未清理，属正常现象，您可以安全地忽略或 `cls` / `clear` 清理。

**Q: 在集成终端中，除了执行包管理器的命令，我还可以执行其他普通命令吗？**
A: 完全可以！因为它是一个完整、真实的系统 Shell 伪终端（PTY）。您可以把它当成普通的 Terminal 使用，比如键入 `git status`、`ls`、`dir` 或者是运行您的 Python 脚本，它都完美支持，并且同样具有高色彩 ANSI 渲染和 Tab 自动补全功能。

**Q: 我在设置中修改了终端默认 Shell，为什么没有立即变化？**
A: 终端的 Shell 调起以及模式的切换（模拟/真实终端）由于涉及到底层 PTY 进程与线程的销毁与重新实例化，因此需要您**重新启动 OmniPack** 才会正式生效。

**Q: 更新标记为 `[当前宿主]` 的 Python 环境时，为什么 OmniPack 会退出？**
A: 宿主环境正在运行 OmniPack。为避免运行中的 Python 文件被覆盖，程序会先退出，再由独立更新器执行选定的包或 Python 运行时更新；成功后自动重新启动 OmniPack。

**Q: 为什么 OmniPack 能够以管理员身份卸载用户级（User Scope）的 WinGet 应用？**
A: WinGet 官方出于安全策略在提权环境下直接执行 `winget uninstall` 会报错拦截。OmniPack 创新性地引入了“双层保障”：优先通过注册表深度解析官方原生卸载器（ARP Uninstaller）进行彻底卸载；若无注册表项，则使用 Windows 令牌降权机制（De-elevation）以标准用户身份拉起 WinGet 执行卸载，既保证了干净无残留，又消除了拦截报错。

**Q: 全局 npm 环境中显示的 `[pnpm]` 是什么意思？**
A: 这表示该全局工具（如 `pnpm`, `vue`, `vite` 等）是由 pnpm 全局安装的。OmniPack 实现了 npm 与 pnpm 全局包的混合统一纳管，并在卸载或更新时智能选择对应工具，您无需关心底层是由谁安装的。

---

*OmniPack - 您手边最专业的全平台包管理专家。*
