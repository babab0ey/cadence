"""Preferences for display, navigation and annotations."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from core.logging_config import get_log_file
from resources.icons import make_icon
from ui.dialogs.base_dialog import ViewerDialog


class SettingsSection(QtWidgets.QWidget):
    def __init__(self, title):
        super().__init__()
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(12, 16, 12, 12)
        self.layout.setSpacing(12)
        heading = QtWidgets.QLabel(title)
        heading.setProperty("role", "sectionTitle")
        self.layout.addWidget(heading)

    def add_row(self, title, description, control):
        layout = QtWidgets.QHBoxLayout()
        layout.setSpacing(20)
        text = QtWidgets.QVBoxLayout()
        text.setSpacing(4)
        label = QtWidgets.QLabel(title)
        label.setWordWrap(True)
        caption = QtWidgets.QLabel(description)
        caption.setProperty("role", "caption")
        caption.setWordWrap(True)
        text.addWidget(label)
        text.addWidget(caption)
        layout.addLayout(text, 1)
        control.setAccessibleName(title)
        if isinstance(control, (QtWidgets.QCheckBox, QtWidgets.QComboBox)):
            label.setBuddy(control)
        layout.addWidget(control, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.layout.addLayout(layout)


class SettingsDialog(ViewerDialog):
    settingsChanged = QtCore.pyqtSignal(dict)

    def __init__(self, app_config, parent=None):
        self.app_config = dict(app_config)
        super().__init__("Настройки", "", bool(app_config.get("dark_theme")), parent)
        self.setMinimumSize(560, 432)
        self.resize(664, 532)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.content_layout.addWidget(self.tabs)

        appearance = SettingsSection("Размер и цвет")
        self.theme_buttons = {}
        self.theme_group = QtWidgets.QButtonGroup(self)
        theme_control = QtWidgets.QWidget()
        theme_layout = QtWidgets.QHBoxLayout(theme_control)
        theme_layout.setContentsMargins(0, 0, 0, 0)
        theme_layout.setSpacing(4)
        current_theme = app_config.get("theme_mode", "light")
        for mode, label in (("light", "Светлая"), ("dark", "Тёмная"), ("auto", "Авто")):
            button = QtWidgets.QPushButton(label)
            button.setCheckable(True)
            button.setChecked(mode == current_theme)
            self.theme_group.addButton(button)
            self.theme_buttons[mode] = button
            theme_layout.addWidget(button)
        appearance.add_row("Тема", "Авто использует настройку Windows", theme_control)

        self.font_combo = self._combo((("Обычный", 15), ("Крупный", 17), ("Очень крупный", 19)))
        self._select(self.font_combo, app_config.get("font_size", 17 if app_config.get("large_ui") else 15))
        appearance.add_row("Размер текста", "Применяется к панелям, списку и диалогам", self.font_combo)
        self.metadata_check = self._check(app_config.get("show_image_metadata", False))
        appearance.add_row("Данные поверх снимка", "Имя пациента, дата и параметры DICOM в области просмотра", self.metadata_check)
        self._add_tab("Оформление", appearance)

        viewer = SettingsSection("Изображение и управление")
        self.quality_combo = self._combo((("Детальное", "high"), ("Сбалансированное", "balanced"), ("Быстрое", "fast")))
        self.quality_combo.setCurrentIndex(1)
        self._select(self.quality_combo, app_config.get("render_quality", "balanced"))
        viewer.add_row("Качество предпросмотра", "Детализация во время изменения тона мышью", self.quality_combo)
        self.interpolation_check = self._check(app_config.get("smooth_interpolation", True))
        viewer.add_row("Сглаживание", "Плавное масштабирование изображения", self.interpolation_check)
        self.wheel_zoom_check = self._check(app_config.get("wheel_zoom", True))
        viewer.add_row("Масштаб колёсиком", "Alt + колёсико переключает кадры", self.wheel_zoom_check)

        sensitivity_wrap = QtWidgets.QWidget()
        sensitivity_layout = QtWidgets.QVBoxLayout(sensitivity_wrap)
        sensitivity_layout.setContentsMargins(0, 0, 0, 0)
        self.sensitivity_label = QtWidgets.QLabel()
        self.sensitivity_label.setProperty("role", "caption")
        self.sensitivity_slider = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.sensitivity_slider.setAccessibleName("Чувствительность регулировки тона")
        self.sensitivity_slider.setMinimumWidth(128)
        self.sensitivity_slider.setRange(40, 200)
        self.sensitivity_slider.setValue(int(app_config.get("wl_sensitivity", 100)))
        self.sensitivity_slider.valueChanged.connect(self._update_sensitivity_label)
        sensitivity_layout.addWidget(self.sensitivity_label)
        sensitivity_layout.addWidget(self.sensitivity_slider)
        self._update_sensitivity_label(self.sensitivity_slider.value())
        viewer.add_row("Чувствительность регулировки", "Движение с зажатой правой кнопкой мыши", sensitivity_wrap)
        self._add_tab("Просмотр", viewer)

        notes = SettingsSection("Рабочие инструменты")
        self.note_color = QtGui.QColor(app_config.get("note_color", "#D97757"))
        if not self.note_color.isValid():
            self.note_color = QtGui.QColor("#D97757")
        self.note_color_button = QtWidgets.QPushButton()
        self.note_color_button.clicked.connect(self._pick_color)
        self._update_color_button()
        notes.add_row("Цвет текста", "Новые заметки на снимках", self.note_color_button)
        log_button = QtWidgets.QPushButton("Открыть журнал")
        log_button.clicked.connect(self._open_log)
        notes.add_row("Журнал Cadence", "Подробности ошибок загрузки", log_button)
        self._add_tab("Инструменты", notes)

        self.add_footer_button("Отмена", self.reject)
        self.add_footer_button("Сохранить", self._on_accepted, "primary").setDefault(True)
        self.theme_buttons.get(current_theme, self.theme_buttons["light"]).setFocus()

    def _add_tab(self, label, content):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        document = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(document)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.addWidget(content)
        layout.addStretch()
        scroll.setWidget(document)
        self.tabs.addTab(scroll, label)

    @staticmethod
    def _combo(options):
        combo = QtWidgets.QComboBox()
        for label, value in options:
            combo.addItem(label, value)
        return combo

    @staticmethod
    def _select(combo, value):
        index = combo.findData(value)
        if index != -1:
            combo.setCurrentIndex(index)

    @staticmethod
    def _check(checked):
        checkbox = QtWidgets.QCheckBox()
        checkbox.setChecked(bool(checked))
        checkbox.toggled.connect(lambda on: checkbox.setText("Включено" if on else "Выключено"))
        checkbox.setText("Включено" if checked else "Выключено")
        return checkbox

    def _update_sensitivity_label(self, value):
        self.sensitivity_label.setText(f"{value}%")

    def _pick_color(self):
        color = QtWidgets.QColorDialog.getColor(self.note_color, self, "Цвет пометок")
        if color.isValid():
            self.note_color = color
            self._update_color_button()

    def _update_color_button(self):
        self.note_color_button.setText(self.note_color.name().upper())
        self.note_color_button.setIcon(make_icon("pen-line", self.note_color.name(), 18))

    @staticmethod
    def _open_log():
        path = get_log_file()
        if path:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))

    def _on_accepted(self):
        theme = next(mode for mode, button in self.theme_buttons.items() if button.isChecked())
        font_size = self.font_combo.currentData()
        quality = self.quality_combo.currentData()
        self.app_config.update(
            theme_mode=theme, dark_theme=theme == "dark", font_size=font_size, large_ui=font_size > 15,
            show_image_metadata=self.metadata_check.isChecked(),
            render_quality=quality, low_quality=quality == "fast",
            smooth_interpolation=self.interpolation_check.isChecked(),
            wheel_zoom=self.wheel_zoom_check.isChecked(),
            wl_sensitivity=self.sensitivity_slider.value(), note_color=self.note_color.name(),
        )
        self.settingsChanged.emit(self.app_config)
        self.accept()

