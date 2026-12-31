from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QCheckBox, QPushButton, QFrame, QSizePolicy, QMessageBox
)
from PySide6.QtCore import Qt, Signal, QTimer
from core.manager_base import Package
from core.trace_logger import trace_event, is_trace_enabled


def _collect_constraint_details(pkg: Package, env=None) -> list[tuple[str, str]]:
    details = []
    seen = set()
    dep_graph = getattr(env, "dep_graph", {}) if env is not None else {}
    for parent_norm in sorted(set(getattr(pkg, "required_by", []) or [])):
        parent = dep_graph.get(parent_norm) if isinstance(dep_graph, dict) else None
        parent_name = getattr(parent, "name", "") or parent_norm
        parent_requires = getattr(parent, "requires", []) or []
        matched = False
        for dep_req in parent_requires:
            if getattr(dep_req, "norm_name", "") != getattr(pkg, "norm_name", ""):
                continue
            constraint = str(getattr(dep_req, "constraint", "") or "").strip()
            entry = (parent_name, constraint)
            if entry not in seen:
                details.append(entry)
                seen.add(entry)
            matched = True
        if not matched:
            entry = (parent_name, "")
            if entry not in seen:
                details.append(entry)
                seen.add(entry)
    return details


def _build_constraint_warning(pkg: Package, env=None) -> str:
    if not pkg.latest_version:
        return ""
    constraint_details = _collect_constraint_details(pkg, env)
    if constraint_details:
        lines = [f"latest {pkg.latest_version} may violate the following dependencies:"]
        for parent_name, constraint in constraint_details:
            if constraint:
                lines.append(f"  • {parent_name} requires {pkg.name}{constraint}")
            else:
                lines.append(f"  • {parent_name} requires {pkg.name}")
        return "\n".join(lines)
    return f"latest {pkg.latest_version} may violate dependencies."


def _build_variant_tooltip(pkg: Package) -> str:
    from core.runtime_update import extract_local_version
    inst_local = extract_local_version(pkg.version)
    latest_local = extract_local_version(pkg.latest_version)
    inst_display = inst_local if inst_local else "(none)"
    latest_display = latest_local if latest_local else "(none)"
    return f"Build variant may change: {inst_display} → {latest_display}\nUpgrading may switch to a different build type."


class PackageCard(QFrame):
    """
    Component: Single Package Row (Tree Node)
    [▶] [Checkbox] [Name] [Constraint] [Version -> Latest] [Channel] [Update/Install/Remove Button]
    Supports collapsible children for dependency tree display (Pip) and Channel badges (NPM).
    """

    selection_changed = Signal(str, bool)          # pkg_name, is_selected
    update_requested = Signal(str, str)            # pkg_name, channel
    remove_requested = Signal(str)                 # pkg_name
    install_requested = Signal(str)                # pkg_name (for missing deps)
    config_requested = Signal(str)                 # pkg_name

    def __init__(self, pkg: Package, depth: int = 0, env=None):
        super().__init__()
        self.pkg = pkg
        self.depth = depth
        self.env = env  # Reference to Environment for child lookups
        self.is_expanded = False
        self._children_loaded = False
        self._child_cards = []

        self.setObjectName("MissingPackageCard" if pkg.is_missing else "PackageCard")

        self.main_layout = QVBoxLayout()
        self.setLayout(self.main_layout)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.row_widget = None
        
        # --- Children Container (collapsible) ---
        self.children_container = QWidget()
        self.children_container.setVisible(False)
        self.children_layout = QVBoxLayout()
        self.children_container.setLayout(self.children_layout)
        self.children_layout.setContentsMargins(0, 0, 0, 0)
        self.children_layout.setSpacing(1)
        self.main_layout.addWidget(self.children_container)
        
        self._build_row_ui()

    def _build_row_ui(self):
        if self.row_widget:
            self.main_layout.removeWidget(self.row_widget)
            self.row_widget.deleteLater()
            
        self.row_widget = QWidget()
        self.row_widget.setObjectName("PackageCardRow")
        row_layout = QHBoxLayout()
        self.row_widget.setLayout(row_layout)
        
        # Insert row_widget at the top of main_layout
        self.main_layout.insertWidget(0, self.row_widget)
        
        pkg = self.pkg
        depth = self.depth
        
        indent = 8 + (depth * 20)
        row_layout.setContentsMargins(indent, 4, 8, 4)

        # Toggle Arrow (only if has children)
        if pkg.has_children and not pkg.is_missing:
            self.toggle_btn = QLabel("▶")
            self.toggle_btn.setObjectName("PkgToggleArrow")
            self.toggle_btn.setFixedWidth(16)
            self.toggle_btn.setCursor(Qt.PointingHandCursor)
            self.toggle_btn.mousePressEvent = lambda e: self._toggle_children()
            row_layout.addWidget(self.toggle_btn)
        else:
            spacer_lbl = QLabel(" ")
            spacer_lbl.setObjectName("PkgLeafDot")
            spacer_lbl.setFixedWidth(16)
            row_layout.addWidget(spacer_lbl)

        # Checkbox (always created for alignment, but disabled for missing packages)
        self.checkbox = QCheckBox()
        self.checkbox.setChecked(pkg.is_selected)
        if pkg.is_missing:
            self.checkbox.setEnabled(False)
        else:
            self.checkbox.stateChanged.connect(self._on_check_changed)
        row_layout.addWidget(self.checkbox)

        # Name
        display_name = pkg.metadata.get("display_name", pkg.name) if pkg.metadata else pkg.name
        name_lbl = QLabel()
        name_lbl.setObjectName("PkgNameMissing" if pkg.is_missing else "PkgName")
        
        location = pkg.metadata.get("location") if pkg.metadata else None
        install_path = pkg.metadata.get("install_path") if pkg.metadata else None
        env_type = str(getattr(self.env, "type", "") or "").lower() if self.env else ""
        pkg_manager = str(pkg.metadata.get("package_manager", "")).lower() if pkg.metadata else ""
        
        if env_type == "system" and location == "user":
            name_lbl.setText(f"{display_name} <span style='color: #42A5F5; font-weight: bold;'>[user]</span>")
        elif env_type == "system" and location == "system":
            name_lbl.setText(f"{display_name} <span style='color: #FF9800; font-weight: bold;'>[sys]</span>")
        elif env_type == "winget":
            if location == "user":
                name_lbl.setText(f"{display_name} <span style='color: #42A5F5; font-weight: bold;'>[user]</span>")
            elif location == "system":
                name_lbl.setText(f"{display_name} <span style='color: #FF9800; font-weight: bold;'>[sys]</span>")
            elif location == "system_and_user":
                name_lbl.setText(f"{display_name} <span style='color: #FF9800; font-weight: bold;'>[sys]</span> <span style='color: #42A5F5; font-weight: bold;'>[user]</span>")
            else:
                name_lbl.setText(display_name)
        elif env_type == "global" and pkg_manager == "pnpm":
            name_lbl.setText(f"{display_name} <span style='color: #F69220; font-weight: bold;'>[pnpm]</span>")
            name_lbl.setToolTip(f"{display_name}\nGlobally installed via pnpm")
        else:
            name_lbl.setText(display_name)
            
        if location == "user":
            tooltip_text = "Installed in User site-packages" if env_type != "winget" else "Installed in User scope"
            if install_path:
                tooltip_text += f"\nPath: {install_path}"
            name_lbl.setToolTip(tooltip_text)
        elif location == "system":
            tooltip_text = "Installed in System site-packages" if env_type != "winget" else "Installed in Machine scope"
            if install_path:
                tooltip_text += f"\nPath: {install_path}"
            name_lbl.setToolTip(tooltip_text)
        elif location == "system_and_user":
            tooltip_text = "Installed in Machine and User scopes"
            if install_path:
                tooltip_text += f"\nPath: {install_path}"
            name_lbl.setToolTip(tooltip_text)
            
        row_layout.addWidget(name_lbl, 1)  # Stretch

        # Version constraint (shown for non-top-level items)
        if pkg.version_constraint:
            constraint_lbl = QLabel(pkg.version_constraint)
            constraint_lbl.setObjectName("PkgConstraint")
            row_layout.addWidget(constraint_lbl)

        # Version / Status
        if pkg.is_missing:
            status_lbl = QLabel("Not Installed")
            status_lbl.setObjectName("PkgMissingLabel")
            row_layout.addWidget(status_lbl)
        elif pkg.latest_version and pkg.has_update:
            if getattr(pkg, "breaks_constraint", False):
                if getattr(pkg, "safe_update_version", ""):
                    ver_text = f"{pkg.version} ➜ {pkg.safe_update_version} 🔒 (latest {pkg.latest_version})"
                    ver_lbl = QLabel(ver_text)
                    ver_lbl.setObjectName("PkgVersionUpdateConstrained")
                    constraint_info = _build_constraint_warning(pkg, self.env)
                    if constraint_info:
                        ver_lbl.setToolTip(constraint_info + f"\n\nCan safely update to {pkg.safe_update_version}")
                else:
                    ver_text = f"{pkg.version} ➜ {pkg.latest_version} ⚠"
                    ver_lbl = QLabel(ver_text)
                    ver_lbl.setObjectName("PkgVersionUpdateWarning")
                    constraint_info = _build_constraint_warning(pkg, self.env)
                    if constraint_info:
                        ver_lbl.setToolTip(constraint_info + "\n\nNo safe intermediate version available within constraints")
            elif getattr(pkg, "build_variant_mismatch", False):
                ver_text = f"{pkg.version} ➜ {pkg.latest_version} 🔀"
                ver_lbl = QLabel(ver_text)
                ver_lbl.setObjectName("PkgVersionUpdateVariant")
                variant_info = _build_variant_tooltip(pkg)
                if variant_info:
                    ver_lbl.setToolTip(variant_info)
            else:
                ver_text = f"{pkg.version} ➜ {pkg.latest_version}"
                ver_lbl = QLabel(ver_text)
                ver_lbl.setObjectName("PkgVersionUpdate")
            row_layout.addWidget(ver_lbl)
        else:
            ver_lbl = QLabel(pkg.version)
            ver_lbl.setObjectName("PkgVersionBase")
            row_layout.addWidget(ver_lbl)

        # NPM Channel Badge (if available in metadata)
        channel = pkg.metadata.get("channel") if pkg.metadata else None
        if channel:
            ch_lbl = QLabel(f"[{channel.capitalize()}]")
            ch_lbl.setObjectName(f"PkgChannelBadge_{channel}")
            # Color is typically handled by QSS based on object name or we can inline style later.
            if channel != "latest":
                ch_lbl.setStyleSheet("color: #4cc9f0; font-weight: bold;")
            else:
                ch_lbl.setStyleSheet("color: #888;")
            row_layout.addWidget(ch_lbl)

        for badge in (pkg.metadata or {}).get("badges", []):
            if isinstance(badge, str):
                badge = {"text": badge}
            badge_text = str(badge.get("text", "")).strip()
            if not badge_text:
                continue
            badge_lbl = QLabel(badge_text)
            badge_lbl.setObjectName("PkgMetaBadge")
            tooltip = str(badge.get("tooltip", "")).strip()
            if tooltip:
                badge_lbl.setToolTip(tooltip)
            style = str(badge.get("style", "")).strip()
            if style:
                badge_lbl.setStyleSheet(style)
            row_layout.addWidget(badge_lbl)

        # Action Buttons
        if pkg.is_missing:
            # Install/Register button
            if env_type == "winget" and location == "system":
                self.action_btn = QPushButton("±")
                self.action_btn.setObjectName("ActionBtnCompound")
                self.action_btn.setStyleSheet("color: #FF9800; font-weight: bold; font-size: 11pt;")
                self.action_btn.setCursor(Qt.PointingHandCursor)
                self.action_btn.setToolTip("Click to select action (Register for user or Uninstall from system)")
                self.action_btn.clicked.connect(self._on_compound_btn_clicked)
                row_layout.addWidget(self.action_btn)
            else:
                self.action_btn = QPushButton("+")
                self.action_btn.setObjectName("ActionBtnInstall")
                self.action_btn.setCursor(Qt.PointingHandCursor)
                self.action_btn.setToolTip(f"Install {pkg.name}")
                self.action_btn.clicked.connect(lambda: self.install_requested.emit(self._action_target()))
                row_layout.addWidget(self.action_btn)
        else:
            supports_config = bool((pkg.metadata or {}).get("supports_config")) or (pkg.metadata and "channels_available" in pkg.metadata)
            if supports_config:
                conf_btn = QPushButton("⚙")
                conf_btn.setObjectName("ActionBtnConfig")
                conf_btn.setToolTip(f"Configure {pkg.name}")
                conf_btn.setCursor(Qt.PointingHandCursor)
                conf_btn.clicked.connect(lambda: self.config_requested.emit(self._action_target()))
                row_layout.addWidget(conf_btn)
            # Update Button (Only if update available)
            if pkg.has_update or bool((pkg.metadata or {}).get("allow_prereleases")):
                can_update = bool((pkg.metadata or {}).get("can_update", True))
                blocked_reason = str((pkg.metadata or {}).get("update_blocked_reason", "")).strip()
                if getattr(pkg, "breaks_constraint", False):
                    if getattr(pkg, "safe_update_version", ""):
                        up_btn = QPushButton("⇧")
                        up_btn.setObjectName("PkgUpdateBtnConstrained")
                        up_btn.setToolTip(f"Update {pkg.name} to {pkg.safe_update_version} (Safe)")
                        up_btn.setCursor(Qt.PointingHandCursor)
                        target_channel = channel or "latest"
                        target = f"{self._action_target()}=={pkg.safe_update_version}"
                        up_btn.clicked.connect(lambda checked=False, t=target, c=target_channel: self.update_requested.emit(t, c))
                        row_layout.addWidget(up_btn)
                    else:
                        up_btn = QPushButton("⇧")
                        up_btn.setObjectName("PkgUpdateBtnWarning")
                        constraint_info = _build_constraint_warning(pkg, self.env)
                        up_btn.setToolTip(f"Update {pkg.name} (⚠ may break version constraints)")
                        up_btn.setCursor(Qt.PointingHandCursor)
                        target_channel = channel or "latest"
                        up_btn.clicked.connect(lambda checked=False: self._confirm_constraint_update(pkg, target_channel))
                        row_layout.addWidget(up_btn)
                elif getattr(pkg, "build_variant_mismatch", False):
                    up_btn = QPushButton("⇧")
                    up_btn.setObjectName("PkgUpdateBtnVariant")
                    variant_info = _build_variant_tooltip(pkg)
                    up_btn.setToolTip(f"Update {pkg.name} (🔀 build variant may change)")
                    up_btn.setCursor(Qt.PointingHandCursor)
                    target_channel = channel or "latest"
                    up_btn.clicked.connect(lambda: self._confirm_variant_update(pkg, target_channel))
                    row_layout.addWidget(up_btn)
                else:
                    up_btn = QPushButton("⇧")
                    up_btn.setObjectName("PkgUpdateBtn")
                    if can_update:
                        up_btn.setCursor(Qt.PointingHandCursor)
                        if pkg.has_update:
                            up_btn.setToolTip(f"Update {pkg.name}")
                        else:
                            up_btn.setToolTip(
                                f"Try updating {pkg.name} including pre-release versions"
                            )
                        target_channel = channel or "latest"
                        up_btn.clicked.connect(lambda: self.update_requested.emit(self._action_target(), target_channel))
                    else:
                        up_btn.setEnabled(False)
                        up_btn.setToolTip(blocked_reason or f"{pkg.name} cannot be updated right now.")
                    row_layout.addWidget(up_btn)
            else:
                spacer = QWidget()
                spacer.setObjectName("ActionBtnSpacer")
                row_layout.addWidget(spacer)

            # Remove Button
            non_removable = bool((pkg.metadata or {}).get("non_removable", False))
            rm_btn = QPushButton("-")
            rm_btn.setObjectName("ActionBtnRemove")
            
            if env_type == "winget" and non_removable:
                rm_btn.setEnabled(False)
                rm_btn.setToolTip("This is a system protected application and cannot be uninstalled.")
            else:
                rm_btn.setCursor(Qt.PointingHandCursor)
                rm_btn.setToolTip(f"Remove {pkg.name}")
                rm_btn.clicked.connect(lambda: self.remove_requested.emit(self._action_target()))
                
            row_layout.addWidget(rm_btn)

        # Removed main_layout.addWidget(row_widget)

        # Children container setup moved to __init__

    def _on_check_changed(self, state):
        checked_val = Qt.Checked.value if hasattr(Qt.Checked, "value") else 2

        self.pkg.is_selected = (state == checked_val)
        self.selection_changed.emit(self.pkg.name, self.pkg.is_selected)
        if is_trace_enabled():
            trace_event(
                "package_card",
                "checkbox_change",
                pkg_name=self.pkg.name,
                norm_name=self.pkg.norm_name,
                state=int(state),
                is_selected=self.pkg.is_selected,
                has_update=getattr(self.pkg, "has_update", False),
                is_missing=getattr(self.pkg, "is_missing", False),
            )

    def set_checked(self, checked: bool):
        if self.checkbox and not getattr(self.pkg, "is_missing", False):
            self.pkg.is_selected = checked
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(checked)
            self.checkbox.blockSignals(False)

    def set_check_state(self, state):
        if not self.checkbox:
            return

        checked_val = Qt.Checked.value if hasattr(Qt.Checked, "value") else 2
        self.set_checked(state == checked_val)

    def _confirm_constraint_update(self, pkg, target_channel):
        warning_text = _build_constraint_warning(pkg, self.env)
        reply = QMessageBox.warning(
            self,
            "Constraint Warning",
            f"Update {pkg.name} from {pkg.version} to {pkg.latest_version}?\n\n"
            f"{warning_text}\n\n"
            f"This may break packages that depend on {pkg.name}.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.update_requested.emit(self._action_target(), target_channel)

    def _confirm_variant_update(self, pkg, target_channel):
        variant_info = _build_variant_tooltip(pkg)
        reply = QMessageBox.warning(
            self,
            "Build Variant Change",
            f"Update {pkg.name} from {pkg.version} to {pkg.latest_version}?\n\n"
            f"{variant_info}\n\n"
            f"This may switch to a different build type (e.g. CUDA → CPU).",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.update_requested.emit(self._action_target(), target_channel)

    def _action_target(self) -> str:
        metadata = getattr(self.pkg, "metadata", {}) or {}
        base_target = str(metadata.get("target_id", self.pkg.name))
        location = metadata.get("location")
        version = str(self.pkg.version).strip()
        env_type = str(getattr(self.env, "type", "") or "").lower() if self.env else ""
        
        if env_type == "winget":
            if location:
                # If location is a physical path (e.g. C:\...), resolve it to a scope
                if "\\" in location or "/" in location or ":" in location:
                    import os
                    user_profile = os.environ.get("USERPROFILE", "").lower()
                    if user_profile and location.lower().startswith(user_profile):
                        location = "user"
                    elif "c:\\users\\" in location.lower():
                        location = "user"
                    else:
                        location = "system"
            
            parts = [base_target]
            if location:
                parts.append(location)
                if version:
                    parts.append(version)
            elif version:
                parts.append("")  # empty location placeholder
                parts.append(version)
                
            return ":".join(parts)

        # Pip system package with scope (user / system)
        if location and env_type == "system":
            return f"{base_target}:{location}"

        # Standard package target for npm, pip virtualenvs, etc.
        return base_target

    def _on_compound_btn_clicked(self):
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QAction
        
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #1e1e24;
                border: 1px solid #33333f;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 20px;
                color: #e0e0e0;
            }
            QMenu::item:selected {
                background-color: #2a2a35;
                color: #ffffff;
            }
        """)
        
        act_register = QAction("➕ Register for Current User", menu)
        pkg_id = self.pkg.metadata.get("package_id", self.pkg.name)
        act_register.triggered.connect(lambda: self.install_requested.emit(f"{pkg_id}:user"))
        menu.addAction(act_register)
        
        non_removable = bool((self.pkg.metadata or {}).get("non_removable", False))
        act_uninstall = QAction("❌ Uninstall from Machine (UAC)", menu)
        if non_removable:
            act_uninstall.setEnabled(False)
            act_uninstall.setText("❌ Uninstall from Machine (System Protected)")
        else:
            act_uninstall.triggered.connect(lambda: self.remove_requested.emit(self._action_target()))
        menu.addAction(act_uninstall)
        
        menu.addSeparator()
        act_config = QAction("⚙ View Details / Configure", menu)
        act_config.triggered.connect(lambda: self.config_requested.emit(self._action_target()))
        menu.addAction(act_config)
        
        pos = self.action_btn.mapToGlobal(self.action_btn.rect().bottomLeft())
        menu.exec(pos)

    def _toggle_children(self):
        """Toggle expand/collapse of child dependencies."""
        self.is_expanded = not self.is_expanded
        self.children_container.setVisible(self.is_expanded)
        if hasattr(self, 'toggle_btn'):
            self.toggle_btn.setText("▼" if self.is_expanded else "▶")

        if self.is_expanded and not self._children_loaded:
            self._load_children()

    def expand_sync(self):
        """Synchronously expand and load children."""
        if not self.is_expanded:
            self.is_expanded = True
            self.children_container.setVisible(True)
            if hasattr(self, 'toggle_btn'):
                self.toggle_btn.setText("▼")
            if not self._children_loaded:
                self._load_children(sync=True)

    def _load_children(self, sync=False):
        """Lazy-load child dependency cards."""
        if not self.env or not getattr(self.pkg, 'requires', None):
            return

        self._children_loaded = True
        self._child_load_queue = list(self.pkg.requires)
        if sync:
            self._process_child_load_queue(batch_size=9999)
        else:
            QTimer.singleShot(0, self._process_child_load_queue)

    def _process_child_load_queue(self, batch_size=8):
        """Batch-load children to avoid UI freeze."""
        count = 0
        while self._child_load_queue and count < batch_size:
            dep_req = self._child_load_queue.pop(0)

            # Look up the actual package in the environment, prioritizing matching location (system/user)
            child_pkg = None
            parent_location = self.pkg.metadata.get("location") if self.pkg.metadata else None
            
            if self.env and hasattr(self.env, "packages"):
                for p in getattr(self.env, "packages", []):
                    if p.norm_name == dep_req.norm_name:
                        if p.metadata.get("location") == parent_location:
                            child_pkg = p
                            break
            
            if child_pkg is None and hasattr(self.env, "get_package_by_norm_name"):
                child_pkg = self.env.get_package_by_norm_name(dep_req.norm_name)

            if child_pkg is None:
                # Create a ghost/missing package for display
                child_pkg = Package(
                    name=dep_req.name,
                    version="",
                    norm_name=dep_req.norm_name,
                    is_missing=True,
                    is_top_level=False,
                    version_constraint=dep_req.constraint,
                )
            else:
                # Create a display copy with constraint from parent
                child_pkg = Package(
                    name=child_pkg.name,
                    version=child_pkg.version,
                    latest_version=child_pkg.latest_version,
                    has_update=child_pkg.has_update,
                    is_selected=child_pkg.is_selected,
                    requires=child_pkg.requires,
                    required_by=child_pkg.required_by,
                    is_top_level=False,
                    is_missing=child_pkg.is_missing,
                    version_constraint=dep_req.constraint,
                    norm_name=child_pkg.norm_name,
                    metadata=child_pkg.metadata,
                    breaks_constraint=getattr(child_pkg, "breaks_constraint", False),
                    build_variant_mismatch=getattr(child_pkg, "build_variant_mismatch", False),
                    safe_update_version=getattr(child_pkg, "safe_update_version", ""),
                )

            card = PackageCard(child_pkg, depth=self.depth + 1, env=self.env)

            # Forward signals
            card.update_requested.connect(self.update_requested)
            card.remove_requested.connect(self.remove_requested)
            card.install_requested.connect(self.install_requested)
            card.selection_changed.connect(self.selection_changed)
            card.config_requested.connect(self.config_requested)

            self._child_cards.append(card)
            self.children_layout.addWidget(card)
            count += 1

        if self._child_load_queue and batch_size != 9999:
            QTimer.singleShot(5, self._process_child_load_queue)

    def clear_children(self):
        """Remove all child cards (for refresh)."""
        self._children_loaded = False
        self._child_cards.clear()
        from ui.utils import clear_layout
        clear_layout(self.children_layout)
