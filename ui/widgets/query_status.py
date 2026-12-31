from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget


class QueryStatusWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.label = QLabel()
        self.label.setObjectName("QueryStatusLabel")
        layout.addWidget(self.label)

        self.progress = QProgressBar()
        self.progress.setObjectName("QueryStatusProgress")
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(90)
        self.progress.setMaximumHeight(10)
        layout.addWidget(self.progress)
        layout.addStretch()
        self.set_loading("")

    def set_loading(self, message: str):
        self.label.setText(message)
        self.label.setStyleSheet("")
        self.label.setVisible(bool(message))
        self.progress.show()
        self.show()

    def set_result(self, message: str, success: bool = True):
        self.label.setText(message)
        self.label.setStyleSheet(
            "color: #4CAF50;" if success else "color: #FF9800;"
        )
        self.label.setVisible(bool(message))
        self.progress.hide()
        self.setVisible(bool(message))
