import sys
import os
from PySide6.QtWidgets import (
    QLabel, QPushButton, QCheckBox, QDialog, QLineEdit, QDialogButtonBox, QVBoxLayout
)
from PySide6.QtCore import Signal
from core.manager_base import Environment
from ui.widgets.add_package_dialog import AddPackageDialog
from ui.widgets.env_card_base import BaseEnvCard

from core.utils import determine_path_tooltip


class PipEnvCard(BaseEnvCard):
    download_updated_wheels_requested = Signal(str)  # env_path
    export_whl_urls_requested = Signal(str)           # env_path

    def __init__(self, env: Environment):
        super().__init__(env)

    def _show_context_menu(self, global_pos):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)

        pkg_list = self.env.packages if self.env.packages is not None else []
        outdated_pkgs = [
            p for p in pkg_list
            if not getattr(p, "is_missing", False) and getattr(p, "has_update", False)
        ]

        dl_whl_action = menu.addAction("📥 Download Update whl")
        dl_whl_action.setEnabled(len(outdated_pkgs) > 0)

        export_urls_action = menu.addAction("📋 Export Update whl URLs")
        export_urls_action.setEnabled(len(outdated_pkgs) > 0)

        menu.addSeparator()
        rename_action = menu.addAction("✏️ Rename Environment")
        edit_action = menu.addAction("⚙️ Edit Settings")
        menu.addSeparator()
        del_action = menu.addAction("❌ Delete Environment")

        action = menu.exec(global_pos)

        if action == dl_whl_action:
            self.download_updated_wheels_requested.emit(self.env.path)
        elif action == export_urls_action:
            self.export_whl_urls_requested.emit(self.env.path)
        elif action == rename_action:
            self.rename_requested.emit(self.env.path)
        elif action == edit_action:
            self.edit_requested.emit(self.env.path)
        elif action == del_action:
            self.remove_env_requested.emit(self.env.path)

    def _build_header_ui(self):
        super()._build_header_ui()

        # Python Version
        self.ver_lbl = QLabel()
        self.ver_lbl.setObjectName("EnvVersion")
        if self.env.python_version:
            self.ver_lbl.setText(f"(Python {self.env.python_version})")
        self.h_layout.addWidget(self.ver_lbl)

        self.type_lbl = QLabel()
        self.type_lbl.setObjectName("EnvTypeBadge")
        self.h_layout.addWidget(self.type_lbl)

        self.host_badge_lbl = QLabel()
        self.host_badge_lbl.setObjectName("EnvHostBadge")
        self.host_badge_lbl.setVisible(False)
        self.h_layout.addWidget(self.host_badge_lbl)

        self.h_layout.addStretch()

        # Status Badges
        self.badge_lbl = QLabel()
        self.badge_lbl.setObjectName("EnvBadge")
        self.badge_lbl.setVisible(False)
        self.h_layout.addWidget(self.badge_lbl)

        self.count_lbl = QLabel()
        self.count_lbl.setObjectName("EnvCount")
        self.h_layout.addWidget(self.count_lbl)

        # Action Buttons
        self.term_btn = QPushButton(">_")
        self.term_btn.setObjectName("EnvActivateBtn")
        self.term_btn.setToolTip("Open in Terminal (Activate Environment)")
        self.term_btn.clicked.connect(lambda: self.activate_requested.emit(self.env.path))
        self.h_layout.addWidget(self.term_btn)

        refresh_btn = QPushButton("↻")
        refresh_btn.setObjectName("EnvRefreshBtn")
        refresh_btn.setToolTip("Refresh Environment")
        refresh_btn.clicked.connect(lambda: self.refresh_requested.emit(self.env.path))
        self.h_layout.addWidget(refresh_btn)

        self.runtime_up_btn = QPushButton("Py")
        self.runtime_up_btn.setObjectName("EnvRuntimeUpdateBtn")
        self.runtime_up_btn.setToolTip("Update Python runtime")
        self.runtime_up_btn.clicked.connect(lambda: self.runtime_update_requested.emit(self.env.path))
        self.h_layout.addWidget(self.runtime_up_btn)

        self.up_all_btn = QPushButton("⇧")
        self.up_all_btn.setObjectName("EnvUpdateAllBtn")
        self.up_all_btn.setToolTip("Update all packages")
        self.up_all_btn.clicked.connect(lambda: self.update_all_requested.emit(self.env.path))
        self.h_layout.addWidget(self.up_all_btn)

        self.add_pkg_btn = QPushButton("+")
        self.add_pkg_btn.setObjectName("ActionBtnInstall")
        self.add_pkg_btn.setToolTip("Add dependency (e.g., vtk, gmsh vtk==9.5.2)")
        self.add_pkg_btn.clicked.connect(self._on_add_package_clicked)
        self.h_layout.addWidget(self.add_pkg_btn)

        self.update_ui()

    def _on_add_package_clicked(self):
        dialog = AddPackageDialog('pip', self)
        if dialog.exec() == QDialog.Accepted:
            pkg_names, force = dialog.get_data()
            if pkg_names:
                self.add_package_requested.emit(self.env.path, pkg_names, force)

    def update_ui(self):
        title = f"{self.env.name}"
        self.name_lbl.setText(title)

        tooltip = determine_path_tooltip(str(self.env.path))

        self.name_lbl.setToolTip(tooltip)
        
        env_type = str(getattr(self.env, "type", "") or "").lower()
        if env_type == "system":
            self.type_lbl.setText("[System]")
            self.type_lbl.setStyleSheet("color: #FF9800;")
        elif env_type == "venv":
            self.type_lbl.setText("[venv]")
            self.type_lbl.setStyleSheet("color: #42A5F5;")
        elif env_type:
            self.type_lbl.setText(f"[{env_type.capitalize()}]")
            self.type_lbl.setStyleSheet("color: #4CAF50;")
        else:
            self.type_lbl.setText("")
            self.type_lbl.setStyleSheet("")

        from core.utils import is_self_hosting_env
        is_host = is_self_hosting_env(str(self.env.path))
        if is_host:
            self.host_badge_lbl.setText("[Current Host ⚠️]")
            self.host_badge_lbl.setStyleSheet(
                "color: #FFB300; font-weight: bold; background: rgba(255, 179, 0, 0.15); "
                "border-radius: 3px; padding: 1px 4px;"
            )
            self.host_badge_lbl.setToolTip(
                "[Current Runtime Host]\n"
                "OmniPack is running through this virtual environment.\n"
                "Because of Windows process file locks, python.exe and currently loaded core modules "
                "(such as PySide6) are exclusively occupied and cannot be updated or upgraded to a minor version from within the app."
            )
            self.host_badge_lbl.setVisible(True)
            tooltip = "⚠️ [OmniPack is running through this environment (locked)]"
            self.name_lbl.setToolTip(tooltip)
        else:
            self.host_badge_lbl.setVisible(False)
            
        runtime_ver = getattr(self.env, "runtime_version", "") or self.env.python_version
        runtime_latest = getattr(self.env, "runtime_latest_version", "")
        runtime_has_update = bool(getattr(self.env, "runtime_has_update", False))
        if runtime_ver:
            if runtime_has_update and runtime_latest:
                self.ver_lbl.setText(f"(Python {runtime_ver} -> {runtime_latest})")
            else:
                self.ver_lbl.setText(f"(Python {runtime_ver})")

        pkg_list = self.env.packages if self.env.packages is not None else []
        real_pkgs = [p for p in pkg_list if getattr(p, "is_missing", False) is False]
        pkg_count = len(real_pkgs) if getattr(self.env, "is_scanned", False) else "?"
        outdated_count = sum(1 for p in real_pkgs if p.has_update) if getattr(self.env, "is_scanned", False) else 0

        if getattr(self.env, "is_broken", False):
            self.count_lbl.setText("⚠️ Damaged")
            self.count_lbl.setStyleSheet("color: #F44336; font-weight: bold;")
            self.count_lbl.setToolTip(f"Interpreter damaged: {getattr(self.env, 'broken_reason', '')}\nClick the Py button on the right to repair")
            self.badge_lbl.setVisible(False)
            self.up_all_btn.setVisible(False)
            self.runtime_up_btn.setVisible(True)
            self.runtime_up_btn.setText("Py")
            self.runtime_up_btn.setStyleSheet("color: #F44336; font-weight: bold; border: 1px solid #F44336;")
            self.runtime_up_btn.setToolTip("Repair Python interpreter in this environment")
            self.add_pkg_btn.setEnabled(False)
            self.term_btn.setEnabled(True)
        else:
            self.count_lbl.setText(f"{pkg_count} pkgs")
            self.count_lbl.setStyleSheet("")
            self.count_lbl.setToolTip("")
            self.add_pkg_btn.setEnabled(True)
            self.term_btn.setEnabled(True)

            if outdated_count > 0:
                self.badge_lbl.setText(f"⬆ {outdated_count}")
                self.badge_lbl.setVisible(True)
                self.up_all_btn.setVisible(True)
            else:
                self.badge_lbl.setVisible(False)
                self.up_all_btn.setVisible(False)

            self.runtime_up_btn.setText("Py")
            self.runtime_up_btn.setStyleSheet("")
            if runtime_has_update:
                self.runtime_up_btn.setVisible(True)
                if is_host:
                    self.runtime_up_btn.setToolTip(
                        f"Update Python runtime: {runtime_ver} -> {runtime_latest} "
                        "(⚠️ This environment is running OmniPack; click to view external upgrade commands)"
                    )
                else:
                    self.runtime_up_btn.setToolTip(f"Update Python runtime: {runtime_ver} -> {runtime_latest}")
            else:
                self.runtime_up_btn.setVisible(False)
                self.runtime_up_btn.setToolTip("Python runtime is up to date")

        if self.is_expanded and getattr(self.env, "is_scanned", False):
            self._start_lazy_load()

