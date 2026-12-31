# 内建终端 Shell 与进程生命周期

## 当前行为

保留 PTY 架构（Windows 使用 `pywinpty`，macOS/Linux 使用 `pty`），并在现有终端渲染层（`pyte` + Qt 自绘）上改进 Shell 选择和进程清理。

- Windows 默认按 `pwsh` → `powershell` → `cmd.exe` 顺序探测可用 Shell。
- macOS/Linux 默认使用 `$SHELL`，无有效 Shell 时回退到 `/bin/sh`；也支持自定义可执行文件。
- 设置页可配置终端模式和 Shell。已有显式 Shell 配置继续生效；修改设置后需重启 OmniPack。
- 关闭终端时，Windows 使用 `taskkill /T /F` 清理整个进程树；POSIX 系统尝试向进程组发送 `SIGHUP`，并回收子进程。
- PTY 读取线程在检测到进程退出后继续读取已缓冲输出，避免丢失最后一段终端内容。
- 主窗口关闭和应用退出都会调用终端清理逻辑。

## 相关实现与测试

| 文件 | 职责 |
|---|---|
| `core/terminal/shells.py` | Windows 自动 Shell 探测 |
| `core/config.py` | 跨平台 Shell 配置默认值与解析 |
| `ui/panels/settings_dialog.py` | 平台适配的 Shell 选项 |
| `ui/widgets/terminal_panel.py` | Shell 解析及终端关闭清理 |
| `core/terminal/backend.py` | 平台 PTY 后端与进程清理 |
| `core/terminal/output_thread.py` | 退出后的 PTY 缓冲输出排空 |
| `tests/test_terminal_shells.py` | Shell 探测顺序与 `auto` 配置解析测试 |

命令渲染仍由 `ShellCommandRenderer` 按 Shell 类型处理；本次无需替换 PTY 架构或重写渲染层。
