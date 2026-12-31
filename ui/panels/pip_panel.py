"""
PipPanel — Self-contained QWidget for managing Python (pip/uv) environments.
Extracted from OmniPack.pyw to keep the main window thin.
"""
import os
import subprocess
import sys
import webbrowser
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
)
from PySide6.QtCore import Qt, QTimer, Signal

from core.manager_base import Environment
from core.runtime_update import (
    download_runtime_installer,
    build_installer_run_command,
    get_python_installer_url,
)
from managers.base_worker import BaseCmdWorker
from managers.pip_manager import (
    PipManager,
    _pip_package_options_key,
    get_pip_package_options,
)
from ui.panels.base_panel import BasePanel
from core.trace_logger import trace_event, is_trace_enabled, get_trace_path

class RuntimeInstallerWorker(BaseCmdWorker):
    """Download and run the official runtime installer as a winget fallback."""

    installer_done = Signal(bool, str)  # success, message
    progress_changed = Signal(int, int, int, float, float)  # step_idx, downloaded, total, speed, eta
    step_changed = Signal(int, str, int)  # step_idx, step_name, total_steps

    def __init__(self, runtime_kind: str, version: str, proxy_settings=None):
        super().__init__()
        self.runtime_kind = runtime_kind
        self.version = version
        self.proxy_settings = proxy_settings or {}

    def run(self):
        try:
            self.step_changed.emit(1, "Fetch source", 4)
            label = "Node.js" if self.runtime_kind == "node" else "Python"
            self._log(
                f"Downloading {label} {self.version} installer...",
                "system",
            )

            import time
            start_time = time.monotonic()
            last_downloaded = 0
            last_time = start_time

            def _progress(downloaded: int, total: int):
                nonlocal last_downloaded, last_time
                now = time.monotonic()
                elapsed = now - start_time
                interval_time = now - last_time
                
                if interval_time > 0:
                    speed = (downloaded - last_downloaded) / interval_time
                else:
                    speed = downloaded / elapsed if elapsed > 0 else 0.0
                    
                eta = (total - downloaded) / speed if speed > 0 and total > 0 else 0.0
                self.progress_changed.emit(2, downloaded, total, speed, eta)
                
                last_downloaded = downloaded
                last_time = now

                if total:
                    pct = downloaded * 100 // total
                    self._log(
                        f"... {downloaded / 1_048_576:.1f} / {total / 1_048_576:.1f} MB ({pct}%)",
                        "system",
                    )
                else:
                    self._log(
                        f"... {downloaded / 1_048_576:.1f} MB downloaded",
                        "system",
                    )

            self.step_changed.emit(2, "Download package", 4)
            installer_path, err = download_runtime_installer(
                self.runtime_kind,
                self.version,
                proxy_settings=self.proxy_settings,
                progress_callback=_progress,
            )
            if err:
                self.success = False
                self._log(f"✗ Download failed: {err}", "error")
                self.installer_done.emit(False, err)
                return

            self._log(f"✓ Downloaded to {installer_path}", "success")

            self.step_changed.emit(3, "Verify signature", 4)
            self.progress_changed.emit(3, 0, 0, 0.0, 0.0)

            cmd, cmd_err = build_installer_run_command(installer_path, self.runtime_kind)
            if cmd_err:
                self.success = False
                self._log(f"✗ {cmd_err}", "error")
                self.installer_done.emit(False, cmd_err)
                return

            self.step_changed.emit(4, "Install system package", 4)
            self.progress_changed.emit(4, 0, 0, 0.0, 0.0)

            self._log("Running installer (may require administrator privileges)...", "system")
            self._run_command(cmd)

            if self.success:
                self._log("✓ Installer completed successfully", "success")
            else:
                self._log(
                    "✗ Installer returned non-zero (try running as administrator, or "
                    "download and install manually)",
                    "error",
                )
            self.installer_done.emit(self.success, "")
        except Exception as exc:
            self.success = False
            self._log(f"✗ Installer error: {exc}", "error")
            self.installer_done.emit(False, str(exc))
        finally:
            self._flush_logs()


class PipPanel(BasePanel):
    """Complete pip management panel with left (env list) + right (console) split."""

    def __init__(self, config_mgr, parent=None):
        super().__init__(config_mgr, parent)
        self.pip_mgr = PipManager(config_mgr)
        self._env_cards = {}
        self._update_queue = []
        self._active_update_envs = set()
        self._outdated_filter_enabled = False
        self._deferred_full_refresh_envs = set()
        self._scheduled_full_refresh_envs = set()
        from core.utils import StreamingAnsiStripper
        self._ansi_stripper = StreamingAnsiStripper()
        self._interceptor_buffer = ""
        self._active_operations = []  # list of dicts: {"env_path": str, "type": str, "pkgs": list, "marker": str}
        
        from PySide6.QtCore import QTimer
        self._marker_timer = QTimer(self)
        self._marker_timer.timeout.connect(self._check_marker_files)
        self._marker_timer.start(1000)
        
        from PySide6.QtCore import QFileSystemWatcher
        self._fs_watcher = QFileSystemWatcher(self)
        self._fs_watcher.directoryChanged.connect(self._on_directory_changed)
        
        self._fs_debounce_timers = {}

        self._build_pip_ui()
        self._connect_signals()

    def _build_pip_ui(self):
        self._setup_common_toolbar(
            search_callback=self._on_search_text_changed,
            outdated_callback=self._toggle_outdated_only,
            refresh_callback=self.start_scan,
            batch_update_callback=self._batch_update,
            batch_remove_callback=self._batch_remove,
            manage_envs_callback=self._open_settings,
            add_env_callback=self._show_add_menu
        )
        
        from ui.widgets.runtime_setup_widget import RuntimeSetupWidget
        self.setup_widget = RuntimeSetupWidget("python")
        self.setup_widget.install_requested.connect(self._on_install_missing_runtime)
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, self.setup_widget)
        self.setup_widget.hide()

    def _on_install_missing_runtime(self, runtime_kind, version):
        self.console.log_divider(f"INSTALLING {runtime_kind.upper()} {version}")
        self._start_installer_download(runtime_kind, version, "")

    def _show_add_menu(self):
        from PySide6.QtWidgets import QMenu, QFileDialog, QInputDialog, QMessageBox
        from core.env_detector import resolve_python_env, generate_smart_env_name
        import os

        menu = QMenu(self)

        def process_path(path):
            res_val, res_type = resolve_python_env(path)
            if not res_val:
                QMessageBox.warning(self, "Invalid Path", f"Could not detect valid Python Environment in:\n{path}")
                return
            res_val = os.path.normpath(res_val)
            existing_keys = {self._path_key(e.get("path", "")) for e in self.config_mgr.config.pip_environments}
            if self._path_key(res_val) in existing_keys:
                QMessageBox.information(self, "Info", "Already added.")
                return
            smart_name = generate_smart_env_name(res_val, res_type)
            text, ok = QInputDialog.getText(self, "Name", "Confirm name:", text=smart_name)
            if not ok or not text: return

            self.config_mgr.add_pip_env(path=res_val, name=text, env_type=res_type)
            self.start_scan()

        def add_dir():
            p = QFileDialog.getExistingDirectory(self, "Select Folder", "", QFileDialog.Option.ShowDirsOnly)
            if p: process_path(p)

        def add_file():
            p, _ = QFileDialog.getOpenFileName(self, "Select Python", "", "Python (*.exe python*);;All (*)")
            if p: process_path(p)

        def add_direct():
            text, ok = QInputDialog.getText(self, "Add Python environment by Path", "Enter full path:")
            if ok and text.strip():
                process_path(text.strip().strip('\"').strip('\''))

        def add_batch():
            text, ok = QInputDialog.getMultiLineText(self, "Batch Add", 
                "Paste multiple paths from Explorer/Everything:\nOne path per line.")
            if ok and text.strip():
                added_count = 0
                for line in text.strip().splitlines():
                    path_str = line.strip().strip('"').strip("'")
                    if path_str:
                        res_val, res_type = resolve_python_env(path_str)
                        if res_val:
                            res_val = os.path.normpath(res_val)
                            existing_keys = {self._path_key(e.get("path", "")) for e in self.config_mgr.config.pip_environments}
                            if self._path_key(res_val) not in existing_keys:
                                smart_name = generate_smart_env_name(res_val, res_type)
                                self.config_mgr.add_pip_env(path=res_val, name=smart_name, env_type=res_type, save=False)
                                added_count += 1
                if added_count > 0:
                    self.config_mgr.save_config()
                    self.start_scan()
                    QMessageBox.information(self, "Success", f"Imported {added_count} new environments!")
                else:
                    QMessageBox.warning(self, "No Valid Paths", "Could not detect any new valid paths.")

        menu.addAction("📁 From Directory (Project/Venv)...", add_dir)
        menu.addAction("📄 From Executable (python.exe)...", add_file)
        menu.addAction("⌨️ Enter Path...", add_direct)
        menu.addAction("📋 Batch Paste...", add_batch)

        from PySide6.QtGui import QCursor
        menu.exec(QCursor.pos())

    def _connect_signals(self):
        self.pip_mgr.log_msg.connect(self._log)
        self.pip_mgr.log_batch.connect(self._log_batch)
        self.pip_mgr.env_scanned.connect(self._on_env_scanned)
        self.pip_mgr.specific_packages_scanned.connect(self._on_specific_packages_scanned)
        self.pip_mgr.runtime_update_done.connect(self._on_runtime_update_done)

    # ── Status bar helper (delegated to parent window) ──

    def _log(self, msg: str, tag: str = "stdout"):
        self.console.log(msg, tag)

    def _log_batch(self, entries: list):
        self.console.log_batch(entries)

    # ── Scan ─────────────────────────────────────────────────────────────

    def start_scan(self):
        """Initial / Refresh all scan"""
        self.console.log_divider("REFRESH ALL")
        self._log("Starting global scan...", "system")
        self.refresh_btn.setEnabled(False)

        try:
            self._clear_env_card_widgets()
            
            # Clear existing file watchers
            if self._fs_watcher.directories():
                self._fs_watcher.removePaths(self._fs_watcher.directories())

            self.pip_mgr.reload_envs()
            envs = self.pip_mgr.list_environments()

            self._total_scan_count = len(envs) if envs else 1
            self._scanned_envs_count = 0

            self.task_monitor.start_task(
                task_name="Scan Environments",
                total_steps=self._total_scan_count,
                step_names=[e.name for e in envs] if envs else ["Scan"],
                escape_url=""
            )

            force_show = getattr(self.config_mgr.config, "force_show_setup", False)
            if force_show:
                self.setup_widget.show()
            else:
                self.setup_widget.hide()

            if not envs:
                self._log("No Python environments found. Please add one or install a new one.", "error")
                self.setup_widget.show()
                self.refresh_btn.setEnabled(True)
                return
            
            self._log(f"Loading {len(envs)} environments...", "system")
            self._env_cards = {}

            for env in envs:
                from ui.widgets.pip_env_card import PipEnvCard
                self._log(f"Initializing card for {env.name}...", "stdout")
                card = PipEnvCard(env)
                self._apply_current_filters_to_card(card)
                
                idx = self.scroll_layout.indexOf(self.add_env_btn)
                if idx == -1:
                    idx = self.scroll_layout.count() - 2
                self.scroll_layout.insertWidget(idx, card)

                norm_path = self._path_key(env.path)
                self._env_cards[norm_path] = card

                card.refresh_requested.connect(self._refresh_single_env)
                card.runtime_update_requested.connect(self._update_runtime_in_env)
                card.download_updated_wheels_requested.connect(self._on_download_updated_wheels)
                card.export_whl_urls_requested.connect(self._on_export_whl_urls)
                card.update_all_requested.connect(self._update_all_in_env)
                card.update_package_requested.connect(lambda p, c, e: self._start_pkg_update(p, e))
                card.config_package_requested.connect(self._config_package)
                card.remove_package_requested.connect(self._start_pkg_remove)
                card.add_package_requested.connect(self._start_pkg_install)
                card.selection_state_changed.connect(self._on_selection_state_changed)
                card.expand_toggled.connect(lambda *a: self._sync_expand_checkbox())
                card.activate_requested.connect(self._on_activate_requested)
                card.remove_env_requested.connect(self._on_remove_env_requested)
                card.rename_requested.connect(self._on_rename_env_requested)
                card.edit_requested.connect(self._on_edit_env_requested)
                card.reorder_requested.connect(self._on_reorder_requested)

                self.pip_mgr.scan_environment(env)
                
                # Watch site-packages for manual terminal command changes
                import os
                site_packages_list = self._get_site_packages_paths(env)
                watched_any = False
                for sp in site_packages_list:
                    if os.path.exists(sp):
                        self._fs_watcher.addPath(sp)
                        watched_any = True
                if not watched_any and os.path.exists(env.path):
                    self._fs_watcher.addPath(env.path)

            self._log("All environments queued for scan.", "system")
        except Exception as e:
            import traceback
            self._log(f"Scan failed with error: {str(e)}", "error")
            self._log(traceback.format_exc(), "error")
            self.refresh_btn.setEnabled(True)

    def _on_env_scanned(self, env: Environment):
        self._scanned_envs_count = getattr(self, "_scanned_envs_count", 0) + 1
        total_scans = getattr(self, "_total_scan_count", 1)
        self.task_monitor.update_progress(
            current_step=min(self._scanned_envs_count, total_scans),
            downloaded=min(self._scanned_envs_count, total_scans),
            total=total_scans,
            speed=0.0,
            eta=0.0
        )
        norm_key = self._path_key(env.path)
        package_options = self._pip_package_options(env.path)
        for pkg in env.packages:
            pkg.metadata["supports_config"] = True
            pkg.metadata["allow_prereleases"] = bool(
                package_options.get(pkg.norm_name, {}).get("allow_prereleases", False)
            )
        if norm_key in self._env_cards:
            card = self._env_cards[norm_key]
            card.update_ui()
            self._apply_outdated_state_to_card(card)

        if getattr(env, "_last_scan_mode", "full") == "fast" and norm_key in self._deferred_full_refresh_envs:
            self._deferred_full_refresh_envs.discard(norm_key)
            if norm_key not in self._scheduled_full_refresh_envs:
                self._scheduled_full_refresh_envs.add(norm_key)
                QTimer.singleShot(0, lambda path=env.path: self._start_background_full_refresh(path))
        QTimer.singleShot(200, self._check_all_tasks_done)

    def _pip_package_options(self, env_path: str) -> dict:
        return get_pip_package_options(self.config_mgr, env_path)

    def _config_package(self, package_target: str, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if not env:
            return
        target_name = str(package_target or "").split(":", 1)[0].split("==", 1)[0].strip()
        target_norm = _pip_package_options_key(env.path, target_name)[1]
        pkg = next((item for item in env.packages if item.norm_name == target_norm), None)
        if not pkg:
            return

        from managers.pip_manager import build_pip_source_args

        package_settings = self._pip_package_options(env.path).get(pkg.norm_name, {})
        allow_prereleases = bool(
            package_settings.get("allow_prereleases", False)
            if isinstance(package_settings, dict)
            else False
        )
        source_args = build_pip_source_args(self.config_mgr)
        source = source_args[1] if len(source_args) > 1 else "System-configured index"
        install_path = str(pkg.metadata.get("install_path", "")).strip()

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Configure {pkg.name}")
        dialog.setMinimumWidth(500)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        form.addRow("Package:", QLabel(pkg.name))
        form.addRow("Installed:", QLabel(pkg.version or "-"))
        form.addRow("Latest stable:", QLabel(pkg.latest_version or "-"))
        form.addRow("Package index:", QLabel(source))
        if install_path:
            location = QLabel(install_path)
            location.setWordWrap(True)
            location.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow("Install location:", location)
        if pkg.version_constraint:
            form.addRow("Required version:", QLabel(pkg.version_constraint))
        if pkg.required_by:
            form.addRow("Required by:", QLabel(", ".join(pkg.required_by)))
        layout.addLayout(form)

        pre_release_check = QCheckBox("Allow pre-release versions when updating (pip --pre)")
        pre_release_check.setChecked(allow_prereleases)
        layout.addWidget(pre_release_check)
        note = QLabel(
            "This preference is saved for this package in this Python environment. "
            "When enabled, the next update command includes --pre."
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        from ui.utils import add_copy_details_button
        add_copy_details_button(
            dialog,
            lambda: "\n".join(
                [
                    f"Package: {pkg.name}",
                    f"Installed: {pkg.version or '-'}",
                    f"Latest stable: {pkg.latest_version or '-'}",
                    f"Package index: {source}",
                    f"Allow pre-release versions: {pre_release_check.isChecked()}",
                    *([f"Install location: {install_path}"] if install_path else []),
                ]
            ),
            buttons,
        )
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.Accepted:
            return

        settings = self.config_mgr.config.pip_settings
        all_options = settings.setdefault("package_options", {})
        env_key, _ = _pip_package_options_key(env.path, "")
        env_options = all_options.setdefault(env_key, {})
        if pre_release_check.isChecked():
            env_options[pkg.norm_name] = {"allow_prereleases": True}
        else:
            env_options.pop(pkg.norm_name, None)
            if not env_options:
                all_options.pop(env_key, None)
        self.config_mgr.save_config()

        pkg.metadata["supports_config"] = True
        pkg.metadata["allow_prereleases"] = pre_release_check.isChecked()
        card = self._env_cards.get(self._path_key(env.path))
        if card:
            card.update_package_in_ui(pkg)

    def _check_all_tasks_done(self):
        if not self.pip_mgr._active_workers:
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
                        
                    env = self._find_env_by_path(self.pip_mgr.environments, op["env_path"])
                    if env:
                        if exit_code != 0:
                            self._log(f"Command failed with exit code {exit_code}. Doing full refresh instead of optimistic.", "error")
                            self._refresh_single_env(env.path)
                        else:
                            refresh_names = list(op.get("refresh_names") or [])
                            if op.get("force_full_refresh") or not refresh_names:
                                self._refresh_single_env(env.path)
                            else:
                                self.pip_mgr.scan_specific_packages(env, refresh_names)
                except Exception as e:
                    self._log(f"Error reading marker file: {e}", "error")
                    env = self._find_env_by_path(self.pip_mgr.environments, op["env_path"])
                    if env:
                        self._refresh_single_env(env.path)
            else:
                remaining_ops.append(op)
                
        self._active_operations = remaining_ops
        
    def _get_site_packages_path(self, env):
        import os
        path = env.path
        if os.path.isfile(path):
            py_dir = os.path.dirname(path)
            if os.name == "nt":
                if os.path.basename(py_dir).lower() == "scripts":
                    base_dir = os.path.dirname(py_dir)
                else:
                    base_dir = py_dir
                return os.path.normpath(os.path.join(base_dir, "Lib", "site-packages"))
            else:
                if os.path.basename(py_dir).lower() == "bin":
                    base_dir = os.path.dirname(py_dir)
                else:
                    base_dir = py_dir
                lib_dir = os.path.join(base_dir, "lib")
                if os.path.exists(lib_dir):
                    for child in os.listdir(lib_dir):
                        if child.startswith("python"):
                            return os.path.normpath(os.path.join(lib_dir, child, "site-packages"))
                return None
        else:
            if os.name == "nt":
                return os.path.normpath(os.path.join(path, "Lib", "site-packages"))
            else:
                return os.path.normpath(os.path.join(path, "lib", f"python{env.version}", "site-packages"))

    def _get_site_packages_paths(self, env) -> list:
        import os
        paths = []
        site_pkg = self._get_site_packages_path(env)
        if site_pkg:
            paths.append(os.path.normpath(site_pkg))
        
        if env.type == "system":
            from core.utils import get_user_site_packages
            from managers.pip_manager import resolve_python_executable
            py_exe = resolve_python_executable(env)
            user_site = get_user_site_packages(py_exe)
            if user_site and os.path.exists(user_site):
                paths.append(os.path.normpath(user_site))
                
        return paths

    def _on_directory_changed(self, path: str):
        import os
        path = os.path.normpath(path)
        # Find which env this belongs to
        for env in self.pip_mgr.environments:
            site_packages_list = self._get_site_packages_paths(env)
            norm_env_path = os.path.normpath(env.path)
            
            matched = False
            for sp in site_packages_list:
                if path == sp:
                    matched = True
                    break
            if path == norm_env_path:
                matched = True
                
            if matched:
                norm_key = self._path_key(env.path)
                if norm_key not in self._fs_debounce_timers:
                    from PySide6.QtCore import QTimer
                    t = QTimer(self)
                    t.setSingleShot(True)
                    t.setInterval(2000) # 2 seconds debounce
                    t.timeout.connect(lambda e=env: self._on_fs_debounce_timeout(e))
                    self._fs_debounce_timers[norm_key] = t
                self._fs_debounce_timers[norm_key].start()

    def _on_fs_debounce_timeout(self, env):
        self._log(f"Detected file system changes in environment {env.name}. Auto-refreshing...", "system")
        self._refresh_single_env(env.path)

    def _on_specific_packages_scanned(self, env_path: str, found_pkgs: list, requested_names: list):
        norm_key = self._path_key(env_path)
        manager_env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if norm_key in self._env_cards and manager_env:
            card = self._env_cards[norm_key]
            env = manager_env
            card.env = env
            
            existing_pkg_map = {p.name.lower(): p for p in env.packages}
            found_names = set()
            
            for new_pkg in found_pkgs:
                package_options = self._pip_package_options(env.path).get(new_pkg.norm_name, {})
                new_pkg.metadata["supports_config"] = True
                new_pkg.metadata["allow_prereleases"] = bool(
                    package_options.get("allow_prereleases", False)
                    if isinstance(package_options, dict)
                    else False
                )
                found_names.add(new_pkg.name.lower())
                if new_pkg.name.lower() in existing_pkg_map:
                    # Update existing
                    old_pkg = existing_pkg_map[new_pkg.name.lower()]
                    old_pkg.version = new_pkg.version
                    old_pkg.latest_version = new_pkg.latest_version
                    old_pkg.has_update = new_pkg.has_update
                    old_pkg.metadata = new_pkg.metadata
                    old_pkg.requires = new_pkg.requires
                    old_pkg.required_by = new_pkg.required_by
                    old_pkg.is_top_level = new_pkg.is_top_level
                    old_pkg.is_missing = new_pkg.is_missing
                    old_pkg.version_constraint = new_pkg.version_constraint
                    old_pkg.norm_name = new_pkg.norm_name
                    old_pkg.breaks_constraint = getattr(new_pkg, "breaks_constraint", False)
                    old_pkg.build_variant_mismatch = getattr(new_pkg, "build_variant_mismatch", False)
                    old_pkg.safe_update_version = getattr(new_pkg, "safe_update_version", "")
                    card.update_package_in_ui(old_pkg)
                else:
                    # Add new
                    env.packages.append(new_pkg)
                    card.add_package_to_ui(new_pkg)
            
            # Remove packages that were requested but not found (uninstalled)
            for req_name in requested_names:
                req_lower = req_name.lower()
                if req_lower not in found_names:
                    if req_lower in existing_pkg_map:
                        env.packages.remove(existing_pkg_map[req_lower])
                        card.remove_package_from_ui(existing_pkg_map[req_lower].name)

            env.dep_graph = {
                getattr(pkg, "norm_name", ""): pkg
                for pkg in env.packages
                if getattr(pkg, "norm_name", "")
            }
            card.update_summary_label()
            card.update_ui()
            self._apply_outdated_state_to_card(card)
            card._refresh_selection_states()
            self._update_status_counts()

    def _update_status_counts(self):
        self._emit_status_counts(self.pip_mgr.environments)

    def _get_env(self, env_path: str):
        return self._find_env_by_path(self.pip_mgr.environments, env_path)

    # ── Single Env ───────────────────────────────────────────────────────

    def _refresh_single_env(self, env_path: str, scan_mode: str = "full", schedule_full: bool = False):
        target_key = self._path_key(env_path)
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if env:
            self._total_scan_count = 1
            self._scanned_envs_count = 0
            if not self.task_monitor.active:
                self.task_monitor.start_task(
                    task_name=f"Refresh Env: {env.name}",
                    total_steps=1,
                    step_names=["Scan Metadata"],
                    escape_url=""
                )
                self.task_monitor.update_progress(1, 0, 1, 0.0, 0.0)
            self._log(f"Refreshing {env.name}...", "system")
            if schedule_full:
                self._deferred_full_refresh_envs.add(target_key)
            elif scan_mode == "full":
                self._deferred_full_refresh_envs.discard(target_key)
            env.is_scanned = False
            if target_key in self._env_cards:
                self._env_cards[target_key]._pkgs_loaded = False
            self.pip_mgr.scan_environment(env, scan_mode=scan_mode)

    def _on_remove_env_requested(self, env_path: str):
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(self, "Confirm Delete", f"Are you sure you want to remove the environment?\n\n{env_path}", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.config_mgr.remove_pip_env(env_path)
            self.start_scan()

    def _on_rename_env_requested(self, env_path: str):
        from PySide6.QtWidgets import QInputDialog
        envs = self.config_mgr.config.pip_environments
        for env in envs:
            if self._path_key(env.get("path", "")) == self._path_key(env_path):
                new_name, ok = QInputDialog.getText(self, "Rename", "New Name:", text=env.get("name", ""))
                if ok and new_name:
                    env["name"] = new_name
                    self.config_mgr.save_config()
                    self.start_scan()
                break

    def _on_edit_env_requested(self, env_path: str):
        self._open_settings(edit_env_path=env_path)

    def _on_reorder_requested(self, source_path: str, target_path: str, position: str):
        envs = self.config_mgr.config.pip_environments
        source_idx = next((i for i, e in enumerate(envs) if self._path_key(e.get("path", "")) == self._path_key(source_path)), -1)
        target_idx = next((i for i, e in enumerate(envs) if self._path_key(e.get("path", "")) == self._path_key(target_path)), -1)
        
        if source_idx >= 0 and target_idx >= 0 and source_idx != target_idx:
            env = envs.pop(source_idx)
            target_idx = next((i for i, e in enumerate(envs) if self._path_key(e.get("path", "")) == self._path_key(target_path)), -1)
            if position == "after":
                target_idx += 1
            envs.insert(target_idx, env)
            self.config_mgr.save_config()
            
            mgr_source_idx = next((i for i, e in enumerate(self.pip_mgr.environments) if self._path_key(e.path) == self._path_key(source_path)), -1)
            mgr_target_idx = next((i for i, e in enumerate(self.pip_mgr.environments) if self._path_key(e.path) == self._path_key(target_path)), -1)
            if mgr_source_idx >= 0 and mgr_target_idx >= 0:
                mgr_env = self.pip_mgr.environments.pop(mgr_source_idx)
                mgr_target_idx = next((i for i, e in enumerate(self.pip_mgr.environments) if self._path_key(e.path) == self._path_key(target_path)), -1)
                if position == "after":
                    mgr_target_idx += 1
                self.pip_mgr.environments.insert(mgr_target_idx, mgr_env)
            
            self._reorder_env_cards(self.pip_mgr.environments, self._env_cards)

    def _start_background_full_refresh(self, env_path: str):
        target_key = self._path_key(env_path)
        self._scheduled_full_refresh_envs.discard(target_key)
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if not env:
            return

        self._log(f"Background refresh for {env.name}: checking updates and dependency tree...", "system")
        self.pip_mgr.scan_environment(env, scan_mode="full")

    def _update_runtime_in_env(self, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if not env:
            return

        if getattr(env, "is_broken", False):
            from ui.widgets.env_repair_dialog import EnvRepairDialog
            from PySide6.QtWidgets import QDialog
            dialog = EnvRepairDialog(env, self.pip_mgr.environments, self)
            if dialog.exec() == QDialog.Accepted:
                action, target = dialog.get_result()
                if action == "install":
                    ver = env.python_version or env.runtime_version
                    if not ver:
                        ver = getattr(env, "runtime_cycle", "") or "3.13"
                    self._offer_installer_fallback("python", ver, env.path)
                elif action == "migrate" and target:
                    self._start_migrate_env(env, target)
                elif action == "manual":
                    from PySide6.QtWidgets import QApplication
                    cmd = f'py -m venv --upgrade "{env.path}"'
                    QApplication.clipboard().setText(cmd)
                    QMessageBox.information(self, "Command has been copied to the clipboard", f"Command has been copied to the clipboard:\n{cmd}\n Please run it in a terminal that contains a valid Python interpreter.")
            return

        current_ver = getattr(env, "runtime_version", "") or getattr(env, "python_version", "") or ""
        latest_ver = getattr(env, "runtime_latest_version", "") or ""
        has_flag = bool(getattr(env, "runtime_has_update", False))

        from core.runtime_update import is_newer_version
        has_update = has_flag or (bool(current_ver) and bool(latest_ver) and is_newer_version(latest_ver, current_ver))

        if not has_update and not getattr(env, "is_broken", False):
            self._log(f"No Python runtime update available in {env.name}.", "system")
            QMessageBox.information(
                self,
                "No Runtime Update Available",
                f"Python runtime in {env.name} is already up to date ({current_ver or 'latest'}).",
            )
            return

        env_type = str(getattr(env, "type", "") or "").lower()
        cycle = getattr(env, "runtime_cycle", "") or ""
        cycle_display = f"Python {cycle}" if cycle else "Python"

        from core.utils import is_self_hosting_env
        if is_self_hosting_env(env.path):
            reply = QMessageBox.question(
                self,
                "Update Python after exit",
                f"The virtual environment \"{env.name}\" is used to run OmniPack.\n\n"
                f"Python: {current_ver or 'Current version'} -> {latest_ver or 'Available version'}\n\n"
                "OmniPack will exit before the system shell updates this environment.\n"
                "The updater does not load OmniPack's third-party packages and will restart OmniPack automatically.\n\n"
                "Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply == QMessageBox.Yes:
                from core.runtime_update import build_python_runtime_update_command

                commands, reason = build_python_runtime_update_command(
                    env_type, env.path, cycle, latest_ver
                )
                if not commands:
                    QMessageBox.warning(
                        self,
                        "Unable to Update Python",
                        reason or "No executable Python update command is available.",
                    )
                    return

                optional_steps = {
                    index
                    for index, command in enumerate(commands)
                    if os.path.basename(str(command[0])).lower() in {"winget", "winget.exe"}
                    and len(commands) > 1
                }
                self.console.log_divider(f"RUNTIME UPDATE in {env.name}")
                self._start_host_env_update_after_exit(
                    commands,
                    env.name,
                    continue_on_error_commands=optional_steps,
                )
            return

        if env_type == "venv" and os.name == "nt":
            msg = (
                f"Update {cycle_display} runtime in {env.name}?\n\n"
                f"{current_ver or 'Current'} -> {latest_ver or 'Latest'}\n\n"
                f"This will first update the system {cycle_display} installation via winget if necessary,\n"
                f"then upgrade this virtual environment.\n\n"
                f"This does not update packages."
            )
        else:
            msg = (
                f"Update {cycle_display} runtime in {env.name}?\n\n"
                f"{current_ver or 'Current'} -> {latest_ver or 'Latest'}\n\n"
                f"This does not update packages."
            )

        reply = QMessageBox.question(
            self,
            "Confirm Runtime Update",
            msg,
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.console.setVisible(True)
            self.console.log_divider(f"RUNTIME UPDATE in {env.name}")
            worker = self.pip_mgr.update_runtime(env)
            self.task_monitor.start_task(
                task_name=f"Update Python {latest_ver or 'Latest'}",
                total_steps=2,
                step_names=["Upgrade Sys Python", "Upgrade Venv"],
            )
            worker.step_changed.connect(
                lambda step_idx, step_name, total_steps: self.task_monitor.update_progress(
                    step_idx, 0, 0, 0, 0
                )
            )
            worker.progress_changed.connect(
                lambda step_idx, downloaded, total, speed, eta: self.task_monitor.update_progress(
                    step_idx, downloaded, total, speed, eta
                )
            )

    def _on_export_whl_urls(self, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if not env:
            return

        pkg_list = env.packages if env.packages is not None else []
        outdated_pkgs = [
            p for p in pkg_list
            if not getattr(p, "is_missing", False) and getattr(p, "has_update", False)
        ]

        if not outdated_pkgs:
            QMessageBox.information(
                self,
                "No Updates Available",
                f"No outdated packages found in {env.name}.",
            )
            return

        from PySide6.QtWidgets import QFileDialog
        output_file, _ = QFileDialog.getSaveFileName(
            self,
            f"Select TXT File to Export whl URLs ({env.name})",
            "updated_wheels_urls.txt",
            "Text Files (*.txt);;All Files (*)",
        )
        if not output_file:
            return

        self.console.log_divider(f"EXPORT WHL URLS in {env.name}")
        self._log(
            f"Resolving whl URLs for {len(outdated_pkgs)} package(s) -> {output_file}...",
            "system",
        )
        self.pip_mgr.export_updated_wheels_urls(env, outdated_pkgs, output_file)

    def _on_download_updated_wheels(self, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if not env:
            return

        pkg_list = env.packages if env.packages is not None else []
        outdated_pkgs = [
            p for p in pkg_list
            if not getattr(p, "is_missing", False) and getattr(p, "has_update", False)
        ]

        if not outdated_pkgs:
            QMessageBox.information(
                self,
                "No Updates Available",
                f"No outdated packages found in {env.name}.",
            )
            return

        from PySide6.QtWidgets import QFileDialog
        dest_dir = QFileDialog.getExistingDirectory(
            self,
            f"Select Folder to Save Wheel Files ({env.name})",
            "",
        )
        if not dest_dir:
            return

        self.console.log_divider(f"DOWNLOAD WHEELS in {env.name}")
        self._log(
            f"Starting download of {len(outdated_pkgs)} wheel(s) to {dest_dir}...",
            "system",
        )
        self.pip_mgr.download_updated_wheels(env, outdated_pkgs, dest_dir)

    def _start_migrate_env(self, env, target_exe_path, extra_args=None):
        import os
        from PySide6.QtCore import QThread, Signal
        import subprocess

        class MigrateThread(QThread):
            finished_sig = Signal(bool, str)
            def run(self):
                try:
                    cmd = [target_exe_path] + (extra_args or []) + ["-m", "venv", "--upgrade", env.path]
                    res = subprocess.run(cmd, capture_output=True, text=True)
                    if res.returncode == 0:
                        self.finished_sig.emit(True, "Migration successful!")
                    else:
                        self.finished_sig.emit(False, res.stderr or "Unkown error")
                except Exception as e:
                    self.finished_sig.emit(False, str(e))

        self._log(f"Migrating {env.name} using {target_exe_path}...", "system")
        self._migrate_thread = MigrateThread()
        def on_done(success, msg):
            if success:
                self._log(f"Migrate success: {msg}", "success")
                self._refresh_single_env(env.path)
            else:
                self._log(f"Migrate failed: {msg}", "error")
                QMessageBox.warning(self, "Migration failed", msg)
        self._migrate_thread.finished_sig.connect(on_done)
        self._migrate_thread.start()

    def _on_runtime_update_done(self, env_path: str, success: bool, message: str,
                                 winget_failed: bool = False, target_version: str = ""):
        self.task_monitor.finish_task(success=success, message=message)
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        env_name = env.name if env else env_path
        if success:
            self._log(f"Python runtime update finished for {env_name}.", "success")
        elif winget_failed and target_version:
            self._log(
                f"Python runtime update failed for {env_name}: {message}", "error"
            )
            self._offer_installer_fallback("python", target_version, env_path)
        else:
            self._log(f"Python runtime update failed for {env_name}: {message}", "error")
            QMessageBox.warning(self, "Runtime Update Failed", message or "Runtime update command failed.")

        if not winget_failed:
            self._refresh_single_env(env_path, scan_mode="fast", schedule_full=True)

    def _offer_installer_fallback(self, runtime_kind: str, version: str, env_path: str):
        """Show a dialog offering to download and run the official installer."""
        label = "Node.js" if runtime_kind == "node" else "Python"
        url = get_python_installer_url(version) if runtime_kind == "python" else ""
        msg = (
            f"winget could not complete the automatic {label} upgrade (it may not be managed locally by winget, or this version may not be available from the configured source).\n\n"
            f"Would you like to download the official {label} {version} installer and run an in-place upgrade?\n\n"
            f"• Download and silently run the official installer (about 25-30 MB).\n"
            f"• Existing environment settings will be preserved (administrator permission may be required)."
        )
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(f"{label} Update Alternative - Official Installer")
        msg_box.setText(msg)
        download_btn = msg_box.addButton("Download & Install", QMessageBox.AcceptRole)
        open_btn = msg_box.addButton("Open Webpage", QMessageBox.ActionRole)
        cancel_btn = msg_box.addButton("Cancel", QMessageBox.RejectRole)
        msg_box.exec()
        clicked = msg_box.clickedButton()

        if clicked == download_btn:
            self.console.log_divider(f"INSTALLER FALLBACK ({label} {version})")
            self._start_installer_download(runtime_kind, version, env_path)
        elif clicked == open_btn:
            if url:
                webbrowser.open(url)
                self._log(f"Opened download page for {label} {version}.", "system")
        # Cancel → nothing

    def _start_installer_download(self, runtime_kind: str, version: str, env_path: str):
        """Launch the installer download + run worker."""
        self._installer_worker = RuntimeInstallerWorker(
            runtime_kind,
            version,
            proxy_settings=getattr(self.config_mgr.config, "proxy_settings", {}) or {},
        )
        self._installer_worker.log_msg.connect(self._log)
        self._installer_worker.log_batch.connect(self._log_batch)
        self._installer_worker.installer_done.connect(
            lambda success, msg: self._on_installer_done(env_path, success, msg)
        )

        label = "Node.js" if runtime_kind == "node" else "Python"
        from core.runtime_update import get_python_installer_url, get_node_installer_url
        try:
            escape_url = get_node_installer_url(version) if runtime_kind == "node" else get_python_installer_url(version)
        except Exception:
            escape_url = "https://nodejs.org/en/download/" if runtime_kind == "node" else "https://www.python.org/downloads/"

        self.task_monitor.start_task(
            task_name=f"Install {label} {version}",
            total_steps=4,
            step_names=["Fetch Release", "Download Pkg", "Verify Signature", "System Install"],
            escape_url=escape_url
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

    def _on_installer_done(self, env_path: str, success: bool, message: str):
        if success:
            self.task_monitor.finish_task(success=True)
        else:
            self.task_monitor.finish_task(success=False, message=message)

        if hasattr(self, "setup_widget"):
            self.setup_widget.reset_state()
            
        if success:
            self._log("Runtime installer completed. Refreshing...", "system")
        elif message:
            QMessageBox.warning(self, "Installer Failed", message)
            
        if env_path and success:
            env = self._find_env_by_path(self.pip_mgr.environments, env_path)
            if env and getattr(env, "type", "") == "venv":
                import shutil
                py_launcher = shutil.which("py")
                if py_launcher:
                    cycle = getattr(env, "runtime_cycle", "")
                    extra_args = [f"-{cycle}"] if cycle else []
                    self._start_migrate_env(env, py_launcher, extra_args)
                    return
                else:
                    py_cmd = shutil.which(f"python{getattr(env, 'runtime_cycle', '')}")
                    if py_cmd:
                        self._start_migrate_env(env, py_cmd)
                        return
                        
        if env_path:
            self._refresh_single_env(env_path, scan_mode="fast", schedule_full=True)
        else:
            self.start_scan()

    def _confirm_host_env_package_mutation(self, env, pkg_names: list[str], action: str = "update") -> bool:
        """Check if modifying packages in this environment carries host lock risk, and prompt user if needed.

        Returns True if the operation should proceed, False to abort.
        """
        from core.utils import is_self_hosting_env
        is_host_env = is_self_hosting_env(env.path)

        if is_host_env and action == "update":
            pkg_desc = ", ".join(pkg_names) if pkg_names else "selected packages"
            reply = QMessageBox.question(
                self,
                "Update the host environment after exit",
                f"The environment \"{env.name}\" is used to run OmniPack.\n\n"
                f"Packages to update: {pkg_desc}\n\n"
                "OmniPack will exit before the system updater applies the update without loading OmniPack dependencies.\n"
                "OmniPack will restart automatically after the update. Continue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            return reply == QMessageBox.Yes

        if not is_host_env:
            return True

        raw_names = []
        for name in pkg_names:
            clean = name.split(":", 1)[0].split("==", 1)[0].split(">=", 1)[0].strip().lower()
            if clean:
                raw_names.append(clean)

        locked_suspects = {"pyside6", "shiboken6", "pywinpty", "winpty", "pyte"}
        matched_locked = [n for n in raw_names if n in locked_suspects]
        is_risky = bool(matched_locked) or len(raw_names) > 3

        if is_risky:
            pkg_desc = ", ".join(matched_locked) if matched_locked else (f"{len(raw_names)} packages" if len(raw_names) > 1 else (raw_names[0] if raw_names else "related dependencies"))
            action_verb = "Update" if action == "update" else "Uninstall"
            msg = (
                f"⚠️ RISK: The current virtual environment is running OmniPack\n\n"
                f"Virtual environment \"{env.name}\" is occupied by OmniPack's current process.\n\n"
                f"Packages involved in this {action_verb.lower()} operation: {pkg_desc}.\n"
                f"On Windows, the graphics libraries and core native modules (.pyd / .dll) used by OmniPack are locked exclusively by the operating system.\n"
                f"Forcing these files to be overwritten or deleted while OmniPack is running may cause permission conflicts (WinError 32 / access denied) and could damage the environment or package files.\n\n"
                f"Recommended action:\n"
                f"Close OmniPack, then run the {action_verb.lower()} operation in an external terminal.\n\n"
                f"Still try to force the {action_verb.lower()} operation in the built-in terminal?"
            )
            reply = QMessageBox.warning(
                self,
                "Host Environment File Lock Risk",
                msg,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            return reply == QMessageBox.Yes

        return True

    def _start_host_env_update_after_exit(
        self,
        commands: list[list[str]],
        env_name: str,
        continue_on_error_commands: set[int] | None = None,
        post_update_commands: list[list[str]] | None = None,
    ) -> bool:
        """Run self-host environment updates after this process exits."""
        from core.self_update import build_relaunch_command, start_self_update

        optional = continue_on_error_commands or set()
        task_commands = [
            {"argv": list(command), "continue_on_error": index in optional}
            for index, command in enumerate(commands)
            if command
        ]
        task_commands.extend(
            {"argv": list(command), "continue_on_error": False}
            for command in post_update_commands or []
            if command
        )
        if not task_commands:
            QMessageBox.warning(self, "Unable to Update", "No executable update command is available.")
            return False

        entry_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        try:
            start_self_update(
                task_commands,
                build_relaunch_command(),
                entry_dir,
            )
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Unable to Start Updater",
                f"Could not start the post-exit update process: {exc}",
            )
            return False

        self._log(
            f"Queued update for the OmniPack host environment ({env_name}); exiting before changing files.",
            "system",
        )
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()
        return True

    def _build_host_env_metadata_cleanup_command(self, env, package_targets: list[str]) -> list[str] | None:
        site_packages = self._get_site_packages_path(env)
        if not site_packages:
            return None

        from core.pip_spec import canonicalize_pip_name

        packages_by_name = {
            canonicalize_pip_name(pkg.name): pkg
            for pkg in getattr(env, "packages", [])
        }
        cleanup_targets = []
        for target in package_targets:
            package_ref = str(target).split(":", 1)[0]
            package_name, separator, pinned_version = package_ref.partition("==")
            package = packages_by_name.get(canonicalize_pip_name(package_name))
            expected_version = pinned_version or (
                str(getattr(package, "latest_version", "") or "") if package else ""
            )
            if package_name and expected_version:
                cleanup_targets.append(f"{package_name}=={expected_version}")

        if not cleanup_targets:
            return None

        script_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "..",
                "..",
                "scripts",
                "cleanup_duplicate_dist_info.py",
            )
        )
        return [
            sys.executable,
            "-S",
            script_path,
            os.path.abspath(site_packages),
            *cleanup_targets,
        ]

    def _update_all_in_env(self, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if env and env.is_scanned:
            outdated = self._build_update_targets(
                pkg for pkg in env.packages if getattr(pkg, "has_update", False)
            )
            if not outdated:
                self._log(f"No updatable packages in {env.name}.", "system")
                return
            self.console.log_divider(f"UPDATE ALL in {env.name}")
            import uuid
            marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
            real_outdated = [pkg.split(":", 1)[0] for pkg in outdated]
            if not self._confirm_host_env_package_mutation(env, real_outdated, action="update"):
                return
            cmd_lists = self.pip_mgr.build_update_command(env, outdated)
            if cmd_lists and isinstance(cmd_lists[0], str):
                cmd_lists = [cmd_lists]

            from core.utils import is_self_hosting_env
            if is_self_hosting_env(env.path):
                cleanup_command = self._build_host_env_metadata_cleanup_command(
                    env, outdated
                )
                self._start_host_env_update_after_exit(
                    cmd_lists,
                    env.name,
                    post_update_commands=[cleanup_command] if cleanup_command else [],
                )
                return

            self._active_operations.append({"env_path": env.path, "type": "update", "pkgs": real_outdated, "marker": marker})
                
            from core.terminal.command_renderer import ShellCommandRenderer
            shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
            
            cmd_strs = [ShellCommandRenderer.render(c, shell_name) for c in cmd_lists if c]
            shell_lower = shell_name.lower()
            is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
            is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
            
            connector = " ; " if (is_pwsh or is_posix) else " & "
            cmd_str = connector.join(cmd_strs)
            
            cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
            ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _start_pkg_update(self, pkg_name: str, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if env:
            real_name = pkg_name.split(":", 1)[0]
            if not self._confirm_host_env_package_mutation(env, [real_name], action="update"):
                return
            self.console.log_divider(f"UPDATE {real_name}")
            import uuid
            marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
            cmd_lists = self.pip_mgr.build_update_command(env, [pkg_name])
            if cmd_lists and isinstance(cmd_lists[0], str):
                cmd_lists = [cmd_lists]

            from core.utils import is_self_hosting_env
            if is_self_hosting_env(env.path):
                cleanup_command = self._build_host_env_metadata_cleanup_command(
                    env, [pkg_name]
                )
                self._start_host_env_update_after_exit(
                    cmd_lists,
                    env.name,
                    post_update_commands=[cleanup_command] if cleanup_command else [],
                )
                return

            self._active_operations.append({"env_path": env.path, "type": "update", "pkgs": [real_name], "marker": marker})
                
            from core.terminal.command_renderer import ShellCommandRenderer
            shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
            
            cmd_strs = [ShellCommandRenderer.render(c, shell_name) for c in cmd_lists if c]
            shell_lower = shell_name.lower()
            is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
            is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
            
            connector = " ; " if (is_pwsh or is_posix) else " & "
            cmd_str = connector.join(cmd_strs)
            
            cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
            ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _start_pkg_remove(self, pkg_name: str, env_path: str):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if env:
            real_name = pkg_name.split(":", 1)[0]
            reply = QMessageBox.question(
                self, "Confirm Uninstall",
                f"Uninstall {real_name} from {env.name}?",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                if not self._confirm_host_env_package_mutation(env, [real_name], action="remove"):
                    return
                self.console.log_divider(f"UNINSTALL {real_name}")
                import uuid
                marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
                self._active_operations.append({"env_path": env.path, "type": "remove", "pkgs": [real_name], "marker": marker})
                
                cmd_lists = self.pip_mgr.build_remove_command(env, [pkg_name])
                if cmd_lists and isinstance(cmd_lists[0], str):
                    cmd_lists = [cmd_lists]
                    
                from core.terminal.command_renderer import ShellCommandRenderer
                shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
                
                cmd_strs = [ShellCommandRenderer.render(c, shell_name) for c in cmd_lists if c]
                shell_lower = shell_name.lower()
                is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
                is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
                
                connector = " ; " if (is_pwsh or is_posix) else " & "
                cmd_str = connector.join(cmd_strs)
                
                cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
                ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _start_pkg_install(self, env_path: str, pkg_names: str, force_reinstall: bool = False):
        env = self._find_env_by_path(self.pip_mgr.environments, env_path)
        if env:
            import uuid
            marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
            self._active_operations.append({"env_path": env.path, "type": "install", "pkgs": pkg_names.split(), "marker": marker})
            
            cmd_list = self.pip_mgr.build_install_command(env, pkg_names, force_reinstall)
            from core.terminal.command_renderer import ShellCommandRenderer
            shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
            cmd_str = ShellCommandRenderer.render(cmd_list, shell_name)
            cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
            ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _on_activate_requested(self, env_path: str):
        env = self._get_env(env_path)
        if not env:
            self._log("Failed to activate: environment not found.", "error")
            return
        
        from pathlib import Path
        from managers.pip_manager import resolve_python_executable
        
        exe_path = resolve_python_executable(env)
        if not exe_path:
            self._log(f"No executable path found for {env.name}, cannot activate.", "error")
            return
            
        executable = Path(exe_path)

        # Simulated mode: open external terminal since ConsolePanel can't execute commands
        if self.terminal is self.console:
            if getattr(env, "type", "") == "venv":
                target_dir = str(executable.parent.parent)
            else:
                target_dir = str(executable.parent)
            self._log(f"Opening external terminal at {target_dir}...", "cmd")
            try:
                subprocess.Popen(
                    ["cmd.exe", "/d", "/k", f'cd /d "{target_dir}"'],
                    cwd=target_dir,
                    creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0,
                )
            except Exception as e:
                self._log(f"Failed to open terminal: {e}", "error")
            return

        shell_name = "cmd.exe"
        if hasattr(self.terminal, "_resolve_shell"):
            shell_name = os.path.basename(self.terminal._resolve_shell()).lower()
            
        is_powershell = "powershell" in shell_name or "pwsh" in shell_name
        
        if getattr(env, "type", "") == "venv":
            scripts_dir = executable.parent
            project_dir = scripts_dir.parent
            
            self._log(f"Activating {env.name} in terminal...", "cmd")
            
            # Change directory to the project root
            if is_powershell:
                self.terminal.write(f'Set-Location -LiteralPath "{project_dir}"\r')
            else:
                self.terminal.write(f'pushd "{project_dir}"\r')
            
            # Execute activate script based on shell
            if is_powershell:
                activate_script = scripts_dir / "Activate.ps1"
                if activate_script.exists():
                    cmd = f"(Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned -ErrorAction Ignore) ; (. '{activate_script}')"
                    self.terminal.write(cmd + "\r")
            else:
                activate_bat = scripts_dir / "activate.bat"
                if activate_bat.exists():
                    cmd = f'"{activate_bat}"'
                else:
                    activate_script = scripts_dir / "activate"
                    cmd = f'"{activate_script}"'
                self.terminal.write(cmd + "\r")
                
        else:
            self._log(f"Opening {env.name} in terminal...", "cmd")
            # For System environments (e.g., Blender Python, global Python), there is no activate script.
            # We just change directory to where the executable lives.
            target_dir = executable.parent
            if is_powershell:
                self.terminal.write(f'Set-Location -LiteralPath "{target_dir}"\r')
            else:
                self.terminal.write(f'pushd "{target_dir}"\r')

    # ── Selection / Filter ───────────────────────────────────────────────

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

        raw_state = state.value if hasattr(state, "value") else int(state)

        # Treat toolbar interaction as a binary toggle. The checkbox may display
        # a partial state as feedback, but user clicks should still behave as
        # simple on/off for the outdated filter.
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
        if is_trace_enabled():
            trace_event(
                "pip_panel",
                "toolbar_outdated_change",
                state=int(raw_state),
                enabled=self._outdated_filter_enabled,
                selection_mode=selection_mode,
                trace_path=get_trace_path(),
            )

    def _on_search_text_changed(self, text):
        q = text.lower()
        for env_path, card in self._env_cards.items():
            card.filter_packages(q)

    # ── Batch Update ─────────────────────────────────────────────────────

    def _batch_update(self):
        env_packages = {}
        env_objects = {}
        for _env_path, card in self._env_cards.items():
            env = card.env
            if getattr(env, "is_scanned", False):
                pkgs = self._build_update_targets(
                    pkg
                    for pkg in env.packages
                    if getattr(pkg, "is_selected", False) and getattr(pkg, "has_update", False)
                )
                if pkgs:
                    key = self._path_key(env.path)
                    env_packages[key] = pkgs
                    env_objects[key] = env

        if not env_packages:
            self._log("No updatable packages selected.", "system")
            return

        total = sum(len(v) for v in env_packages.values())
        self.console.log_divider(f"BATCH UPDATE ({total} packages across {len(env_packages)} environments)")

        from core.utils import is_self_hosting_env
        host_entries = [
            (key, env_objects[key], pkg_names)
            for key, pkg_names in env_packages.items()
            if is_self_hosting_env(env_objects[key].path)
        ]
        if host_entries:
            for _key, env, pkg_names in host_entries:
                if not self._confirm_host_env_package_mutation(env, pkg_names, action="update"):
                    return

            deferred_commands = []
            for key, env in env_objects.items():
                commands = self.pip_mgr.build_update_command(env, env_packages[key])
                if commands and isinstance(commands[0], str):
                    commands = [commands]
                deferred_commands.extend(commands)

            cleanup_commands = []
            for _key, env, pkg_names in host_entries:
                cleanup_command = self._build_host_env_metadata_cleanup_command(
                    env, pkg_names
                )
                if cleanup_command:
                    cleanup_commands.append(cleanup_command)

            host_names = ", ".join(env.name for _key, env, _packages in host_entries)
            self._start_host_env_update_after_exit(
                deferred_commands,
                host_names,
                post_update_commands=cleanup_commands,
            )
            return

        for key, pkg_names in env_packages.items():
            env = env_objects[key]
            if not self._confirm_host_env_package_mutation(env, pkg_names, action="update"):
                continue
            import uuid
            marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
            real_pkg_names = [pkg.split(":", 1)[0] for pkg in pkg_names]
            self._active_operations.append({"env_path": env.path, "type": "update", "pkgs": real_pkg_names, "marker": marker})
            
            cmd_lists = self.pip_mgr.build_update_command(env, pkg_names)
            if cmd_lists and isinstance(cmd_lists[0], str):
                cmd_lists = [cmd_lists]
                
            from core.terminal.command_renderer import ShellCommandRenderer
            shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
            
            cmd_strs = [ShellCommandRenderer.render(c, shell_name) for c in cmd_lists if c]
            shell_lower = shell_name.lower()
            is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
            is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
            
            connector = " ; " if (is_pwsh or is_posix) else " & "
            cmd_str = connector.join(cmd_strs)
            
            cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
            ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    def _build_update_targets(self, packages):
        targets = []
        for pkg in packages:
            loc = pkg.metadata.get("location", "")
            loc_suffix = f":{loc}" if loc else ""
            if getattr(pkg, "breaks_constraint", False):
                safe_ver = str(getattr(pkg, "safe_update_version", "") or "").strip()
                if not safe_ver:
                    continue
                targets.append(f"{pkg.name}=={safe_ver}{loc_suffix}")
            else:
                targets.append(f"{pkg.name}{loc_suffix}")
        return targets

    # ── Batch Remove ─────────────────────────────────────────────────────

    def _batch_remove(self):
        env_packages = {}
        env_objects = {}
        for _env_path, card in self._env_cards.items():
            env = card.env
            if getattr(env, "is_scanned", False):
                pkgs = []
                for pkg in env.packages:
                    if getattr(pkg, "is_selected", False):
                        loc = pkg.metadata.get("location", "")
                        if loc:
                            pkgs.append(f"{pkg.name}:{loc}")
                        else:
                            pkgs.append(pkg.name)
                if pkgs:
                    key = self._path_key(env.path)
                    env_packages[key] = pkgs
                    env_objects[key] = env

        if not env_packages:
            self._log("No packages selected for batch remove.", "system")
            return

        total = sum(len(v) for v in env_packages.values())
        reply = QMessageBox.question(
            self, "Confirm Batch Uninstall",
            f"Are you sure you want to uninstall {total} packages?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.console.log_divider(f"BATCH UNINSTALL ({total} packages across {len(env_packages)} environments)")
            for key, pkg_names in env_packages.items():
                env = env_objects[key]
                if not self._confirm_host_env_package_mutation(env, pkg_names, action="remove"):
                    continue
                import uuid
                marker = f"__OMNIPACK_OP_DONE_{uuid.uuid4().hex}__"
                real_pkg_names = [pkg.split(":", 1)[0] for pkg in pkg_names]
                self._active_operations.append({"env_path": env.path, "type": "remove", "pkgs": real_pkg_names, "marker": marker})
                
                cmd_lists = self.pip_mgr.build_remove_command(env, pkg_names)
                if cmd_lists and isinstance(cmd_lists[0], str):
                    cmd_lists = [cmd_lists]
                    
                from core.terminal.command_renderer import ShellCommandRenderer
                shell_name = os.path.basename(self.terminal._resolve_shell()).lower() if hasattr(self.terminal, "_resolve_shell") else "cmd.exe"
                
                cmd_strs = [ShellCommandRenderer.render(c, shell_name) for c in cmd_lists if c]
                shell_lower = shell_name.lower()
                is_pwsh = "powershell" in shell_lower or "pwsh" in shell_lower
                is_posix = shell_lower in {"sh", "bash", "zsh", "fish", "dash"}
                
                connector = " ; " if (is_pwsh or is_posix) else " & "
                cmd_str = connector.join(cmd_strs)
                
                cmd_str = ShellCommandRenderer.append_marker(cmd_str, marker, shell_name, include_exit_code=True)
                ShellCommandRenderer.write_rendered_command(self.terminal, cmd_str)

    # ── Settings ─────────────────────────────────────────────────────────

    def _open_settings(self, edit_env_path=None):
        from ui.panels.settings_dialog import SettingsDialog
        dialog = SettingsDialog(self.config_mgr, initial_tab="pip", parent=self)

        if isinstance(edit_env_path, str) and edit_env_path:
            for i in range(dialog.pip_list.count()):
                if dialog.pip_list.item(i).data(Qt.UserRole) == edit_env_path:
                    dialog.pip_list.setCurrentRow(i)
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(10, lambda: dialog._edit_env("pip"))
                    break

        def on_envs_changed():
            self._log("Config changed. Syncing UI...", "system")
            old_keys = set(self._env_cards.keys())

            self.pip_mgr.reload_envs()
            new_envs = self.pip_mgr.list_environments()
            new_keys = {self._path_key(e.path) for e in new_envs}

            # Removals
            for key in (old_keys - new_keys):
                card = self._env_cards.pop(key)
                card.deleteLater()

            # Additions
            for key in (new_keys - old_keys):
                env = next(e for e in new_envs if self._path_key(e.path) == key)
                from ui.widgets.pip_env_card import PipEnvCard
                card = PipEnvCard(env)
                self._apply_current_filters_to_card(card)
                self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
                self._env_cards[key] = card

                card.refresh_requested.connect(self._refresh_single_env)
                card.runtime_update_requested.connect(self._update_runtime_in_env)
                card.download_updated_wheels_requested.connect(self._on_download_updated_wheels)
                card.export_whl_urls_requested.connect(self._on_export_whl_urls)
                card.update_all_requested.connect(self._update_all_in_env)
                card.update_package_requested.connect(lambda p, c, e: self._start_pkg_update(p, e))
                card.config_package_requested.connect(self._config_package)
                card.remove_package_requested.connect(self._start_pkg_remove)
                card.add_package_requested.connect(self._start_pkg_install)
                card.selection_state_changed.connect(self._on_selection_state_changed)
                card.expand_toggled.connect(lambda *a: self._sync_expand_checkbox())
                card.activate_requested.connect(self._on_activate_requested)
                card.remove_env_requested.connect(self._on_remove_env_requested)
                card.rename_requested.connect(self._on_rename_env_requested)
                card.edit_requested.connect(self._on_edit_env_requested)
                card.reorder_requested.connect(self._on_reorder_requested)
                self.pip_mgr.scan_environment(env)

            # Existing: force UI refresh (name changes, etc.)
            for key in (old_keys & new_keys):
                self._env_cards[key].update_ui()

            # Reorder cards to match new env order (no scanning)
            self._reorder_env_cards(new_envs, self._env_cards)
            self._sync_expand_checkbox()

        dialog.settings_changed.connect(on_envs_changed)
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
        for env in self.pip_mgr.environments:
            for pkg in env.packages:
                if pkg.has_update and not getattr(pkg, "is_missing", False):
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
        if is_trace_enabled():
            trace_event(
                "pip_panel",
                "toolbar_outdated_sync",
                total_outdated=total,
                selected_outdated=selected,
                state=int(target.value if hasattr(target, "value") else int(target)),
            )

    def _sync_selection_checkbox_state(self):
        total = 0
        selected = 0
        for env in self.pip_mgr.environments:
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
