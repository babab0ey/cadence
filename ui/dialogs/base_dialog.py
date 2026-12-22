"""Shared modal chrome and responsive footer."""

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtCore import Qt

from resources.design_tokens import theme_tokens
from resources.icons import make_icon


class ViewerDialog(QtWidgets.QDialog):
    def __init__(self, title, subtitle="", dark=False, parent=None):
        super().__init__(parent)
        self.dark = bool(dark)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setObjectName("viewerDialog")

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.surface = QtWidgets.QFrame()
        self.surface.setObjectName("dialogSurface")
        self.surface.setStyleSheet(
            f"QFrame#dialogSurface {{ border: 1px solid {theme_tokens(dark)['border']}; }}"
        )
        outer.addWidget(self.surface)
        surface_layout = QtWidgets.QVBoxLayout(self.surface)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.setSpacing(0)

        header_layout = QtWidgets.QHBoxLayout()
        header_layout.setContentsMargins(24, 20, 16, 8)
        title_column = QtWidgets.QVBoxLayout()
        title_column.setSpacing(4)
        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setObjectName("dialogTitle")
        title_column.addWidget(self.title_label)
        if subtitle:
            label = QtWidgets.QLabel(subtitle)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setProperty("role", "secondary")
            label.setWordWrap(True)
            title_column.addWidget(label)
        header_layout.addLayout(title_column, 1)
        close_button = QtWidgets.QToolButton()
        close_button.setProperty("buttonStyle", "ghost")
        close_button.setProperty("iconOnly", True)
        close_button.setToolTip("Закрыть")
        close_button.setAccessibleName("Закрыть")
        close_button.setIcon(make_icon("x", theme_tokens(self.dark)["text_secondary"], 18))
        close_button.clicked.connect(self.reject)
        header_layout.addWidget(close_button, alignment=Qt.AlignmentFlag.AlignTop)
        surface_layout.addLayout(header_layout)

        self.content = QtWidgets.QWidget()
        self.content_layout = QtWidgets.QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(24, 8, 24, 16)
        self.content_layout.setSpacing(12)
        surface_layout.addWidget(self.content, 1)

        self.footer = QtWidgets.QWidget()
        self.footer.setObjectName("dialogFooter")
        self.footer_layout = QtWidgets.QHBoxLayout(self.footer)
        self.footer_layout.setContentsMargins(24, 12, 24, 12)
        self.footer_layout.setSpacing(8)
        self.footer_layout.addStretch(1)
        surface_layout.addWidget(self.footer)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < self.content.y():
            if self.windowHandle() and self.windowHandle().startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def showEvent(self, event):
        area = self.screen().availableGeometry().adjusted(12, 12, -12, -12)
        self.resize(self.size().boundedTo(area.size()))
        parent = self.parentWidget()
        anchor = parent.frameGeometry().intersected(area) if parent else area
        center = anchor.center() if not anchor.isEmpty() else area.center()
        x = max(area.left(), min(center.x() - self.width() // 2, area.right() - self.width() + 1))
        y = max(area.top(), min(center.y() - self.height() // 2, area.bottom() - self.height() + 1))
        self.move(x, y)
        super().showEvent(event)

    def add_footer_button(self, text, callback, style="secondary", icon=""):
        button = QtWidgets.QPushButton(text)
        button.setProperty("buttonStyle", style)
        if icon:
            key = "text_on_accent" if style == "primary" else "text_primary"
            button.setIcon(make_icon(icon, theme_tokens(self.dark)[key], 18))
            button.setIconSize(QtCore.QSize(18, 18))
        button.clicked.connect(callback)
        self.footer_layout.addWidget(button)
        return button
