"""Handle study drags with a Qt widget and ordinary mouse events."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt


class StudyDrag(QtCore.QObject):
    def __init__(self, window, sources, describe, drop):
        super().__init__(window)
        self.window = window
        self.describe = describe
        self.drop = drop
        self._source = None
        self._payload = None
        self._press = None
        self._active = False

        self.preview = QtWidgets.QLabel(window.centralWidget())
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.preview.setFixedSize(72, 72)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #242321; color: #F2EEE7; border: 1px solid #9E8A7B; border-radius: 6px;")
        self.preview.hide()

        window.installEventFilter(self)
        for source in sources:
            source.installEventFilter(self)

    def cancel(self):
        was_active = self._active
        self._active = False
        self._source = None
        self._payload = None
        if was_active:
            self.preview.hide()
            self.preview.clear()
        return was_active

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.window:
            if kind in (QtCore.QEvent.Type.WindowDeactivate, QtCore.QEvent.Type.Hide):
                self.cancel()
            return False

        if kind == QtCore.QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.cancel()
            self._payload = self.describe(watched, event.position().toPoint(), event.modifiers())
            if self._payload is not None:
                self._source = watched
                self._press = event.globalPosition().toPoint()
            return False

        if self._source is None:
            return False
        if kind in (QtCore.QEvent.Type.Hide, QtCore.QEvent.Type.UngrabMouse) and watched is self._source:
            self.cancel()
        elif kind == QtCore.QEvent.Type.MouseMove:
            if not event.buttons() & Qt.MouseButton.LeftButton:
                self.cancel()
                return False
            point = event.globalPosition().toPoint()
            if not self._active:
                if (point - self._press).manhattanLength() < QtWidgets.QApplication.startDragDistance():
                    return False
                self._show_preview(self._payload[2])
                self._active = True
            self.preview.move(self.preview.parentWidget().mapFromGlobal(point) + QtCore.QPoint(12, 12))
            self.preview.show()
            self.preview.raise_()
            return True
        elif kind == QtCore.QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            payload = self._payload
            if self.cancel():
                # Remove the preview before any file load or view swap starts.
                self.drop(payload[:2], event.globalPosition().toPoint())
        return False

    def _show_preview(self, image):
        if isinstance(image, QtGui.QImage):
            image = QtGui.QPixmap.fromImage(image)
        if image is None or image.isNull():
            self.preview.setText("Снимок")
            return
        self.preview.setPixmap(image.scaled(
            64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))
