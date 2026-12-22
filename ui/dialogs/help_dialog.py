"""Concise mouse and keyboard guide for a non-technical user."""

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtCore import Qt

from resources.design_tokens import theme_tokens
from resources.icons import make_pixmap
from ui.dialogs.base_dialog import ViewerDialog


class HelpRow(QtWidgets.QFrame):
    def __init__(self, icon, action, explanation, dark=False, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 7, 0, 7)
        layout.setSpacing(12)
        icon_label = QtWidgets.QLabel()
        icon_label.setFixedSize(32, 32)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(make_pixmap(icon, theme_tokens(dark)["accent"], 22))
        layout.addWidget(icon_label)
        text = QtWidgets.QVBoxLayout()
        text.setSpacing(2)
        title = QtWidgets.QLabel(action)
        title.setWordWrap(True)
        text.addWidget(title)
        detail = QtWidgets.QLabel(explanation)
        detail.setProperty("role", "caption")
        detail.setWordWrap(True)
        text.addWidget(detail)
        layout.addLayout(text, 1)


class HelpDialog(ViewerDialog):
    def __init__(self, parent=None):
        dark = bool(getattr(parent, "is_dark_theme", False))
        super().__init__("Как пользоваться", "Главные действия мышью и клавиатурой", dark, parent)
        self.setMinimumSize(540, 440)
        self.resize(620, 540)

        scroll = QtWidgets.QScrollArea()
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        start = self._section("Как вставить снимки в Word")
        for args in (
            ("folder-open", "1. Откройте папку", "Выберите папку одного исследования. Кнопки 1, 2 и 4 меняют число окон."),
            ("copy", "2. Нажмите на снимок и выберите «Копировать»", "Для общей картинки нажмите «Копировать все». Проверьте имена файлов и пометки."),
            ("file-image", "3. Вставьте в документ", "В Word поставьте курсор на нужную строку и нажмите Ctrl+V или кнопку «Вставить»."),
        ):
            start.layout().addWidget(HelpRow(*args, dark, start))
        layout.addWidget(start)
        gestures = self._section("Мышь и тачпад")
        for args in (
            ("mouse", "Колёсико мыши", "Изменить масштаб снимка"),
            ("contrast", "Правая кнопка + движение ← →", "Изменить контраст"),
            ("contrast", "Правая кнопка + движение ↑ ↓", "Изменить яркость"),
            ("maximize-2", "Двойной щелчок", "Открыть снимок во весь экран или вернуться назад"),
            ("move", "Сдвиг", "Увеличьте снимок кнопкой +. Нажмите «Сдвиг» и потяните за снимок. Для выхода нажмите «Готово»."),
            ("maximize", "Вписать", "Вернуть выбранный снимок целиком, сохранив поворот."),
        ):
            gestures.layout().addWidget(HelpRow(*args, dark, gestures))
        layout.addWidget(gestures)

        keyboard = self._section("Клавиатура")
        for args in (
            ("keyboard", "Esc", "Выйти из полноэкранного просмотра"),
            ("keyboard", "Alt + колёсико", "Предыдущий или следующий кадр"),
            ("folder-open", "Ctrl + Shift + O", "Открыть папку с исследованием"),
            ("copy", "Ctrl + C", "Кликните по снимку, чтобы скопировать весь текущий кадр"),
            ("copy-grid", "Ctrl + Shift + C", "Скопировать текущую раскладку одной картинкой"),
            ("info", "Ctrl + I", "Открыть информацию о пациенте"),
        ):
            keyboard.layout().addWidget(HelpRow(*args, dark, keyboard))
        layout.addWidget(keyboard)

        measurements = self._section("Измерения и пометки")
        for args in (
            ("ruler", "Линейка", "Проведите линию. Без шага пикселей результат указан в px. Пометка «детектор» означает размер на детекторе."),
            ("drafting-compass", "Угол", "Измерить угол по трём точкам"),
            ("scan", "Прямоугольник или эллипс", "Площадь по пикселям внутри контура. Для серых снимков показаны среднее, отклонение и пределы. Сохранить фрагмент можно через меню «…»."),
            ("info", "Единицы измерения", "Значения зависят от метаданных снимка. Cadence не проходил клиническую валидацию."),
            ("pen-line", "Перо и заметка", "Оставить визуальную или текстовую пометку"),
        ):
            measurements.layout().addWidget(HelpRow(*args, dark, measurements))
        layout.addWidget(measurements)
        layout.addStretch()
        scroll.setWidget(body)
        self.content_layout.addWidget(scroll)
        close = self.add_footer_button("Понятно", self.accept, "primary", "check")
        close.setDefault(True)

    @staticmethod
    def _section(title):
        card = QtWidgets.QFrame()
        card.setObjectName("sectionCard")
        layout = QtWidgets.QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(2)
        heading = QtWidgets.QLabel(title)
        heading.setProperty("role", "sectionTitle")
        layout.addWidget(heading)
        return card
