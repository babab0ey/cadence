"""Patient information dialog optimized for copying into documents."""

import os

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from resources.design_tokens import GEOMETRY, theme_tokens
from resources.icons import make_icon
from ui.dialogs.base_dialog import ViewerDialog


class PatientField(QtWidgets.QFrame):
    copied = QtCore.pyqtSignal(str)

    def __init__(self, label, value, dark=False, parent=None):
        super().__init__(parent)
        self.label_text = str(label)
        self.value_text = str(value or "—")
        self.dark = dark
        self.setMouseTracking(True)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(8)
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(2)
        label_widget = QtWidgets.QLabel(self.label_text)
        label_widget.setProperty("role", "caption")
        column.addWidget(label_widget)
        self.value_label = QtWidgets.QLabel(self.value_text)
        self.value_label.setTextFormat(Qt.TextFormat.PlainText)
        self.value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.value_label.setWordWrap(True)
        column.addWidget(self.value_label)
        layout.addLayout(column, 1)
        self.copy_button = QtWidgets.QToolButton()
        self.copy_button.setProperty("buttonStyle", "ghost")
        self.copy_button.setProperty("iconOnly", True)
        self.copy_button.setToolTip(f"Копировать поле «{self.label_text}»")
        self.copy_button.setIcon(make_icon("copy", theme_tokens(dark)["text_secondary"], 18))
        self.copy_button.setIconSize(QtCore.QSize(18, 18))
        self.copy_button.clicked.connect(self.copy_value)
        self.copy_button.setAccessibleName(f"Копировать поле {self.label_text}")
        layout.addWidget(self.copy_button)

    def copy_value(self):
        QtWidgets.QApplication.clipboard().setText(self.value_text)
        self.copy_button.setIcon(make_icon("check", "#4CAF82", 18))
        self.copied.emit(self.label_text)
        QtCore.QTimer.singleShot(800, self._restore_copy_icon)

    def _restore_copy_icon(self):
        self.copy_button.setIcon(make_icon("copy", theme_tokens(self.dark)["text_secondary"], 18))


class DicomInfoDialog(ViewerDialog):
    def __init__(self, view_index, vd, current_zoom, brightness, contrast, negative_mode, is_dark_theme, parent=None):
        filename = os.path.basename(vd.file_path or "Файл не выбран")
        super().__init__(
            "Информация о пациенте",
            f"Снимок {view_index + 1} · {filename}",
            is_dark_theme,
            parent,
        )
        self.setMinimumSize(612, 420)
        self.resize(688, 566)
        self._sections = self._build_sections(vd, current_zoom, brightness, contrast, negative_mode)
        self._plain_text = self._make_plain_text()
        self._report_text = self._make_report_text()

        scroll = QtWidgets.QScrollArea()
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        body = QtWidgets.QWidget()
        body_layout = QtWidgets.QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)
        for section_name, fields in self._sections:
            body_layout.addWidget(self._section_card(section_name, fields, is_dark_theme))
        body_layout.addStretch()
        scroll.setWidget(body)
        tabs = QtWidgets.QTabWidget()
        tabs.setDocumentMode(True)
        tabs.addTab(self._report_copy_card(), "Для отчёта")
        tabs.addTab(scroll, "Все сведения")
        self.content_layout.addWidget(tabs)

        close_button = self.add_footer_button("Закрыть", self.accept, "secondary")
        close_button.setToolTip("Закрыть окно информации")
        self.copy_report_button = self.add_footer_button(
            "Копировать для отчёта", self.copy_report, "primary", "copy"
        )
        self.copy_report_button.setToolTip("Копировать данные от пациента до учреждения")
        self.copy_all_button = self.add_footer_button("Копировать всё", self.copy_all, "primary", "copy")
        def select_tab(index):
            self.copy_report_button.setVisible(index == 0)
            self.copy_all_button.setVisible(index == 1)
            (self.copy_all_button if index else self.copy_report_button).setDefault(True)
        tabs.currentChanged.connect(select_tab)
        select_tab(0)
        self.report_text_edit.setFocus()

    @staticmethod
    def _build_sections(vd, zoom, brightness, contrast, negative):
        return (
            ("Пациент", (
                ("ФИО", vd.patient_name),
                ("Идентификатор", vd.patient_id),
                ("Дата рождения", vd.patient_birth_date),
                ("Пол", vd.patient_sex),
            )),
            ("Исследование", (
                ("Дата", vd.study_date),
                ("Время", vd.study_time),
                ("Описание", vd.study_description),
                ("Вид исследования", vd.modality),
                ("Область тела", f"{vd.body_part} {vd.view_position}".strip()),
                ("Учреждение", vd.institution_name),
            )),
            ("Серия", (
                ("Описание серии", vd.series_description or "—"),
                ("Имя файла", os.path.basename(vd.file_path or "—")),
                ("Количество кадров", vd.number_of_frames),
                ("Шаг по строкам × столбцам",
                 (f"{vd.pixel_spacing[0]:g} × {vd.pixel_spacing[1]:g} мм" +
                  (" (детектор)" if vd.spacing_source == "detector" else "")) if vd.pixel_spacing else "Не указан"),
                ("Яркость / Контраст", f"{brightness} / {contrast:.2f}"),
                ("Масштаб", f"{zoom:.2f}×"),
                ("Негатив", "Включён" if negative else "Выключен"),
            )),
            ("Оборудование", (
                ("Производитель", getattr(vd, "manufacturer", "N/A")),
                ("Модель", getattr(vd, "equipment_model", "N/A")),
                ("Рабочая станция", getattr(vd, "station_name", "N/A")),
            )),
        )

    def _section_card(self, title, fields, dark):
        card = QtWidgets.QFrame()
        card.setObjectName("sectionCard")
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)
        heading = QtWidgets.QLabel(title)
        heading.setProperty("role", "sectionTitle")
        layout.addWidget(heading)
        for label, value in fields:
            layout.addWidget(PatientField(label, value, dark, card))
        return card

    def _report_copy_card(self):
        card = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(8)
        self.report_text_edit = QtWidgets.QPlainTextEdit(self._report_text)
        self.report_text_edit.setObjectName("reportCopyArea")
        self.report_text_edit.setReadOnly(True)
        self.report_text_edit.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.report_text_edit.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.report_text_edit.setAccessibleName("Данные пациента для копирования в отчёт")
        layout.addWidget(self.report_text_edit, 1)
        hint = QtWidgets.QLabel("Выделите нужные строки и нажмите Ctrl+C")
        hint.setProperty("role", "caption")
        layout.addWidget(hint)
        return card

    def _make_plain_text(self):
        lines = []
        for section, fields in self._sections:
            if lines and section != "Исследование":
                lines.append("")
            lines.append(section)
            lines.extend(f"{label}: {value}" for label, value in fields)
        return "\n".join(lines)

    def _make_report_text(self):
        lines = []
        for section, fields in self._sections[:2]:
            if lines and section != "Исследование":
                lines.append("")
            lines.append(section)
            lines.extend(f"{label}: {value}" for label, value in fields)
        return "\n".join(lines)

    def copy_report(self):
        QtWidgets.QApplication.clipboard().setText(self._report_text)
        self.copy_report_button.setText("Скопировано")
        self.copy_report_button.setIcon(make_icon("check", theme_tokens(self.dark)["text_on_accent"], 18))
        QtCore.QTimer.singleShot(800, self._restore_copy_report)

    def _restore_copy_report(self):
        self.copy_report_button.setText("Копировать для отчёта")
        self.copy_report_button.setIcon(make_icon("copy", theme_tokens(self.dark)["text_on_accent"], 18))

    def copy_all(self):
        QtWidgets.QApplication.clipboard().setText(self._plain_text)
        self.copy_all_button.setText("Скопировано")
        self.copy_all_button.setIcon(make_icon("check", theme_tokens(self.dark)["text_on_accent"], 18))
        QtCore.QTimer.singleShot(800, self._restore_copy_all)

    def _restore_copy_all(self):
        self.copy_all_button.setText("Копировать всё")
        self.copy_all_button.setIcon(make_icon("copy", theme_tokens(self.dark)["text_on_accent"], 18))
