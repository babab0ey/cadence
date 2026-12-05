"""Keyboard-accessible controls for the viewer shell."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from core.utils import DICOM_PRESETS
from resources.design_tokens import theme_tokens
from resources.icons import make_icon
from tools.tool_manager import ToolManager


PERMANENT_PRIMARY_ORDER = ("info", "open_folder", "adjustments", "zoom", "focus")
_PRIMARY = {
    "info": ("info", "Пациент", "Информация о пациенте", "Ctrl+I"),
    "open_folder": ("folder-open", "Открыть папку", "Открыть папку с исследованием", "Ctrl+Shift+O"),
    "adjustments": ("contrast", "Тон", "Яркость, контраст и негатив", ""),
    "zoom": ("zoom-in", "", "Изменить масштаб", ""),
    "focus": ("maximize-2", "", "Во весь экран", "F11"),
}
_TOOLS = (
    (ToolManager.TOOL_NONE, "mouse-pointer-2", "Курсор", "Esc"),
    (ToolManager.TOOL_RULER, "ruler", "Линейка", "Alt+R"),
    (ToolManager.TOOL_ANGLE, "drafting-compass", "Угол", "Alt+A"),
    (ToolManager.TOOL_ROI, "scan", "Область интереса", "Alt+O"),
    (ToolManager.TOOL_PEN, "pen-line", "Перо", "Alt+P"),
    (ToolManager.TOOL_NOTE, "notebook-pen", "Заметка", "Alt+N"),
)
_COMMANDS = {
    "open_file": ("file-plus-2", "Открыть файл", "Ctrl+O"),
    "copy": ("copy", "Копировать снимок", ""),
    "copy_all": ("copy-grid", "Копировать все снимки с экрана", "Ctrl+Shift+C"),
    "export": ("save", "Сохранить снимок", "Ctrl+S"),
    "settings": ("settings", "Настройки", "Ctrl+,"),
    "undo": ("undo-2", "Отменить", "Ctrl+Z"),
    "redo": ("redo-2", "Повторить", "Ctrl+Y"),
    "rotate": ("rotate-cw", "Повернуть на 90°", "Ctrl+R"),
    "flip_h": ("flip-horizontal-2", "Отразить по горизонтали", "Ctrl+H"),
    "flip_v": ("flip-vertical-2", "Отразить по вертикали", "Ctrl+Shift+V"),
    "zoom_in": ("zoom-in", "Увеличить", "Ctrl++"),
    "zoom_out": ("zoom-out", "Уменьшить", "Ctrl+-"),
    "reset_view": ("maximize", "Вписать в окно", "Ctrl+0"),
    "clear_drawings": ("eraser", "Стереть все пометки", ""),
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
        self._layout.setSpacing(4)
        self._commands = {}
        self._shortcuts = []

        for key in PERMANENT_PRIMARY_ORDER:
            icon, caption, label, keys = _PRIMARY[key]
            button = self._button(icon, self._tooltip(label, keys), caption, primary=key == "open_folder")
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
            self._view_button(action, icon, label)
        self.set_current_mode(0)

        self._separator()
        self.tool_group = QtGui.QActionGroup(self)
        self.tool_actions = {}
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
            if tool in (ToolManager.TOOL_ANGLE, ToolManager.TOOL_ROI, ToolManager.TOOL_PEN, ToolManager.TOOL_NOTE):
                self._wide_buttons.append(button)
        self.set_tool_for_visible_views(ToolManager.TOOL_NONE)

        self.tools_button = self._button("drafting-compass", "Измерения и пометки", "Инструменты")
        self.tools_button.clicked.connect(self._show_tools_menu)
        self._layout.addStretch(1)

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
        action.toggled.connect(button.setChecked)
        return button

    def _action(self, icon, text):
        action = QtGui.QAction(text, self)
        self._icon_targets.append((action, icon, False))
        return action

    def _separator(self):
        separator = QtWidgets.QFrame(self)
        separator.setObjectName("toolbarSeparator")
        self._layout.addSpacing(4)
        self._layout.addWidget(separator)
        self._layout.addSpacing(4)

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
        for key in ("zoom_in", "zoom_out", "reset_view"):
            menu.addAction(self._commands[key])
        self._popup(menu, anchor)

    def _show_tools_menu(self):
        menu = self._menu(self.tools_button)
        for action in self.tool_actions.values():
            menu.addAction(action)
        self._popup(menu, self.tools_button)

    def _show_more_menu(self):
        menu = self._menu(self.more_button)
        for group in (
            ("open_file", "copy_all", "copy", "export"),
            ("undo", "redo", "rotate", "flip_h", "flip_v"),
            ("clear_drawings", "clear_active", "clear_all"),
            ("toggle_theme", "help"),
        ):
            if not menu.isEmpty():
                menu.addSeparator()
            for key in group:
                menu.addAction(self._commands[key])
        presets = menu.addMenu("Предустановки окна DICOM")
        for index, name in enumerate(DICOM_PRESETS):
            presets.addAction(name, lambda i=index: self.presetChanged.emit(i))
        self._popup(menu, self.more_button)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_state()

    def _update_responsive_state(self):
        if not hasattr(self, "tools_button"):
            return
        compact = self.width() < 1100
        if self._compact != compact:
            self._compact = compact
            self._primary_buttons["open_folder"].setText("Папка" if compact else "Открыть папку")
            self._set_button_caption(self.tools_button, "" if compact else "Инструменты")
            self._set_button_caption(self._copy_button, "" if compact else "Копировать")
        copy_all_compact = self.width() < 1160
        if self._copy_all_compact != copy_all_compact:
            self._copy_all_compact = copy_all_compact
            self._set_button_caption(self._copy_all_button, "" if copy_all_compact else "Копировать все")
        for button in (*self._primary_buttons.values(), self.tools_button, self._copy_button, self._copy_all_button):
            if button.text():
                required = button.fontMetrics().horizontalAdvance(button.text()) + 52
                button.setMinimumWidth(required)
            else:
                button.setMinimumWidth(40)
        wide = self.width() >= (1480 if self.fontMetrics().height() >= 21 else 1360)
        for button in self._wide_buttons:
            button.setVisible(wide)
        self.tools_button.setVisible(not wide)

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

    def selected_tool(self):
        action = self.tool_group.checkedAction()
        return action.data() if action else ToolManager.TOOL_NONE

    def update_toolbar_icons(self):
        tokens = theme_tokens(self.is_dark_theme)
        for target, name, primary in self._icon_targets:
            color = tokens["text_on_accent"] if primary else tokens["text_primary"]
            target.setIcon(make_icon(name, color, 18))
