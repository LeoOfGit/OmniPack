import os
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QRadioButton, QComboBox, QFrame, QButtonGroup, QMessageBox, QApplication
)
from PySide6.QtCore import Qt
from core.manager_base import Environment

class EnvRepairDialog(QDialog):
    def __init__(self, broken_env: Environment, system_envs: list, parent=None):
        super().__init__(parent)
        self.broken_env = broken_env
        self.system_envs = [e for e in system_envs if getattr(e, "type", "") == "system"]
        self.setWindowTitle("🛠️ Venv Repair Assistant")
        self.setMinimumWidth(500)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)

        info_lbl = QLabel(
            f"<b>Failed to load environment: {self.broken_env.name}</b><br><br>"
            f"Detected that the Python interpreter associated with this virtual environment is damaged or missing.<br>"
            f"Reason: {getattr(self.broken_env, 'broken_reason', 'Interpreter file does not exist')}<br><br>"
            "Select a method to fix it:"
        )
        info_lbl.setWordWrap(True)
        layout.addWidget(info_lbl)

        self.btn_group = QButtonGroup(self)

        # Option A
        self.radio_install = QRadioButton("Option A: Reinstall the associated Python version (Recommended)")
        self.radio_install.setChecked(True)
        layout.addWidget(self.radio_install)
        self.btn_group.addButton(self.radio_install, 1)

        desc_install = QLabel("Reinstall the Python version originally dependent on this virtual environment through the system package manager.")
        desc_install.setStyleSheet("color: gray; margin-left: 20px;")
        desc_install.setWordWrap(True)
        layout.addWidget(desc_install)

        # Option B
        self.radio_migrate = QRadioButton("Option B: Migrate the environment to another Python version already in the system")
        layout.addWidget(self.radio_migrate)
        self.btn_group.addButton(self.radio_migrate, 2)

        desc_migrate = QLabel("Rewrite the underlying link of the virtual environment to use another Python interpreter currently in the system.")
        desc_migrate.setStyleSheet("color: gray; margin-left: 20px;")
        desc_migrate.setWordWrap(True)
        layout.addWidget(desc_migrate)

        # Migrate ComboBox
        h_layout = QHBoxLayout()
        h_layout.addSpacing(20)
        self.combo_system_envs = QComboBox()
        if not self.system_envs:
            self.combo_system_envs.addItem("No associated global system Python detected")
            self.combo_system_envs.setEnabled(False)
            self.radio_migrate.setEnabled(False)
        else:
            for env in self.system_envs:
                ver = env.python_version or "Unknown"
                self.combo_system_envs.addItem(f"{env.name} (Python {ver})", env.path)
        h_layout.addWidget(self.combo_system_envs)
        layout.addLayout(h_layout)

        # Option C
        self.radio_manual = QRadioButton("Option C: Copy and execute the repair command manually")
        layout.addWidget(self.radio_manual)
        self.btn_group.addButton(self.radio_manual, 3)

        desc_manual = QLabel("Copy and execute the repair command manually in your terminal.")
        desc_manual.setStyleSheet("color: gray; margin-left: 20px;")
        desc_manual.setWordWrap(True)
        layout.addWidget(desc_manual)

        layout.addSpacing(10)
        
        # Buttons
        btn_layout = QHBoxLayout()
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("Fix")
        self.ok_btn.clicked.connect(self.accept)
        self.ok_btn.setDefault(True)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.ok_btn)
        
        layout.addLayout(btn_layout)

    def get_result(self):
        choice = self.btn_group.checkedId()
        if choice == 1:
            return "install", None
        elif choice == 2:
            target_path = self.combo_system_envs.currentData()
            return "migrate", target_path
        elif choice == 3:
            return "manual", None
        return None, None
