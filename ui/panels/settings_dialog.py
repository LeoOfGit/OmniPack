import os
from pathlib import Path
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QFileDialog, QMessageBox, QInputDialog, QDialogButtonBox, QWidget,
    QTabWidget, QGroupBox, QLineEdit, QButtonGroup, QAbstractItemView, QCheckBox, QPlainTextEdit, QComboBox,
    QTextEdit, QSizePolicy, QScrollArea, QFrame
)
from PySide6.QtCore import Qt, Signal, QTimer, QThread

from core.config import ConfigManager
from core.network_proxy import normalize_proxy_settings
from core.pypi_cache import (
    get_cache_status,
    cache_file_path,
    start_refresh_task,
    cancel_refresh_task,
    get_refresh_state,
    resolve_refresh_source,
)
from version import __version__
from core.env_detector import resolve_python_env, generate_smart_env_name, resolve_npm_env, describe_npm_env
from core.source_profiles import (
    PYPI_OFFICIAL_INDEX,
    NPM_OFFICIAL_REGISTRY,
    COMMON_PIP_MIRRORS,
    COMMON_NPM_REGISTRIES,
    detect_system_pip_index_url,
    detect_system_npm_registry_url,
    detect_system_winget_source_url,
)
from ui.panels.winget_settings_page import WingetTaskWorker

_NPM_GLOBAL_PATH_CACHE = None
def _get_npm_global_path_cached():
    global _NPM_GLOBAL_PATH_CACHE
    if _NPM_GLOBAL_PATH_CACHE is None:
        try:
            from managers.npm_manager import NpmBaseHelper
            _, root = NpmBaseHelper.get_global_prefix_and_root()
            _NPM_GLOBAL_PATH_CACHE = root or "System Global"
        except Exception:
            _NPM_GLOBAL_PATH_CACHE = "System Global"
    return _NPM_GLOBAL_PATH_CACHE


class SystemUrlDetectThread(QThread):
    detected = Signal(str, str, str)  # pip_url, npm_url, winget_url

    def run(self):
        try:
            from core.source_profiles import detect_system_pip_index_url, detect_system_npm_registry_url, detect_system_winget_source_url
            pip_url = detect_system_pip_index_url()
        except Exception:
            pip_url = ""

        try:
            from core.source_profiles import detect_system_npm_registry_url
            npm_url = detect_system_npm_registry_url()
        except Exception:
            npm_url = ""

        try:
            from core.source_profiles import detect_system_winget_source_url
            winget_url = detect_system_winget_source_url() if os.name == "nt" else ""
        except Exception:
            winget_url = ""

        self.detected.emit(pip_url, npm_url, winget_url)


class SettingsDialog(QDialog):
    """Unified settings dialog for environments and source mirrors."""

    settings_changed = Signal()

    def __init__(self, config_mgr: ConfigManager, initial_tab: str = "pip", parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._changed = False
        self._initial_tab = initial_tab

        self._pip_system_url = ""
        self._npm_system_url = ""
        self._pip_custom_url = ""
        self._npm_custom_url = ""
        self._winget_workers = set()
        self._pypi_cache_log_cursor = 0
        self._pypi_progress_timer = QTimer(self)
        self._pypi_progress_timer.setInterval(500)
        self._pypi_progress_timer.timeout.connect(self._on_pypi_progress_tick)

        self.setWindowTitle("Settings")
        self.resize(640, 480)

        self._create_ui()
        self._load_envs("pip")
        self._load_envs("npm")
        self._load_source_settings()
        self._load_proxy_settings()
        self._load_pypi_cache_settings()
        self._load_winget_settings()
        self._load_terminal_settings()
        self._set_initial_tab()

    def _create_ui(self):
        layout = QVBoxLayout(self)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_env_tab("pip"), "Python Environments")
        self.tabs.addTab(self._build_env_tab("npm"), "NPM Environments")
        self.tabs.addTab(self._build_sources_tab(), "Sources")
        self.tabs.addTab(self._build_backend_tab(), "Backend")
        self.tabs.addTab(self._build_proxy_tab(), "Proxy")
        self.tabs.addTab(self._build_terminal_tab(), "Terminal")
        layout.addWidget(self.tabs)

        self.button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.button_box.accepted.connect(self._on_accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

    def _build_env_tab(self, kind: str):
        """Unified builder for Pip and NPM environment management tabs."""
        page = QWidget()
        layout = QVBoxLayout(page)

        is_pip = (kind == "pip")
        title = "Python Environments" if is_pip else "NPM Environments"
        layout.addWidget(QLabel(f"{title} (Drag to reorder; Double click to edit; Del key to remove):"))

        list_w = QListWidget()
        list_w.setDragDropMode(QAbstractItemView.InternalMove)
        
        if is_pip:
            self.pip_list = list_w
        else:
            self.npm_list = list_w
            
        list_w.model().rowsMoved.connect(lambda *a, k=kind: self._sync_order(k))
        list_w.itemDoubleClicked.connect(lambda _i, k=kind: self._edit_env(k))
        list_w.installEventFilter(self)
        list_w.setProperty("env_kind", kind)
        layout.addWidget(list_w)

        # Row 1: The "Input" actions (Auto / Manual / Batch)
        row1 = QHBoxLayout()
        btn1 = QPushButton("Detect System")
        btn1.clicked.connect(self._on_auto_add_clicked if is_pip else self._add_global_env)
        row1.addWidget(btn1)

        btn2 = QPushButton("Add Manually...")
        btn2.clicked.connect(lambda _checked=False, k=kind: self._add_specific(k))
        row1.addWidget(btn2)

        btn3 = QPushButton("Batch Paste...")
        btn3.clicked.connect(lambda _checked=False, k=kind: self._batch_add(k))
        row1.addWidget(btn3)
        layout.addLayout(row1)

        # Row 2: The "Edit/Remove" actions
        row2 = QHBoxLayout()
        edit_btn = QPushButton("Edit Selected")
        edit_btn.clicked.connect(lambda _checked=False, k=kind: self._edit_env(k))
        row2.addWidget(edit_btn)

        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(lambda _checked=False, k=kind: self._remove_env(k))
        row2.addWidget(remove_btn)
        layout.addLayout(row2)

        return page

    def _set_initial_tab(self):
        tab_map = {"pip": 0, "npm": 1, "sources": 2, "backend": 3, "proxy": 4, "terminal": 5}
        tab_map["winget"] = 3
        self.tabs.setCurrentIndex(tab_map.get(self._initial_tab, 0))

    @staticmethod
    def _norm_key(path: str) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def _pick_existing_directory(self, title: str, start_dir: str = "") -> str:
        options = QFileDialog.Option.ShowDirsOnly
        return QFileDialog.getExistingDirectory(self, title, start_dir, options)

    def _pick_open_file(self, title: str, file_filter: str, start_dir: str = "") -> str:
        path, _ = QFileDialog.getOpenFileName(self, title, start_dir, file_filter)
        return path

    def _add_path_direct(self, kind: str):
        label = "Python environment" if kind == "pip" else "NPM project"
        text, ok = QInputDialog.getText(
            self,
            f"Add {label} by Path",
            "Enter full path (supports mapped drive like S:\\ and UNC path like \\\\server\\share\\...):",
        )
        if not ok:
            return
        path = text.strip().strip('"').strip("'")
        if path:
            self._process_path(kind, path)

    def _add_specific(self, kind: str):
        """Unified 'Add Manually' logic."""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        if kind == "pip":
            menu.addAction("📁 From Directory (Project/Venv)...", self._add_pip_folder)
            menu.addAction("📄 From Executable (python.exe)...", self._add_pip_file)
            menu.addAction("⌨️ Enter Path...", lambda: self._add_path_direct("pip"))
        else:
            menu.addAction("📁 From Directory (Project root)...", self._add_npm_folder)
            menu.addAction("📄 From File (package.json)...", self._add_npm_file)
            menu.addAction("⌨️ Enter Path...", lambda: self._add_path_direct("npm"))

        btn = self.sender()
        if btn:
            menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        else:
            menu.exec(self.cursor().pos())

    def _get_env_map(self, kind: str):
        """Metadata map to drive generic logic."""
        if kind == "pip":
            return {
                "list": self.pip_list,
                "config_list": self.config_mgr.config.pip_environments,
                "add_fn": self.config_mgr.add_pip_env,
                "remove_fn": self.config_mgr.remove_pip_env,
                "resolve_fn": resolve_python_env,
                "name": "Python Environment",
                "label_fn": lambda e: f"{e['name']} ({e['path']})",
                "set_cfg_fn": lambda val: setattr(self.config_mgr.config, "pip_environments", val)
            }
        else:
            return {
                "list": self.npm_list,
                "config_list": self.config_mgr.config.npm_environments,
                "add_fn": self.config_mgr.add_npm_env,
                "remove_fn": self.config_mgr.remove_npm_env,
                "resolve_fn": resolve_npm_env,
                "name": "NPM Project",
                "label_fn": lambda e: f"{e['name']} ({_get_npm_global_path_cached() if e.get('path') == 'global' else e.get('path', '')})",
                "set_cfg_fn": lambda val: setattr(self.config_mgr.config, "npm_environments", val)
            }

    def _load_envs(self, kind: str):
        m = self._get_env_map(kind)
        m["list"].clear()
        for env in m["config_list"]:
            m["list"].addItem(m["label_fn"](env))
            m["list"].item(m["list"].count() - 1).setData(Qt.UserRole, env["path"])

    def _remove_env(self, kind: str):
        m = self._get_env_map(kind)
        item = m["list"].currentItem()
        if not item: return
        m["remove_fn"](item.data(Qt.UserRole))
        self._changed = True
        self._load_envs(kind)

    def _sync_order(self, kind: str):
        m = self._get_env_map(kind)
        new_envs = []
        for i in range(m["list"].count()):
            path = m["list"].item(i).data(Qt.UserRole)
            for env in m["config_list"]:
                if self._norm_key(env.get("path", "")) == self._norm_key(path):
                    new_envs.append(env)
                    break
        m["set_cfg_fn"](new_envs)
        self.config_mgr.save_config()
        self._changed = True

    def _batch_add(self, kind: str):
        m = self._get_env_map(kind)
        text, ok = QInputDialog.getMultiLineText(self, f"Batch Add {m['name']}s", 
            f"Paste multiple paths from Explorer/Everything:\nOne path per line.")
        if not ok or not text.strip(): return
        
        existing_keys = {self._norm_key(e.get("path", "")) for e in m["config_list"]}
        added_count = 0
        for line in text.strip().splitlines():
            path_str = line.strip().strip('"').strip("'")
            if path_str and self._process_path(kind, path_str, silent=True, save=False, reload=False, existing_keys=existing_keys):
                added_count += 1
        
        if added_count > 0:
            self.config_mgr.save_config()
            self._load_envs(kind)
            QMessageBox.information(self, "Success", f"Imported {added_count} new {m['name']}s!")
        else:
            QMessageBox.warning(self, "No Valid Paths", "Could not detect any new valid paths.")

    def _process_path(self, kind: str, input_path: str, silent=False, save=True, reload=True, existing_keys=None) -> bool:
        m = self._get_env_map(kind)
        res_val, res_type = m["resolve_fn"](input_path)
        if not res_val:
            if not silent: QMessageBox.warning(self, "Invalid Path", f"Could not detect valid {m['name']} in:\n{input_path}")
            return False
             
        res_val = os.path.normpath(res_val)
        norm_key = self._norm_key(res_val)
        if existing_keys is None:
            existing_keys = {self._norm_key(e.get("path", "")) for e in m["config_list"]}

        if norm_key in existing_keys:
            if not silent: QMessageBox.information(self, "Info", "Already added.")
            return False
            
        if kind == "pip":
            env_type = res_type
            smart_name = generate_smart_env_name(res_val, env_type)
        else:
            env_type, smart_name = describe_npm_env(res_val, res_type or "")
        if not silent:
            text, ok = QInputDialog.getText(self, "Name", "Confirm name:", text=smart_name)
            if not ok or not text: return False
            smart_name = text
            
        m["add_fn"](path=res_val, name=smart_name, env_type=env_type, save=save)
        existing_keys.add(norm_key)
        self._changed = True
        if reload: self._load_envs(kind)
        return True

    def _edit_env(self, kind: str):
        m = self._get_env_map(kind)
        item = m["list"].currentItem()
        if not item: return

        old_path = item.data(Qt.UserRole)
        env_index = next((i for i, e in enumerate(m["config_list"]) if e["path"] == old_path), -1)
        if env_index == -1: return

        current_env = m["config_list"][env_index]
        new_name, ok = QInputDialog.getText(self, "Edit", "Name:", text=current_env["name"])
        if not ok or not new_name: return

        if QMessageBox.question(self, "Change Path", f"Current:\n{current_env['path']}\n\nChange path?", 
                                QMessageBox.Yes|QMessageBox.No) == QMessageBox.Yes:
            p = self._pick_existing_directory("Select Folder", os.path.dirname(current_env["path"]))
            if p:
                res_val, res_type = m["resolve_fn"](p)
                if res_val:
                    current_env["path"] = os.path.normpath(res_val)
                    current_env["type"] = res_type
                else:
                    QMessageBox.warning(self, "Invalid", "Invalid directory.")
                    return

        current_env["name"] = new_name
        self.config_mgr.save_config()
        self._changed = True
        self._load_envs(kind)

    # ---------- Unified logic ----------

    def _on_auto_add_clicked(self):
        """Scan for system Python environments using the comprehensive find_system_pythons()."""
        from core.utils import find_system_pythons

        try:
            found = find_system_pythons()
        except Exception as e:
            QMessageBox.critical(self, "Scanner Error", f"A fatal error occurred during scanning:\n{str(e)}")
            return

        existing_set = {self._norm_key(e["path"]) for e in self.config_mgr.config.pip_environments}
        added_count = 0
        existing_count = 0

        for py_info in found:
            py_path = os.path.normpath(py_info["path"])
            if self._norm_key(py_path) in existing_set:
                existing_count += 1
            else:
                self.config_mgr.add_pip_env(
                    path=py_path,
                    name=py_info["name"],
                    env_type="system",
                    tags=py_info.get("tags", []),
                    save=False,
                )
                existing_set.add(self._norm_key(py_path))
                added_count += 1

        if added_count > 0:
            self.config_mgr.save_config()
            self._load_envs("pip")
            QMessageBox.information(self, "Auto Detect",
                f"Scan Complete!\n\n"
                f"- Found: {len(found)} locations\n"
                f"- Already in list: {existing_count}\n"
                f"- Newly Added: {added_count}\n\n"
                "Your environment list has been updated.")
        else:
            QMessageBox.information(self, "Auto Detect",
                f"Scan Complete.\n\n"
                f"- Found: {len(found)} locations\n"
                f"- Already in list: {existing_count}\n"
                f"- New found: 0\n\n"
                "No new Python environments were found in standard system locations.")

    def _add_pip_folder(self):
        p = self._pick_existing_directory("Select Folder")
        if p: self._process_path("pip", p)

    def _add_pip_file(self):
        p = self._pick_open_file("Select Python", "Python (*.exe python*);;All (*)")
        if p: self._process_path("pip", p)

    def _add_npm_folder(self):
        p = self._pick_existing_directory("Select NPM Root")
        if p: self._process_path("npm", p)

    def _add_npm_file(self):
        path = self._pick_open_file("Select NPM Package Metadata", "NPM Entry (package.json);;All Files (*)")
        if path:
            self._process_path("npm", path)

    def _add_global_env(self):
        path = "global"
        if any(e.get("path") == path for e in self.config_mgr.config.npm_environments):
            QMessageBox.information(self, "Info", "Already exists.")
            return
        self.config_mgr.add_npm_env(path=path, name="Global Packages", env_type="global")
        self._changed = True
        self._load_envs("npm")

    # ---------- Sources tab ----------

    def _build_sources_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        
        page = QWidget()
        scroll.setWidget(page)
        
        layout = QVBoxLayout(page)

        hint = QLabel("Source settings affect pip/uv/npm commands, PyPI cache refresh, and WinGet source selection.")
        hint.setObjectName("SettingsHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        pip_group = QGroupBox("Python (uv/pip)")
        pip_layout = QVBoxLayout(pip_group)
        pip_layout.addWidget(QLabel("Source mode (one-click):"))
        pip_modes = [
            ("system", "Follow System"),
            ("official", "Official PyPI"),
            ("custom", "Custom Mirror"),
        ]
        pip_cards, self.pip_source_mode_group, self.pip_source_mode_buttons = self._create_mode_cards(pip_modes)
        pip_layout.addWidget(pip_cards)

        pip_url_row = QHBoxLayout()
        pip_url_row.addWidget(QLabel("Index URL:"))
        self.pip_index_url = QLineEdit()
        self.pip_index_url.textChanged.connect(self._on_pip_url_edited)
        pip_url_row.addWidget(self.pip_index_url, 1)
        pip_layout.addLayout(pip_url_row)

        pip_layout.addWidget(self._build_preset_row(COMMON_PIP_MIRRORS, "pip"))
        layout.addWidget(pip_group)

        npm_group = QGroupBox("Node.js (npm)")
        npm_layout = QVBoxLayout(npm_group)
        npm_layout.addWidget(QLabel("Source mode (one-click):"))
        npm_modes = [
            ("system", "Follow System"),
            ("official", "Official Registry"),
            ("custom", "Custom Registry"),
        ]
        npm_cards, self.npm_source_mode_group, self.npm_source_mode_buttons = self._create_mode_cards(npm_modes)
        npm_layout.addWidget(npm_cards)

        npm_url_row = QHBoxLayout()
        npm_url_row.addWidget(QLabel("Registry URL:"))
        self.npm_registry_url = QLineEdit()
        self.npm_registry_url.textChanged.connect(self._on_npm_url_edited)
        npm_url_row.addWidget(self.npm_registry_url, 1)
        npm_layout.addLayout(npm_url_row)

        npm_layout.addWidget(self._build_preset_row(COMMON_NPM_REGISTRIES, "npm"))
        layout.addWidget(npm_group)

        if os.name == "nt":
            winget_group = QGroupBox("Windows Apps (WinGet)")
            winget_layout = QVBoxLayout(winget_group)

            winget_url_row = QHBoxLayout()
            winget_url_row.addWidget(QLabel("Source URL:"))
            self.winget_source_url = QLineEdit()
            winget_url_row.addWidget(self.winget_source_url, 1)
            winget_layout.addLayout(winget_url_row)

            _WINGET_PRESETS = [
                ("Winget CDN", "https://cdn.winget.microsoft.com/cache"),
                ("MS Store", "https://storeedgefd.dsx.mp.microsoft.com/v9.0"),
            ]
            winget_layout.addWidget(self._build_preset_row(_WINGET_PRESETS, "winget"))

            layout.addWidget(winget_group)

        layout.addStretch()
        return scroll

    def _build_backend_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        page = QWidget()
        scroll.setWidget(page)

        layout = QVBoxLayout(page)

        hint = QLabel("Backend behavior for OmniPack internals, package cache, and WinGet scanning/updating.")
        hint.setObjectName("SettingsHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        engine_group = QGroupBox("Internal Engine (uv)")
        engine_layout = QVBoxLayout(engine_group)

        self.uv_path_label = QLabel("Detecting...")
        self.uv_path_label.setWordWrap(True)
        self.uv_path_label.setStyleSheet("color: gray; font-size: 11px;")
        engine_layout.addWidget(self.uv_path_label)

        uv_btn_row = QHBoxLayout()
        uv_path_btn = QPushButton("Path")
        uv_path_btn.clicked.connect(self._browse_uv_path)
        uv_btn_row.addWidget(uv_path_btn)
        uv_auto_btn = QPushButton("Auto")
        uv_auto_btn.clicked.connect(self._reset_uv_path)
        uv_btn_row.addWidget(uv_auto_btn)
        uv_update_btn = QPushButton("Check && Update")
        uv_update_btn.clicked.connect(self._update_uv_engine)
        uv_btn_row.addWidget(uv_update_btn)
        uv_install_btn = QPushButton("Install uv")
        uv_install_btn.clicked.connect(self._install_uv_manually)
        uv_btn_row.addWidget(uv_install_btn)
        uv_btn_row.addStretch()
        engine_layout.addLayout(uv_btn_row)

        self.uv_version_label = QLabel("Testing engine...")
        self.uv_version_label.setWordWrap(True)
        self.uv_version_label.setStyleSheet("color: gray; font-size: 11px; font-style: italic;")
        engine_layout.addWidget(self.uv_version_label)
        layout.addWidget(engine_group)

        pnpm_group = QGroupBox("Node Backend (pnpm)")
        pnpm_layout = QVBoxLayout(pnpm_group)

        self.use_pnpm_check = QCheckBox("Use pnpm as package manager (faster, parallel downloads)")
        self.use_pnpm_check.toggled.connect(self._mark_changed)
        pnpm_layout.addWidget(self.use_pnpm_check)

        self.pnpm_path_label = QLabel("Detecting...")
        self.pnpm_path_label.setWordWrap(True)
        self.pnpm_path_label.setStyleSheet("color: gray; font-size: 11px;")
        pnpm_layout.addWidget(self.pnpm_path_label)

        pnpm_btn_row = QHBoxLayout()
        pnpm_path_btn = QPushButton("Path")
        pnpm_path_btn.clicked.connect(self._browse_pnpm_path)
        pnpm_btn_row.addWidget(pnpm_path_btn)
        pnpm_auto_btn = QPushButton("Auto")
        pnpm_auto_btn.clicked.connect(self._reset_pnpm_path)
        pnpm_btn_row.addWidget(pnpm_auto_btn)
        pnpm_update_btn = QPushButton("Check && Update")
        pnpm_update_btn.clicked.connect(self._update_pnpm_engine)
        pnpm_btn_row.addWidget(pnpm_update_btn)
        pnpm_install_btn = QPushButton("Install pnpm")
        pnpm_install_btn.clicked.connect(self._install_pnpm_manually)
        pnpm_btn_row.addWidget(pnpm_install_btn)
        pnpm_btn_row.addStretch()
        pnpm_layout.addLayout(pnpm_btn_row)

        self.pnpm_version_label = QLabel("Testing pnpm...")
        self.pnpm_version_label.setWordWrap(True)
        self.pnpm_version_label.setStyleSheet("color: gray; font-size: 11px; font-style: italic;")
        pnpm_layout.addWidget(self.pnpm_version_label)
        layout.addWidget(pnpm_group)

        if os.name == "nt":
            winget_group = QGroupBox("WinGet Backend")
            winget_layout = QVBoxLayout(winget_group)

            self.winget_path_label = QLabel("Detecting...")
            self.winget_path_label.setWordWrap(True)
            self.winget_path_label.setStyleSheet("color: gray; font-size: 11px;")
            winget_layout.addWidget(self.winget_path_label)

            winget_btn_row = QHBoxLayout()
            winget_path_btn = QPushButton("Path")
            winget_path_btn.clicked.connect(self._browse_winget_path)
            winget_btn_row.addWidget(winget_path_btn)
            winget_auto_btn = QPushButton("Auto")
            winget_auto_btn.clicked.connect(self._reset_winget_path)
            winget_btn_row.addWidget(winget_auto_btn)
            winget_update_btn = QPushButton("Diagnose")
            winget_update_btn.clicked.connect(self._refresh_winget_diagnostics)
            winget_btn_row.addWidget(winget_update_btn)
            self.winget_mode_combo = QComboBox()
            self.winget_mode_combo.addItem("silent", "silent")
            self.winget_mode_combo.addItem("default", "default")
            self.winget_mode_combo.addItem("interactive", "interactive")
            self.winget_mode_combo.currentIndexChanged.connect(self._mark_changed)
            winget_btn_row.addWidget(self.winget_mode_combo)
            winget_btn_row.addStretch()
            winget_layout.addLayout(winget_btn_row)

            self.winget_diag_label = QLabel("Click button to run WinGet diagnostics...")
            self.winget_diag_label.setWordWrap(True)
            self.winget_diag_label.setStyleSheet("color: gray; font-size: 11px; font-style: italic;")
            winget_layout.addWidget(self.winget_diag_label)

            layout.addWidget(winget_group)

        cache_group = QGroupBox("PyPI Search Cache")
        cache_layout = QVBoxLayout(cache_group)
        cache_hint = QLabel("Python package search uses this local cache only.")
        cache_hint.setWordWrap(True)
        cache_layout.addWidget(cache_hint)

        self.pypi_cache_status_label = QLabel("Loading cache status...")
        self.pypi_cache_status_label.setWordWrap(True)
        self.pypi_cache_status_label.setStyleSheet("color: gray;")
        cache_layout.addWidget(self.pypi_cache_status_label)

        cache_btn_row = QHBoxLayout()
        self.pypi_cache_refresh_btn = QPushButton("Update Cache")
        self.pypi_cache_refresh_btn.clicked.connect(self._on_refresh_pypi_cache_clicked)
        cache_btn_row.addWidget(self.pypi_cache_refresh_btn)
        self.pypi_cache_open_btn = QPushButton("Open Cache Folder")
        self.pypi_cache_open_btn.clicked.connect(self._open_pypi_cache_folder)
        cache_btn_row.addWidget(self.pypi_cache_open_btn)
        cache_btn_row.addStretch()
        cache_layout.addLayout(cache_btn_row)

        self.pypi_cache_auto_refresh_check = QCheckBox("Auto refresh in background on startup")
        self.pypi_cache_auto_refresh_check.toggled.connect(lambda _checked=False: self._on_pypi_cache_settings_changed())
        cache_layout.addWidget(self.pypi_cache_auto_refresh_check)

        self.pypi_cache_log = QPlainTextEdit()
        self.pypi_cache_log.setReadOnly(True)
        self.pypi_cache_log.setPlaceholderText("Cache update progress will appear here.")
        cache_layout.addWidget(self.pypi_cache_log, 1)
        layout.addWidget(cache_group, 1)
        return scroll

    def _create_mode_cards(self, modes):
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        group = QButtonGroup(container)
        group.setExclusive(True)
        buttons = {}

        for mode, title in modes:
            btn = QPushButton(title)
            btn.setObjectName("SourceModeCard")
            btn.setProperty("mode", mode)
            btn.setCheckable(True)
            btn.clicked.connect(self._on_source_mode_changed)
            group.addButton(btn)
            buttons[mode] = btn
            row.addWidget(btn)

        return container, group, buttons

    def _build_preset_row(self, profiles, source_kind: str):
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(QLabel("Quick fill:"))
        for name, url in profiles:
            btn = QPushButton(name)
            btn.setObjectName("SourcePresetBtn")
            btn.clicked.connect(lambda _checked=False, k=source_kind, u=url: self._on_quick_fill(k, u))
            row.addWidget(btn)
        row.addStretch()
        return row_widget

    def _on_accept(self):
        self._save_source_settings()
        self._save_proxy_settings()
        self._save_pypi_cache_settings()
        self._save_winget_settings()
        self._save_terminal_settings()
        if self._changed:
            self.settings_changed.emit()
            self._changed = False
        self.accept()

    def done(self, r):
        if hasattr(self, "_detect_thread") and self._detect_thread and self._detect_thread.isRunning():
            try:
                self._detect_thread.detected.disconnect()
            except Exception:
                pass
            self._detect_thread.quit()
            self._detect_thread.wait()
        super().done(r)

    # ---------- Specialized Helpers ----------

    def _show_selectable_message(self, title, msg, icon=QMessageBox.Information):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(msg)
        box.setIcon(icon)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.exec()

    def _build_proxy_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(8)

        hint = QLabel("Proxy applies to cache refresh, internal requests, and optional pip/npm commands.")
        hint.setObjectName("SettingsHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        proxy_group = QGroupBox("Proxy Connection")
        proxy_layout = QVBoxLayout(proxy_group)

        self.proxy_enabled_check = QCheckBox("Enable Proxy")
        self.proxy_same_check = QCheckBox("Same for HTTP and HTTPS")
        self.proxy_same_check.setChecked(True)

        self.proxy_http_edit = QLineEdit()
        self.proxy_http_edit.setPlaceholderText("e.g. http://127.0.0.1:3128")

        self.proxy_https_edit = QLineEdit()
        self.proxy_https_edit.setPlaceholderText("e.g. http://127.0.0.1:3128")

        enabled_row = QHBoxLayout()
        enabled_row.addWidget(self.proxy_enabled_check)
        enabled_row.addSpacing(20)
        enabled_row.addWidget(self.proxy_same_check)
        enabled_row.addStretch()
        proxy_layout.addLayout(enabled_row)

        http_row = QHBoxLayout()
        http_row.addWidget(QLabel("HTTP:"))
        http_row.addWidget(self.proxy_http_edit)
        proxy_layout.addLayout(http_row)

        https_row = QHBoxLayout()
        https_row.addWidget(QLabel("HTTPS:"))
        https_row.addWidget(self.proxy_https_edit)
        proxy_layout.addLayout(https_row)

        self.proxy_enabled_check.toggled.connect(self._on_proxy_fields_changed)
        self.proxy_same_check.toggled.connect(self._on_proxy_fields_changed)
        self.proxy_http_edit.textChanged.connect(self._on_proxy_fields_changed)
        self.proxy_https_edit.textChanged.connect(self._on_proxy_fields_changed)

        layout.addWidget(proxy_group)

        target_group = QGroupBox("Apply Proxy To")
        target_layout = QVBoxLayout(target_group)

        self.proxy_target_pypi = QCheckBox("PyPI cache update requests (pypi.org / files.pythonhosted.org)")
        self.proxy_target_pypi.toggled.connect(self._on_proxy_fields_changed)
        target_layout.addWidget(self.proxy_target_pypi)

        self.proxy_target_npm = QCheckBox("NPM domains (registry.npmjs.org)")
        self.proxy_target_npm.toggled.connect(self._on_proxy_fields_changed)
        target_layout.addWidget(self.proxy_target_npm)

        self.proxy_target_pip_cmd = QCheckBox("pip / uv commands (install, update, etc.)")
        self.proxy_target_pip_cmd.toggled.connect(self._on_proxy_fields_changed)
        target_layout.addWidget(self.proxy_target_pip_cmd)

        self.proxy_target_github = QCheckBox("GitHub API (uv update check)")
        self.proxy_target_github.toggled.connect(self._on_proxy_fields_changed)
        target_layout.addWidget(self.proxy_target_github)

        self.proxy_target_winget = QCheckBox("winget commands (runtime checks, app scans, installs, updates)")
        self.proxy_target_winget.toggled.connect(self._on_proxy_fields_changed)
        target_layout.addWidget(self.proxy_target_winget)

        layout.addWidget(target_group)

        test_group = QGroupBox("Connectivity Test")
        test_layout = QVBoxLayout(test_group)
        test_hint = QLabel("Compare direct vs proxy latency. Expand details only when needed.")
        test_hint.setWordWrap(True)
        test_layout.addWidget(test_hint)

        test_btn_row = QHBoxLayout()
        self.proxy_test_btn = QPushButton("Test Direct vs Proxy")
        self.proxy_test_btn.clicked.connect(self._on_test_proxy_connections_clicked)
        test_btn_row.addWidget(self.proxy_test_btn)
        self.proxy_test_toggle_btn = QPushButton("Show Details")
        self.proxy_test_toggle_btn.clicked.connect(self._toggle_proxy_test_output)
        test_btn_row.addWidget(self.proxy_test_toggle_btn)
        test_btn_row.addStretch()
        test_layout.addLayout(test_btn_row)

        self.proxy_test_output = QTextEdit()
        self.proxy_test_output.setReadOnly(True)
        self.proxy_test_output.setPlaceholderText("Click the button to test connectivity.")
        self.proxy_test_output.setVisible(False)
        test_layout.addWidget(self.proxy_test_output, 1)

        layout.addWidget(test_group, 1) # Give stretch factor of 1 to the test group
        return scroll

    # ---------- Terminal tab ----------

    def _build_terminal_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(8)

        hint = QLabel(
            "Configure the integrated terminal shell and console display mode.\n"
            "Changes take effect after restarting OmniPack."
        )
        hint.setObjectName("SettingsHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # ── Console mode ────────────────────────────────────────────
        mode_group = QGroupBox("Console Mode")
        mode_layout = QVBoxLayout(mode_group)

        self.console_mode_combo = QComboBox()
        self.console_mode_combo.addItem("Simulated Console (log viewer)", "simulated")
        self.console_mode_combo.addItem("Real Terminal (PTY interactive)", "real_terminal")
        self.console_mode_combo.currentIndexChanged.connect(self._mark_changed)
        mode_layout.addWidget(self.console_mode_combo)

        mode_hint = QLabel(
            "Simulated: read-only log output (current default).\n"
            "Real Terminal: full interactive shell with keyboard input, "
            "ANSI colours, tab-completion, etc."
        )
        mode_hint.setWordWrap(True)
        mode_hint.setStyleSheet("color: gray; font-size: 11px;")
        mode_layout.addWidget(mode_hint)
        layout.addWidget(mode_group)

        # ── Shell selection ──────────────────────────────────────────
        shell_group = QGroupBox("Shell Program")
        shell_layout = QVBoxLayout(shell_group)

        shell_row = QHBoxLayout()
        shell_row.addWidget(QLabel("Shell:"))
        self.terminal_shell_combo = QComboBox()
        import os as _os
        if _os.name == "nt":
            self.terminal_shell_combo.addItem("cmd.exe", "cmd")
            self.terminal_shell_combo.addItem("powershell.exe", "powershell")
            self.terminal_shell_combo.addItem("pwsh.exe (PowerShell 7)", "pwsh")
        else:
            self.terminal_shell_combo.addItem("Auto ($SHELL, fallback /bin/sh)", "auto")
            self.terminal_shell_combo.addItem("pwsh (PowerShell 7)", "pwsh")
        self.terminal_shell_combo.addItem("Custom…", "custom")
        self.terminal_shell_combo.currentIndexChanged.connect(self._on_terminal_shell_changed)
        shell_row.addWidget(self.terminal_shell_combo, 1)
        shell_layout.addLayout(shell_row)

        custom_row = QHBoxLayout()
        custom_row.addWidget(QLabel("Custom path:"))
        self.terminal_custom_path = QLineEdit()
        self.terminal_custom_path.setPlaceholderText("e.g. C:\\Program Files\\Git\\bin\\bash.exe")
        self.terminal_custom_path.textChanged.connect(self._mark_changed)
        custom_row.addWidget(self.terminal_custom_path, 1)
        shell_layout.addLayout(custom_row)

        layout.addWidget(shell_group)
        layout.addStretch()
        return scroll

    def _on_terminal_shell_changed(self, _index):
        is_custom = self.terminal_shell_combo.currentData() == "custom"
        self.terminal_custom_path.setEnabled(is_custom)
        self._changed = True

    def _load_terminal_settings(self):
        settings = getattr(self.config_mgr.config, "terminal_settings", {}) or {}
        shell = str(settings.get("shell", "")).strip()
        custom_path = str(settings.get("custom_path", "")).strip()
        mode = getattr(self.config_mgr.config, "console_mode", "real_terminal")

        # Console mode
        self.console_mode_combo.blockSignals(True)
        idx = self.console_mode_combo.findData(mode)
        self.console_mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.console_mode_combo.blockSignals(False)

        # Shell
        self.terminal_shell_combo.blockSignals(True)
        idx = self.terminal_shell_combo.findData(shell)
        if idx < 0:
            shell = str(self.terminal_shell_combo.itemData(0))
            idx = 0
        self.terminal_shell_combo.setCurrentIndex(idx)
        self.terminal_shell_combo.blockSignals(False)

        self.terminal_custom_path.setText(custom_path)
        self.terminal_custom_path.setEnabled(shell == "custom")

    def _save_terminal_settings(self):
        # Terminal settings dict
        existing_ts = getattr(self.config_mgr.config, "terminal_settings", {}) or {}
        new_ts = {
            "shell": str(self.terminal_shell_combo.currentData() or self.terminal_shell_combo.itemData(0)),
            "custom_path": self.terminal_custom_path.text().strip(),
        }
        # Console mode
        existing_mode = getattr(self.config_mgr.config, "console_mode", "real_terminal")
        new_mode = str(self.console_mode_combo.currentData() or "real_terminal")

        if existing_ts != new_ts or existing_mode != new_mode:
            self.config_mgr.config.terminal_settings = new_ts
            self.config_mgr.config.console_mode = new_mode
            self.config_mgr.save_config()
            self._changed = True

    def _load_source_settings(self):
        pip_settings = getattr(self.config_mgr.config, "pip_settings", {}) or {}
        npm_settings = getattr(self.config_mgr.config, "npm_settings", {}) or {}

        self._uv_custom_path = str(pip_settings.get("uv_path", "")).strip()
        self._refresh_uv_path_label()
        self._check_uv_version()

        self._pnpm_custom_path = str(npm_settings.get("pnpm_path", "")).strip()
        self.use_pnpm_check.setChecked(bool(npm_settings.get("use_pnpm", False)))
        self._refresh_pnpm_path_label()
        self._check_pnpm_version()

        self._pip_custom_url = str(pip_settings.get("index_url", "")).strip()
        self._npm_custom_url = str(npm_settings.get("registry_url", "")).strip()
        
        # Initialize system URLs as "(detecting...)" placeholders to avoid blocking UI dialog startup
        self._pip_system_url = "(detecting...)"
        self._npm_system_url = "(detecting...)"
        self._winget_system_url = ""

        self._set_mode_value(self.pip_source_mode_buttons, str(pip_settings.get("source_mode", "system")))
        self._set_mode_value(self.npm_source_mode_buttons, str(npm_settings.get("source_mode", "system")))
        self._apply_source_ui()

        if os.name == "nt":
            winget_settings = getattr(self.config_mgr.config, "winget_settings", {}) or {}
            saved_winget_url = str(winget_settings.get("source_url", "")).strip()
            
            self.winget_source_url.blockSignals(True)
            if saved_winget_url:
                self.winget_source_url.setText(saved_winget_url)
            else:
                self.winget_source_url.setText("")
            self.winget_source_url.setPlaceholderText("Current Source: (detecting...)")
            self.winget_source_url.blockSignals(False)

        # Launch background thread to query external registry settings asynchronously
        self._detect_thread = SystemUrlDetectThread(self)
        self._detect_thread.detected.connect(self._on_system_urls_detected)
        self._detect_thread.start()

    def _on_system_urls_detected(self, pip_url: str, npm_url: str, winget_url: str):
        self._pip_system_url = pip_url
        self._npm_system_url = npm_url
        self._winget_system_url = winget_url

        if os.name == "nt" and hasattr(self, "winget_source_url"):
            self.winget_source_url.blockSignals(True)
            if self._winget_system_url:
                self.winget_source_url.setPlaceholderText(f"Current Source: {self._winget_system_url}")
            else:
                self.winget_source_url.setPlaceholderText("Current Source: (Not detected)")
            self.winget_source_url.blockSignals(False)

        self._apply_source_ui()

    def _load_proxy_settings(self):
        settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})
        targets = settings.get("targets", {})

        self.proxy_enabled_check.blockSignals(True)
        self.proxy_same_check.blockSignals(True)
        self.proxy_http_edit.blockSignals(True)
        self.proxy_https_edit.blockSignals(True)
        self.proxy_target_pypi.blockSignals(True)
        self.proxy_target_npm.blockSignals(True)
        self.proxy_target_pip_cmd.blockSignals(True)
        self.proxy_target_github.blockSignals(True)
        self.proxy_target_winget.blockSignals(True)

        self.proxy_enabled_check.setChecked(bool(settings.get("enabled", False)))
        
        http_val = str(settings.get("http_proxy", ""))
        https_val = str(settings.get("https_proxy", ""))
        is_same = (http_val == https_val)
        self.proxy_same_check.setChecked(is_same)

        self.proxy_http_edit.setText(http_val)
        self.proxy_https_edit.setText(https_val)
        self.proxy_target_pypi.setChecked(bool(targets.get("pypi", False)))
        self.proxy_target_npm.setChecked(bool(targets.get("npm", False)))
        self.proxy_target_pip_cmd.setChecked(bool(targets.get("pip", False)))
        self.proxy_target_github.setChecked(bool(targets.get("github", False)))
        self.proxy_target_winget.setChecked(bool(targets.get("winget", False)))

        self.proxy_enabled_check.blockSignals(False)
        self.proxy_same_check.blockSignals(False)
        self.proxy_http_edit.blockSignals(False)
        self.proxy_https_edit.blockSignals(False)
        self.proxy_target_pypi.blockSignals(False)
        self.proxy_target_npm.blockSignals(False)
        self.proxy_target_pip_cmd.blockSignals(False)
        self.proxy_target_github.blockSignals(False)
        self.proxy_target_winget.blockSignals(False)

        self._apply_proxy_ui()

    def _load_pypi_cache_settings(self):
        settings = getattr(self.config_mgr.config, "pypi_cache_settings", {}) or {}
        self.pypi_cache_auto_refresh_check.blockSignals(True)
        self.pypi_cache_auto_refresh_check.setChecked(bool(settings.get("auto_refresh_on_start", True)))
        self.pypi_cache_auto_refresh_check.blockSignals(False)
        self.pypi_cache_log.clear()
        self._pypi_cache_log_cursor = 0
        self._sync_pypi_refresh_ui()
        if not self._pypi_progress_timer.isActive():
            self._pypi_progress_timer.start()

    def _load_winget_settings(self):
        if os.name != "nt":
            return
        settings = getattr(self.config_mgr.config, "winget_settings", {}) or {}

        self.winget_mode_combo.blockSignals(True)

        self._winget_custom_path = str(settings.get("winget_path", "") or "").strip()

        mode_value = str(settings.get("install_mode", "silent") or "silent").strip().lower()
        mode_index = self.winget_mode_combo.findData(mode_value)
        self.winget_mode_combo.setCurrentIndex(mode_index if mode_index >= 0 else 0)

        self.winget_mode_combo.blockSignals(False)

        self._refresh_winget_diagnostics()

    def _save_source_settings(self):
        pip_mode = self._get_selected_mode(self.pip_source_mode_group)
        npm_mode = self._get_selected_mode(self.npm_source_mode_group)

        pip_settings = getattr(self.config_mgr.config, "pip_settings", {}) or {}
        npm_settings = getattr(self.config_mgr.config, "npm_settings", {}) or {}

        new_pip = dict(pip_settings)
        new_pip["source_mode"] = pip_mode
        new_pip["index_url"] = self._pip_custom_url
        new_pip["uv_path"] = self._uv_custom_path

        new_npm = dict(npm_settings)
        new_npm["source_mode"] = npm_mode
        new_npm["registry_url"] = self._npm_custom_url
        new_npm["use_pnpm"] = self.use_pnpm_check.isChecked()
        new_npm["pnpm_path"] = self._pnpm_custom_path

        changed_local = False
        if new_pip != pip_settings or new_npm != npm_settings:
            self.config_mgr.config.pip_settings = new_pip
            self.config_mgr.config.npm_settings = new_npm
            changed_local = True

        if os.name == "nt":
            winget_settings = getattr(self.config_mgr.config, "winget_settings", {}) or {}
            new_winget = dict(winget_settings)
            input_url = self.winget_source_url.text().strip()
            new_winget["source_url"] = input_url
            
            old_url = winget_settings.get("source_url", "")
            if new_winget != winget_settings:
                self.config_mgr.config.winget_settings = new_winget
                changed_local = True
                
            if input_url != old_url:
                target_url = input_url if input_url else "https://cdn.winget.microsoft.com/cache"
                self._start_winget_worker(
                    "source-update-url",
                    name="winget",
                    arg=target_url,
                    source_type="Microsoft.PreIndexed.Package"
                )

        if changed_local:
            self.config_mgr.save_config()
            self._changed = True

    def _save_proxy_settings(self):
        existing = getattr(self.config_mgr.config, "proxy_settings", {}) or {}
        http_proxy = self.proxy_http_edit.text().strip()
        https_proxy = self.proxy_https_edit.text().strip()
        if self.proxy_same_check.isChecked():
            https_proxy = http_proxy

        new_settings = normalize_proxy_settings({
            "enabled": self.proxy_enabled_check.isChecked(),
            "http_proxy": http_proxy,
            "https_proxy": https_proxy,
            "targets": {
                "pypi": self.proxy_target_pypi.isChecked(),
                "npm": self.proxy_target_npm.isChecked(),
                "pip": self.proxy_target_pip_cmd.isChecked(),
                "github": self.proxy_target_github.isChecked(),
                "winget": self.proxy_target_winget.isChecked(),
            },
        })
        normalized_existing = normalize_proxy_settings(existing)
        if normalized_existing != new_settings:
            old_winget_proxy = normalized_existing.get("enabled", False) and normalized_existing.get("targets", {}).get("winget", False)
            new_winget_proxy = new_settings.get("enabled", False) and new_settings.get("targets", {}).get("winget", False)
            if old_winget_proxy != new_winget_proxy:
                task = "enable-proxy" if new_winget_proxy else "disable-proxy"
                self._start_winget_worker(task)

            self.config_mgr.config.proxy_settings = new_settings
            self.config_mgr.save_config()
            self._changed = True

    def _save_pypi_cache_settings(self):
        existing = getattr(self.config_mgr.config, "pypi_cache_settings", {}) or {}
        new_settings = {
            "auto_refresh_on_start": bool(self.pypi_cache_auto_refresh_check.isChecked()),
            "stale_after_hours": int(existing.get("stale_after_hours", 24) or 24),
        }
        if existing != new_settings:
            self.config_mgr.config.pypi_cache_settings = new_settings
            self.config_mgr.save_config()
            self._changed = True

    def _save_winget_settings(self):
        if os.name != "nt":
            return
        existing = getattr(self.config_mgr.config, "winget_settings", {}) or {}
        new_settings = {
            "install_mode": str(self.winget_mode_combo.currentData() or "silent").strip().lower(),
            "winget_path": self._winget_custom_path,
        }
        if existing != new_settings:
            self.config_mgr.config.winget_settings = new_settings
            self.config_mgr.save_config()
            self._changed = True

    def _mark_changed(self, _value=None):
        self._changed = True

    def _start_winget_worker(self, task_name: str, **kwargs):
        if os.name != "nt":
            return
        proxy_settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})
        if "winget_path" not in kwargs:
            kwargs["winget_path"] = getattr(self, "_winget_custom_path", "")
        
        cmd_info = ""
        if task_name == "enable-proxy":
            cmd_info = "winget settings --enable ProxyCommandLineOptions"
        elif task_name == "disable-proxy":
            cmd_info = "winget settings --disable ProxyCommandLineOptions"
        elif task_name == "source-update-url":
            cmd_info = "winget source update/reset ..."

        if cmd_info:
            p = self.parent()
            while p:
                if hasattr(p, "_log"):
                    p._log(f"Executing: {cmd_info}", "system")
                    break
                p = p.parent()

        worker = WingetTaskWorker(task_name, proxy_settings, **kwargs)
        worker.finished_task.connect(self._on_winget_worker_finished)
        worker.finished.connect(lambda w=worker: self._winget_workers.discard(w))
        worker.finished.connect(worker.deleteLater)
        self._winget_workers.add(worker)
        worker.start()

    def _refresh_winget_path_label(self):
        from core.winget_helpers import find_winget_executable
        resolved = find_winget_executable() or "not found"
        if self._winget_custom_path:
            if os.path.exists(self._winget_custom_path):
                self.winget_path_label.setText(f"Custom: {self._winget_custom_path}")
            else:
                self.winget_path_label.setText(f"Custom (Invalid): {self._winget_custom_path}\n(Fallback to: {resolved})")
        else:
            self.winget_path_label.setText(f"Auto-detected: {resolved}")

    def _refresh_winget_diagnostics(self):
        if os.name != "nt":
            return
        self._refresh_winget_path_label()
        self.winget_diag_label.setText("Checking WinGet status...")
        self._start_winget_worker("diagnostics", winget_path=self._winget_custom_path)

    def _browse_winget_path(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select winget Executable",
            "",
            "Executable (*.exe);;All Files (*)" if os.name == "nt" else "Executable (*);;All Files(*)",
        )
        if path:
            self._winget_custom_path = path
            self._refresh_winget_path_label()
            self._refresh_winget_diagnostics()
            self._changed = True

    def _reset_winget_path(self):
        self._winget_custom_path = ""
        self._refresh_winget_path_label()
        self._refresh_winget_diagnostics()
        self._changed = True

    def _log_to_parent(self, text: str, tag: str = "system"):
        p = self.parent()
        while p:
            if hasattr(p, "_log"):
                p._log(text, tag)
                break
            p = p.parent()

    def _on_winget_worker_finished(self, task_name: str, payload, error: str):
        if task_name == "diagnostics":
            if error:
                self.winget_diag_label.setText(f"Diagnostics failed: {error}")
                return
            available = bool((payload or {}).get("available"))
            if not available:
                self.winget_diag_label.setText("WinGet executable not found.")
                return
            msg = (
                f"Available: yes\n"
                f"Path: {(payload or {}).get('path', '')}\n"
                f"Version: {(payload or {}).get('version', '(unknown)')}\n"
                f"Sources: {(payload or {}).get('source_count', 0)}"
            )
            source_error = str((payload or {}).get("source_error", "")).strip()
            if source_error:
                msg += f"\nSource status: {source_error}"
            self.winget_diag_label.setText(msg)
            return
        elif task_name == "source-update-url":
            if error:
                self.winget_diag_label.setText(f"WinGet Source Update Failed: {error}\n(Please confirm if you have administrator privileges)")
                self._log_to_parent(f"WinGet source update failed: {error}", "error")
            else:
                self.winget_diag_label.setText("WinGet Source Updated Successfully.")
                self._log_to_parent("WinGet source updated successfully.", "success")
            return
        elif task_name == "enable-proxy":
            if error:
                self.winget_diag_label.setText(f"Enable WinGet ProxyCommandLineOptions Failed: {error}\n(Possibly requires administrator privileges)")
                self._log_to_parent(f"Failed to enable WinGet ProxyCommandLineOptions: {error}", "error")
            else:
                self.winget_diag_label.setText("WinGet ProxyCommandLineOptions Enabled Successfully.")
                self._log_to_parent("WinGet ProxyCommandLineOptions enabled successfully.", "success")
            return
        elif task_name == "disable-proxy":
            if error:
                self.winget_diag_label.setText(f"Disable WinGet ProxyCommandLineOptions Failed: {error}\n(Possibly requires administrator privileges)")
                self._log_to_parent(f"Failed to disable WinGet ProxyCommandLineOptions: {error}", "error")
            else:
                self.winget_diag_label.setText("WinGet ProxyCommandLineOptions Disabled Successfully.")
                self._log_to_parent("WinGet ProxyCommandLineOptions disabled successfully.", "success")
            return

    def _on_proxy_fields_changed(self, _value=None):
        if hasattr(self, "proxy_same_check") and self.proxy_same_check.isChecked():
            self.proxy_https_edit.blockSignals(True)
            self.proxy_https_edit.setText(self.proxy_http_edit.text())
            self.proxy_https_edit.blockSignals(False)
        self._changed = True
        self._apply_proxy_ui()

    def _apply_proxy_ui(self):
        enabled = self.proxy_enabled_check.isChecked()
        self.proxy_same_check.setEnabled(enabled)
        self.proxy_http_edit.setEnabled(enabled)
        self.proxy_https_edit.setEnabled(enabled and not self.proxy_same_check.isChecked())
        self.proxy_target_pypi.setEnabled(enabled)
        self.proxy_target_npm.setEnabled(enabled)
        self.proxy_target_pip_cmd.setEnabled(enabled)
        self.proxy_target_github.setEnabled(enabled)
        self.proxy_target_winget.setEnabled(enabled)

    def _on_pypi_cache_settings_changed(self):
        self._changed = True

    def _format_age(self, age_seconds):
        if age_seconds is None:
            return "unknown"
        if age_seconds < 60:
            return f"{age_seconds}s"
        if age_seconds < 3600:
            return f"{age_seconds // 60}m"
        return f"{age_seconds // 3600}h"

    def _refresh_pypi_cache_status_text(self, refresh_state=None):
        status = get_cache_status()
        package_count = int(status.get("package_count", 0))
        updated_at = str(status.get("updated_at", "")) or "unknown"
        source = str(status.get("source", "unknown"))
        stale_text = "yes" if bool(status.get("stale", True)) else "no"
        age_text = self._format_age(status.get("age_seconds"))
        state = refresh_state or get_refresh_state()
        is_running = bool(state.get("running", False))
        percent = state.get("percent")
        stage_text = str(state.get("stage", "") or "")
        message = str(state.get("message", "") or "")
        refresh_source = str(state.get("source_label", "") or "")
        if not refresh_source:
            refresh_source = self._resolve_pypi_refresh_source_from_ui().get("source_label", "")

        base_text = f"Packages: {package_count} | Updated: {updated_at} | Age: {age_text} | Stale: {stale_text} | Source: {source}"
        if refresh_source:
            base_text += f" | Refresh Source: {refresh_source}"
        if is_running:
            if percent is not None:
                state_text = f" | Refresh: {percent:.1f}% ({stage_text})"
            else:
                state_text = f" | Refresh: running ({stage_text})"
            self.pypi_cache_status_label.setStyleSheet("color: #FF9800;")
            self.pypi_cache_status_label.setText(base_text + state_text)
        elif stage_text == "error":
            self.pypi_cache_status_label.setStyleSheet("color: #E57373;")
            self.pypi_cache_status_label.setText(base_text + f" | Last refresh failed: {message}")
        elif stage_text == "cancelled":
            self.pypi_cache_status_label.setStyleSheet("color: #B0BEC5;")
            self.pypi_cache_status_label.setText(base_text + f" | Last refresh: {message}")
        else:
            self.pypi_cache_status_label.setStyleSheet("color: gray;")
            self.pypi_cache_status_label.setText(base_text)

    def _append_pypi_cache_log(self, message: str):
        self.pypi_cache_log.appendPlainText(message)

    def _sync_pypi_refresh_ui(self):
        state = get_refresh_state()
        logs = state.get("logs", [])
        if self._pypi_cache_log_cursor > len(logs):
            self._pypi_cache_log_cursor = 0
        for line in logs[self._pypi_cache_log_cursor :]:
            self._append_pypi_cache_log(line)
        self._pypi_cache_log_cursor = len(logs)

        if bool(state.get("running", False)):
            percent = state.get("percent")
            if percent is not None:
                self.pypi_cache_refresh_btn.setText(f"Cancel Update ({percent:.1f}%)")
            else:
                self.pypi_cache_refresh_btn.setText("Cancel Update")
            self.pypi_cache_refresh_btn.setEnabled(True)
        else:
            self.pypi_cache_refresh_btn.setText("Update Cache")
            self.pypi_cache_refresh_btn.setEnabled(True)

        self._refresh_pypi_cache_status_text(refresh_state=state)

    def _on_pypi_progress_tick(self):
        self._sync_pypi_refresh_ui()

    def _on_refresh_pypi_cache_clicked(self):
        state = get_refresh_state()
        if bool(state.get("running", False)):
            cancel_refresh_task()
            self._sync_pypi_refresh_ui()
            return
        proxy_settings = self._current_proxy_settings_from_ui()
        pip_settings = self._build_pip_settings_snapshot_for_cache()
        started = start_refresh_task(
            proxy_settings=proxy_settings,
            timeout=None,
            pip_settings=pip_settings,
            system_index_url=self._pip_system_url,
        )
        if started:
            self.pypi_cache_log.clear()
            self._pypi_cache_log_cursor = 0
        self._sync_pypi_refresh_ui()

    def _open_pypi_cache_folder(self):
        cache_dir = str(cache_file_path().parent)
        try:
            if os.name == "nt":
                os.startfile(cache_dir)
            elif os.name == "darwin":
                import subprocess
                subprocess.Popen(["open", cache_dir])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", cache_dir])
        except Exception as e:
            self._append_pypi_cache_log(f"Failed to open cache folder: {e}")

    def _current_proxy_settings_from_ui(self):
        return normalize_proxy_settings({
            "enabled": self.proxy_enabled_check.isChecked(),
            "http_proxy": self.proxy_http_edit.text().strip(),
            "https_proxy": self.proxy_https_edit.text().strip(),
            "targets": {
                "pypi": self.proxy_target_pypi.isChecked(),
                "npm": self.proxy_target_npm.isChecked(),
                "pip": self.proxy_target_pip_cmd.isChecked(),
                "github": self.proxy_target_github.isChecked(),
                "winget": self.proxy_target_winget.isChecked(),
            },
        })

    def _toggle_proxy_test_output(self):
        visible = not self.proxy_test_output.isVisible()
        self.proxy_test_output.setVisible(visible)
        self.proxy_test_toggle_btn.setText("Hide Details" if visible else "Show Details")

    def _build_pip_settings_snapshot_for_cache(self) -> dict:
        return {
            "source_mode": self._get_selected_mode(self.pip_source_mode_group),
            "index_url": self._pip_custom_url,
            "uv_path": self._uv_custom_path,
        }

    def _resolve_pypi_refresh_source_from_ui(self) -> dict:
        return resolve_refresh_source(
            pip_settings=self._build_pip_settings_snapshot_for_cache(),
            system_index_url=self._pip_system_url,
        )

    def _on_test_proxy_connections_clicked(self):
        from PySide6.QtCore import QThread, Signal
        import urllib.request
        import time

        service_specs = [
            ("pypi", "PyPI API", "https://pypi.org/pypi/pip/json"),
            ("pypi", "PyPI Simple", "https://pypi.org/simple/pip/"),
            ("npm", "NPM Registry", "https://registry.npmjs.org/-/ping"),
            ("github", "GitHub API", "https://api.github.com/rate_limit"),
            ("winget", "Winget CDN", "https://cdn.winget.microsoft.com/cache/source.msix"),
        ]
        ui_settings = self._current_proxy_settings_from_ui()
        proxy_map = {}
        if ui_settings.get("http_proxy"):
            proxy_map["http"] = ui_settings["http_proxy"]
        if ui_settings.get("https_proxy"):
            proxy_map["https"] = ui_settings["https_proxy"]

        class ProxyConnectivityWorker(QThread):
            result_ready = Signal(list, str)

            def __init__(self, specs, settings, proxies):
                super().__init__()
                self.specs = specs
                self.settings = settings
                self.proxies = proxies

            @staticmethod
            def _probe(url: str, headers: dict, mode: str, proxies: dict):
                import ssl
                try:
                    ctx = ssl._create_unverified_context()
                except Exception:
                    ctx = None
                    
                handler = urllib.request.ProxyHandler({}) if mode == "direct" else urllib.request.ProxyHandler(proxies)
                opener = urllib.request.build_opener(
                    handler,
                    urllib.request.HTTPSHandler(context=ctx) if ctx else urllib.request.HTTPSHandler()
                )
                req = urllib.request.Request(url, headers=headers)
                start = time.perf_counter()
                try:
                    with opener.open(req, timeout=8) as response:
                        response.read(1)
                        elapsed_ms = int((time.perf_counter() - start) * 1000)
                        return f"OK {elapsed_ms}ms (HTTP {response.getcode()})"
                except Exception as e:
                    elapsed_ms = int((time.perf_counter() - start) * 1000)
                    return f"FAIL {elapsed_ms}ms ({e})"

            def run(self):
                rows = []
                proxy_note = ""
                if not self.proxies:
                    proxy_note = "Proxy not configured (HTTP/HTTPS empty)."
                for target_key, name, url in self.specs:
                    headers = {"User-Agent": f"OmniPack/{__version__}"}
                    if "github.com" in url:
                        headers["Accept"] = "application/vnd.github+json"
                    policy = "ON" if self.settings.get("enabled") and self.settings.get("targets", {}).get(target_key, False) else "OFF"
                    direct = self._probe(url, headers, "direct", {})
                    proxy = "SKIP (proxy not configured)" if not self.proxies else self._probe(url, headers, "proxy", self.proxies)
                    rows.append((name, policy, direct, proxy))
                self.result_ready.emit(rows, proxy_note)

        self.proxy_test_btn.setEnabled(False)
        self.proxy_test_btn.setText("Testing...")
        if not self.proxy_test_output.isVisible():
            self.proxy_test_output.setVisible(True)
            self.proxy_test_toggle_btn.setText("Hide Details")
        self.proxy_test_output.setHtml("<i style='color: gray;'>Running connectivity tests...</i>")

        self._proxy_test_worker = ProxyConnectivityWorker(service_specs, ui_settings, proxy_map)

        def on_ready(rows, proxy_note):
            html = """
            <style>
                table { border-collapse: collapse; width: 100%; font-family: Consolas, monospace; font-size: 12px; }
                th { text-align: left; border-bottom: 2px solid #555; padding: 4px; color: #aaa; }
                td { padding: 4px; border-bottom: 1px solid #333; vertical-align: top; }
                .ok { color: #6BCB77; font-weight: bold; }
                .fail { color: #FF6B6B; font-weight: bold; }
                .policy-on { color: #4CC9F0; }
                .policy-off { color: #888; }
                .note { color: #E8A838; font-style: italic; margin-top: 8px; }
            </style>
            <table>
                <tr>
                    <th>Service</th>
                    <th>App Policy</th>
                    <th>Direct</th>
                    <th>Proxy</th>
                </tr>
            """
            for name, policy, direct, proxy in rows:
                p_class = "policy-on" if policy == "ON" else "policy-off"
                
                def fmt_res(res):
                    if res.startswith("OK"):
                        return f"<span class='ok'>{res}</span>"
                    if res.startswith("FAIL"):
                        return f"<span class='fail'>{res}</span>"
                    return res

                html += f"""
                <tr>
                    <td><b>{name}</b></td>
                    <td class='{p_class}'>{policy}</td>
                    <td>{fmt_res(direct)}</td>
                    <td>{fmt_res(proxy)}</td>
                </tr>
                """
            
            html += "</table>"
            if proxy_note:
                html += f"<div class='note'>{proxy_note}</div>"
            
            if not self.proxy_test_output.isVisible():
                self.proxy_test_output.setVisible(True)
                self.proxy_test_toggle_btn.setText("Hide Details")
            
            self.proxy_test_output.setHtml(html)
            self.proxy_test_btn.setEnabled(True)
            self.proxy_test_btn.setText("Test Direct vs Proxy")

        self._proxy_test_worker.result_ready.connect(on_ready)
        self._proxy_test_worker.finished.connect(self._proxy_test_worker.deleteLater)
        self._proxy_test_worker.start()

    def _on_source_mode_changed(self, _checked=False):
        self._apply_source_ui()
        self._refresh_pypi_cache_status_text()

    def _on_quick_fill(self, source_kind: str, url: str):
        if source_kind == "pip":
            self._pip_custom_url = url
            self._set_mode_value(self.pip_source_mode_buttons, "custom")
        elif source_kind == "npm":
            self._npm_custom_url = url
            self._set_mode_value(self.npm_source_mode_buttons, "custom")
        elif source_kind == "winget":
            self.winget_source_url.setText(url)
            self._mark_changed()
            return
        self._apply_source_ui()
        self._refresh_pypi_cache_status_text()

    def _on_pip_url_edited(self, text: str):
        if self._get_selected_mode(self.pip_source_mode_group) == "custom":
            self._pip_custom_url = text.strip()
            self._refresh_pypi_cache_status_text()

    def _on_npm_url_edited(self, text: str):
        if self._get_selected_mode(self.npm_source_mode_group) == "custom":
            self._npm_custom_url = text.strip()

    def _apply_source_ui(self):
        pip_mode = self._get_selected_mode(self.pip_source_mode_group)
        npm_mode = self._get_selected_mode(self.npm_source_mode_group)

        self._update_mode_card_texts("pip")
        self._update_mode_card_texts("npm")

        self._set_url_view(
            line_edit=self.pip_index_url,
            mode=pip_mode,
            system_url=self._pip_system_url,
            official_url=PYPI_OFFICIAL_INDEX,
            custom_url=self._pip_custom_url,
        )
        self._set_url_view(
            line_edit=self.npm_registry_url,
            mode=npm_mode,
            system_url=self._npm_system_url,
            official_url=NPM_OFFICIAL_REGISTRY,
            custom_url=self._npm_custom_url,
        )

    def _update_mode_card_texts(self, source_kind: str):
        if source_kind == "pip":
            buttons = self.pip_source_mode_buttons
            system_url = self._pip_system_url
            official_url = PYPI_OFFICIAL_INDEX
            custom_url = self._pip_custom_url
        else:
            buttons = self.npm_source_mode_buttons
            system_url = self._npm_system_url
            official_url = NPM_OFFICIAL_REGISTRY
            custom_url = self._npm_custom_url

        system_text = system_url if system_url else "(no system override detected)"
        custom_text = custom_url if custom_url else "(use URL field or quick fill)"

        if "system" in buttons:
            buttons["system"].setText(f"Follow System\n{system_text}")
        if "official" in buttons:
            buttons["official"].setText(f"Official\n{official_url}")
        if "custom" in buttons:
            buttons["custom"].setText(f"Custom\n{custom_text}")

    @staticmethod
    def _set_url_view(line_edit: QLineEdit, mode: str, system_url: str, official_url: str, custom_url: str):
        if mode == "custom":
            value = custom_url
            editable = True
        elif mode == "official":
            value = official_url
            editable = False
        else:
            value = system_url
            editable = False

        line_edit.blockSignals(True)
        line_edit.setText(value)
        line_edit.setReadOnly(not editable)
        from ui.utils import update_widget_style_property
        update_widget_style_property(line_edit, "readonly", not editable)
        line_edit.blockSignals(False)

    @staticmethod
    def _get_selected_mode(group: QButtonGroup) -> str:
        btn = group.checkedButton()
        return str(btn.property("mode")) if btn else "system"

    @staticmethod
    def _set_mode_value(buttons: dict, value: str):
        btn = buttons.get(value) or buttons.get("system")
        if btn:
            btn.setChecked(True)

    def _refresh_uv_path_label(self):
        from core.utils import get_uv_path
        resolved = get_uv_path(self.config_mgr)
        if self._uv_custom_path:
            self.uv_path_label.setText(f"Custom: {self._uv_custom_path}")
        else:
            self.uv_path_label.setText(f"Auto-detected: {resolved}")

    def _browse_uv_path(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select uv Executable",
            "",
            "Executable (*.exe);;All Files (*)" if os.name == "nt" else "Executable (*);;All Files(*)",
        )
        if path:
            self._uv_custom_path = path
            self._refresh_uv_path_label()
            self._check_uv_version()
            self._changed = True

    def _reset_uv_path(self):
        self._uv_custom_path = ""
        self._refresh_uv_path_label()
        self._check_uv_version()
        self._changed = True

    def _check_uv_version(self):
        # Prevent spamming network/disk IO while typing
        if hasattr(self, '_uv_version_timer'):
            self._uv_version_timer.stop()
        else:
            from PySide6.QtCore import QTimer
            self._uv_version_timer = QTimer(self)
            self._uv_version_timer.setSingleShot(True)
            self._uv_version_timer.timeout.connect(self._run_uv_version_check)
        
        self._uv_version_timer.start(500)

    def _run_uv_version_check(self):
        from core.utils import get_uv_path
        from core.network_proxy import urlopen as proxy_urlopen, normalize_proxy_settings

        old_uv_path = str(self.config_mgr.config.pip_settings.get("uv_path", ""))
        self.config_mgr.config.pip_settings["uv_path"] = self._uv_custom_path
        uv_path = get_uv_path(self.config_mgr)
        self.config_mgr.config.pip_settings["uv_path"] = old_uv_path
        proxy_settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})

        from PySide6.QtCore import QThread, Signal
        import subprocess, json

        class UvVersionCheckWorker(QThread):
            version_ready = Signal(str, str) # local, remote
            
            def __init__(self, executable, proxy_settings):
                super().__init__()
                self.executable = executable
                self.proxy_settings = proxy_settings
                
            def run(self):
                local_ver = "Unknown"
                remote_ver = "Unknown"
                
                # Check local
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                try:
                    res = subprocess.run([self.executable, "--version"], capture_output=True, text=True, creationflags=flags)
                    if res.returncode == 0:
                        local_ver = res.stdout.strip()
                except Exception:
                    pass
                
                # Check remote (only if local actually executed successfully, otherwise it's not a valid uv path)
                if local_ver != "Unknown":
                    try:
                        with proxy_urlopen(
                            "https://api.github.com/repos/astral-sh/uv/releases/latest",
                            timeout=3,
                            headers={'User-Agent': f'OmniPack/{__version__}'},
                            proxy_settings=self.proxy_settings,
                        ) as response:
                            data = json.loads(response.read().decode())
                            remote_ver = data.get("tag_name", "").lstrip("v")
                    except Exception:
                        remote_ver = "Network error"
                        
                self.version_ready.emit(local_ver, remote_ver)

        self.uv_version_label.setText(f"Targeting: {uv_path} (checking version...)")
        self.uv_version_label.setStyleSheet("color: gray; font-style: italic;")
        
        self._uv_version_worker = UvVersionCheckWorker(uv_path, proxy_settings)
        
        def on_version_ready(local_ver, remote_ver):
            if local_ver == "Unknown":
                self.uv_version_label.setText(f"<b>Targeting:</b> {uv_path}<br/>(Invalid or not found)")
                self.uv_version_label.setStyleSheet("color: #E91E63; font-weight: bold;")
                return
                
            msg = f"<b>Targeting:</b> {uv_path}<br/><b>Local:</b> {local_ver}"
            
            # Extract just the version number (e.g., '0.11.0') from 'uv 0.11.0 (hash ...)'
            import re
            m = re.search(r"uv\s+([0-9.]+)", local_ver)
            local_pure = m.group(1) if m else local_ver.replace("uv ", "").split()[0]
            
            if remote_ver not in ("Unknown", "Network error"):
                if local_pure != remote_ver:
                    msg += f"<br/><span style='color: #FF9800;'><b>Update Available:</b> {remote_ver}</span>"
                    self.uv_version_label.setStyleSheet("color: #FF9800;") 
                else:
                    msg += " <span style='color: #4CAF50;'>(Up to date)</span>"
                    self.uv_version_label.setStyleSheet("color: #4CAF50;") 
            else:
                 msg += f"<br/><i>(Remote check failed: {remote_ver})</i>"
                 self.uv_version_label.setStyleSheet("color: gray;")
                 
            self.uv_version_label.setText(msg)
            
        self._uv_version_worker.version_ready.connect(on_version_ready)
        self._uv_version_worker.start()

    def _update_uv_engine(self):
        from core.utils import get_uv_path
        from core.network_proxy import merge_env_for_command, normalize_proxy_settings, urlopen as proxy_urlopen

        uv_path = get_uv_path(self.config_mgr)
        proxy_settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})

        # Disable button to prevent multiple clicks and show loading state
        update_btn = self.sender()
        if isinstance(update_btn, QPushButton):
            update_btn.setEnabled(False)
            update_btn.setText("Updating... Please wait")

        # Define local worker class to avoid polluting global scope
        from PySide6.QtCore import QThread, Signal
        import subprocess

        class UvUpdateWorker(QThread):
            result_ready = Signal(bool, str, str)  # success, title, message

            def __init__(self, uv_path, proxy_settings):
                super().__init__()
                self.uv_path = uv_path
                self.proxy_settings = proxy_settings

            def run(self):
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                try:
                    cmd = [self.uv_path, "self", "update"]
                    res = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        creationflags=flags,
                        env=merge_env_for_command(cmd, proxy_settings=self.proxy_settings),
                    )
                    if res.returncode == 0:
                        out = res.stdout.strip() or res.stderr.strip()
                        self.result_ready.emit(True, "Success", f"Update successful:\n{out}")
                        return

                    combined = (res.stderr or "") + (res.stdout or "")
                    if "Self-update is only available" in combined:
                        self._download_latest_from_github()
                        return

                    out = res.stderr.strip() or res.stdout.strip()
                    self.result_ready.emit(False, "Failed", f"Update failed (code {res.returncode}):\n{out}")
                except FileNotFoundError:
                    self.result_ready.emit(False, "Not Found", f"Could not execute '{self.uv_path}'. Ensure uv is correctly configured.")
                except Exception as e:
                    self.result_ready.emit(False, "Error", f"Error executing update:\n{e}")

            def _download_latest_from_github(self):
                import json
                import sys
                import platform
                import zipfile
                import tarfile
                import io
                import tempfile

                # 1. Get latest release info from GitHub API
                try:
                    with proxy_urlopen(
                        "https://api.github.com/repos/astral-sh/uv/releases/latest",
                        timeout=10,
                        headers={
                            "User-Agent": f"OmniPack/{__version__}",
                            "Accept": "application/vnd.github+json",
                        },
                        proxy_settings=self.proxy_settings,
                    ) as response:
                        data = json.loads(response.read().decode())
                        tag = str(data.get("tag_name", "")).strip()
                        if not tag:
                            self.result_ready.emit(False, "Error", "Could not determine latest uv version from GitHub.")
                            return
                except Exception as e:
                    self.result_ready.emit(False, "Download Failed", f"Could not fetch latest release info:\n{e}")
                    return

                # 2. Determine platform asset suffix
                machine = platform.machine().lower()
                if os.name == "nt":
                    if machine in ("amd64", "x86_64"):
                        asset_suffix = "x86_64-pc-windows-msvc.zip"
                    elif machine in ("i386", "i686"):
                        asset_suffix = "i686-pc-windows-msvc.zip"
                    elif machine in ("arm64", "aarch64"):
                        asset_suffix = "aarch64-pc-windows-msvc.zip"
                    else:
                        self.result_ready.emit(False, "Unsupported", f"Unsupported Windows architecture: {machine}")
                        return
                elif sys.platform == "darwin":
                    asset_suffix = "aarch64-apple-darwin.tar.gz" if machine in ("arm64", "aarch64") else "x86_64-apple-darwin.tar.gz"
                else:
                    if machine in ("aarch64", "arm64"):
                        asset_suffix = "aarch64-unknown-linux-gnu.tar.gz"
                    elif machine in ("amd64", "x86_64"):
                        asset_suffix = "x86_64-unknown-linux-gnu.tar.gz"
                    elif machine in ("i386", "i686"):
                        asset_suffix = "i686-unknown-linux-gnu.tar.gz"
                    else:
                        self.result_ready.emit(False, "Unsupported", f"Unsupported Linux architecture: {machine}")
                        return

                # 3. Find the download URL from release assets
                download_url = ""
                sha256_url = ""
                for asset in data.get("assets", []):
                    name = str(asset.get("name", ""))
                    if name in (asset_suffix, f"uv-{asset_suffix}"):
                        download_url = str(asset.get("browser_download_url", ""))
                    elif name in (asset_suffix + ".sha256", f"uv-{asset_suffix}.sha256"):
                        sha256_url = str(asset.get("browser_download_url", ""))
                if not download_url:
                    self.result_ready.emit(False, "Not Found", f"No matching asset found for: {asset_suffix}")
                    return

                # 4. Download the archive and hash
                try:
                    with proxy_urlopen(
                        download_url,
                        timeout=300,
                        headers={"User-Agent": f"OmniPack/{__version__}"},
                        proxy_settings=self.proxy_settings,
                        force_proxy=True,
                    ) as response:
                        archive_data = response.read()

                    if sha256_url:
                        with proxy_urlopen(
                            sha256_url,
                            timeout=30,
                            headers={"User-Agent": f"OmniPack/{__version__}"},
                            proxy_settings=self.proxy_settings,
                            force_proxy=True,
                        ) as res_hash:
                            expected_hash = res_hash.read().decode().split()[0].strip().lower()

                        import hashlib
                        actual_hash = hashlib.sha256(archive_data).hexdigest()
                        if expected_hash and actual_hash != expected_hash:
                            self.result_ready.emit(False, "Security Error", f"Checksum mismatch for {asset_suffix}.\nExpected: {expected_hash}\nActual:   {actual_hash}")
                            return
                except Exception as e:
                    self.result_ready.emit(False, "Download Failed", f"Could not download uv release:\n{e}")
                    return

                # 5. Extract the uv binary from the archive
                exe_name = "uv.exe" if os.name == "nt" else "uv"
                try:
                    if asset_suffix.endswith(".zip"):
                        with zipfile.ZipFile(io.BytesIO(archive_data)) as zf:
                            uv_member = None
                            for name in zf.namelist():
                                basename = os.path.basename(name.rstrip("/"))
                                if basename in (exe_name, "uv"):
                                    uv_member = name
                                    break
                            if not uv_member:
                                self.result_ready.emit(False, "Extract Failed", "Could not find uv binary in downloaded archive.")
                                return
                            extracted = zf.read(uv_member)
                    else:
                        with tarfile.open(fileobj=io.BytesIO(archive_data), mode="r:gz") as tf:
                            uv_member = None
                            for member in tf.getmembers():
                                basename = os.path.basename(member.name.rstrip("/"))
                                if basename in (exe_name, "uv"):
                                    uv_member = member
                                    break
                            if not uv_member:
                                self.result_ready.emit(False, "Extract Failed", "Could not find uv binary in downloaded archive.")
                                return
                            extracted = tf.extractfile(uv_member).read()
                except Exception as e:
                    self.result_ready.emit(False, "Extract Failed", f"Could not extract uv binary:\n{e}")
                    return

                # 6. Replace the existing binary atomically
                target_dir = os.path.dirname(self.uv_path)
                tmp = tempfile.NamedTemporaryFile(delete=False, dir=target_dir if os.path.isdir(target_dir) else None)
                try:
                    tmp.write(extracted)
                    tmp.close()
                    backup = self.uv_path + ".old"
                    if os.path.exists(backup):
                        os.remove(backup)
                    if os.path.exists(self.uv_path):
                        os.rename(self.uv_path, backup)
                    os.rename(tmp.name, self.uv_path)
                    if os.path.exists(backup):
                        os.remove(backup)
                except Exception as e:
                    try:
                        os.unlink(tmp.name)
                    except Exception:
                        pass
                    self.result_ready.emit(False, "Replace Failed", f"Could not replace uv binary:\n{e}")
                    return

                self.result_ready.emit(True, "Success", f"uv updated to {tag} (via GitHub download).")

        self._uv_worker = UvUpdateWorker(uv_path, proxy_settings)
        
        # --- Animation Timer ---
        from PySide6.QtCore import QTimer
        self._anim_timer = QTimer(self)
        self._dots_count = 0
        def update_anim():
            self._dots_count = (self._dots_count + 1) % 4
            dots = "." * self._dots_count
            if isinstance(update_btn, QPushButton):
                update_btn.setText(f"Updating{dots} Please wait")
        
        self._anim_timer.timeout.connect(update_anim)
        self._anim_timer.start(500) # 2 fps animation
        # -----------------------

        def on_result(success, title, msg):
            if hasattr(self, "_anim_timer"):
                self._anim_timer.stop()
                
            if isinstance(update_btn, QPushButton):
                update_btn.setEnabled(True)
                update_btn.setText("Check for Update / Self Update (uv)")
                
            if success:
                self._show_selectable_message(title, msg)
                self._run_uv_version_check()
            else:
                self._show_selectable_message(title, msg, QMessageBox.Warning)
                
        self._uv_worker.result_ready.connect(on_result)
        self._uv_worker.start()

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Delete:
            kind = obj.property("env_kind")
            if kind in ("pip", "npm"):
                self._remove_env(kind)
                return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        for worker in list(getattr(self, "_winget_workers", set())):
            try:
                worker.wait(1500)
            except Exception:
                pass
        if hasattr(self, "_pypi_progress_timer") and self._pypi_progress_timer.isActive():
            self._pypi_progress_timer.stop()
        if self._changed:
            self.settings_changed.emit()
            self._changed = False
        super().closeEvent(event)

    def _refresh_pnpm_path_label(self):
        from core.utils import get_pnpm_path
        resolved = get_pnpm_path(self.config_mgr)
        if hasattr(self, "_pnpm_custom_path") and self._pnpm_custom_path:
            self.pnpm_path_label.setText(f"Custom: {self._pnpm_custom_path}")
        else:
            self.pnpm_path_label.setText(f"Auto-detected: {resolved}")

    def _browse_pnpm_path(self):
        filter_str = "Executable (*.cmd *.exe);;All Files (*)" if os.name == "nt" else "Executable (*);;All Files(*)"
        path, _ = QFileDialog.getOpenFileName(self, "Select pnpm Executable", "", filter_str)
        if path:
            self._pnpm_custom_path = path
            self._refresh_pnpm_path_label()
            self._check_pnpm_version()
            self._changed = True

    def _reset_pnpm_path(self):
        self._pnpm_custom_path = ""
        self._refresh_pnpm_path_label()
        self._check_pnpm_version()
        self._changed = True

    def _check_pnpm_version(self):
        if hasattr(self, '_pnpm_version_timer'):
            self._pnpm_version_timer.stop()
        else:
            from PySide6.QtCore import QTimer
            self._pnpm_version_timer = QTimer(self)
            self._pnpm_version_timer.setSingleShot(True)
            self._pnpm_version_timer.timeout.connect(self._run_pnpm_version_check)
        self._pnpm_version_timer.start(500)

    def _run_pnpm_version_check(self):
        from core.utils import get_pnpm_path
        from core.network_proxy import normalize_proxy_settings, urlopen as proxy_urlopen

        old_pnpm_path = str(self.config_mgr.config.npm_settings.get("pnpm_path", ""))
        self.config_mgr.config.npm_settings["pnpm_path"] = getattr(self, "_pnpm_custom_path", "")
        pnpm_path = get_pnpm_path(self.config_mgr)
        self.config_mgr.config.npm_settings["pnpm_path"] = old_pnpm_path
        proxy_settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})

        from PySide6.QtCore import QThread, Signal
        import subprocess, json

        class PnpmVersionCheckWorker(QThread):
            version_ready = Signal(str, str)

            def __init__(self, executable, proxy_settings):
                super().__init__()
                self.executable = executable
                self.proxy_settings = proxy_settings

            def run(self):
                local_ver = "Unknown"
                remote_ver = "Unknown"
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                try:
                    res = subprocess.run([self.executable, "--version"], capture_output=True, text=True, creationflags=flags)
                    if res.returncode == 0:
                        local_ver = res.stdout.strip()
                except Exception:
                    pass

                if local_ver != "Unknown":
                    try:
                        with proxy_urlopen("https://registry.npmjs.org/pnpm/latest", timeout=4, proxy_settings=self.proxy_settings) as resp:
                            data = json.loads(resp.read().decode())
                            remote_ver = data.get("version", "Unknown")
                    except Exception:
                        remote_ver = "Network error"

                self.version_ready.emit(local_ver, remote_ver)

        self.pnpm_version_label.setText(f"Targeting: {pnpm_path} (checking version...)")
        self.pnpm_version_label.setStyleSheet("color: gray; font-style: italic;")

        self._pnpm_version_worker = PnpmVersionCheckWorker(pnpm_path, proxy_settings)

        def on_pnpm_version_ready(local_ver, remote_ver):
            if local_ver == "Unknown":
                self.pnpm_version_label.setText(f"<b>Targeting:</b> {pnpm_path}<br/>(Not found or not installed)")
                self.pnpm_version_label.setStyleSheet("color: #E91E63; font-weight: bold;")
                return

            msg = f"<b>Targeting:</b> {pnpm_path}<br/><b>Local:</b> {local_ver}"
            if remote_ver not in ("Unknown", "Network error"):
                if local_ver != remote_ver:
                    msg += f"<br/><span style='color: #FF9800;'><b>Update Available:</b> {remote_ver}</span>"
                    self.pnpm_version_label.setStyleSheet("color: #FF9800;")
                else:
                    msg += " <span style='color: #4CAF50;'>(Up to date)</span>"
                    self.pnpm_version_label.setStyleSheet("color: #4CAF50;")
            else:
                msg += f"<br/><i>(Remote check failed: {remote_ver})</i>"
                self.pnpm_version_label.setStyleSheet("color: gray;")

            self.pnpm_version_label.setText(msg)

        self._pnpm_version_worker.version_ready.connect(on_pnpm_version_ready)
        self._pnpm_version_worker.finished.connect(self._pnpm_version_worker.deleteLater)
        self._pnpm_version_worker.start()

    def _update_pnpm_engine(self):
        from core.utils import get_pnpm_path
        from core.network_proxy import merge_env_for_command, normalize_proxy_settings
        import subprocess
        from PySide6.QtCore import QThread, Signal

        pnpm_path = get_pnpm_path(self.config_mgr)
        proxy_settings = normalize_proxy_settings(getattr(self.config_mgr.config, "proxy_settings", {}) or {})

        btn = self.sender()
        if isinstance(btn, QPushButton):
            btn.setEnabled(False)
            btn.setText("Updating pnpm...")

        class PnpmUpdateWorker(QThread):
            result_ready = Signal(bool, str, str)

            def __init__(self, pnpm_path, proxy_settings):
                super().__init__()
                self.pnpm_path = pnpm_path
                self.proxy_settings = proxy_settings

            def run(self):
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                # 1. Primary: Use official 'pnpm self-update'
                cmd = [self.pnpm_path, "self-update"]
                try:
                    res = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        creationflags=flags,
                        env=merge_env_for_command(cmd, proxy_settings=self.proxy_settings),
                    )
                    if res.returncode == 0:
                        out = res.stdout.strip() or res.stderr.strip()
                        self.result_ready.emit(True, "Success", f"pnpm updated successfully:\n{out}")
                        return

                    # 2. Fallback: try global update via npm if npm is installed
                    import shutil
                    npm_path = shutil.which("npm.cmd") or shutil.which("npm")
                    if npm_path:
                        npm_cmd = [npm_path, "install", "-g", "pnpm@latest"]
                        npm_res = subprocess.run(
                            npm_cmd,
                            capture_output=True,
                            text=True,
                            creationflags=flags,
                            env=merge_env_for_command(npm_cmd, proxy_settings=self.proxy_settings),
                        )
                        if npm_res.returncode == 0:
                            self.result_ready.emit(True, "Success", f"pnpm updated via npm:\n{npm_res.stdout.strip()}")
                            return

                    # 3. Fallback for older pnpm releases: pnpm add -g pnpm@latest
                    legacy_cmd = [self.pnpm_path, "add", "-g", "pnpm@latest"]
                    legacy_res = subprocess.run(
                        legacy_cmd,
                        capture_output=True,
                        text=True,
                        creationflags=flags,
                        env=merge_env_for_command(legacy_cmd, proxy_settings=self.proxy_settings),
                    )
                    if legacy_res.returncode == 0:
                        self.result_ready.emit(True, "Success", f"pnpm updated successfully:\n{legacy_res.stdout.strip()}")
                        return

                    err_msg = res.stderr.strip() or res.stdout.strip() or f"Code {res.returncode}"
                    self.result_ready.emit(False, "Update Failed", err_msg)
                except Exception as e:
                    self.result_ready.emit(False, "Error", str(e))

        self._pnpm_update_worker = PnpmUpdateWorker(pnpm_path, proxy_settings)

        def _on_done(ok, title, msg):
            if isinstance(btn, QPushButton):
                btn.setEnabled(True)
                btn.setText("Check && Update")
            if ok:
                QMessageBox.information(self, title, msg)
            else:
                QMessageBox.warning(self, title, msg)
            self._check_pnpm_version()

        self._pnpm_update_worker.result_ready.connect(_on_done)
        self._pnpm_update_worker.finished.connect(self._pnpm_update_worker.deleteLater)
        self._pnpm_update_worker.start()

    def _install_pnpm_manually(self):
        from core.backend_installer import install_pnpm_backend
        from PySide6.QtCore import QThread, Signal

        btn = self.sender()
        if isinstance(btn, QPushButton):
            btn.setEnabled(False)
            btn.setText("Installing pnpm...")

        proxy_settings = getattr(self.config_mgr.config, "proxy_settings", {}) or {}

        class PnpmInstallWorker(QThread):
            done = Signal(bool, str)

            def run(self):
                ok, path = install_pnpm_backend(config_mgr=None, proxy_settings=proxy_settings)
                self.done.emit(ok, path)

        self._manual_pnpm_worker = PnpmInstallWorker(self)

        def _on_install_done(ok, path):
            if isinstance(btn, QPushButton):
                btn.setEnabled(True)
                btn.setText("Install pnpm")
            if ok:
                self._pnpm_custom_path = path
                self.use_pnpm_check.setChecked(True)
                self._refresh_pnpm_path_label()
                self._check_pnpm_version()
                QMessageBox.information(self, "pnpm Installed", f"pnpm successfully installed to:\n{path}")
            else:
                QMessageBox.warning(self, "Installation Failed", path)

        self._manual_pnpm_worker.done.connect(_on_install_done)
        self._manual_pnpm_worker.start()

    def _install_uv_manually(self):
        from core.backend_installer import install_uv_backend
        from PySide6.QtCore import QThread, Signal

        btn = self.sender()
        if isinstance(btn, QPushButton):
            btn.setEnabled(False)
            btn.setText("Installing uv...")

        proxy_settings = getattr(self.config_mgr.config, "proxy_settings", {}) or {}

        class UvInstallWorker(QThread):
            done = Signal(bool, str)

            def run(self):
                ok, path = install_uv_backend(config_mgr=None, proxy_settings=proxy_settings)
                self.done.emit(ok, path)

        self._manual_uv_worker = UvInstallWorker(self)

        def _on_install_done(ok, path):
            if isinstance(btn, QPushButton):
                btn.setEnabled(True)
                btn.setText("Install uv")
            if ok:
                self._uv_custom_path = path
                self._refresh_uv_path_label()
                self._check_uv_version()
                QMessageBox.information(self, "uv Installed", f"uv successfully installed to:\n{path}")
            else:
                QMessageBox.warning(self, "Installation Failed", path)

        self._manual_uv_worker.done.connect(_on_install_done)
        self._manual_uv_worker.start()
