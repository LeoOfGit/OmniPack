import os
import time
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QStackedLayout, QFrame
)
from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QDesktopServices

class TaskMonitorWidget(QFrame):
    task_started = Signal()
    task_finished = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TaskMonitorWidget")
        self.current_mode = None # "wide" or "narrow"
        
        # Latest task metrics
        self.task_name = ""
        self.current_step = 1
        self.total_steps = 1
        self.step_names = []
        self.downloaded_bytes = 0
        self.total_bytes = 0
        self.speed = 0.0
        self.eta = 0.0
        self.escape_url = ""
        self.is_indeterminate = True
        self.active = False
        
        self.setStyleSheet("""
            QFrame#TaskMonitorWidget {
                background-color: #2b2b2b;
                border-top: 1px solid #3c3c3c;
                border-bottom: 1px solid #3c3c3c;
            }
            QLabel {
                color: #d0d0d0;
                font-size: 11px;
            }
            QLabel#TitleLabel {
                font-weight: bold;
                color: #ffffff;
            }
            QProgressBar {
                background-color: #1e1e1e;
                border: 1px solid #3c3c3c;
                border-radius: 3px;
                text-align: center;
                color: #ffffff;
                font-size: 9px;
                height: 12px;
            }
            QProgressBar::chunk {
                background-color: #0e639c;
                border-radius: 2px;
            }
        """)

        # Main layout is a stacked layout for wide/narrow modes
        self.stacked_layout = QStackedLayout(self)
        self.stacked_layout.setContentsMargins(10, 4, 10, 4)
        
        self._build_wide_widget()
        self._build_narrow_widget()
        
        self.stacked_layout.addWidget(self.wide_widget)
        self.stacked_layout.addWidget(self.narrow_widget)
        
        self.stacked_layout.setCurrentIndex(0)
        self.setFixedHeight(34) # Default wide height
        
    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = event.size().width()
        if width < 380:
            if self.current_mode != "narrow":
                self.current_mode = "narrow"
                self.stacked_layout.setCurrentIndex(1)
                self.setFixedHeight(72) # Expand vertically in narrow mode
                self.update_ui()
        else:
            if self.current_mode != "wide":
                self.current_mode = "wide"
                self.stacked_layout.setCurrentIndex(0)
                self.setFixedHeight(34) # Compact height in wide mode
                self.update_ui()
                
    def _build_wide_widget(self):
        self.wide_widget = QWidget()
        layout = QHBoxLayout(self.wide_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        
        self.w_title_label = QLabel()
        self.w_title_label.setObjectName("TitleLabel")
        
        self.w_steps_label = QLabel()
        
        self.w_progress_bar = QProgressBar()
        
        self.w_meta_label = QLabel()
        
        self.w_escape_btn = QPushButton("Manual Download")
        self.w_escape_btn.setCursor(Qt.PointingHandCursor)
        self.w_escape_btn.setStyleSheet("""
            QPushButton {
                background: none;
                border: none;
                color: #007acc;
                text-decoration: underline;
                padding: 0;
                font-size: 11px;
            }
            QPushButton:hover {
                color: #0098ff;
            }
        """)
        self.w_escape_btn.clicked.connect(self._on_escape_clicked)
        
        layout.addWidget(self.w_title_label)
        layout.addWidget(self.w_steps_label)
        layout.addWidget(self.w_progress_bar, 1)
        layout.addWidget(self.w_meta_label)
        layout.addWidget(self.w_escape_btn)
        
    def _build_narrow_widget(self):
        self.narrow_widget = QWidget()
        layout = QVBoxLayout(self.narrow_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        
        # Row 1: Title & steps info
        row1 = QHBoxLayout()
        self.n_title_label = QLabel()
        self.n_title_label.setObjectName("TitleLabel")
        self.n_steps_label = QLabel()
        row1.addWidget(self.n_title_label)
        row1.addStretch()
        row1.addWidget(self.n_steps_label)
        
        # Row 2: Progress bar
        self.n_progress_bar = QProgressBar()
        
        # Row 3: Meta metadata & escape button
        row3 = QHBoxLayout()
        self.n_meta_label = QLabel()
        
        self.n_escape_btn = QPushButton("Manual Download")
        self.n_escape_btn.setCursor(Qt.PointingHandCursor)
        self.n_escape_btn.setStyleSheet("""
            QPushButton {
                background: none;
                border: none;
                color: #007acc;
                text-decoration: underline;
                padding: 0;
                font-size: 11px;
            }
            QPushButton:hover {
                color: #0098ff;
            }
        """)
        self.n_escape_btn.clicked.connect(self._on_escape_clicked)
        
        row3.addWidget(self.n_meta_label)
        row3.addStretch()
        row3.addWidget(self.n_escape_btn)
        
        layout.addLayout(row1)
        layout.addWidget(self.n_progress_bar)
        layout.addLayout(row3)
        
    def start_task(self, task_name: str, total_steps: int = 1, step_names: list = None, escape_url: str = ""):
        self.task_name = task_name
        self.total_steps = max(1, total_steps)
        self.step_names = step_names or []
        self.current_step = 1
        self.downloaded_bytes = 0
        self.total_bytes = 0
        self.speed = 0.0
        self.eta = 0.0
        self.escape_url = escape_url
        self.is_indeterminate = True
        self.active = True
        self.show()
        self.update_ui()
        self.task_started.emit()
        
    def update_progress(self, current_step: int, downloaded: int, total: int, speed: float, eta: float):
        self.current_step = current_step
        self.downloaded_bytes = downloaded
        self.total_bytes = total
        self.speed = speed
        self.eta = eta
        self.is_indeterminate = (total <= 0)
        self.update_ui()
        
    def finish_task(self, success: bool = True, message: str = ""):
        self.active = False
        if success:
            finished_text = f"✓ {self.task_name} Completed"
            self.w_title_label.setText(finished_text)
            self.n_title_label.setText(finished_text)
            self.w_progress_bar.setRange(0, 100)
            self.n_progress_bar.setRange(0, 100)
            self.w_progress_bar.setValue(100)
            self.n_progress_bar.setValue(100)
            self.w_meta_label.setText("")
            self.n_meta_label.setText("")
        else:
            failed_text = f"✗ {self.task_name} Failed"
            self.w_title_label.setText(failed_text)
            self.n_title_label.setText(failed_text)
            if message:
                truncated_msg = message.splitlines()[0] if message else "Error"
                if len(truncated_msg) > 40:
                    truncated_msg = truncated_msg[:37] + "..."
                self.w_meta_label.setText(truncated_msg)
                self.n_meta_label.setText(truncated_msg)
                
        # Hide after 2 seconds
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2000, self.hide)
        self.task_finished.emit()
        
    def update_ui(self):
        if not self.active:
            return
            
        title_text = f"⚙️ {self.task_name}"
        self.w_title_label.setText(title_text)
        self.n_title_label.setText(title_text)
        
        # Build step text
        step_desc = ""
        if self.step_names and 0 <= self.current_step - 1 < len(self.step_names):
            current_step_name = self.step_names[self.current_step - 1]
            step_desc = f"{current_step_name} ({self.current_step}/{self.total_steps})"
        else:
            step_desc = f"Step {self.current_step}/{self.total_steps}"
            
        if self.current_mode == "wide":
            steps_arrow = []
            for i, name in enumerate(self.step_names):
                step_idx = i + 1
                if step_idx < self.current_step:
                    steps_arrow.append("●")
                elif step_idx == self.current_step:
                    steps_arrow.append(f"▶ {name}")
                else:
                    steps_arrow.append("○")
            if steps_arrow:
                self.w_steps_label.setText(" ➔ ".join(steps_arrow))
            else:
                self.w_steps_label.setText(step_desc)
        else:
            self.n_steps_label.setText(step_desc)
            
        # Progress Bar range & value
        if self.is_indeterminate:
            self.w_progress_bar.setRange(0, 0)
            self.n_progress_bar.setRange(0, 0)
        else:
            self.w_progress_bar.setRange(0, 100)
            self.n_progress_bar.setRange(0, 100)
            pct = 0
            if self.total_bytes > 0:
                pct = int(self.downloaded_bytes * 100 / self.total_bytes)
            self.w_progress_bar.setValue(pct)
            self.n_progress_bar.setValue(pct)
            
        # Build Meta string
        meta_parts = []
        if self.total_bytes > 0:
            if self.speed == 0.0 and self.total_bytes < 500:
                # Step counter mode (e.g. 2/5 environments)
                meta_parts.append(f"{self.downloaded_bytes}/{self.total_bytes}")
            else:
                # File download mode (MB size display)
                downloaded_mb = self.downloaded_bytes / 1_048_576
                total_mb = self.total_bytes / 1_048_576
                meta_parts.append(f"{downloaded_mb:.1f}/{total_mb:.1f} MB")
            
        if self.speed > 0:
            speed_mb = self.speed / 1_048_576
            meta_parts.append(f"⚡ {speed_mb:.1f} MB/s")
            
        if self.eta > 0:
            if self.eta > 60:
                mins = int(self.eta // 60)
                secs = int(self.eta % 60)
                meta_parts.append(f"⏳ {mins}m {secs}s")
            else:
                meta_parts.append(f"⏳ {int(self.eta)}s")
                
        meta_text = " | ".join(meta_parts) if meta_parts else ("Running..." if self.is_indeterminate else "")
        self.w_meta_label.setText(meta_text)
        self.n_meta_label.setText(meta_text)
        
        # Escape button URL
        if self.escape_url:
            self.w_escape_btn.show()
            self.n_escape_btn.show()
        else:
            self.w_escape_btn.hide()
            self.n_escape_btn.hide()
            
    def _on_escape_clicked(self):
        if self.escape_url:
            QDesktopServices.openUrl(QUrl(self.escape_url))
