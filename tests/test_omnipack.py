import os
import pytest
from core.npm_spec import split_npm_spec
from core.terminal.command_renderer import ShellCommandRenderer
from core.config import ConfigManager
from version import __version__

def test_split_npm_spec():
    assert split_npm_spec("react") == ("react", None)
    assert split_npm_spec("react@18") == ("react", "18")
    assert split_npm_spec("@vue/cli") == ("@vue/cli", None)
    assert split_npm_spec("@vue/cli@latest") == ("@vue/cli", "latest")
    assert split_npm_spec("@scope/pkg@1.2.3") == ("@scope/pkg", "1.2.3")

def test_command_renderer_cmd():
    cmd = ["C:\\Program Files\\nodejs\\npm.cmd", "install", "react"]
    res = ShellCommandRenderer.render(cmd, "cmd.exe")
    assert res == '"C:\\Program Files\\nodejs\\npm.cmd" install react'

def test_command_renderer_pwsh():
    cmd = ["C:\\Program Files\\nodejs\\npm.cmd", "install", "react"]
    res = ShellCommandRenderer.render(cmd, "powershell.exe")
    assert res == "& 'C:\\Program Files\\nodejs\\npm.cmd' 'install' 'react'"

def test_command_renderer_pwsh_no_args():
    cmd = ["C:\\Program Files\\nodejs\\npm.cmd"]
    res = ShellCommandRenderer.render(cmd, "pwsh.exe")
    assert res == '& \'C:\\Program Files\\nodejs\\npm.cmd\''

def test_command_renderer_posix():
    cmd = ["/usr/local/bin/npm", "install", "react"]
    res = ShellCommandRenderer.render(cmd, "bash")
    assert res == "/usr/local/bin/npm install react"

def test_append_marker_cmd():
    import tempfile
    import os
    tmp = tempfile.gettempdir()
    marker_file = os.path.join(tmp, "MARKER.done").replace('/', '\\')
    res = ShellCommandRenderer.append_marker("echo foo", "MARKER", "cmd.exe", True)
    assert res == f"echo foo\necho %ERRORLEVEL% > \"{marker_file}\""

def test_append_marker_pwsh():
    import tempfile
    import os
    tmp = tempfile.gettempdir()
    marker_file = os.path.join(tmp, "MARKER.done").replace('/', '\\')
    res = ShellCommandRenderer.append_marker("echo foo", "MARKER", "powershell", True)
    assert res == f"echo foo ; $LASTEXITCODE | Out-File -FilePath '{marker_file}' -Encoding ascii"

def test_config_manager_corrupt_json(tmp_path, monkeypatch):
    import core.config
    monkeypatch.setattr(core.config, "get_persistent_root", lambda: tmp_path)
    config_file = tmp_path / "omnipack_config.json"
    config_file.write_text("{corrupt json", encoding="utf-8")
    
    mgr = ConfigManager()
    # It should not crash, it should load default
    assert mgr.config is not None
    assert mgr.config.version == __version__
    
    # Check if a backup was created
    backups = list(tmp_path.glob("omnipack_config.corrupt.*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{corrupt json"

def test_parse_winget_table():
    from core.winget_helpers import parse_winget_table
    output_en = """Name     Id       Version   Available  Source
----     --       -------   ---------  ------
OmniPack pkg_id   1.0.0     2.0.0      winget
"""
    res = parse_winget_table(output_en)
    assert len(res) == 1
    assert res[0]["name"] == "OmniPack"
    assert res[0]["id"] == "pkg_id"
    assert res[0]["available"] == "2.0.0"

    output_zh = """名称     ID       版本      可用       源
----     --       ----      ----       --
OmniPack pkg_id   1.0.0     2.0.0      winget
"""
    res_zh = parse_winget_table(output_zh)
    assert len(res_zh) == 1
    assert res_zh[0]["name"] == "OmniPack"

    # Test with installed/search modes which trigger the regex [^\s\x00]+
    res_zh_installed = parse_winget_table(output_zh, mode="installed")
    assert len(res_zh_installed) == 1
    assert res_zh_installed[0]["name"] == "OmniPack"
    assert res_zh_installed[0]["source"] == "winget"

def test_marker_parser():
    import re
    buffer = "some output\n__OMNIPACK_OP_DONE_123__:-1\n"
    match = re.search(r"(?:^|[\r\n])(__OMNIPACK_OP_DONE_[a-f0-9]+__)(?::(-?\d+))?", buffer)
    assert match is not None
    assert match.group(1) == "__OMNIPACK_OP_DONE_123__"
    assert match.group(2) == "-1"

    buffer_no_code = "some output\n__OMNIPACK_OP_DONE_123__\n"
    match = re.search(r"(?:^|[\r\n])(__OMNIPACK_OP_DONE_[a-f0-9]+__)(?::(-?\d+))?", buffer_no_code)
    assert match is not None
    assert match.group(1) == "__OMNIPACK_OP_DONE_123__"
    assert match.group(2) is None

def test_pwsh_marker_execution():
    import subprocess
    import tempfile
    import os
    if os.name != "nt":
        return
    cmd = ["cmd.exe", "/c", "exit 42"]
    res = ShellCommandRenderer.render(cmd, "powershell")
    import uuid
    marker_name = f"MARKER_{uuid.uuid4().hex}"
    marker_cmd = ShellCommandRenderer.append_marker(res, marker_name, "powershell", True)
    
    marker_file = os.path.join(tempfile.gettempdir(), f"{marker_name}.done")
    if os.path.exists(marker_file):
        os.remove(marker_file)
        
    p = subprocess.run(["powershell.exe", "-NoProfile", "-Command", marker_cmd], capture_output=True, text=True)
    
    assert os.path.exists(marker_file)
    with open(marker_file, "r") as f:
        assert f.read().strip() == "42"
    os.remove(marker_file)

def test_import_all_core_modules():
    import ui.panels.pip_panel
    import ui.panels.npm_panel
    import ui.panels.winget_panel
    import managers.pip_manager
    import managers.npm_manager
    import managers.winget_manager
    import core.pypi_cache
    import core.runtime_update
    import ui.widgets.add_package_dialog

def test_terminal_write_ends_with_newline():
    from unittest.mock import MagicMock
    from ui.panels.npm_panel import NpmPanel
    
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    panel = NpmPanel(MagicMock(), None)
    panel.terminal = MagicMock()
    panel.npm_mgr.build_remove_command = MagicMock(return_value=["npm", "uninstall", "react"])
    
    env_mock = MagicMock()
    env_mock.path = "test_env"
    panel._find_env_by_path = MagicMock(return_value=env_mock)
    
    # Mock QMessageBox.question to return Yes
    from PySide6.QtWidgets import QMessageBox
    orig_question = QMessageBox.question
    QMessageBox.question = MagicMock(return_value=QMessageBox.Yes)
    
    try:
        panel._start_pkg_remove("react", "test_env")
        assert panel.terminal.write.called
        written_str = panel.terminal.write.call_args[0][0]
        # Must end with actual \r or \n character, not literal string \\n
        assert written_str.endswith("\r") or written_str.endswith("\n")
        assert not written_str.endswith("\\n")
    finally:
        QMessageBox.question = orig_question

def test_cmd_marker_execution():
    import subprocess
    import tempfile
    import os
    if os.name != "nt":
        return
    cmd = ["cmd.exe", "/c", "exit 42"]
    res = ShellCommandRenderer.render(cmd, "cmd.exe")
    import uuid
    marker_name = f"MARKER_{uuid.uuid4().hex}"
    marker_cmd = ShellCommandRenderer.append_marker(res, marker_name, "cmd.exe", True)
    
    marker_file = os.path.join(tempfile.gettempdir(), f"{marker_name}.done")
    if os.path.exists(marker_file):
        os.remove(marker_file)
        
    p = subprocess.run(["cmd.exe", "/Q"], input=marker_cmd + "\nexit\n", capture_output=True, text=True)
    
    assert os.path.exists(marker_file)
    with open(marker_file, "r") as f:
        assert f.read().strip() == "42"
    os.remove(marker_file)

def test_winget_fallback_commands():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.winget_mgr.build_update_command.return_value = ["winget", "upgrade", "foo"]
    panel.winget_mgr.build_update_fallback_install_command.return_value = ["winget", "install", "foo"]
    
    env_mock = MagicMock()
    
    # Test pwsh
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="powershell.exe")
    pwsh_cmd = panel._build_update_terminal_command(env_mock, {}, "MARKER")
    assert "if ($LASTEXITCODE -ne 0) { & 'winget' 'install' 'foo' }" in pwsh_cmd
    
    # Test cmd
    panel.terminal._resolve_shell = MagicMock(return_value="cmd.exe")
    cmd_cmd = panel._build_update_terminal_command(env_mock, {}, "MARKER")
    
    import tempfile
    import os
    tmp = tempfile.gettempdir()
    marker_file = os.path.join(tmp, "MARKER.done").replace('/', '\\')
    
    assert 'winget upgrade foo || winget install foo' in cmd_cmd
    assert f'\necho %ERRORLEVEL% > "{marker_file}"' in cmd_cmd

def test_npm_install_channel_parsing():
    from unittest.mock import MagicMock
    from ui.panels.npm_panel import NpmPanel
    from managers.npm_manager import NpmManager
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = NpmPanel(MagicMock(), None)
    panel.terminal = MagicMock()
    
    env_mock = MagicMock()
    env_mock.path = "test_env"
    panel._get_env = MagicMock(return_value=env_mock)
    
    # We mock build_install_command to capture what it receives
    panel.npm_mgr.build_install_command = MagicMock(return_value=["npm", "install"])
    
    # 1. Plain package
    panel._start_pkg_install("test_env", "react")
    panel.npm_mgr.build_install_command.assert_called_with(env_mock, "react", channel="latest")
    
    # 2. Explicit tag
    panel._start_pkg_install("test_env", "react@beta")
    panel.npm_mgr.build_install_command.assert_called_with(env_mock, "react@beta", channel="latest")
    
    # 3. Scoped with tag
    panel._start_pkg_install("test_env", "@scope/pkg@next")
    panel.npm_mgr.build_install_command.assert_called_with(env_mock, "@scope/pkg@next", channel="latest")
    
    # Now let's test NpmManager's actual build_install_command
    npm_mgr = NpmManager(MagicMock())
    
    # 1. Plain package -> becomes pkg@latest
    cmd = npm_mgr.build_install_command(env_mock, "react", channel="latest")
    assert "react@latest" in cmd
    
    # 2. Scoped package with beta -> tag preserved
    cmd = npm_mgr.build_install_command(env_mock, "@scope/pkg@beta", channel="latest")
    assert "@scope/pkg@beta" in cmd
    
    # 3. Multiple packages -> mixed tags
    cmd = npm_mgr.build_install_command(env_mock, "vue @types/node@18", channel="latest")
    assert "vue@latest" in cmd
    assert "@types/node@18" in cmd

def test_winget_batch_write_path():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.terminal = MagicMock()

    panel._batch_update()
    assert panel.terminal.write.called

def test_pip_panel_fs_watcher_sync():
    from ui.panels.pip_panel import PipPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    import os
    
    app = QApplication.instance() or QApplication([])
    config_mgr = MagicMock()
    panel = PipPanel(config_mgr, None)
    
    env_mock = MagicMock()
    env_mock.path = "/mock/venv"
    panel.pip_mgr.environments = [env_mock]
    
    panel._get_site_packages_path = MagicMock(return_value="/mock/venv/Lib/site-packages")
    panel._refresh_single_env = MagicMock()
    
    changed_path = os.path.normpath("/mock/venv/Lib/site-packages")
    panel._on_directory_changed(changed_path)
    
    norm_key = panel._path_key(env_mock.path)
    assert norm_key in panel._fs_debounce_timers
    
    panel._on_fs_debounce_timeout(env_mock)
    panel._refresh_single_env.assert_called_once_with(env_mock.path)


def test_pip_panel_update_all_uses_safe_version():
    from ui.panels.pip_panel import PipPanel
    from core.manager_base import Package
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = PipPanel(MagicMock(), None)
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="powershell.exe")
    panel.pip_mgr.build_update_command = MagicMock(return_value=["uv", "pip", "install", "-U"])

    constrained = Package(
        name="A",
        version="1.6",
        latest_version="2.1",
        has_update=True,
        breaks_constraint=True,
        safe_update_version="1.9",
    )
    unconstrained = Package(
        name="B",
        version="1.0",
        latest_version="1.1",
        has_update=True,
    )
    blocked = Package(
        name="C",
        version="1.0",
        latest_version="2.0",
        has_update=True,
        breaks_constraint=True,
        safe_update_version="",
    )

    env_mock = MagicMock()
    env_mock.path = "test_env"
    env_mock.name = "Test Env"
    env_mock.is_scanned = True
    env_mock.packages = [constrained, unconstrained, blocked]
    panel._find_env_by_path = MagicMock(return_value=env_mock)

    panel._update_all_in_env(env_mock.path)

    panel.pip_mgr.build_update_command.assert_called_once_with(env_mock, ["A==1.9", "B"])


def test_pip_panel_batch_update_uses_safe_version():
    from ui.panels.pip_panel import PipPanel
    from core.manager_base import Package
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = PipPanel(MagicMock(), None)
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="powershell.exe")
    panel.pip_mgr.build_update_command = MagicMock(return_value=["uv", "pip", "install", "-U"])

    constrained = Package(
        name="A",
        version="1.6",
        latest_version="2.1",
        has_update=True,
        is_selected=True,
        breaks_constraint=True,
        safe_update_version="1.9",
    )
    unconstrained = Package(
        name="B",
        version="1.0",
        latest_version="1.1",
        has_update=True,
        is_selected=True,
    )
    blocked = Package(
        name="C",
        version="1.0",
        latest_version="2.0",
        has_update=True,
        is_selected=True,
        breaks_constraint=True,
        safe_update_version="",
    )

    env_mock = MagicMock()
    env_mock.path = "test_env"
    env_mock.is_scanned = True
    env_mock.packages = [constrained, unconstrained, blocked]

    card_mock = MagicMock()
    card_mock.env = env_mock
    panel._env_cards = {"test_env": card_mock}

    panel._batch_update()

    panel.pip_mgr.build_update_command.assert_called_once_with(env_mock, ["A==1.9", "B"])

def test_npm_panel_fs_watcher_sync():
    from ui.panels.npm_panel import NpmPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    import os
    
    app = QApplication.instance() or QApplication([])
    config_mgr = MagicMock()
    panel = NpmPanel(config_mgr, None)
    
    env_mock = MagicMock()
    env_mock.path = "/mock/project"
    panel.npm_mgr.environments = [env_mock]
    
    panel._refresh_single_env = MagicMock()
    
    changed_path = os.path.normpath(os.path.join(env_mock.path, "node_modules"))
    panel._on_directory_changed(changed_path)
    
    norm_key = panel._path_key(env_mock.path)
    assert norm_key in panel._fs_debounce_timers
    
    panel._on_fs_debounce_timeout(env_mock)
    panel._refresh_single_env.assert_called_once_with(env_mock.path)

def test_winget_real_write_path():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.winget_mgr.build_update_command.return_value = ["winget", "upgrade", "foo"]
    panel.winget_mgr.build_update_fallback_install_command.return_value = ["winget", "install", "foo"]
    
    env_mock = MagicMock()
    panel._get_env = MagicMock(return_value=env_mock)
    pkg_mock = MagicMock()
    pkg_mock.name = "foo"
    panel._find_package = MagicMock(return_value=pkg_mock)
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="cmd.exe")
    
    # This should not raise NameError
    panel._start_pkg_update("foo", "latest", "env")
    assert panel.terminal.write.called

def test_cmd_marker_pywinpty():
    import os
    if os.name != "nt":
        return
    import time
    from core.terminal.command_renderer import ShellCommandRenderer
    try:
        from winpty import PtyProcess
    except ImportError:
        return # Skip if pywinpty is not available
    
    cmd = ["cmd.exe", "/c", "exit 42"]
    res = ShellCommandRenderer.render(cmd, "cmd.exe")
    import uuid
    marker_name = f"MARKER_{uuid.uuid4().hex}"
    marker_cmd = ShellCommandRenderer.append_marker(res, marker_name, "cmd.exe", True)
    
    pty = PtyProcess.spawn("cmd.exe")
    
    # Mock a terminal with write method that writes to pty
    class MockTerminal:
        def write(self, text):
            pty.write(text)
            
    ShellCommandRenderer.write_rendered_command(MockTerminal(), marker_cmd)
    
    # Wait for the marker file to appear
    import tempfile
    marker_file = os.path.join(tempfile.gettempdir(), f"{marker_name}.done")
    if os.path.exists(marker_file):
        os.remove(marker_file)

    output = ""
    for _ in range(20):
        try:
            pass
        except Exception:
            pass
        if os.path.exists(marker_file):
            break
        time.sleep(0.1)
    
    pty.terminate()
    assert os.path.exists(marker_file)
    with open(marker_file, "r") as f:
        assert f.read().strip() == "42"
    os.remove(marker_file)

def test_winget_batch_write_path():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.winget_mgr.build_remove_command.return_value = ["winget", "uninstall", "foo"]
    
    env_mock = MagicMock()
    env_mock.path = "test_env"
    env_mock.is_scanned = True
    
    pkg_mock = MagicMock()
    pkg_mock.name = "foo"
    pkg_mock.is_selected = True
    env_mock.packages = [pkg_mock]
    
    card_mock = MagicMock()
    card_mock.env = env_mock
    panel._env_cards = {"test_env": card_mock}
    
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="cmd.exe")
    
    from PySide6.QtWidgets import QMessageBox
    orig_question = QMessageBox.question
    QMessageBox.question = MagicMock(return_value=QMessageBox.Yes)
    
    try:
        panel._batch_remove()
        assert panel.terminal.write.called
    finally:
        QMessageBox.question = orig_question

def test_winget_sanitize_output():
    from core.winget_helpers import _sanitize_terminal_output, parse_winget_table
    
    # Test ANSI removal
    raw = "\x1b[2J\x1b[H\x1b[?25lName      Id\n----      --\nFoo       bar"
    clean = _sanitize_terminal_output(raw)
    assert "Name      Id" in clean
    assert "\x1b" not in clean
    
    # Test \r and \b processing
    raw2 = "-\r\\\r|\r/\rName                                   Id\n-----------------------------------------  --\nFoo                                        bar"
    clean2 = _sanitize_terminal_output(raw2)
    assert clean2.startswith("Name")
    
    raw3 = "  - \b\b\b \\ \b\b\bName   Id\n----   --\nFoo    bar"
    clean3 = _sanitize_terminal_output(raw3)
    assert "Name" in clean3
    
    # Verify the table parser works with the dirty output
    app = QApplication.instance() or QApplication([])
    panel = PipPanel(MagicMock(), None)
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="powershell.exe")
    panel.pip_mgr.build_update_command = MagicMock(return_value=["uv", "pip", "install", "-U"])

    constrained = Package(
        name="A",
        version="1.6",
        latest_version="2.1",
        has_update=True,
        is_selected=True,
        breaks_constraint=True,
        safe_update_version="1.9",
    )
    unconstrained = Package(
        name="B",
        version="1.0",
        latest_version="1.1",
        has_update=True,
        is_selected=True,
    )
    blocked = Package(
        name="C",
        version="1.0",
        latest_version="2.0",
        has_update=True,
        is_selected=True,
        breaks_constraint=True,
        safe_update_version="",
    )

    env_mock = MagicMock()
    env_mock.path = "test_env"
    env_mock.is_scanned = True
    env_mock.packages = [constrained, unconstrained, blocked]

    card_mock = MagicMock()
    card_mock.env = env_mock
    panel._env_cards = {"test_env": card_mock}

    panel._batch_update()

    panel.pip_mgr.build_update_command.assert_called_once_with(env_mock, ["A==1.9", "B"])

def test_npm_panel_fs_watcher_sync():
    from ui.panels.npm_panel import NpmPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    import os
    
    app = QApplication.instance() or QApplication([])
    config_mgr = MagicMock()
    panel = NpmPanel(config_mgr, None)
    
    env_mock = MagicMock()
    env_mock.path = "/mock/project"
    panel.npm_mgr.environments = [env_mock]
    
    panel._refresh_single_env = MagicMock()
    
    changed_path = os.path.normpath(os.path.join(env_mock.path, "node_modules"))
    panel._on_directory_changed(changed_path)
    
    norm_key = panel._path_key(env_mock.path)
    assert norm_key in panel._fs_debounce_timers
    
    panel._on_fs_debounce_timeout(env_mock)
    panel._refresh_single_env.assert_called_once_with(env_mock.path)

def test_winget_real_write_path():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.winget_mgr.build_update_command.return_value = ["winget", "upgrade", "foo"]
    panel.winget_mgr.build_update_fallback_install_command.return_value = ["winget", "install", "foo"]
    
    env_mock = MagicMock()
    panel._get_env = MagicMock(return_value=env_mock)
    pkg_mock = MagicMock()
    pkg_mock.name = "foo"
    panel._find_package = MagicMock(return_value=pkg_mock)
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="cmd.exe")
    
    # This should not raise NameError
    panel._start_pkg_update("foo", "latest", "env")
    assert panel.terminal.write.called

def test_cmd_marker_pywinpty():
    import os
    if os.name != "nt":
        return
    import time
    from core.terminal.command_renderer import ShellCommandRenderer
    try:
        from winpty import PtyProcess
    except ImportError:
        return # Skip if pywinpty is not available
    
    cmd = ["cmd.exe", "/c", "exit 42"]
    res = ShellCommandRenderer.render(cmd, "cmd.exe")
    import uuid
    marker_name = f"MARKER_{uuid.uuid4().hex}"
    marker_cmd = ShellCommandRenderer.append_marker(res, marker_name, "cmd.exe", True)
    
    pty = PtyProcess.spawn("cmd.exe")
    
    # Mock a terminal with write method that writes to pty
    class MockTerminal:
        def write(self, text):
            pty.write(text)
            
    ShellCommandRenderer.write_rendered_command(MockTerminal(), marker_cmd)
    
    # Wait for the marker file to appear
    import tempfile
    marker_file = os.path.join(tempfile.gettempdir(), f"{marker_name}.done")
    if os.path.exists(marker_file):
        os.remove(marker_file)

    for _ in range(50):
        if os.path.exists(marker_file):
            break
        time.sleep(0.1)
    
    pty.terminate()
    assert os.path.exists(marker_file)
    with open(marker_file, "r") as f:
        assert f.read().strip() == "42"
    os.remove(marker_file)

def test_winget_batch_write_path():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel.winget_mgr.build_remove_command.return_value = ["winget", "uninstall", "foo"]
    
    env_mock = MagicMock()
    env_mock.path = "test_env"
    env_mock.is_scanned = True
    
    pkg_mock = MagicMock()
    pkg_mock.name = "foo"
    pkg_mock.is_selected = True
    env_mock.packages = [pkg_mock]
    
    card_mock = MagicMock()
    card_mock.env = env_mock
    panel._env_cards = {"test_env": card_mock}
    
    panel.terminal = MagicMock()
    panel.terminal._resolve_shell = MagicMock(return_value="cmd.exe")
    
    from PySide6.QtWidgets import QMessageBox
    orig_question = QMessageBox.question
    QMessageBox.question = MagicMock(return_value=QMessageBox.Yes)
    
    try:
        panel._batch_remove()
        assert panel.terminal.write.called
    finally:
        QMessageBox.question = orig_question

def test_winget_sanitize_output():
    from core.winget_helpers import _sanitize_terminal_output, parse_winget_table
    
    # Test ANSI removal
    raw = "\x1b[2J\x1b[H\x1b[?25lName      Id\n----      --\nFoo       bar"
    clean = _sanitize_terminal_output(raw)
    assert "Name      Id" in clean
    assert "\x1b" not in clean
    
    # Test \r and \b processing
    raw2 = "-\r\\\r|\r/\rName                                   Id\n-----------------------------------------  --\nFoo                                        bar"
    clean2 = _sanitize_terminal_output(raw2)
    assert clean2.startswith("Name")
    
    raw3 = "  - \b\b\b \\ \b\b\bName   Id\n----   --\nFoo    bar"
    clean3 = _sanitize_terminal_output(raw3)
    assert "Name" in clean3
    
    # Verify the table parser works with the dirty output
    # Here the raw output has garbage characters that shift the header right by 17 spaces
    raw4 = "   -    -    \\ Name                                   Id\n----------------------------------------------------------------------\nFoo                                        bar"
    rows = parse_winget_table(raw4, mode="installed")
    assert len(rows) == 1
    assert rows[0]["name"] == "Foo"
    assert rows[0]["id"] == "bar"


def test_uwp_dynamic_detection(tmp_path):
    from core.winget_helpers import detect_uwp_package_info
    
    # 1. Test with a non-existent manifest
    is_app, name = detect_uwp_package_info("nonexistent.pkg", None)
    assert not is_app
    assert name is None
    
    # 2. Test with a mock standard appx manifest
    manifest_app = tmp_path / "AppxManifest_App.xml"
    manifest_app.write_text("""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
  <Properties>
    <DisplayName>Mock Application</DisplayName>
  </Properties>
  <Applications>
    <Application Id="App">
    </Application>
  </Applications>
</Package>
""", encoding="utf-8")
    
    is_app, name = detect_uwp_package_info("mock.app", str(manifest_app))
    assert is_app
    assert name == "Mock Application"
    
    # 3. Test with a mock standard framework manifest (no Applications element)
    manifest_fw = tmp_path / "AppxManifest_Fw.xml"
    manifest_fw.write_text("""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
  <Properties>
    <DisplayName>Mock Framework</DisplayName>
  </Properties>
</Package>
""", encoding="utf-8")
    
    is_app, name = detect_uwp_package_info("mock.fw", str(manifest_fw))
    assert not is_app
    # Name fallback should be "Mock Framework"
    assert name == "Mock Framework"
    
    # 4. Test with a mock bundle manifest containing an application package
    manifest_bundle = tmp_path / "AppxBundleManifest.xml"
    manifest_bundle.write_text("""<?xml version="1.0" encoding="utf-8"?>
<Bundle xmlns="http://schemas.microsoft.com/appx/manifest/bundle/windows10">
  <Identity Name="MockBundle" />
  <Packages>
    <Package Type="application" FileName="sub.msix" />
    <Package Type="resource" FileName="sub_res.msix" />
  </Packages>
</Bundle>
""", encoding="utf-8")
    
    is_app, name = detect_uwp_package_info("mock.bundle", str(manifest_bundle))
    assert is_app
    assert name == "Mock Bundle"
    
    # 5. Test with a system path (should return False for is_app)
    sys_manifest = tmp_path / "Windows" / "SystemApps" / "AppxManifest.xml"
    sys_manifest.parent.mkdir(parents=True, exist_ok=True)
    sys_manifest.write_text("""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
  <Properties>
    <DisplayName>System App</DisplayName>
  </Properties>
  <Applications>
    <Application Id="App"></Application>
  </Applications>
</Package>
""", encoding="utf-8")
    
    is_app, name = detect_uwp_package_info("sys.app", str(sys_manifest))
    assert not is_app


def test_winget_version_specific_matching():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    
    # Mock environment and packages
    env = MagicMock()
    
    pkg_1 = MagicMock()
    pkg_1.name = "WindowsAppRuntime.1.7"
    pkg_1.version = "1.7.8"
    pkg_1.metadata = {"package_id": "Microsoft.WindowsAppRuntime.1.7", "location": "system"}
    
    pkg_2 = MagicMock()
    pkg_2.name = "WindowsAppRuntime.1.7"
    pkg_2.version = "1.7.9"
    pkg_2.metadata = {"package_id": "Microsoft.WindowsAppRuntime.1.7", "location": "system"}
    
    env.packages = [pkg_1, pkg_2]
    
    # 1. Match specific version 1.7.8
    match = panel._find_package(env, "Microsoft.WindowsAppRuntime.1.7:system:1.7.8")
    assert match is pkg_1
    
    # 2. Match specific version 1.7.9
    match2 = panel._find_package(env, "Microsoft.WindowsAppRuntime.1.7:system:1.7.9")
    assert match2 is pkg_2
    
    # 3. Match without version (should return first candidate pkg_1)
    match3 = panel._find_package(env, "Microsoft.WindowsAppRuntime.1.7:system")
    assert match3 is pkg_1


def test_winget_pin_query_resolution():
    from ui.panels.winget_panel import WingetPanel
    from unittest.mock import MagicMock
    
    panel = WingetPanel(MagicMock(), None)
    panel.winget_mgr = MagicMock()
    panel._open_package_config_dialog = MagicMock()
    panel._get_env = MagicMock()
    
    env = MagicMock()
    env.path = "env_path"
    panel._get_env.return_value = env
    
    pkg_1 = MagicMock()
    pkg_1.name = "WindowsAppRuntime.1.7"
    pkg_1.version = "1.7.8"
    pkg_1.is_missing = False
    pkg_1.metadata = {"package_id": "Microsoft.WindowsAppRuntime.1.7", "location": "system", "pin_state_known": False}
    
    pkg_2 = MagicMock()
    pkg_2.name = "WindowsAppRuntime.1.7"
    pkg_2.version = "1.7.9"
    pkg_2.is_missing = False
    pkg_2.metadata = {"package_id": "Microsoft.WindowsAppRuntime.1.7", "location": "system", "pin_state_known": False}
    
    env.packages = [pkg_1, pkg_2]
    
    # Trigger config for 1.7.8
    panel._config_package("Microsoft.WindowsAppRuntime.1.7:system:1.7.8", "env_path")
    assert ("env_path", "Microsoft.WindowsAppRuntime.1.7:system:1.7.8") in panel._pin_refresh_targets
    
    # Simulate callback
    panel._on_pin_state_ready("env_path", "Microsoft.WindowsAppRuntime.1.7", False)
    
    # Verify it opened the dialog for pkg_1 (1.7.8) and NOT pkg_2 (1.7.9)
    panel._open_package_config_dialog.assert_called_once_with(env, pkg_1)


def test_download_wheels_command():
    from core.manager_base import Environment, Package
    from managers.pip_manager import PipManager
    from unittest.mock import MagicMock

    cfg_mgr = MagicMock()
    cfg_mgr.config.pip_settings = {"source_mode": "custom", "index_url": "https://pypi.tuna.tsinghua.edu.cn/simple"}
    cfg_mgr.get_proxy_settings.return_value = {}

    pip_mgr = PipManager(cfg_mgr)
    env = Environment(name="test_env", path="C:\\test_venv", type="venv")
    pkg1 = Package(name="numpy", version="1.21.0", has_update=True, latest_version="1.26.0")
    pkg2 = Package(name="requests", version="2.25.0", has_update=True, latest_version="2.31.0")

    worker = pip_mgr.download_updated_wheels(env, [pkg1, pkg2], "C:\\downloads")
    assert worker.pkg_specs == ["numpy==1.26.0", "requests==2.31.0"]
    assert worker.dest_dir == "C:\\downloads"
    assert worker.source_args == ["--index-url", "https://pypi.tuna.tsinghua.edu.cn/simple"]


def test_build_python_runtime_update_command_skip_winget(monkeypatch):
    import os
    from core.runtime_update import build_python_runtime_update_command

    monkeypatch.setattr("os.name", "nt")
    monkeypatch.setattr("shutil.which", lambda cmd: "C:\\Windows\\py.exe" if cmd == "py" else "C:\\Windows\\winget.exe")
    monkeypatch.setattr("core.runtime_update.resolve_venv_root", lambda path: "C:\\my_venv")
    monkeypatch.setattr("core.runtime_update._get_latest_local_python_info", lambda cycle: ("3.14.6", "C:\\Python314\\python.exe", ""))

    cmds, err = build_python_runtime_update_command("venv", "C:\\my_venv", "3.14", target_version="3.14.6")
    assert err == ""
    # Should skip winget and contain only 1 command using local_sys_py
    assert len(cmds) == 1
    assert cmds[0] == ["C:\\Python314\\python.exe", "-m", "venv", "--upgrade", "C:\\my_venv"]


def test_export_whl_urls():
    from core.manager_base import Environment, Package
    from managers.pip_manager import PipManager
    from unittest.mock import MagicMock

    cfg_mgr = MagicMock()
    cfg_mgr.config.pip_settings = {"source_mode": "official"}
    cfg_mgr.get_proxy_settings.return_value = {}

    pip_mgr = PipManager(cfg_mgr)
    env = Environment(name="test_env", path="C:\\test_venv", type="venv")
    pkg1 = Package(name="numpy", version="1.21.0", has_update=True, latest_version="1.26.0")

    worker = pip_mgr.export_updated_wheels_urls(env, [pkg1], "C:\\test_urls.txt")
    assert worker.output_file == "C:\\test_urls.txt"
    assert len(worker.packages) == 1
    assert worker.packages[0].name == "numpy"




def test_package_card_action_target_by_env_type(monkeypatch):
    from core.manager_base import Environment, Package
    from ui.widgets.package_card import PackageCard
    from PySide6.QtWidgets import QApplication
    import sys

    app = QApplication.instance() or QApplication(sys.argv)

    # 1. NPM Global Environment
    npm_env = Environment(name="Global", path="global", type="global")
    npm_pkg = Package(name="@google/gemini-cli", version="0.35.3")
    npm_card = PackageCard(npm_pkg, env=npm_env)
    assert npm_card._action_target() == "@google/gemini-cli"

    # 2. Pip Virtual Environment
    venv_env = Environment(name="venv", path="C:\\test_venv", type="venv")
    venv_pkg = Package(name="requests", version="2.31.0")
    venv_card = PackageCard(venv_pkg, env=venv_env)
    assert venv_card._action_target() == "requests"

    # 3. Pip System Environment with user location
    sys_env = Environment(name="System", path="C:\\Python312", type="system")
    sys_pkg = Package(name="pytest", version="8.0.0", metadata={"location": "user"})
    sys_card = PackageCard(sys_pkg, env=sys_env)
    assert sys_card._action_target() == "pytest:user"

    # 4. WinGet Environment
    winget_env = Environment(name="WinGet", path="winget", type="winget")
    winget_pkg = Package(name="Git", version="2.44.0", metadata={"target_id": "Git.Git", "location": "system"})
    winget_card = PackageCard(winget_pkg, env=winget_env)
    assert winget_card._action_target() == "Git.Git:system:2.44.0"


def test_npm_panel_config_package_resolution():
    from core.manager_base import Environment, Package
    from ui.panels.npm_panel import NpmPanel
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    import sys

    app = QApplication.instance() or QApplication(sys.argv)

    cfg_mgr = MagicMock()
    cfg_mgr.config.npm_environments = [{"path": "global", "name": "Global", "type": "global"}]
    cfg_mgr.config.npm_apps = {}
    cfg_mgr.get_proxy_settings.return_value = {}

    panel = NpmPanel.__new__(NpmPanel)
    panel.config_mgr = cfg_mgr
    panel.npm_mgr = MagicMock()
    
    pkg = Package(
        name="@google/gemini-cli",
        version="0.35.3",
        metadata={"channel_versions": {"latest": "0.35.3"}, "channels_available": ["latest"]}
    )
    env = Environment(name="Global", path="global", type="global", packages=[pkg])
    panel.npm_mgr.environments = [env]
    panel._open_config_package_dialog = MagicMock()

    # Call with clean name
    panel._config_package("@google/gemini-cli", "global")
    panel._open_config_package_dialog.assert_called_with(env, pkg, {"latest": "0.35.3"})

    # Call with colon/version target suffix (defensive test)
    panel._open_config_package_dialog.reset_mock()
    panel._config_package("@google/gemini-cli::0.35.3", "global")
    panel._open_config_package_dialog.assert_called_with(env, pkg, {"latest": "0.35.3"})


def test_npm_dist_tags_worker_fetch_http(monkeypatch):
    from ui.panels.npm_panel import NpmDistTagsWorker
    from unittest.mock import MagicMock
    import json

    worker = NpmDistTagsWorker("@google/gemini-cli", registry_url="https://registry.npmjs.org")

    class MockResponse:
        status = 200
        def __init__(self, data):
            self._data = data
        def read(self):
            return json.dumps(self._data).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    mock_data = {
        "latest": "0.64.0",
        "nightly": "0.66.0-nightly.20261020",
        "preview": "0.65.0-preview.0"
    }

    class MockOpener:
        def open(self, req, timeout=5):
            # Verify scoped package is encoded
            assert "@google%2Fgemini-cli" in req.full_url
            return MockResponse(mock_data)

    monkeypatch.setattr("urllib.request.build_opener", lambda *args: MockOpener())

    res = worker._fetch_via_http()
    assert res == mock_data


def test_runtime_update_worker_winget_retry_and_failure(monkeypatch=None):
    import shutil
    from unittest.mock import patch
    from core.manager_base import Environment
    from managers.pip_manager import RuntimeUpdateWorker
    from unittest.mock import MagicMock

    with patch("shutil.which", return_value="C:\\Windows\\winget.exe"):
        env = Environment(name="Python315", path="C:\\Python315", type="system")
        env.runtime_version = "3.15.0"
        env.runtime_latest_version = "3.15.1"
        env.runtime_cycle = "3.15"

        worker = RuntimeUpdateWorker(env)
        assert worker._is_winget_cmd(["winget", "upgrade", "--id", "Python.Python.3.15"])
        assert worker._is_winget_cmd(["winget.exe", "install", "--id", "Python.Python.3.15"])
        assert not worker._is_winget_cmd(["python", "-m", "venv"])

        # Test failure reason parsing
        mock_res_no_installed = MagicMock()
        mock_res_no_installed.stdout = "No installed package found matching input criteria."
        mock_res_no_installed.stderr = ""
        reason = worker._parse_winget_failure_reason(mock_res_no_installed)
        assert "No installed package found" in reason

        mock_res_no_pkg = MagicMock()
        mock_res_no_pkg.stdout = "No package found matching input criteria."
        mock_res_no_pkg.stderr = ""
        reason2 = worker._parse_winget_failure_reason(mock_res_no_pkg)
        assert "Package not found" in reason2

        # Test automatic retry with winget install
        call_log = []
        def fake_run_cmd(cmd, capture_output=True):
            call_log.append(cmd)
            mock_result = MagicMock()
            if "upgrade" in cmd:
                worker.success = False
                mock_result.stdout = "No installed package found matching input criteria."
                mock_result.stderr = ""
                mock_result.returncode = 1
            elif "install" in cmd:
                worker.success = True
                mock_result.stdout = "Successfully installed"
                mock_result.stderr = ""
                mock_result.returncode = 0
            return mock_result

        worker._run_command = fake_run_cmd
        worker.run()
        assert worker.success is True
        assert len(call_log) == 2
        assert "upgrade" in call_log[0]
        assert "install" in call_log[1]


def test_runtime_update_worker_fallback_when_both_fail(monkeypatch=None):
    from unittest.mock import patch, MagicMock
    from core.manager_base import Environment
    from managers.pip_manager import RuntimeUpdateWorker

    with patch("shutil.which", return_value="C:\\Windows\\winget.exe"):
        env = Environment(name="Python315", path="C:\\Python315", type="system")
        env.runtime_version = "3.15.0"
        env.runtime_latest_version = "3.15.1"
        env.runtime_cycle = "3.15"

        worker = RuntimeUpdateWorker(env)

        def fake_run_cmd_all_fail(cmd, capture_output=True):
            worker.success = False
            mock_result = MagicMock()
            mock_result.stdout = "No package found matching input criteria."
            mock_result.stderr = ""
            mock_result.returncode = 1
            return mock_result

        worker._run_command = fake_run_cmd_all_fail
        worker.run()
        assert worker.success is False
        assert worker.winget_failed is True
        assert "winget update failed" in worker.result_message


def test_npm_runtime_update_worker_retry():
    from unittest.mock import patch, MagicMock
    from core.manager_base import Environment
    from managers.npm_manager import NpmRuntimeUpdateWorker

    with patch("shutil.which", return_value="C:\\Windows\\winget.exe"):
        env = Environment(name="global", path="global", type="global")
        env.runtime_version = "20.10.0"
        env.runtime_latest_version = "20.11.0"
        env.runtime_cycle = "20"

        worker = NpmRuntimeUpdateWorker(env)
        call_log = []
        def fake_run(cmd, capture_output=True):
            call_log.append(cmd)
            mock_res = MagicMock()
            if "upgrade" in cmd:
                worker.success = False
                mock_res.stdout = "No installed package found matching input criteria."
                mock_res.stderr = ""
                mock_res.returncode = 1
            else:
                worker.success = True
                mock_res.stdout = "Success"
                mock_res.stderr = ""
                mock_res.returncode = 0
            return mock_res

        worker._run_command = fake_run
        worker.run()
        assert worker.success is True
        assert len(call_log) == 2
        assert "upgrade" in call_log[0]
        assert "install" in call_log[1]


def test_add_package_dialog_item_selection():
    import sys
    from unittest.mock import patch
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui.widgets.add_package_dialog import AddPackageDialog

    app = QApplication.instance() or QApplication(sys.argv)
    dlg = AddPackageDialog("npm")
    dlg.show()

    results = [
        {"name": "express", "version": "4.18.2", "description": "Fast web framework"},
        {"name": "express-validator", "version": "7.0.0", "description": "Validation middleware"},
        {"name": "express-session", "version": "1.17.3", "description": "Session middleware"}
    ]

    dlg._on_search_results(dlg._search_seq, results)
    app.processEvents()

    assert dlg.list_widget.count() == 3
    assert dlg.list_widget.itemWidget(dlg.list_widget.item(0)) is None

    # 1. Click item 1
    item1 = dlg.list_widget.item(1)
    rect1 = dlg.list_widget.visualItemRect(item1)
    QTest.mouseClick(dlg.list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, rect1.center())
    app.processEvents()
    assert dlg.search_input.text() == "express-validator"
    assert dlg.proceed_btn_1.isEnabled()

    # 2. Re-clicking item should refresh search_input
    dlg.search_input.setText("changed")
    QTest.mouseClick(dlg.list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, rect1.center())
    app.processEvents()
    assert dlg.search_input.text() == "express-validator"

    # 3. Clicking item should cancel active search timer
    dlg._search_timer.start(1000)
    item0 = dlg.list_widget.item(0)
    rect0 = dlg.list_widget.visualItemRect(item0)
    QTest.mouseClick(dlg.list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, rect0.center())
    app.processEvents()
    assert not dlg._search_timer.isActive()
    assert dlg.search_input.text() == "express"

    # 4. Double click should advance to page_config
    with patch.object(dlg, "_start_search_worker"), patch("ui.widgets.add_package_dialog.NpmChannelsWorker.start"):
        item2 = dlg.list_widget.item(2)
        rect2 = dlg.list_widget.visualItemRect(item2)
        QTest.mouseClick(dlg.list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, rect2.center())
        QTest.mouseDClick(dlg.list_widget.viewport(), Qt.LeftButton, Qt.NoModifier, rect2.center())
        app.processEvents()

    assert dlg.stack.currentWidget() == dlg.page_config
    assert dlg._final_pkg_name == "express-session"

    dlg._cleanup_workers()
    dlg.close()



