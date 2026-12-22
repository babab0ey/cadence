"""Brightness and contrast controls in the shared modal design language."""

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtCore import Qt

from ui.dialogs.base_dialog import ViewerDialog


class AdjustmentsDialog(ViewerDialog):
    brightnessChanged = QtCore.pyqtSignal(int)
    contrastChanged = QtCore.pyqtSignal(int)
    negativeChanged = QtCore.pyqtSignal(bool)
    valuesApplied = QtCore.pyqtSignal(int, int, bool)
    valuesReset = QtCore.pyqtSignal()

    def __init__(self, brightness, contrast, negative, is_dark_theme, parent=None):
        super().__init__(
            "Яркость и контраст",
            "Настройки применяются к открытым снимкам",
            is_dark_theme,
            parent,
        )
        self.setMinimumSize(528, 432)
        self._original_brightness = brightness
        self._original_contrast = contrast
        self._original_negative = negative

        card = QtWidgets.QFrame()
        card.setObjectName("sectionCard")
        card_layout = QtWidgets.QVBoxLayout(card)
        card_layout.setContentsMargins(16, 16, 16, 16)
        card_layout.setSpacing(18)

        self.brightness_slider, self.brightness_value_label = self._slider_row(
            card_layout, "Яркость", -128, 128, brightness
        )
        self.contrast_slider, self.contrast_value_label = self._slider_row(
            card_layout, "Контраст", 1, 500, round(contrast * 100), percent=True
        )
        self.content_layout.addWidget(card)

        switches = QtWidgets.QFrame()
        switches.setObjectName("sectionCard")
        switches_layout = QtWidgets.QVBoxLayout(switches)
        switches_layout.setContentsMargins(16, 14, 16, 14)
        self.negative_check = QtWidgets.QCheckBox("Негатив")
        self.negative_check.setChecked(negative)
        switches_layout.addWidget(self.negative_check)
        self.optimize_check = QtWidgets.QCheckBox("Применять только по кнопке")
        self.optimize_check.setChecked(False)
        self.optimize_check.setToolTip("Включите на очень слабом компьютере")
        switches_layout.addWidget(self.optimize_check)
        self.content_layout.addWidget(switches)
        self.content_layout.addStretch()

        self.add_footer_button("Сбросить", self._reset_values, "ghost", "rotate-ccw")
        self.add_footer_button("Отмена", self.reject, "secondary")
        apply_button = self.add_footer_button("Применить", self._on_accepted, "primary", "check")
        apply_button.setDefault(True)

        self._pending = QtCore.QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.timeout.connect(self._preview)
        self.brightness_slider.valueChanged.connect(self._on_brightness_changed)
        self.contrast_slider.valueChanged.connect(self._on_contrast_changed)
        self.negative_check.toggled.connect(self._on_negative_changed)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None and hasattr(parent, "all_views"):
            area = self.screen().availableGeometry().adjusted(10, 10, -10, -10)
            window = parent.frameGeometry().intersected(area)
            active = parent.all_views[parent.last_active_view_index]
            centre = active.mapToGlobal(active.rect().center())
            x = window.left() if centre.x() >= window.center().x() else window.right()-self.width()
            self.move(max(area.left(), min(x, area.right()-self.width())), self.y())

    @staticmethod
    def _slider_row(parent_layout, title, minimum, maximum, value, percent=False):
        row = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        heading = QtWidgets.QHBoxLayout()
        heading.addWidget(QtWidgets.QLabel(title))
        heading.addStretch()
        label = QtWidgets.QLabel(f"{value}%" if percent else str(value))
        label.setProperty("role", "caption")
        heading.addWidget(label)
        layout.addLayout(heading)
        slider = QtWidgets.QSlider()
        slider.setOrientation(Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        layout.addWidget(slider)
        parent_layout.addWidget(row)
        return slider, label

    def _preview(self):
        if not self.optimize_check.isChecked():
            self.valuesApplied.emit(self.brightness_slider.value(), self.contrast_slider.value(),
                                    self.negative_check.isChecked())

    def _on_brightness_changed(self, value):
        self.brightness_value_label.setText(str(value))
        self._pending.start(65)

    def _on_contrast_changed(self, value):
        self.contrast_value_label.setText(f"{value}%")
        self._pending.start(65)

    def _on_negative_changed(self, checked):
        self._pending.start(10)

    def _reset_values(self):
        self.brightness_slider.setValue(0)
        self.contrast_slider.setValue(100)
        self.negative_check.setChecked(False)
        if not self.optimize_check.isChecked():
            self._pending.stop()
            self.valuesReset.emit()

    def _on_accepted(self):
        self._pending.stop()
        self.valuesApplied.emit(
            self.brightness_slider.value(),
            self.contrast_slider.value(),
            self.negative_check.isChecked(),
        )
        self.accept()

    def reject(self):
        self._pending.stop()
        self.valuesApplied.emit(
            self._original_brightness,
            round(self._original_contrast * 100),
            self._original_negative,
        )
        super().reject()
