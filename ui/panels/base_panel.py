import os
from PySide6.QtWidgets import QWidget, QVBoxLayout, QSplitter, QScrollArea, QFrame, QHBoxLayout, QLineEdit, QPushButton, QCheckBox
from PySide6.QtCore import Qt, Signal

class BasePanel(QWidget):
    """
    Base class for all package management panels (Pip, Npm, etc.)
    Provides a consistent Layout: [Left (Toolbar + ScrollArea) | Right (Console)]
    """
    status_changed = Signal(str, str)
    
    # Common UI Constants
    LEFT_MIN_WIDTH = 400
    CONSOLE_MIN_WIDTH = 150
    STRETCH_LEFT = 2
    STRETCH_RIGHT = 1

    def __init__(self, config_mgr, parent=None):
        super().__init__(parent)
        self.config_mgr = config_mgr
        self._build_base_ui()

    def _build_base_ui(self):
        root_layout = QVBoxLayout()
        self.setLayout(root_layout)
        root_layout.setContentsMargins(0, 0, 0, 0)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)

        # ── Left Container ──
        self.left_container = QWidget()
        self.left_layout = QVBoxLayout(self.left_container)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(0)
        self.left_container.setMinimumWidth(self.LEFT_MIN_WIDTH)

        # Toolbar (Subclasses should add widgets here)
        self.toolbar = QWidget()
        self.toolbar.setObjectName("LeftToolbar")
        self.tb_layout = QHBoxLayout(self.toolbar)
        self.tb_layout.setContentsMargins(5, 5, 5, 5)
        self.left_layout.addWidget(self.toolbar)

        # Scroll Area
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("BaseScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)

        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("BaseScrollContent")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(10, 10, 10, 10)
        self.scroll_layout.setSpacing(10)

        self.add_env_btn = QPushButton("➕ Add Environment")
        self.add_env_btn.setObjectName("AddEnvBtn")
        self.add_env_btn.setMinimumHeight(40)
        self.scroll_layout.addWidget(self.add_env_btn)

        self.scroll_layout.addStretch()

        self.scroll_area.setWidget(self.scroll_content)
        self.left_layout.addWidget(self.scroll_area)

        self.splitter.addWidget(self.left_container)

        # ── Right: Console and Terminal Splitter ──
        self.right_splitter = QSplitter(Qt.Vertical)
        self.right_splitter.setHandleWidth(1)
        self.right_splitter.setMinimumWidth(self.CONSOLE_MIN_WIDTH)

        # Always add the traditional ConsolePanel at the top
        from ui.widgets.console_panel import ConsolePanel
        self.console = ConsolePanel(self.right_splitter, self.config_mgr)
        self.right_splitter.addWidget(self.console)

        # Middle: Adaptive Task Monitor Panel (hidden by default)
        from ui.widgets.task_monitor_widget import TaskMonitorWidget
        self.task_monitor = TaskMonitorWidget(self.right_splitter)
        self.right_splitter.addWidget(self.task_monitor)
        self.task_monitor.hide()
        self.task_monitor.task_started.connect(self._ensure_task_monitor_visible)

        mode = getattr(self.config_mgr.config, "console_mode", "real_terminal")
        if mode == "real_terminal":
            from ui.widgets.terminal_panel import RealTerminalPanel
            self.terminal = RealTerminalPanel(self.right_splitter, config_mgr=self.config_mgr)
            self.right_splitter.addWidget(self.terminal)
            self.right_splitter.setStretchFactor(0, 1)
            self.right_splitter.setStretchFactor(1, 0)  # task_monitor
            self.right_splitter.setStretchFactor(2, 2)  # terminal
        else:
            self.terminal = self.console
            
        self.splitter.addWidget(self.right_splitter)

        # Splitter behavior
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, self.STRETCH_LEFT)
        self.splitter.setStretchFactor(1, self.STRETCH_RIGHT)

        root_layout.addWidget(self.splitter)

    def _ensure_task_monitor_visible(self):
        sizes = self.right_splitter.sizes()
        if sum(sizes) == 0:
            return
        # If task_monitor is hidden or too small, allocate 68px for it
        if len(sizes) == 3 and sizes[1] < 68:
            needed = 68 - sizes[1]
            if sizes[2] > needed:
                sizes[2] -= needed
            elif sizes[0] > needed:
                sizes[0] -= needed
            sizes[1] = 68
            self.right_splitter.setSizes(sizes)

    def _log(self, msg: str, tag: str = "stdout"):
        self.console.log(msg, tag)

    def _setup_search_input(self, placeholder="Search & Filter"):
        search_input = QLineEdit()
        search_input.setPlaceholderText(placeholder)
        search_input.setFixedWidth(150)
        search_input.setObjectName("ToolbarSearch")
        return search_input

    def _setup_common_toolbar(
        self,
        search_callback,
        outdated_callback,
        refresh_callback,
        batch_update_callback,
        batch_remove_callback,
        manage_envs_callback,
        add_env_callback=None,
        extra_widgets_before_search=None,
        extra_widgets_end=None
    ):
        """Builds the uniform toolbar layout with customizable injections."""
        # Batch Selection (Tri-state)
        self.selection_checkbox = QCheckBox("Select")
        self.selection_checkbox.setTristate(True)
        self.selection_checkbox.setCheckState(Qt.Unchecked)
        self.selection_checkbox.setObjectName("ToolbarCheckbox")
        self.selection_checkbox.setToolTip("Select/Clear all packages")
        self.selection_checkbox.stateChanged.connect(self._on_selection_checkbox_changed)
        self.tb_layout.addWidget(self.selection_checkbox)

        if extra_widgets_before_search:
            for w in extra_widgets_before_search:
                self.tb_layout.addWidget(w)

        # Search
        self.search_input = self._setup_search_input()
        self.search_input.textChanged.connect(search_callback)
        self.search_input.setToolTip("Search & Filter")
        self.tb_layout.addWidget(self.search_input)

        # Outdated Only
        self.outdated_checkbox = QCheckBox("Outdated")
        self.outdated_checkbox.setTristate(True)
        self.outdated_checkbox.setCheckState(Qt.Unchecked)
        self.outdated_checkbox.setObjectName("ToolbarCheckbox")
        self.outdated_checkbox.setToolTip("Only show packages that have updates available")
        self.outdated_checkbox.stateChanged.connect(outdated_callback)
        self.tb_layout.addWidget(self.outdated_checkbox)

        # Expand (tri-state master control for all cards)
        self.expand_checkbox = QCheckBox("Expand")
        self.expand_checkbox.setTristate(True)
        self.expand_checkbox.setCheckState(Qt.Unchecked)
        self.expand_checkbox.setToolTip("Expand/Collapse all environment cards")
        self.expand_checkbox.stateChanged.connect(self._on_expand_checkbox_changed)
        self.tb_layout.addWidget(self.expand_checkbox)

        # Space before right-aligned buttons
        self.tb_layout.addStretch()

        # Settings
        self.manage_envs_btn = QPushButton("⚙ Settings")
        self.manage_envs_btn.setObjectName("ActionBtnRefresh")
        self.manage_envs_btn.clicked.connect(manage_envs_callback)
        self.tb_layout.addWidget(self.manage_envs_btn)

        if hasattr(self, "add_env_btn"):
            if add_env_callback:
                self.add_env_btn.clicked.connect(add_env_callback)
            else:
                self.add_env_btn.clicked.connect(manage_envs_callback)

        # Refresh
        self.refresh_btn = QPushButton("↻ Refresh")
        self.refresh_btn.setObjectName("ActionBtnRefresh")
        self.refresh_btn.setFixedWidth(85)
        self.refresh_btn.clicked.connect(refresh_callback)
        self.refresh_btn.setToolTip("Refresh")
        self.tb_layout.addWidget(self.refresh_btn)

        # Actions
        self.batch_update_btn = QPushButton("⇧ Update")
        self.batch_update_btn.setObjectName("ActionBtnBatchUpdate")
        self.batch_update_btn.clicked.connect(batch_update_callback)
        self.batch_update_btn.setToolTip("Update all selected packages")
        self.tb_layout.addWidget(self.batch_update_btn)
        self.batch_btn = self.batch_update_btn

        self.batch_remove_btn = QPushButton("- Remove")
        self.batch_remove_btn.setObjectName("ActionBtnBatchRemove")
        self.batch_remove_btn.clicked.connect(batch_remove_callback)
        self.batch_remove_btn.setToolTip("Remove all selected packages")
        self.tb_layout.addWidget(self.batch_remove_btn)
        self.batch_rm_btn = self.batch_remove_btn

        if extra_widgets_end:
            for w in extra_widgets_end:
                self.tb_layout.addWidget(w)

    def _select_all(self):
        """Implemented by subclasses to handle 'Select All' action."""
        pass

    def _deselect_all(self):
        """Implemented by subclasses to handle 'Clear Selection' action."""
        pass

    def _on_expand_checkbox_changed(self, state):
        partial_val = Qt.PartiallyChecked.value if hasattr(Qt.PartiallyChecked, "value") else 1
        raw = state.value if hasattr(state, "value") else int(state)
        cards = getattr(self, "_env_cards", {}).values()
        if not cards:
            return

        self.expand_checkbox.blockSignals(True)

        if raw == partial_val:
            # Partial click → expand all
            self._set_all_cards_expanded(True)
            self.expand_checkbox.setCheckState(Qt.Checked)
        elif state == Qt.Checked or raw == 2:
            self._set_all_cards_expanded(True)
        else:
            self._set_all_cards_expanded(False)

        self.expand_checkbox.blockSignals(False)

    def _sync_expand_checkbox(self):
        """Update the tri-state expand checkbox to reflect all cards' expansion state."""
        cards = list(getattr(self, "_env_cards", {}).values())
        if not cards:
            self.expand_checkbox.blockSignals(True)
            self.expand_checkbox.setCheckState(Qt.Unchecked)
            self.expand_checkbox.blockSignals(False)
            return

        expanded = sum(1 for c in cards if c.is_expanded)
        self.expand_checkbox.blockSignals(True)
        if expanded == 0:
            self.expand_checkbox.setCheckState(Qt.Unchecked)
        elif expanded == len(cards):
            self.expand_checkbox.setCheckState(Qt.Checked)
        else:
            self.expand_checkbox.setCheckState(Qt.PartiallyChecked)
        self.expand_checkbox.blockSignals(False)

    def _set_all_cards_expanded(self, expand: bool):
        for card in getattr(self, "_env_cards", {}).values():
            if card.is_expanded != expand:
                card._toggle_collapse()

    def _on_selection_checkbox_changed(self, state):
        checked_val = Qt.Checked.value if hasattr(Qt.Checked, "value") else 2
        partial_val = Qt.PartiallyChecked.value if hasattr(Qt.PartiallyChecked, "value") else 1

        if state == partial_val:
            # Treat partial as checked when user clicks; partial is display-only.
            self.selection_checkbox.blockSignals(True)
            self.selection_checkbox.setCheckState(Qt.Checked)
            self.selection_checkbox.blockSignals(False)
            state = checked_val

        if state == checked_val or state == Qt.Checked:
            self._select_all()
        else:
            self._deselect_all()

    def _set_selection_checkbox_state(self, state):
        if not hasattr(self, "selection_checkbox"):
            return
        self.selection_checkbox.blockSignals(True)
        self.selection_checkbox.setCheckState(state)
        self.selection_checkbox.blockSignals(False)

    def _clear_env_card_widgets(self):
        """Clear all env cards while keeping the add button, setup widget, and trailing stretch item."""
        to_delete = []
        for i in range(self.scroll_layout.count()):
            item = self.scroll_layout.itemAt(i)
            widget = item.widget()
            if widget and widget != getattr(self, "add_env_btn", None) and widget != getattr(self, "setup_widget", None):
                to_delete.append(widget)
        for w in to_delete:
            self.scroll_layout.removeWidget(w)
            w.deleteLater()

    def _apply_current_filters_to_card(self, card):
        """Apply global toolbar filters to a card."""
        if hasattr(self, "outdated_checkbox"):
            state = self.outdated_checkbox.checkState()
            outdated_on = state != Qt.Unchecked
            card.set_outdated_only(outdated_on, selection_mode="keep")
        if hasattr(self, "search_input"):
            card.filter_packages(self.search_input.text())

    @staticmethod
    def _path_key(path: str) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def _find_env_by_path(self, environments, env_path: str):
        target_key = self._path_key(env_path)
        return next((e for e in environments if self._path_key(e.path) == target_key), None)

    def _reorder_env_cards(self, ordered_envs, env_cards_dict):
        """Rearrange cards in scroll_layout to match the order of ordered_envs."""
        ordered_keys = [
            self._path_key(e.path) for e in ordered_envs
            if self._path_key(e.path) in env_cards_dict
        ]
        # Remove all tracked cards from layout
        for key in ordered_keys:
            self.scroll_layout.removeWidget(env_cards_dict[key])
        # Re-insert in target order (before the add button and stretch)
        for idx, key in enumerate(ordered_keys):
            self.scroll_layout.insertWidget(idx, env_cards_dict[key])

    def _emit_status_counts(self, environments):
        total_envs = len(environments)
        scanned_envs = sum(1 for e in environments if getattr(e, "is_scanned", False))

        pkgs = 0
        updates = 0
        for env in environments:
            if getattr(env, "is_scanned", False):
                pkgs += len(getattr(env, "packages", []))
                updates += sum(1 for p in getattr(env, "packages", []) if getattr(p, "has_update", False))

        status = f"Scanned {scanned_envs}/{total_envs} Envs"
        counts = f"Packages: {pkgs} | Updates: {updates}"
        self.status_changed.emit(status, counts)
