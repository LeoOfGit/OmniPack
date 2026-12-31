from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QCheckBox,
    QMessageBox,
)
from PySide6.QtCore import Qt, QTimer, Signal, QThread
import os
import subprocess
import uuid

from managers.winget_manager import WingetManager
from core.terminal.command_renderer import ShellCommandRenderer
from core.utils import StreamingAnsiStripper
from ui.panels.base_panel import BasePanel
from core.winget_helpers import find_uninstall_location
from managers.base_worker import BaseCmdWorker
from ui.widgets.query_status import QueryStatusWidget


class PackageLocationWorker(QThread):
    location_ready = Signal(str, str, str)  # request_id, location, error

    def __init__(self, request_id: str, package_name: str, package_id: str, parent=None):
        super().__init__(parent)
        self.request_id = request_id
        self.package_name = package_name
        self.package_id = package_id

    def run(self):
        try:
            location = find_uninstall_location(self.package_name, self.package_id)
        except Exception as exc:
            self.location_ready.emit(self.request_id, "", str(exc))
        else:
            self.location_ready.emit(self.request_id, location, "")


class WingetInstallerWorker(BaseCmdWorker):
    """Download and run the WinGet installer from GitHub with precise progress tracking."""
    installer_done = Signal(bool, str)
    progress_changed = Signal(int, int, int, float, float)  # step_idx, downloaded, total, speed, eta
    step_changed = Signal(int, str, int)  # step_idx, step_name, total_steps

    def __init__(self, proxy_settings=None):
        super().__init__()
        self.proxy_settings = proxy_settings or {}

    def run(self):
        try:
            self._log("Initiating WinGet installation/upgrade...", "system")
            
            # Step 1: Fetch Release
            self.step_changed.emit(1, "Fetch Release", 4)
            self.progress_changed.emit(1, 0, 0, 0.0, 0.0)
            self._log("Fetching latest WinGet release info from GitHub API...", "system")
            
            import json
            from core.network_proxy import urlopen
            
            api_url = "https://api.github.com/repos/microsoft/winget-cli/releases/latest"
            headers = {"User-Agent": "OmniPack"}
            msix_url = None
            try:
                with urlopen(api_url, headers=headers, proxy_settings=self.proxy_settings, force_proxy=True) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    for asset in data.get("assets", []):
                        if asset.get("name", "").endswith(".msixbundle"):
                            msix_url = asset.get("browser_download_url")
                            break
            except Exception as e:
                self.success = False
                self._log(f"✗ Failed to fetch GitHub release info: {e}", "error")
                self.installer_done.emit(False, f"Failed to fetch GitHub release info: {e}")
                return

            if not msix_url:
                self.success = False
                self._log("✗ Could not find .msixbundle asset in the latest WinGet release.", "error")
                self.installer_done.emit(False, "Could not find .msixbundle asset in the latest WinGet release.")
                return

            self._log(f"✓ Found latest WinGet release URL: {msix_url}", "success")

            # Step 2: Download Pkg
            self.step_changed.emit(2, "Download Pkg", 4)
            self.progress_changed.emit(2, 0, 0, 0.0, 0.0)
            
            import tempfile
            import time
            
            temp_dir = os.path.join(tempfile.gettempdir(), "OmniPack_WinGet")
            os.makedirs(temp_dir, exist_ok=True)
            
            vclibs_url = "https://aka.ms/Microsoft.VCLibs.x64.14.00.Desktop.appx"
            uixaml_url = "https://github.com/microsoft/microsoft-ui-xaml/releases/download/v2.8.6/Microsoft.UI.Xaml.2.8.x64.appx"
            
            downloads = [
                {"url": vclibs_url, "path": os.path.join(temp_dir, "vclibs.appx")},
                {"url": uixaml_url, "path": os.path.join(temp_dir, "uixaml.appx")},
                {"url": msix_url, "path": os.path.join(temp_dir, "winget.msixbundle")},
            ]
            
            # Default fallback sizes: VCLibs ~ 16MB, UIXaml ~ 3MB, WinGet ~ 35MB
            file_sizes = [16_000_000, 3_000_000, 35_000_000]
            
            self._log("Resolving package file sizes...", "system")
            # Connect to get real content-lengths if possible
            for i, item in enumerate(downloads):
                url = item["url"]
                try:
                    with urlopen(url, headers=headers, proxy_settings=self.proxy_settings, force_proxy=True) as resp:
                        size = int(resp.headers.get("Content-Length", 0))
                        if size > 0:
                            file_sizes[i] = size
                except Exception as e:
                    self._log(f"Warning: Could not fetch Content-Length for {os.path.basename(item['path'])}: {e}", "system")
            
            total_bytes = sum(file_sizes)
            self._log(f"Total download size: {total_bytes / 1_048_576:.2f} MB", "system")
            
            start_time = time.monotonic()
            last_downloaded = 0
            last_time = start_time
            
            def _report_progress(downloaded_in_file, file_index):
                nonlocal last_downloaded, last_time
                current_total_downloaded = sum(file_sizes[:file_index]) + downloaded_in_file
                
                now = time.monotonic()
                elapsed = now - start_time
                interval_time = now - last_time
                
                if interval_time > 0:
                    speed = (current_total_downloaded - last_downloaded) / interval_time
                else:
                    speed = current_total_downloaded / elapsed if elapsed > 0 else 0.0
                    
                eta = (total_bytes - current_total_downloaded) / speed if speed > 0 and total_bytes > 0 else 0.0
                self.progress_changed.emit(2, current_total_downloaded, total_bytes, speed, eta)
                
                last_downloaded = current_total_downloaded
                last_time = now
            
            # Start sequential downloading
            for i, item in enumerate(downloads):
                url = item["url"]
                dest = item["path"]
                filename = os.path.basename(dest)
                self._log(f"Downloading {filename}...", "system")
                
                try:
                    with urlopen(url, headers=headers, proxy_settings=self.proxy_settings, force_proxy=True) as resp:
                        size = int(resp.headers.get("Content-Length", 0))
                        if size > 0:
                            diff = size - file_sizes[i]
                            file_sizes[i] = size
                            total_bytes += diff
                            
                        downloaded = 0
                        with open(dest, "wb") as f:
                            while True:
                                chunk = resp.read(1_048_576)  # 1MB chunk
                                if not chunk:
                                    break
                                f.write(chunk)
                                downloaded += len(chunk)
                                _report_progress(downloaded, i)
                    self._log(f"✓ Downloaded {filename}", "success")
                except Exception as e:
                    self.success = False
                    self._log(f"✗ Failed to download {filename}: {e}", "error")
                    self.installer_done.emit(False, f"Failed to download {filename}: {e}")
                    return

            self._log("✓ All packages downloaded successfully", "success")

            # Step 3: Verify Signature
            self.step_changed.emit(3, "Verify Signature", 4)
            self.progress_changed.emit(3, 0, 0, 0.0, 0.0)
            self._log("Verifying package signatures...", "system")
            
            from core.terminal.command_renderer import ShellCommandRenderer
            
            for item in downloads:
                dest = item["path"]
                filename = os.path.basename(dest)
                quoted_dest = ShellCommandRenderer._pwsh_quote(dest)
                
                pwsh_script = f"$sig = Get-AuthenticodeSignature -LiteralPath {quoted_dest}; if ($sig.Status -eq 'Valid') {{ Write-Output $sig.SignerCertificate.Subject }}"
                res = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", pwsh_script],
                    capture_output=True,
                    text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                )
                subject = res.stdout.strip()
                if not subject:
                    self.success = False
                    self._log(f"✗ Security Error: {filename} has an invalid or missing signature.", "error")
                    self.installer_done.emit(False, f"Security Error: {filename} has an invalid or missing signature.")
                    return
                self._log(f"✓ {filename} signature valid: {subject[:60]}...", "success")

            # Step 4: System Install
            self.step_changed.emit(4, "System Install", 4)
            self.progress_changed.emit(4, 0, 0, 0.0, 0.0)
            self._log("Installing packages (requires UWP deployment permissions)...", "system")
            
            # Construct PowerShell script to install
            vclibs_path = downloads[0]["path"]
            uixaml_path = downloads[1]["path"]
            msix_path = downloads[2]["path"]
            
            install_script = f"""
            $vclibs = {ShellCommandRenderer._pwsh_quote(vclibs_path)}
            $uixaml = {ShellCommandRenderer._pwsh_quote(uixaml_path)}
            $winget = {ShellCommandRenderer._pwsh_quote(msix_path)}

            try {{
                Write-Output "Deploying VCLibs..."
                Add-AppxPackage -Path $vclibs -ErrorAction Continue
            }} catch {{
                Write-Warning "VCLibs installation warning: $_"
            }}

            try {{
                Write-Output "Deploying UI.Xaml..."
                Add-AppxPackage -Path $uixaml -ErrorAction Continue
            }} catch {{
                Write-Warning "UI.Xaml installation warning: $_"
            }}

            try {{
                Write-Output "Deploying WinGet (App Installer)..."
                Add-AppxPackage -Path $winget -ErrorAction Stop
                Write-Output "WinGet installation completed."
            }} catch {{
                Write-Error $_.Exception.Message
                exit 1
            }}
            """
            
            script_path = os.path.join(temp_dir, "install_winget.ps1")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(install_script)
                
            from core.network_proxy import merge_env_for_command
            env = merge_env_for_command(["powershell.exe"], proxy_settings=self.proxy_settings)
            
            process = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                env=env
            )
            
            for line in process.stdout:
                clean_line = line.strip()
                if clean_line:
                    self._log(clean_line, "system")
                    
            process.wait()
            try:
                os.remove(script_path)
            except OSError:
                pass
                
            if process.returncode == 0:
                self.success = True
                self._log("✓ WinGet installation/upgrade completed successfully", "success")
                self.installer_done.emit(True, "")
            else:
                self.success = False
                self._log("✗ Installation script exited with error", "error")
                self.installer_done.emit(False, "Installation script exited with error")

        except Exception as exc:
            self.success = False
            self._log(f"✗ Installer error: {exc}", "error")
            self.installer_done.emit(False, str(exc))
        finally:
            self._flush_logs()


class WingetPanel(BasePanel):
    def __init__(self, config_mgr, parent=None):
        super().__init__(config_mgr, parent)
        self.winget_mgr = WingetManager(config_mgr)
        self._env_cards = {}
        self._outdated_filter_enabled = False
        self._active_operations = []
        
        self._marker_timer = QTimer(self)
        self._marker_timer.timeout.connect(self._check_marker_files)
        self._marker_timer.start(1000)

        self._pin_refresh_targets = set()
        self._package_config_states = {}
        self._package_location_workers = {}
        self._first_winget_settings_ensured = False
        self._init_proxy_workers = set()

        self._build_winget_ui()
        self._connect_signals()

    def _build_winget_ui(self):
        self._setup_common_toolbar(
            search_callback=self._on_search_text_changed,
            outdated_callback=self._toggle_outdated_only,
            refresh_callback=self.start_scan,
            batch_update_callback=self._batch_update,
            batch_remove_callback=self._batch_remove,
            manage_envs_callback=self._open_settings,
        )
        if hasattr(self, "add_env_btn"):
            self.add_env_btn.setVisible(False)
            
        from ui.widgets.runtime_setup_widget import RuntimeSetupWidget
        self.setup_widget = RuntimeSetupWidget("winget")
        self.setup_widget.install_requested.connect(self._on_install_missing_runtime)
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, self.setup_widget)
        self.setup_widget.hide()

    def _on_install_missing_runtime(self, runtime_kind, version):
        self.console.log_divider(f"INSTALLING WINGET")
        self._installer_worker = WingetInstallerWorker(
            proxy_settings=getattr(self.config_mgr.config, "proxy_settings", {}) or {}
        )
        self._installer_worker.log_msg.connect(self._log)
        self._installer_worker.log_batch.connect(self._log_batch)
        self._installer_worker.installer_done.connect(self._on_installer_done)

        self.task_monitor.start_task(
            task_name="Install WinGet",
            total_steps=4,
            step_names=["Fetch Release", "Download Pkg", "Verify Signature", "System Install"],
            escape_url="https://github.com/microsoft/winget-cli/releases/latest"
        )

        self._installer_worker.step_changed.connect(
            lambda step_idx, step_name, total_steps: self.task_monitor.update_progress(
                step_idx, 0, 0, 0, 0
            )
        )
        self._installer_worker.progress_changed.connect(
            lambda step_idx, downloaded, total, speed, eta: self.task_monitor.update_progress(
                step_idx, downloaded, total, speed, eta
            )
        )

        self._installer_worker.start()

    def _on_installer_done(self, success: bool, message: str):
        if success:
            self.task_monitor.finish_task(success=True)
        else:
            self.task_monitor.finish_task(success=False, message=message)

        if hasattr(self, "setup_widget"):
            self.setup_widget.reset_state()
            
        if success:
            self._log("WinGet installer completed. Refreshing...", "system")
            self.start_scan()
        elif message:
            QMessageBox.warning(self, "Installer Failed", message)

    def _connect_signals(self):
        self.winget_mgr.log_msg.connect(self._log)
        self.winget_mgr.log_batch.connect(self._log_batch)
        self.winget_mgr.env_scanned.connect(self._on_env_scanned)
        self.winget_mgr.scan_step_changed.connect(self._on_scan_step_changed)
        self.winget_mgr.pin_done.connect(self._on_pin_done)
        self.winget_mgr.pin_state_ready.connect(self._on_pin_state_ready)
        if hasattr(self.terminal, "pty_output_ready"):
            self.terminal.pty_output_ready.connect(self._on_pty_output_intercepted)

    def _log(self, msg: str, tag: str = "stdout"):
        self.console.log(msg, tag)

    def _log_batch(self, entries: list):
        self.console.log_batch(entries)

    def start_scan(self):
        self.console.log_divider("REFRESH WINGET")
        self._log("Starting WinGet scan...", "system")
        self.refresh_btn.setEnabled(False)

        try:
            self.winget_mgr.invalidate_scan_cache()

            self._clear_env_card_widgets()
            self.winget_mgr.reload_envs()
            envs = self.winget_mgr.list_environments()

            self._total_scan_count = 2
            self._scanned_envs_count = 0

            self.task_monitor.start_task(
                task_name="Scan WinGet",
                total_steps=2,
                step_names=["Scan Installed", "Check Upgrades"],
                escape_url=""
            )
            self.task_monitor.update_progress(1, 0, 0, 0.0, 0.0)
            
            force_show = getattr(self.config_mgr.config, "force_show_setup", False)
            if force_show:
                self.setup_widget.show()
            else:
                self.setup_widget.hide()
                
            if not envs:
                self._log("WinGet is not installed on this system.", "error")
                self.setup_widget.show()
                self.refresh_btn.setEnabled(True)
                return

            self._env_cards = {}
            for env in envs:
                from ui.widgets.winget_env_card import WingetEnvCard

                card = WingetEnvCard(env)
                self._apply_current_filters_to_card(card)
                
                idx = self.scroll_layout.indexOf(self.setup_widget)
                if idx == -1:
                    idx = self.scroll_layout.count() - 2
                self.scroll_layout.insertWidget(idx, card)
                
                self._env_cards[self._path_key(env.path)] = card

                card.refresh_requested.connect(self._refresh_single_env)
                card.update_all_requested.connect(self._update_all_in_env)
                card.runtime_update_requested.connect(self._update_runtime_in_env)
                card.update_package_requested.connect(self._start_pkg_update)
                card.remove_package_requested.connect(self._start_pkg_remove)
                card.add_package_requested.connect(self._start_pkg_install)
                card.config_package_requested.connect(self._config_package)
                card.selection_state_changed.connect(self._on_selection_state_changed)
                card.expand_toggled.connect(lambda *_args: self._sync_expand_checkbox())

                self.winget_mgr.scan_environment(env)
        except Exception as e:
            import traceback
            self._log(f"Scan failed with error: {str(e)}", "error")
            self._log(traceback.format_exc(), "error")
            self.refresh_btn.setEnabled(True)

    def _on_env_scanned(self, env):
        self._scanned_envs_count = 2
        total_scans = 2
        self.task_monitor.update_progress(
            current_step=2,
            downloaded=2,
            total=2,
            speed=0.0,
            eta=0.0
        )
        self._refresh_duplicate_markers()
        norm_key = self._path_key(env.path)
        if norm_key in self._env_cards:
            card = self._env_cards[norm_key]
            card.update_ui()
            self._apply_outdated_state_to_card(card)
        self.refresh_btn.setEnabled(True)
        
        if self._scanned_envs_count >= total_scans:
            self.task_monitor.finish_task(success=True)
        for key, card in self._env_cards.items():
            if key != norm_key:
                card.update_ui()
        QTimer.singleShot(200, self._check_all_tasks_done)

    def _check_all_tasks_done(self):
        if not self.winget_mgr._active_workers:
            self.task_monitor.finish_task(success=True)
            self.refresh_btn.setEnabled(True)
            self._log("All tasks completed.", "system")
            self._update_status_counts()

    def _on_pty_output_intercepted(self, text: str):
        pass  # Kept for backward compatibility with tests
        
    def _check_marker_files(self):
        import os
        import tempfile
        temp_dir = tempfile.gettempdir()
        
        remaining_ops = []
        for op in self._active_operations:
            marker = op.get("marker")
            if not marker:
                continue
                
            marker_file = os.path.join(temp_dir, f"{marker}.done")
            if os.path.exists(marker_file):
                try:
                    with open(marker_file, "r") as f:
                        exit_code_str = f.read().strip()
                    exit_code = int(exit_code_str) if exit_code_str.isdigit() or (exit_code_str.startswith("-") and exit_code_str[1:].isdigit()) else 0
                    
                    try:
                        os.remove(marker_file)
                    except OSError:
                        pass
                        
                    env = self._find_env_by_path(self.winget_mgr.environments, op["env_path"])
                    if env:
                        if exit_code != 0:
                            if exit_code in (-2147024864, 2147942432):
                                self._log("File access violation (0x80070020): Another process is currently using these files. Please close running applications (e.g. Git, IDEs, or background daemons) and try again.", "error")
                            self._log(f"Command failed with exit code {exit_code}. Doing full refresh instead of optimistic.", "error")
                        self._refresh_single_env(env.path)
                except Exception as e:
                    self._log(f"Error reading marker file: {e}", "error")
                    env = self._find_env_by_path(self.winget_mgr.environments, op["env_path"])
                    if env:
                        self._refresh_single_env(env.path)
            else:
                remaining_ops.append(op)
                
        self._active_operations = remaining_ops

    def _build_terminal_command(self, cmd_list: list[str], marker: str) -> str:
        from core.terminal.command_renderer import ShellCommandRenderer
        shell_name = (
            os.path.basename(self.terminal._resolve_shell()).lower()
            if hasattr(self.terminal, "_resolve_shell")
            else "cmd.exe"
        )
        cmd_str = ShellCommandRenderer.render(cmd_list, shell_name)
        return ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)

    def _build_update_terminal_command(self, env, package_spec: dict, marker: str) -> str:
        from core.terminal.command_renderer import ShellCommandRenderer
        shell_name = (
            os.path.basename(self.terminal._resolve_shell()).lower()
            if hasattr(self.terminal, "_resolve_shell")
            else "cmd.exe"
        )
        primary = ShellCommandRenderer.render(self.winget_mgr.build_update_command(env, package_spec), shell_name)
        fallback = ShellCommandRenderer.render(self.winget_mgr.build_update_fallback_install_command(env, package_spec), shell_name)

        is_pwsh = "powershell" in shell_name or "pwsh" in shell_name
        is_posix = shell_name in {"sh", "bash", "zsh", "fish", "dash"}

        if is_pwsh:
            cmd = f"{primary}; if ($LASTEXITCODE -ne 0) {{ {fallback} }}"
        elif is_posix:
            cmd = f"{primary} || {fallback}"
        else:
            cmd = f"{primary} || {fallback}"
        return ShellCommandRenderer.append_marker(cmd, marker, shell_name, include_exit_code=True)

    def _build_manifest_update_terminal_command(self, env, package_spec: dict, manifest_path: str, marker: str) -> str:
        from core.terminal.command_renderer import ShellCommandRenderer
        shell_name = (
            os.path.basename(self.terminal._resolve_shell()).lower()
            if hasattr(self.terminal, "_resolve_shell")
            else "cmd.exe"
        )
        manifest_cmd = ShellCommandRenderer.render(self.winget_mgr.build_manifest_install_command(env, manifest_path, package_spec), shell_name)
        primary = ShellCommandRenderer.render(self.winget_mgr.build_update_command(env, package_spec), shell_name)
        fallback = ShellCommandRenderer.render(self.winget_mgr.build_update_fallback_install_command(env, package_spec), shell_name)

        is_pwsh = "powershell" in shell_name or "pwsh" in shell_name
        is_posix = shell_name in {"sh", "bash", "zsh", "fish", "dash"}

        if is_pwsh:
            cmd = f"{manifest_cmd}; if ($LASTEXITCODE -ne 0) {{ {primary}; if ($LASTEXITCODE -ne 0) {{ {fallback} }} }}"
        elif is_posix:
            cmd = f"{manifest_cmd} || {primary} || {fallback}"
        else:
            cmd = f"{manifest_cmd} || {primary} || {fallback}"
        return ShellCommandRenderer.append_marker(cmd, marker, shell_name, include_exit_code=True)

    def _update_status_counts(self):
        self._emit_status_counts(self.winget_mgr.environments)

    def _refresh_duplicate_markers(self):
        pass

    def _get_env(self, env_path: str):
        return self._find_env_by_path(self.winget_mgr.environments, env_path)

    def _find_package(self, env, target: str):
        target = str(target or "").strip()
        if not env or not target:
            return None
        
        parts = target.split(":")
        clean_target = parts[0]
        location = parts[1] if len(parts) > 1 else None
        version = parts[2] if len(parts) > 2 else None
        
        target_norm = clean_target.lower()
        for pkg in getattr(env, "packages", []):
            metadata = getattr(pkg, "metadata", {}) or {}
            candidates = {
                str(metadata.get("target_id", "")).strip().lower(),
                str(metadata.get("package_id", "")).strip().lower(),
                str(pkg.name).strip().lower(),
            }
            candidates.discard("")
            if target_norm in candidates:
                # Match version if specified
                if version and str(pkg.version).strip() != version:
                    continue
                # Match location scope if specified
                if location and location in {"user", "system"}:
                    pkg_loc = metadata.get("location")
                    if pkg_loc:
                        pkg_scope = pkg_loc
                        if "\\" in pkg_loc or "/" in pkg_loc or ":" in pkg_loc:
                            import os
                            user_profile = os.environ.get("USERPROFILE", "").lower()
                            if user_profile and pkg_loc.lower().startswith(user_profile):
                                pkg_scope = "user"
                            elif "c:\\users\\" in pkg_loc.lower():
                                pkg_scope = "user"
                            else:
                                pkg_scope = "system"
                        if pkg_scope != location:
                            continue
                return pkg
        return None

    @staticmethod
    def _package_spec(pkg) -> dict:
        metadata = getattr(pkg, "metadata", {}) or {}
        return {
            "name": pkg.name,
            "target_id": str(metadata.get("target_id", "")).strip() or pkg.name,
            "package_id": str(metadata.get("package_id", "")).strip() or pkg.name,
            "scope": str(metadata.get("scope", "")).strip(),
            "installed_scope": str(metadata.get("installed_scope", "")).strip(),
            "source": str(metadata.get("update_source", "") or metadata.get("source", "")).strip(),
        }

    def _refresh_single_env(self, env_path: str):
        env = self._get_env(env_path)
        if not env:
            return
        self._total_scan_count = 2
        self._scanned_envs_count = 0
        if not self.task_monitor.active:
            self.task_monitor.start_task(
                task_name=f"Refresh Env: {env.name}",
                total_steps=2,
                step_names=["Scan Installed", "Check Upgrades"],
                escape_url=""
            )
            self.task_monitor.update_progress(1, 0, 0, 0.0, 0.0)
        self._log(f"Refreshing {env.name}...", "system")
        self.winget_mgr.invalidate_scan_cache()
        env.is_scanned = False
        key = self._path_key(env.path)
        if key in self._env_cards:
            self._env_cards[key]._pkgs_loaded = False
        self.winget_mgr.scan_environment(env)

    def _on_scan_step_changed(self, env, step_idx, step_name, total_steps):
        if self.task_monitor.active:
            self.task_monitor.update_progress(
                current_step=step_idx,
                downloaded=0,
                total=0,
                speed=0.0,
                eta=0.0
            )

    def _execute_batch_update_pipeline(self, env_specs: dict, env_objects: dict, title: str):
        from core.terminal.command_renderer import ShellCommandRenderer
        from managers.winget_manager import WingetConcurrentDownloadWorker
        import tempfile

        total = sum(len(specs) for specs in env_specs.values())
        self.console.log_divider(title)

        if total <= 1:
            for key, specs in env_specs.items():
                env = env_objects[key]
                cmds = []
                for spec in specs:
                    marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
                    self._active_operations.append({"env_path": env.path, "marker": marker})
                    cmds.append(self._build_update_terminal_command(env, spec, marker))
                cmd_str = "\n".join(cmds)
                ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)
            return

        cache_base = os.path.join(tempfile.gettempdir(), "omnipack_winget_downloads", uuid.uuid4().hex[:8])
        try:
            os.makedirs(cache_base, exist_ok=True)
        except OSError:
            pass

        tasks = []
        for key, specs in env_specs.items():
            env = env_objects[key]
            for spec in specs:
                tasks.append({
                    "env": env,
                    "package_spec": spec,
                    "download_dir": cache_base,
                })

        if hasattr(self, "batch_update_btn") and self.batch_update_btn:
            self.batch_update_btn.setEnabled(False)
        if hasattr(self, "refresh_btn") and self.refresh_btn:
            self.refresh_btn.setEnabled(False)

        worker = WingetConcurrentDownloadWorker(tasks, self.winget_mgr, max_workers=3, parent=self)
        self._active_download_worker = worker

        self._log(f"Starting parallel download for {total} applications...", "system")
        if self.task_monitor:
            self.task_monitor.start_task(
                task_name=f"Download {total} packages",
                total_steps=total,
                step_names=[f"Download ({total} pkgs)"],
                escape_url=""
            )
            self.task_monitor.update_progress(1, 0, total, 0.0, 0.0)

        def _on_progress(current, total_count):
            if self.task_monitor and self.task_monitor.active:
                self.task_monitor.update_progress(1, current, total_count, 0.0, 0.0)

        def _on_download_finished(results: dict):
            if hasattr(self, "batch_update_btn") and self.batch_update_btn:
                self.batch_update_btn.setEnabled(True)
            if hasattr(self, "refresh_btn") and self.refresh_btn:
                self.refresh_btn.setEnabled(True)
            self._active_download_worker = None

            succeeded = sum(1 for r in results.values() if r.get("success"))
            self._log(f"Concurrent download phase complete ({succeeded}/{total} succeeded). Streaming sequential installation into terminal...", "system")

            all_cmds = []
            for key, specs in env_specs.items():
                env = env_objects[key]
                for spec in specs:
                    pkg_id = str(spec.get("package_id", "") or spec.get("target_id", "") or spec.get("name", "")).strip()
                    res = results.get(pkg_id, {})
                    manifest_path = res.get("manifest_path", "")
                    marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
                    self._active_operations.append({"env_path": env.path, "marker": marker})

                    if res.get("success") and manifest_path and os.path.exists(manifest_path):
                        cmd = self._build_manifest_update_terminal_command(env, spec, manifest_path, marker)
                    else:
                        cmd = self._build_update_terminal_command(env, spec, marker)
                    all_cmds.append(cmd)

            if all_cmds:
                cmd_str = "\n".join(all_cmds)
                ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

        worker.log_msg.connect(self._log)
        worker.progress_changed.connect(_on_progress)
        worker.batch_finished.connect(_on_download_finished)
        worker.start()

    def _update_all_in_env(self, env_path: str):
        env = self._get_env(env_path)
        if not env or not getattr(env, "is_scanned", False):
            return
        package_specs = [
            self._package_spec(pkg)
            for pkg in env.packages
            if getattr(pkg, "has_update", False) 
            and (getattr(pkg, "metadata", {}) or {}).get("can_update", True)
            and (getattr(pkg, "metadata", {}) or {}).get("package_id", "").lower() != "microsoft.appinstaller"
        ]
        if not package_specs:
            self._log(f"No updatable applications in {env.name}.", "system")
            return
        self._execute_batch_update_pipeline({self._path_key(env.path): package_specs}, {self._path_key(env.path): env}, title=f"UPDATE ALL in {env.name}")

    def _start_pkg_update(self, package_target: str, _channel: str, env_path: str):
        env = self._get_env(env_path)
        pkg = self._find_package(env, package_target)
        if not env or not pkg:
            return
        
        # Check if the package is Microsoft.AppInstaller and intercept to trigger runtime update
        pkg_id = (getattr(pkg, "metadata", {}) or {}).get("package_id", "").lower()
        if pkg_id == "microsoft.appinstaller":
            self._update_runtime_in_env(env_path)
            return

        if not (getattr(pkg, "metadata", {}) or {}).get("can_update", True):
            self._config_package(package_target, env_path)
            return
        self.console.log_divider(f"UPDATE {pkg.name}")
        package_spec = self._package_spec(pkg)
        marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
        self._active_operations.append({"env_path": env.path, "marker": marker})
        cmd_str = self._build_update_terminal_command(env, package_spec, marker)
        ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _update_runtime_in_env(self, env_path: str):
        env = self._get_env(env_path)
        if not env:
            return

        current_ver = getattr(env, "runtime_version", "") or "Unknown"
        latest_ver = getattr(env, "runtime_latest_version", "") or "latest"
        if not getattr(env, "runtime_has_update", False):
            self._log("Winget (App Installer) is up to date.", "system")
            return

        msg = (
            f"Update Winget (App Installer)?\n\n"
            f"{current_ver} -> {latest_ver}\n\n"
            f"This will update Microsoft.AppInstaller which provides Winget."
        )

        reply = QMessageBox.question(
            self,
            "Confirm Runtime Update",
            msg,
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.console.log_divider("UPDATE WINGET RUNTIME")
            self._installer_worker = WingetInstallerWorker(
                proxy_settings=getattr(self.config_mgr.config, "proxy_settings", {}) or {}
            )
            self._installer_worker.log_msg.connect(self._log)
            self._installer_worker.log_batch.connect(self._log_batch)
            self._installer_worker.installer_done.connect(self._on_installer_done)

            self.task_monitor.start_task(
                task_name=f"Upgrade WinGet {latest_ver}",
                total_steps=4,
                step_names=["Fetch Release", "Download Pkg", "Verify Signature", "System Install"],
                escape_url="https://github.com/microsoft/winget-cli/releases/latest"
            )

            self._installer_worker.step_changed.connect(
                lambda step_idx, step_name, total_steps: self.task_monitor.update_progress(
                    step_idx, 0, 0, 0, 0
                )
            )
            self._installer_worker.progress_changed.connect(
                lambda step_idx, downloaded, total, speed, eta: self.task_monitor.update_progress(
                    step_idx, downloaded, total, speed, eta
                )
            )

            self._installer_worker.start()

    def _start_pkg_remove(self, package_target: str, env_path: str):
        env = self._get_env(env_path)
        pkg = self._find_package(env, package_target)
        if not env or not pkg:
            return
        
        reply = QMessageBox.question(
            self,
            "Confirm Uninstall",
            f"Uninstall {pkg.name}?\n\nID: {(getattr(pkg, 'metadata', {}) or {}).get('package_id', pkg.name)}",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.console.log_divider(f"UNINSTALL {pkg.name}")
            cmd_list = self.winget_mgr.build_remove_command(env, self._package_spec(pkg))
            marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
            self._active_operations.append({"env_path": env.path, "marker": marker})
            cmd_str = self._build_terminal_command(cmd_list, marker)
            ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _start_pkg_install(self, env_path: str, package_ref: str, _force: bool = False):
        env = self._get_env(env_path)
        if not env:
            return
        self.console.log_divider(f"INSTALL {package_ref}")
        cmd_list = self.winget_mgr.build_install_command(env, package_ref)
        marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
        self._active_operations.append({"env_path": env.path, "marker": marker})
        cmd_str = self._build_terminal_command(cmd_list, marker)
        ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _config_package(self, package_target: str, env_path: str):
        env = self._get_env(env_path)
        pkg = self._find_package(env, package_target)
        if not env or not pkg:
            return

        metadata = getattr(pkg, "metadata", {}) or {}
        if getattr(pkg, "is_missing", False):
            metadata["pin_state_known"] = True
            metadata["pinned_blocking"] = False

        self._open_package_config_dialog(
            env,
            pkg,
            query_pin=not bool(metadata.get("pin_state_known", False)),
        )

    def _on_pin_state_ready(self, env_path: str, package_id: str, is_pinned: bool, success: bool):
        self._pin_refresh_targets.discard((env_path, package_id.lower()))
        for state in list(self._package_config_states.values()):
            if state["env"].path != env_path or state["package_id"].lower() != package_id.lower():
                continue
            state["pin_pending"] = False
            if success:
                pkg = state["pkg"]
                metadata = getattr(pkg, "metadata", {}) or {}
                metadata["pin_state_known"] = True
                metadata["pinned_blocking"] = is_pinned
                metadata["can_update"] = not is_pinned
                metadata["update_blocked_reason"] = "Pinned by winget" if is_pinned else ""
                badges = [badge for badge in metadata.get("badges", []) if "[Pinned]" not in str(badge)]
                if is_pinned:
                    badges.append({"text": "[Pinned]", "tooltip": "Update is blocked by a winget pin."})
                metadata["badges"] = badges
                state["initial_pinned"] = is_pinned
                state["pin_check"].setChecked(is_pinned)
                state["pin_check"].setEnabled(not getattr(pkg, "is_missing", False))
                state["pin_warning"].setVisible(is_pinned and bool(pkg.latest_version))
            else:
                state["pin_failed"] = True
                state["errors"].append("pin status")
            state["ok_button"].setEnabled(success)
            self._update_package_config_status(state)

    def _open_package_config_dialog(self, env, pkg, query_pin: bool = False):
        metadata = getattr(pkg, "metadata", {}) or {}
        is_pinned = bool(metadata.get("pinned_blocking", False))
        package_id = str(metadata.get("package_id", "")).strip() or pkg.name
        source_name = str(metadata.get("source", "")).strip() or "(auto)"
        is_missing = bool(getattr(pkg, "is_missing", False))
        request_id = uuid.uuid4().hex

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Configure {pkg.name}")
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)

        query_status = QueryStatusWidget(dialog)
        layout.addWidget(query_status)

        form = QFormLayout()
        form.addRow("Name:", QLabel(pkg.name))
        form.addRow("ID:", QLabel(package_id))
        form.addRow("Source:", QLabel(source_name))
        inst_ver = "Not Installed" if is_missing else pkg.version
        form.addRow("Installed:", QLabel(inst_ver))
        form.addRow("Available:", QLabel(pkg.latest_version or "-"))
        location_label = None
        if not is_missing:
            location_label = QLabel("Querying...")
            location_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            location_label.setWordWrap(True)
            form.addRow("Location:", location_label)
        layout.addLayout(form)

        if metadata.get("newer_than_server", False):
            warn = QLabel("Installed version is newer than the winget registry. Downgrading is not recommended.")
            warn.setWordWrap(True)
            warn.setStyleSheet("color: #FFB74D;")
            layout.addWidget(warn)

        note = QLabel("Use a blocking pin to hide future WinGet updates for this application.")
        note.setWordWrap(True)
        layout.addWidget(note)

        pin_check = QCheckBox("Ignore updates for this application (winget blocking pin)")
        pin_check.setChecked(is_pinned)
        pin_check.setEnabled(not query_pin and not is_missing)
        if is_missing:
            pin_check.setToolTip("Cannot ignore updates for an application that is not installed.")
        layout.addWidget(pin_check)

        pin_warning = QLabel("This package currently has a newer version, but the update is blocked by a pin.")
        pin_warning.setWordWrap(True)
        pin_warning.setStyleSheet("color: #FFB74D;")
        pin_warning.setVisible(is_pinned and bool(pkg.latest_version))
        layout.addWidget(pin_warning)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_button = buttons.button(QDialogButtonBox.Ok)
        ok_button.setEnabled(not query_pin)
        buttons.rejected.connect(dialog.reject)

        state = {
            "dialog": dialog,
            "env": env,
            "pkg": pkg,
            "package_id": package_id,
            "pin_check": pin_check,
            "pin_warning": pin_warning,
            "ok_button": ok_button,
            "query_status": query_status,
            "location_label": location_label,
            "pin_pending": query_pin,
            "pin_failed": False,
            "location_pending": not is_missing,
            "errors": [],
            "initial_pinned": is_pinned,
        }
        self._package_config_states[request_id] = state

        buttons.accepted.connect(lambda request_id=request_id: self._apply_package_config(request_id))
        buttons.accepted.connect(dialog.accept)
        dialog.finished.connect(lambda _result, request_id=request_id: self._close_package_config(request_id))

        def get_details():
            details = [
                f"Name: {pkg.name}",
                f"ID: {package_id}",
                f"Source: {source_name}",
                f"Installed: {inst_ver}",
                f"Available: {pkg.latest_version or '-'}",
            ]
            if location_label:
                details.append(f"Location: {location_label.text()}")
            return "\n".join(details)

        from ui.utils import add_copy_details_button
        add_copy_details_button(dialog, get_details, buttons)
        layout.addWidget(buttons)

        self._update_package_config_status(state)
        dialog.open()
        QTimer.singleShot(0, lambda request_id=request_id: self._start_package_config_queries(request_id))

    def _start_package_config_queries(self, request_id: str):
        state = self._package_config_states.get(request_id)
        if not state:
            return

        if state["pin_pending"]:
            env = state["env"]
            package_id = state["package_id"]
            key = (env.path, package_id.lower())
            if key not in self._pin_refresh_targets:
                self._pin_refresh_targets.add(key)
                self._log(f"Querying pin state for {state['pkg'].name}...", "system")
                self.winget_mgr.query_pin_state(env, package_id)

        if state["location_pending"]:
            worker = PackageLocationWorker(
                request_id,
                state["pkg"].name,
                state["package_id"],
                self,
            )
            worker.location_ready.connect(self._on_package_location_ready)
            worker.finished.connect(
                lambda request_id=request_id: self._package_location_workers.pop(request_id, None)
            )
            worker.finished.connect(worker.deleteLater)
            self._package_location_workers[request_id] = worker
            worker.start()

    def _on_package_location_ready(self, request_id: str, location: str, error: str):
        state = self._package_config_states.get(request_id)
        if not state:
            return
        state["location_pending"] = False
        if error:
            state["errors"].append(f"install location ({error})")
            state["location_label"].setText("Could not determine location.")
        else:
            state["location_label"].setText(location or "Not found")
        self._update_package_config_status(state)

    def _update_package_config_status(self, state: dict):
        pending = []
        if state["pin_pending"]:
            pending.append("pin status")
        if state["location_pending"]:
            pending.append("install location")

        if pending:
            messages = []
            if state["errors"]:
                messages.append(f"Could not query {', '.join(state['errors'])}")
            messages.append(f"Querying {' and '.join(pending)}...")
            state["query_status"].set_loading("; ".join(messages))
        elif state["errors"]:
            state["query_status"].set_result(
                f"Could not query {', '.join(state['errors'])}.",
                success=False,
            )
        else:
            state["query_status"].set_result("")

    def _apply_package_config(self, request_id: str):
        state = self._package_config_states.get(request_id)
        if not state or state["pin_pending"] or state["pin_failed"]:
            return

        pin_enabled = state["pin_check"].isChecked()
        if pin_enabled == state["initial_pinned"]:
            return

        pkg = state["pkg"]
        self.console.log_divider(f"{'PIN' if pin_enabled else 'UNPIN'} {pkg.name}")
        self.winget_mgr.set_pin_state(state["env"], self._package_spec(pkg), pin_enabled)

    def _close_package_config(self, request_id: str):
        self._package_config_states.pop(request_id, None)

    def _on_pin_done(self, env_path: str, package_id: str, success: bool, enabled: bool):
        action = "Pinned" if enabled else "Unpinned"
        if success:
            self._log(f"{action} {package_id}.", "success")
        else:
            self._log(f"Failed to change pin state for {package_id}.", "error")
            QMessageBox.warning(self, "Pin Action Failed", f"Failed to change pin state for {package_id}.")
        self._refresh_single_env(env_path)

    def _select_all(self):
        for card in self._env_cards.values():
            card.set_all_selected(True)
        self._sync_outdated_checkbox_state()
        self._sync_selection_checkbox_state()

    def _deselect_all(self):
        for card in self._env_cards.values():
            card.set_all_selected(False)
        self._sync_outdated_checkbox_state()
        self._sync_selection_checkbox_state()

    def _toggle_outdated_only(self, state):
        if isinstance(state, bool):
            state = Qt.Checked if state else Qt.Unchecked

        if self._outdated_filter_enabled:
            self._outdated_filter_enabled = False
            is_checked = False
            selection_mode = "clear_all"
        else:
            self._outdated_filter_enabled = True
            is_checked = True
            selection_mode = "select_all"

        for card in self._env_cards.values():
            card.set_outdated_only(is_checked, selection_mode=selection_mode)
        self._sync_outdated_checkbox_state()
        self._sync_selection_checkbox_state()

    def _on_search_text_changed(self, text):
        query = text.lower()
        for _env_path, card in self._env_cards.items():
            card.filter_packages(query)

    def _batch_update(self):
        env_specs = {}
        env_objects = {}
        for _env_path, card in self._env_cards.items():
            env = card.env
            if not getattr(env, "is_scanned", False):
                continue
            specs = []
            for pkg in env.packages:
                metadata = getattr(pkg, "metadata", {}) or {}
                if getattr(pkg, "is_selected", False) and getattr(pkg, "has_update", False) and metadata.get("can_update", True):
                    specs.append(self._package_spec(pkg))
            if specs:
                env_specs[self._path_key(env.path)] = specs
                env_objects[self._path_key(env.path)] = env

        if not env_specs:
            self._log("No updatable applications selected.", "system")
            return

        total = sum(len(specs) for specs in env_specs.values())
        self._execute_batch_update_pipeline(env_specs, env_objects, title=f"BATCH UPDATE ({total} applications)")

    def _batch_remove(self):
        env_specs = {}
        env_objects = {}
        for _env_path, card in self._env_cards.items():
            env = card.env
            if not getattr(env, "is_scanned", False):
                continue
            specs = []
            for pkg in env.packages:
                if getattr(pkg, "is_selected", False):
                    specs.append(self._package_spec(pkg))
            if specs:
                env_specs[self._path_key(env.path)] = specs
                env_objects[self._path_key(env.path)] = env

        if not env_specs:
            self._log("No applications selected for uninstall.", "system")
            return

        total = sum(len(specs) for specs in env_specs.values())
        reply = QMessageBox.question(
            self, "Confirm Batch Uninstall",
            f"Are you sure you want to uninstall {total} selected applications?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.console.log_divider(f"BATCH UNINSTALL ({total} applications)")
            for key, specs in env_specs.items():
                env = env_objects[key]
                cmds = []
                for spec in specs:
                    cmd_list = self.winget_mgr.build_remove_command(env, spec)
                    marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
                    self._active_operations.append({"env_path": env.path, "marker": marker})
                    cmds.append(self._build_terminal_command(cmd_list, marker))
                cmd_str = "\n".join(cmds)
                ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _open_settings(self):
        from ui.panels.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.config_mgr, initial_tab="backend", parent=self)
        dialog.settings_changed.connect(self.start_scan)
        dialog.exec()

    def _apply_outdated_state_to_card(self, card):
        state = self.outdated_checkbox.checkState()
        checked_val = Qt.Checked.value if hasattr(Qt.Checked, "value") else 2
        partial_val = Qt.PartiallyChecked.value if hasattr(Qt.PartiallyChecked, "value") else 1
        raw_state = state.value if hasattr(state, "value") else int(state)

        if raw_state == checked_val:
            card.set_outdated_only(True, selection_mode="select_all")
            self._outdated_filter_enabled = True
        elif raw_state == partial_val:
            card.set_outdated_only(True, selection_mode="keep")
            self._outdated_filter_enabled = True
        else:
            card.set_outdated_only(False, selection_mode="clear_all")
            self._outdated_filter_enabled = False

    def _sync_outdated_checkbox_state(self):
        total = 0
        selected = 0
        for env in self.winget_mgr.environments:
            for pkg in env.packages:
                metadata = getattr(pkg, "metadata", {}) or {}
                if pkg.has_update and metadata.get("can_update", True):
                    total += 1
                    if pkg.is_selected:
                        selected += 1

        if not self._outdated_filter_enabled or selected == 0:
            target = Qt.Unchecked
        elif total == 0 or selected == total:
            target = Qt.Checked
        else:
            target = Qt.PartiallyChecked

        if target == Qt.Unchecked and self._outdated_filter_enabled:
            self._outdated_filter_enabled = False
            for card in self._env_cards.values():
                card.set_outdated_only(False, selection_mode="keep")

        self.outdated_checkbox.blockSignals(True)
        self.outdated_checkbox.setCheckState(target)
        self.outdated_checkbox.blockSignals(False)

    def _sync_selection_checkbox_state(self):
        total = 0
        selected = 0
        for env in self.winget_mgr.environments:
            if not getattr(env, "is_scanned", False):
                continue
            for pkg in getattr(env, "packages", []):
                if getattr(pkg, "is_missing", False):
                    continue
                total += 1
                if getattr(pkg, "is_selected", False):
                    selected += 1

        if total == 0 or selected == 0:
            target = Qt.Unchecked
        elif selected == total:
            target = Qt.Checked
        else:
            target = Qt.PartiallyChecked

        self._set_selection_checkbox_state(target)

    def _on_selection_state_changed(self, _env_path, _selected, _total):
        self._sync_outdated_checkbox_state()
        self._sync_selection_checkbox_state()
