"""Keyboard-accessible controls for the viewer shell."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from core.utils import DICOM_PRESETS
from resources.design_tokens import theme_tokens
from resources.icons import make_icon
from tools.tool_manager import ToolManager


PERMANENT_PRIMARY_ORDER = ("info", "open_folder", "adjustments", "zoom", "focus")
_PRIMARY = {
    "info": ("user-round", "Пациент", "Информация о пациенте", "Ctrl+I"),
    "open_folder": ("folder-open", "Открыть папку", "Открыть папку с исследованием", "Ctrl+Shift+O"),
    "adjustments": ("contrast", "Яркость", "Яркость, контраст и негатив", ""),
    "zoom": ("zoom-in", "", "Изменить масштаб", ""),
    "focus": ("maximize-2", "", "Во весь экран", "F11"),
}
_TOOLS = (
    (ToolManager.TOOL_NONE, "mouse-pointer-2", "Курсор", "Esc"),
    ("pan", "move", "Сдвиг", "Alt+M"),
    (ToolManager.TOOL_RULER, "ruler", "Линейка", "Alt+R"),
    (ToolManager.TOOL_ANGLE, "drafting-compass", "Угол", "Alt+A"),
    (ToolManager.TOOL_ROI, "scan", "Прямоугольная область", "Alt+O"),
    (ToolManager.TOOL_ROI_ELLIPSE, "ellipse-roi", "Эллипс", "Alt+E"),
    (ToolManager.TOOL_PEN, "pen-line", "Перо", "Alt+P"),
    (ToolManager.TOOL_NOTE, "notebook-pen", "Заметка", "Alt+N"),
)
_COMMANDS = {
    "open_file": ("file-plus-2", "Открыть файл", "Ctrl+O"),
    "copy": ("copy", "Копировать снимок", ""),
    "copy_all": ("copy-grid", "Копировать все снимки с экрана", "Ctrl+Shift+C"),
    "export_roi": ("download", "Сохранить фрагмент последней области", ""),
    "export": ("save", "Сохранить снимок", "Ctrl+S"),
    "settings": ("settings", "Настройки", "Ctrl+,"),
    "undo": ("undo-2", "Отменить", "Ctrl+Z"),
    "redo": ("redo-2", "Повторить", "Ctrl+Y"),
    "rotate": ("rotate-cw", "Повернуть все на 90°", "Ctrl+R"),
    "flip_h": ("flip-horizontal-2", "Отразить по горизонтали", "Ctrl+H"),
    "flip_v": ("flip-vertical-2", "Отразить по вертикали", "Ctrl+Shift+V"),
    "actual_size": ("scan", "Выбранный снимок 1:1", "Ctrl+1"),
    "zoom_in": ("zoom-in", "Увеличить все", "Ctrl++"),
    "zoom_out": ("zoom-out", "Уменьшить все", "Ctrl+-"),
    "reset_view": ("maximize", "Сбросить масштаб и поворот всех снимков", "Ctrl+0"),
    "clear_drawings": ("eraser", "Стереть пометки на всех снимках", ""),
    "clear_active": ("x", "Освободить активное окно", ""),
    "clear_all": ("trash-2", "Закрыть исследование", ""),
    "toggle_theme": ("moon", "Сменить тему", ""),
    "help": ("circle-help", "Как пользоваться", "F1"),
}


class TopToolbar(QtWidgets.QToolBar):
    modeChanged = QtCore.pyqtSignal(int)
    toolChanged = QtCore.pyqtSignal(str)
    presetChanged = QtCore.pyqtSignal(int)
    actionTriggered = QtCore.pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__("Основные действия", parent)
        self.setMovable(False)
        self.setFloatable(False)
        self.setObjectName("mainToolbar")
        self.is_dark_theme = False
        self._primary_buttons = {}
        self._icon_targets = []
        self._wide_buttons = []
        self._compact = None
        self._copy_all_compact = None

    def build_toolbar(self):
        surface = QtWidgets.QWidget(self)
        surface.setObjectName("toolbarSurface")
        self.addWidget(surface)
        self._layout = QtWidgets.QHBoxLayout(surface)
        self._layout.setContentsMargins(12, 4, 12, 4)
        self._layout.setSpacing(5)
        surface.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self._layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
        self._commands = {}
        self._shortcuts = []

        for key in PERMANENT_PRIMARY_ORDER:
            icon, caption, label, keys = _PRIMARY[key]
            button = self._button(icon, self._tooltip(label, keys), caption, primary=False)
            button.setObjectName(f"primaryAction_{key}")
            self._primary_buttons[key] = button
            handler = self._show_zoom_menu if key == "zoom" else lambda _checked=False, name=key: self.actionTriggered.emit(name)
            button.clicked.connect(handler)
            if keys and key != "focus":
                self._bind_shortcut(keys, button.click)

        for key, (icon, label, keys) in _COMMANDS.items():
            action = self._action(icon, label)
            self._commands[key] = action
            action.triggered.connect(lambda _checked=False, name=key: self.actionTriggered.emit(name))
            if keys:
                action.setShortcut(QtGui.QKeySequence(keys))
                self.window().addAction(action)

        self._separator()
        self.segment = QtWidgets.QFrame()
        self.segment.setObjectName("layouts")
        self.segment_layout = QtWidgets.QHBoxLayout(self.segment)
        self.segment_layout.setContentsMargins(3, 3, 3, 3)
        self.segment_layout.setSpacing(1)
        self._layout.addWidget(self.segment)
        self.mode_buttons = []
        self.mode_group = QtGui.QActionGroup(self)
        self.mode_actions = []
        for index, (icon, label) in enumerate((
            ("square", "Один снимок"),
            ("columns-2", "Два снимка"),
            ("grid-2x2", "Четыре снимка"),
        )):
            action = self._action(icon, label)
            action.setCheckable(True)
            action.setData(index)
            action.triggered.connect(lambda _checked=False, i=index: self.modeChanged.emit(i))
            self.mode_group.addAction(action)
            self.mode_actions.append(action)
            b = self._view_button(action, icon, label, str(1 << index))
            b.setAccessibleName(label)
            self.mode_buttons.append(b)
            self.segment_layout.addWidget(b)
        self.set_current_mode(0)

        self._separator()
        self.tool_group = QtGui.QActionGroup(self)
        self.tool_actions = {}
        self.tool_buttons = {}
        for tool, icon, label, keys in _TOOLS:
            action = self._action(icon, label)
            action.setData(tool)
            action.setCheckable(True)
            if tool != ToolManager.TOOL_NONE:
                action.setShortcut(QtGui.QKeySequence(keys))
                self.window().addAction(action)
            action.triggered.connect(lambda checked, name=tool: self.toolChanged.emit(name) if checked else None)
            self.tool_group.addAction(action)
            self.tool_actions[tool] = action
            button = self._view_button(action, icon, self._tooltip(label, keys))
            self.tool_buttons[tool] = button
            if tool in ("pan", ToolManager.TOOL_ROI_ELLIPSE, ToolManager.TOOL_ANGLE, ToolManager.TOOL_ROI, ToolManager.TOOL_PEN, ToolManager.TOOL_NOTE):
                self._wide_buttons.append(button)
        self.set_tool_for_visible_views(ToolManager.TOOL_NONE)

        self.tools_button = self._button("pen-line", "Измерения и пометки", "Инструменты")
        self.tools_button.clicked.connect(self._show_tools_menu)
        self.undo_button = self._view_button(self._commands["undo"], "undo-2", "Отменить пометку · Ctrl+Z")
        self._layout.addStretch(1)
        self.ai_button = self._button("scan", "ИИ-анализ ОГК и маммографии · Ctrl+Shift+I", "ИИ-анализ")
        self.ai_button.setObjectName("cxrAnalysis")
        self.ai_button.clicked.connect(lambda: self.actionTriggered.emit("cxr"))
        self._bind_shortcut("Ctrl+Shift+I", self.ai_button.click)

        captions = {"copy_all": "Копировать все", "copy": "Копировать", "settings": ""}
        for key in captions:
            icon, label, keys = _COMMANDS[key]
            caption = captions[key]
            tooltip = self._tooltip(label, "Ctrl+C" if key == "copy" else keys)
            button = self._view_button(self._commands[key], icon, tooltip, caption)
            button.setObjectName(f"toolbar_{key}")
            button.setAccessibleName(label)
            if key == "copy":
                self._copy_button = button
            if key == "copy_all":
                self._copy_all_button = button
        self.more_button = self._button("ellipsis", "Файлы, преобразования и справка")
        self.more_button.setObjectName("moreButton")
        self.more_button.clicked.connect(self._show_more_menu)
        self._copy_button.setProperty("buttonStyle", "primary")
        self.update_toolbar_icons()
        self._update_responsive_state()

    def _bind_shortcut(self, keys, handler):
        self._shortcuts.append(QtGui.QShortcut(QtGui.QKeySequence(keys), self.window(), handler))

    @staticmethod
    def _tooltip(label, keys):
        return f"{label} · {keys}" if keys else label

    def _button(self, icon, tooltip, caption="", primary=False):
        button = QtWidgets.QToolButton(self)
        button.setText(caption)
        button.setToolTip(tooltip)
        button.setAccessibleName(caption or tooltip)
        button.setProperty("buttonStyle", "primary" if primary else "ghost")
        button.setProperty("iconOnly", not caption)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if caption else Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setIconSize(QtCore.QSize(18, 18))
        self._layout.addWidget(button)
        self._icon_targets.append((button, icon, primary))
        return button

    def _view_button(self, action, icon, tooltip, caption=""):
        button = self._button(icon, tooltip, caption)
        button.setCheckable(action.isCheckable())
        button.clicked.connect(action.trigger)
        if action.isCheckable():
            button.clicked.connect(lambda: button.setChecked(action.isChecked()))
        action.toggled.connect(button.setChecked)
        return button

    def _action(self, icon, text):
        action = QtGui.QAction(text, self)
        self._icon_targets.append((action, icon, False))
        return action

    def _separator(self):
        separator = QtWidgets.QFrame(self)
        separator.setObjectName("toolbarSeparator")
        self._layout.addWidget(separator)

    def _menu(self, anchor):
        menu = QtWidgets.QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.aboutToHide.connect(menu.deleteLater)
        return menu

    @staticmethod
    def _popup(menu, anchor):
        menu.popup(anchor.mapToGlobal(QtCore.QPoint(0, anchor.height() + 4)))

    def _show_zoom_menu(self):
        anchor = self._primary_buttons["zoom"]
        menu = self._menu(anchor)
        for key in ("actual_size", "zoom_in", "zoom_out", "reset_view"):
            menu.addAction(self._commands[key])
        self._popup(menu, anchor)

    def _show_tools_menu(self):
        self.tools_button.setChecked(self.selected_tool() != ToolManager.TOOL_NONE)
        menu = self._menu(self.tools_button)
        for action in self.tool_actions.values():
            menu.addAction(action)
        self._popup(menu, self.tools_button)

    def _show_more_menu(self):
        menu = self._menu(self.more_button)
        menu.addAction("ИИ-анализ ОГК и маммографии", self.ai_button.click)
        for key in ("open_file", "export", "export_roi"):
            menu.addAction(self._commands[key])
        menu.addSeparator()
        for key in ("undo", "redo", "rotate"):
            menu.addAction(self._commands[key])
        flips = menu.addMenu("Отразить снимки")
        for key in ("flip_h", "flip_v"):
            flips.addAction(self._commands[key])
        presets = menu.addMenu("Предустановки окна DICOM")
        for index, name in enumerate(DICOM_PRESETS):
            presets.addAction(name, lambda i=index: self.presetChanged.emit(i))
        menu.addSeparator()
        for key in ("toggle_theme", "help"):
            menu.addAction(self._commands[key])
        clear = menu.addMenu("Очистить или закрыть")
        for key in ("clear_drawings", "clear_active", "clear_all"):
            clear.addAction(self._commands[key])
        self._popup(menu, self.more_button)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_state()

    def _update_responsive_state(self):
        if not hasattr(self, "tools_button"):
            return
        # Lay out from actual text metrics. The two copy actions keep their
        # labels before the less frequent tools on small, scaled displays.
        w = self.width()
        size = self.fontMetrics().height()
        wide = w >= (1540 if size >= 21 else 1410)
        self._compact = not wide
        pad = 3 if w < 1100 else 5
        self._layout.setSpacing(pad)
        self._layout.setContentsMargins(pad+3, 4, pad+3, 4)
        for button in self._wide_buttons:
            button.setVisible(wide)
        self.tools_button.setVisible(not wide)
        ruler = self.tool_buttons[ToolManager.TOOL_RULER]
        pointer = self.tool_buttons[ToolManager.TOOL_NONE]
        for button in (ruler, pointer, self.undo_button):
            button.show()

        def caption(button, label):
            if button.text() != label:
                self._set_button_caption(button, label)
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(label) + 41 if label else 42)

        info, folder, tone, zoom, focus = self._primary_buttons.values()
        caption(info, "Пациент")
        caption(folder, "Открыть папку")
        caption(tone, "Яркость")
        caption(self._copy_all_button, "Копировать все")
        caption(self._copy_button, "Копировать")
        caption(self.tools_button, "Инструменты")
        self.ai_button.setVisible(w >= 1024)
        caption(self.ai_button, "ИИ-анализ" if w >= 1280 else "ИИ")
        for i, button in enumerate(self.mode_buttons):
            caption(button, str(1 << i))
        self.segment.setFixedWidth(sum(b.width() for b in self.mode_buttons) + 10)

        def required():
            return self._layout.minimumSize().width() + 6

        for button, label in ((self.ai_button, "ИИ"), (folder, "Папка"), (ruler, None), (self.undo_button, None),
                              (self.tools_button, "Пометки"), (tone, ""), (self.tools_button, ""), (self._copy_all_button, "Все вместе"), (folder, ""),
                              (pointer, None), (info, ""), (self._copy_all_button, ""),
                              (self._copy_button, "")):
            if required() <= w:
                break
            if label is None:
                button.hide()
            else:
                caption(button, label)

    @staticmethod
    def _set_button_caption(button, caption):
        button.setText(caption)
        button.setProperty("iconOnly", not caption)
        style = Qt.ToolButtonStyle.ToolButtonTextBesideIcon if caption else Qt.ToolButtonStyle.ToolButtonIconOnly
        button.setToolButtonStyle(style)
        button.style().unpolish(button)
        button.style().polish(button)

    def set_current_mode(self, index):
        self.mode_actions[index].setChecked(True)

    def set_tool_for_visible_views(self, tool_name):
        self.tool_actions.get(tool_name, self.tool_actions[ToolManager.TOOL_NONE]).setChecked(True)
        if hasattr(self, "tools_button"):
            self.tools_button.setCheckable(tool_name != ToolManager.TOOL_NONE)
            self.tools_button.setChecked(tool_name != ToolManager.TOOL_NONE)
            self.tools_button.setIcon(self.tool_actions[tool_name].icon() if tool_name != ToolManager.TOOL_NONE
                                      else make_icon("pen-line", theme_tokens(self.is_dark_theme)["text_primary"], 18))

    def selected_tool(self):
        action = self.tool_group.checkedAction()
        return action.data() if action else ToolManager.TOOL_NONE

    def update_toolbar_icons(self):
        tokens = theme_tokens(self.is_dark_theme)
        for target, name, primary in self._icon_targets:
            color = tokens["text_on_accent"] if primary or target is self._copy_button else tokens["text_primary"]
            target.setIcon(make_icon(name, color, 18))
        self._update_responsive_state()
