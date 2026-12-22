"""A simple launch page. No study history or patient details on the home screen."""
from pathlib import Path
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt
from resources.icons import make_icon
from resources.design_tokens import theme_tokens


class PrintPanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.art = QtGui.QPixmap(str(Path(__file__).resolve().parents[1] / "resources/morning.png"))
        self.dark = False

    def paintEvent(self, event):
        if self.art.isNull() or self.width() == 0:
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        scale = max(self.width() / self.art.width(), self.height() / self.art.height())
        w, h = self.width() / scale, self.height() / scale
        crop = QtCore.QRectF((self.art.width() - w) / 2, (self.art.height() - h) * .28, w, h)
        painter.drawPixmap(QtCore.QRectF(self.rect()), self.art, crop)
        if self.dark:
            painter.fillRect(self.rect(), QtGui.QColor(28, 22, 16, 95))


class HomePage(QtWidgets.QWidget):
    def __init__(self, viewer):
        super().__init__()
        body = QtWidgets.QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.left = QtWidgets.QFrame()
        self.left.setObjectName("welcome")
        self.left.setMinimumWidth(435)
        body.addWidget(self.left, 55)
        self.print_panel = PrintPanel()
        body.addWidget(self.print_panel, 45)
        self.column = QtWidgets.QVBoxLayout(self.left)
        self.column.setSpacing(0)
        self.icons = []
        brand = QtWidgets.QHBoxLayout()
        logo = QtWidgets.QLabel()
        logo.setPixmap(QtGui.QIcon(str(Path(__file__).resolve().parents[1] / "resources/cadence.ico")).pixmap(42, 42))
        brand.addWidget(logo)
        brand.addSpacing(10)
        name = QtWidgets.QLabel("Cadence")
        name.setObjectName("homeBrand")
        brand.addWidget(name)
        brand.addStretch()
        self.theme = self._button("", "moon", viewer.toggle_theme, "ghost")
        self.theme.setProperty("iconOnly", True)
        brand.addWidget(self.theme)
        self.column.addLayout(brand)
        self.column.addStretch(5)
        self.headline = QtWidgets.QLabel("Просмотр снимков")
        self.headline.setObjectName("headline")
        self.column.addWidget(self.headline)
        self.column.addSpacing(14)
        self.help_text = QtWidgets.QLabel("Откройте папку с исследованием\nили перетащите её в это окно.")
        self.help_text.setObjectName("homeHelp")
        self.column.addWidget(self.help_text)
        self.gap = QtWidgets.QSpacerItem(1, 32)
        self.column.addItem(self.gap)
        self.folder = self._button("Открыть папку", "folder-open", viewer.open_folder, "primary")
        self.file = self._button("Открыть файл", "file-image", viewer.open_file_for_active_view)
        self.column.addWidget(self.folder)
        self.column.addSpacing(12)
        self.column.addWidget(self.file)
        self.column.addSpacing(14)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "secondary")
        self.status.setMinimumHeight(36)
        self.column.addWidget(self.status)
        self.column.addStretch(4)
        links = QtWidgets.QHBoxLayout()
        links.setSpacing(4)
        links.addWidget(self._button("Как пользоваться", "circle-help", viewer.open_help, "ghost"))
        links.addStretch()
        links.addWidget(self._button("Настройки", "settings", viewer.open_settings, "ghost"))
        self.column.addLayout(links)
        self.set_theme(viewer.is_dark_theme)

    def _button(self, label, icon, slot, style="secondary"):
        button = QtWidgets.QPushButton(label)
        button.setProperty("buttonStyle", style)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIconSize(QtCore.QSize(20, 20))
        button.clicked.connect(lambda: slot())
        self.icons.append((button, icon, style))
        return button

    def set_theme(self, dark):
        t = theme_tokens(dark)
        self.print_panel.dark = dark
        self.print_panel.update()
        for button, name, style in self.icons:
            if button is self.theme:
                name = "sun" if dark else "moon"
                button.setToolTip("Светлая тема" if dark else "Тёмная тема")
                button.setAccessibleName(button.toolTip())
            key = {"primary": "text_on_accent", "ghost": "text_secondary"}.get(style, "text_primary")
            button.setIcon(make_icon(name, t[key], 20))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = max(435, int(self.width() * .55))
        inset = max(16, (width - min(540, max(404, int(width * .71)))) // 2)
        vertical = min(60, max(12, (self.height() - 405) // 6))
        self.column.setContentsMargins(inset, vertical, inset, vertical)
        self.gap.changeSize(1, 18 if self.height() < 560 else 34)
        font = QtGui.QFont("Cambria")
        size = 58
        while size > 30:
            font.setPixelSize(size)
            if QtGui.QFontMetrics(font).horizontalAdvance(self.headline.text()) <= width - 2*inset - 6:
                break
            size -= 1
        self.headline.setStyleSheet(f"font-family: Cambria; font-size: {size}px;")
        self.column.invalidate()
