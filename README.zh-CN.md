<img src="./resources/OmniPack.png" alt="OmniPack Hero Banner" height="120" /> 

# OmniPack - 开发者包管理工具

[English](./README.md) | [简体中文](./README.zh-CN.md)

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg?logo=python)
![Node.js](https://img.shields.io/badge/Node.js-NPM%2Fpnpm-green.svg?logo=nodedotjs)
![WinGet](https://img.shields.io/badge/WinGet-Windows-blue.svg?logo=windows)
![PySide6](https://img.shields.io/badge/UI-PySide6-brightgreen.svg?logo=qt)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
![pnpm](https://img.shields.io/badge/pnpm-Supported-orange.svg?logo=pnpm)
![Nuitka](https://img.shields.io/badge/Compiler-Nuitka-blue?logo=python)
![License](https://img.shields.io/badge/License-GPLv3-blue.svg)
[![DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/LeoOfGit/OmniPack)

*专注于开发者所需的**隔离环境与系统包管理管家**。*
> **OmniPack 是一款专为 Python (uv/pip)、Node.js (npm/pnpm) 以及 Windows 系统包管理器 (WinGet) 设计的高性能图形化管理工具。** 旨在帮助开发者更直观地管控本地散乱的虚拟环境、深度透视依赖树，并在 Windows 下统一纳管系统应用，显著提升包管理效率。

---
![OmniPack Node.js View](./resources/Node.js.png)

## 💡 为什么需要 OmniPack？

在市面上，我们已经有了像 UniGetUI 这样优秀的全局应用商店，也有了原生的强大命令行工具（如 `pip`、`npm`、`pnpm`、`winget`）。**那么，OmniPack 解决的是什么痛点？**

如果你名下有很多项目，你的磁盘上肯定散落着**数十个**包含 `.venv` 或 `node_modules` 的历史项目文件夹。
- 每次想要检查或更新某个项目的依赖，你都需要经历：找路径 -> 打开终端 -> `cd` -> `activate` -> 敲击冗长的命令... 
- 当你面对一份数百行的 `pip list` 扁平报错列表时，你根本不知道到底是**哪个顶层依赖**引入了这个该死的冲突版本。
- 当你在管理员终端中卸载某些用户软件时，往往会被系统权限或包管理器的机制性规则阻断。

OmniPack 就是为此而生：**它不是系统应用商店，它是你在工程代码海洋中的环境隔离微观管家。**

---

## ✨ 核心特性

### 🖥️ 内置交互式 PTY 终端与自适应任务监控
彻底告别只能看、不能动、甚至会因为交互性提问导致死锁的“模拟控制台”！OmniPack 将真正的伪终端 (PTY) 引擎直接整合到了 UI 界面中：
- **真正的 PTY 伪终端**：Windows 系统下通过 Nuitka 智能引入轻量级 `pywinpty`，编译体积增量极小；macOS / Linux 系统下直接调用 Python 原生标准库 `pty` 与 `os.fork()`，实现 **0 MB 额外体积开销** 的完美跨平台共享。
- **高色彩 ANSI 与动态进度条**：流式数据由轻量级色彩流解析库 `pyte` 强力驱动，完美支持终端 ANSI 转义字符序列的色彩染色（提供 VS Code 暗色调色盘），并且能完美流式呈现 `uv`、`pip`、`pnpm` 等包管理器的**动态字符进度条**。
- **静默环境同步与操作 Marker 拦截**：左侧环境卡片与工作目录变化时，主程序可无感地向 PTY 管道发送静默指令，在终端中实现自动 `cd` 切换目录和 `activate` 激活 venv。执行包安装、更新或卸载时，主程序将 CLI 语句写进终端执行，并通过唯一的 UUID 标记（Marker）进行结果过滤与成功捕获，结束后自动触发 UI 的**增量快速刷新 (Fast Refresh)**，响应极为迅速。
- **自适应任务监控浮动面板 (TaskMonitorWidget)**：常驻于控制台与终端之间，自适应宽屏 34px 紧凑单行与窄屏 72px 详情双行模式。为运行时安装与系统升级提供多步骤流转指示（获取源 -> 下载包 -> 校验签名 -> 系统安装），实时度量瞬时下载速度、已下载/总大小、剩余时间（ETA），并提供官网 Release 直达按钮。
- **Shell 自动选择与进程清理**：Windows 默认按 PowerShell 7、Windows PowerShell、`cmd.exe` 的顺序选择可用 Shell；macOS/Linux 使用 `$SHELL`，不可用时回退到 `/bin/sh`。设置中也可选择自定义 Shell 与模拟/真实终端模式。关闭 OmniPack 时会一并清理终端子进程。

### 🐍 Python 虚拟环境与依赖深度透视 (uv / pip)
摆脱命令行的扁平列表黑盒，深度掌控每一个 Python 环境：
- **原生的 `uv` 极速引擎支持**：底层深度整合 Astral sh 的 `uv` 引擎，享受比传统 pip 快一个数量级的下载与解析速度。支持在设置中一键在线更新或在缺失时全自动部署。
- **层级依赖树与幽灵依赖识别**：Top-Level 视图过滤干扰，清晰还原真实手动安装的依赖层级树。自动捕获代码中调用了却未在配置文件中正式声明的“幽灵依赖 (Ghost Deps)”。
- **约束感知深度透视与安全中间版本**：当包的最新版违反依赖约束时，自动搜索历史版本推荐约束范围内的最高安全中间版本（蓝色 `🔒` 高亮且支持一键升级）；若无安全路径则显示橙色 `⚠` 并不被 Outdated 自动勾选。自动识别硬件构建变体（如 CUDA 切到 CPU 显示 `🔀`）。
- **用户目录与系统环境双轨隔离**：支持 Python user site-packages 的双路径并发扫描与非管理员特权 `--target` 降级，避免破坏全局环境。
- **虚拟环境破损诊断与三合一修复向导 (EnvRepairDialog)**：当全局 Python 被更新或移除导致虚拟环境失效时，卡片自动标注红色的 `⚠️ Damaged`。向导提供三种修复策略：重新安装原依赖 Python 版本、一键无缝迁移重定向（Rewrite）到系统中其它有效 Python 解释器、或生成手动修复脚本。
- **源码宿主环境退出后更新 (Self-Hosting Deferred Update)**：源码运行时识别并标注 `[当前宿主]`。更新宿主环境中的包或 Python 运行时，会先退出 OmniPack，再由平台自带的更新器执行操作并在成功后重启：Windows 使用 PowerShell，Linux/macOS 使用 `/bin/sh`。更新器不导入 OmniPack 的第三方依赖；包更新后会安全清理已被有效新版取代、且缺少 `RECORD` 的旧版分发元数据，并避免重复包记录造成更新数量误报。
- **按包启用预发布版本更新**：可在 Python 包配置中单独允许 pip 使用 `--pre` 更新该包，不影响其他包的更新策略。
- **Wheel 批量离线下载与 URL 导出**：支持一键为所有待更新的包批量下载 `.whl` 二进制安装文件至本地目录，或结合 PyPI API 与 Simple 索引导出适配全平台的 wheel 下载直链文本列表。

![OmniPack Python View](./resources/Python.png)

### 📦 Node.js 现代工程包管理 (npm / pnpm)
全面拥抱现代前端包管理生态，提供极致的版本与依赖掌控：
- **pnpm 现代化后端原生支持**：支持启用 pnpm 作为核心包管理器引擎，大幅提升安装效率并节省磁盘空间。系统自动扫描定位 PATH 与用户目录下的 pnpm 进程。
- **全局环境混合扫描与精准路由**：在全局环境（Global Packages）中无感合并展示 npm 与 pnpm 安装的工具包，挂载橙色 `[pnpm]` 徽章。卸载或更新时，系统根据包的实际安装来源自动分发为 `npm` 或 `pnpm` 对应指令，协同并存、精准执行。
- **SemVer 2.0.0 规范比对与 10 类渠道感知**：完全遵循语义化版本规范，正确判定预发布阶段（`1.2.3 > 1.2.3-alpha.1`），兼容点分隔与短横线语法。支持精确识别 `alpha`、`beta`、`rc`、`canary`、`next`、`nightly`、`preview`、`dev`、`insiders`、`experimental` 等 10 大预发布分支。
- **秒级 HTTP dist-tags 获取与动态配置升级**：优先通过 HTTP 直连 npm registry 获取渠道版本，秒级响应。包配置对话框支持动态刷新远端渠道，切换更新渠道后即刻根据 SemVer 计算可用版本并触发升级。
- **项目深度溯源**：拖入或选择任意深层子目录，自动向上溯源确定项目根节点并解析 `package.json`。
- **Node.js 运行时补丁更新**：检测到同周期补丁升级时，卡片提供独立的 `Nd` 按钮一键升级 Node 运行时本体。

### 🪟 Windows 内置 WinGet 深度集成 (Windows 特有)
无需打开复杂的命令行或第三方应用商店，OmniPack 原生纳管 Windows 内置包管理器 **WinGet**：
- **统一的应用管理与 Scope 智能标记**：统一展示系统内安装的所有桌面软件，通过审计物理安装路径智能标注 `[sys]`（系统级）与 `[user]`（用户级）高亮标签，当双端同时存在时并列展示双重标记。
- **管理员权限下用户级程序卸载双层保障体系**：
  - **一级保障（ARP 原生卸载器彻底清理）**：深度扫描注册表，直接调用软件官方原生卸载器（MSI 自动切换 `/X {GUID}`，标准 EXE 自动追加静默参数），并通过 `start "" /wait` 同步等待，**真正调用官方卸载逻辑彻底清理文件与注册表，不留残留**。
  - **二级保障（Windows 令牌降权执行器 `de_elevate`）**：对绿色便携版（Portable）等无注册表项的应用，复制标准用户主令牌（`TokenLinkedToken`），以非提权普通身份启动 `winget uninstall`，完美绕过 WinGet 1.29+ 在提权下的 `0x8A15007D` 报错拦截。
- **UWP/MSIX 备置应用离线感知与重注册**：离线扫描注册表与 `AppxManifest.xml` 清单，感知系统已备置（Staged）但当前用户未激活的 UWP 应用，在 UI 中以 Missing 挂载 `[Staged]` 展现，提供一键后台注册安装（`Add-AppxPackage`）或精准卸载。
- **批量更新并发预下载流水线**：批量更新时采用 `ThreadPoolExecutor` 多线程并发预拉取安装包与清单，随后在终端中直接通过 `--manifest` 本地清单模式静默批量安装，消除网络串行超时。
- **核心包安全拦截与 Win32 智能去重 (ARP Deduplication)**：自动探测并拦截系统核心受保护应用（如 App Installer, Edge, Store 等）的卸载按钮；基于 GUID 与哈希去重逻辑，完美消除传统注册表别名产生的重复条目。
- **命令行等宽解析**：自研基于东亚宽字符宽度 padding 的等宽解析引擎，彻底解决 WinGet 表格输出中的空值列与列错位漂移问题。
- **锁定更新 (Blocking Pin)**：原生支持 `winget pin` 指令，一键锁定特定应用版本并展示 `[Pinned]` 徽章。
- **智能 Scope 自动回退 (Scope Fallback)**：系统级安装受阻时，后台自动回退执行 `--scope user` 权限进行补救重试。

![Winget 管理主界面](./resources/Winget.png)

### 🐧 跨平台运行环境自愈与安装引导
OmniPack 实现了跨 Windows、macOS 和 Linux 系统的运行时环境自愈与全自动部署：
- **智能缺失引导界面 (RuntimeSetupWidget)**：当 Pip、Npm 或 WinGet 面板中未检测到任何可用环境时，UI 底部自动展现引导卡片，一键自动下载安装最新的 Python、Node.js 或 WinGet 客户端。
- **WinGet 系统级全自动修复 (Windows)**：若 Windows 系统缺失 WinGet 客户端，OmniPack 可在后台借助 PowerShell 异步从 GitHub 获取官方最新 `.msixbundle`，连同 `VCLibs` 与 `UI.Xaml` 系统依赖一并静默安装，支持网络代理。
- **macOS 与 Linux 一键配置**：Linux 下自动通过 `uv` 极速安装 Python，Node.js 则拉取二进制包解压并软链接到本地 bin；macOS 下自动获取官方 `.pkg` 安装包并流式拉起系统图形安装器。
- **后台后端自动补齐 (BackendAutoInstallerWorker)**：软件启动时后台异步自检，若开启自动安装选项则自动静默部署并配置缺失的 `uv` 与 `pnpm` 后端。

### 🛠️ 开发者体验与 UI 细节打磨
- **环境卡片拖拽重排与快速管理**：卡片支持鼠标拖拽重新排序并持久化；右键卡片头部可快速重命名、删除或一键跳转定位到设置面板对应行。
- **多通道与批量导入 (Batch Paste)**：底部常驻“➕ Add Environment”，支持从文件管理器或 Everything 中复制多个目录直接粘贴导入，自动去重与智能命名。
- **全局文本可复制与包详情导出**：所有提示框、警告框均支持文本鼠标选定与 Ctrl+C 复制；包配置框提供 `Copy Details` 按钮一键导出完整环境信息。
- **设置中心异步镜像源探测**：内嵌后台异步检测线程，打开设置页面时无感检测系统级镜像源，界面操作完全不卡顿。
- **编译级原生性能**：全面适配 Nuitka，支持编译为零依赖原生的单文件独立程序。

---

## 🚀 快速上手 (Quick Start)

### 方法 1：下载免安装便携版 (推荐)
前往 Github Releases 区域获取最新构建的单文件包（支持 Windows/Linux/macOS）。下载后双击即可运行，你的配置和操作数据均会自动记录，环境随你而走。

### 方法 2：源码运行
1. 确保已安装 Python 3.10+
2. 克隆仓库并安装依赖：
   ```bash
   git clone https://github.com/LeoOfGit/OmniPack.git
   cd OmniPack
   pip install -r requirements.txt
   ```
3. 运行程序：
   ```bash
   python OmniPack.py
   ```

---

## 📚 详细文档与指南

- 使用中的疑问？快捷键？高级特性？ 👉 [**《OmniPack 用户指南 (UserGuide)》**](./docs/UserGuide.zh-CN.md)
- 关于底层 `QThread` 同步逻辑与配置落盘细节？ 👉 [**《OmniPack 架构说明 (Architecture)》**](./docs/Architecture.zh-CN.md)
- 各版本的历史演进与更新日志？ 👉 [**《OmniPack 版本更新志 (Changelog)》**](./docs/Changelog.md)
- 如何从源码编译为单文件可执行程序？ 👉 [**《OmniPack 编译指南 (Compile)》**](./docs/Compile.zh-CN.md)
- 想要通过交互式 AI 了解本项目？ 👉 [**《OmniPack DeepWiki》**](https://deepwiki.com/LeoOfGit/OmniPack)

---

<div align="center">
  <sub>OmniPack - 专为开发者打造的全平台隔离环境与系统包管理利器。</sub>
</div>
