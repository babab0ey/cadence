import os
import re
import math
from collections import defaultdict
from PyQt6 import QtWidgets, QtGui, QtCore
from PyQt6.QtCore import Qt

from core.workspace_manager import (
    MAX_VIEWS, create_empty_view_data, sort_files_for_mammo,
    distribute_files, determine_mode, supported_file_extension
)
from core.utils import SUPPORTED_EXTS, DICOM_EXTS, IMAGE_EXTS, JSON_EXTS, PIL_AVAILABLE, convert_numpy_to_qimage
from core.image_loader import (
    apply_adjustments_pipeline,
    create_window_level_preview,
    load_generic_file,
    update_brightness_contrast_only,
)
from core.errors import ViewerError, wrap_unexpected_error
from core.logging_config import get_log_file, get_logger
from core.tasks import FileLoadTask, StudyScanTask, SortedStudyFiles
from models.view_data import ViewData
from resources.design_tokens import GEOMETRY, build_stylesheet, theme_tokens, install_viewer_font
from resources.icons import make_icon
from tools.tool_manager import ToolManager
from ui.viewport import InteractiveGraphicsView
from ui.sidebar import SidebarWidget, StudyRoles
from ui.clipboard_grid import compose_image_grid, describe_frame
from ui.study_drag import StudyDrag
from ui.top_toolbar import TopToolbar
from ui.overlays import clear_overlay_items, update_image_overlay


logger = get_logger("main_window")


from ui.workflow import StudyWorkflow, TOOL_GUIDE


class DICOMViewer(StudyWorkflow, QtWidgets.QMainWindow):
    WINDOW_TITLE = "Просмотр снимков"

    def __init__(self, settings=None):
        install_viewer_font()
        super().__init__()
        self.setWindowTitle(self.WINDOW_TITLE)
        display = self.screen().availableGeometry()
        self.resize(min(1480, display.width() - 36), min(940, display.height() - 48))
        self._minimum_ui_size = QtCore.QSize(760, 476)
        self._settings_enabled = settings is not False
        self.settings = (
            settings
            if self._settings_enabled and settings is not None
            else QtCore.QSettings() if self._settings_enabled else None
        )
        self._is_closing = False
        self._study_title_context_active = False
        self.last_opened_folder = ""
        self.brightness = 0
        self.contrast = 1.0
        self.negative_mode = False
        self.focus_mode = False
        self._focus_view_index = None
        self._focus_restore_mode = None
        self._focus_restore_sidebar_visible = True
        self._focus_restore_toolbar_visible = True
        self._focus_restore_toggle_visible = True
        self._system_fullscreen_active = False
        self._system_fullscreen_started_focus = False
        self._fullscreen_restore_geometry = None
        self._fullscreen_restore_maximized = False
        self.is_dark_theme = False

        self.app_config = {
            'dark_theme': False,
            'theme_mode': 'light',
            'large_ui': False,
            'font_size': 15,
            'show_image_metadata': False,
            'low_quality': False,
            'render_quality': 'balanced',
            'smooth_interpolation': True,
            'wheel_zoom': True,
            'wl_sensitivity': 100,
            'note_color': '#D97757',
            'lang': 'ru'
        }

        if self._settings_enabled:
            self.is_dark_theme = self.settings.value(
                "appearance/dark_theme", False, type=bool
            )
            self.app_config["theme_mode"] = self.settings.value(
                "appearance/theme_mode", "dark" if self.is_dark_theme else "light", type=str
            )
            self.is_dark_theme = self._resolved_dark_theme(self.app_config["theme_mode"])
            self.app_config["dark_theme"] = self.is_dark_theme
            self.app_config["large_ui"] = self.settings.value("appearance/large_ui", False, type=bool)
            saved_font_size = self.settings.value(
                "appearance/font_size", 17, type=int
            )
            self.app_config["font_size"] = saved_font_size if saved_font_size in (15, 17, 19) else 15
            self.app_config["show_image_metadata"] = self.settings.value("viewer/show_metadata", False, type=bool)
            self.app_config["render_quality"] = self.settings.value("viewer/render_quality", "balanced", type=str)
            self.app_config["low_quality"] = self.app_config["render_quality"] == "fast"
            self.app_config["smooth_interpolation"] = self.settings.value("viewer/smooth_interpolation", True, type=bool)
            self.app_config["wheel_zoom"] = self.settings.value("controls/wheel_zoom", True, type=bool)
            self.app_config["wl_sensitivity"] = self.settings.value("controls/wl_sensitivity", 100, type=int)
            self.app_config["note_color"] = self.settings.value("annotations/note_color", "#D97757", type=str)
            self.last_opened_folder = self.settings.value(
                "files/last_folder", "", type=str
            )

        self.view_data = [ViewData() for _ in range(MAX_VIEWS)]
        self.last_active_view_index = 0
        restored_mode = (
            self.settings.value("view/layout_mode", 0, type=int)
            if self._settings_enabled
            else 0
        )
        self.current_mode_index = max(0, min(2, restored_mode))
        self.all_scenes = []
        self.all_views = []
        self.load_pool = QtCore.QThreadPool(self)
        # Two simultaneous decoders keep the interface responsive without
        # multiplying the peak memory of four large mammography images.
        self.load_pool.setMaxThreadCount(2)
        self.scan_pool = QtCore.QThreadPool(self)
        self.scan_pool.setMaxThreadCount(1)
        self._scan_token = 0
        self._next_load_token = 0
        self._pending_loads = {}
        self._active_load_token_by_view = {}
        self._batch_load_id = 0
        self._batch_load_state = None
        self._window_level_state = {}
        self._pending_window_level_view_index = None
        self._window_level_render_timer = QtCore.QTimer(self)
        self._window_level_render_timer.setSingleShot(True)
        self._window_level_render_timer.setInterval(16)
        self._window_level_render_timer.timeout.connect(self._render_pending_window_level)

        self._setup_central_widget()
        restored_sidebar_width = (
            self.settings.value("sidebar/width", 240, type=int)
            if self._settings_enabled else 240
        )
        restored_sidebar_collapsed = (
            self.settings.value("sidebar/collapsed", False, type=bool)
            if self._settings_enabled else False
        )
        self.sidebar.restore_state(restored_sidebar_width, restored_sidebar_collapsed)
        self.sidebar.collapsedChanged.connect(self._resize_sidebar)
        initial_sidebar_width = 48 if restored_sidebar_collapsed else self.sidebar.expanded_width
        self.splitter.setSizes([initial_sidebar_width, max(640, self.width() - initial_sidebar_width)])
        self.sidebar.resize(initial_sidebar_width, self.sidebar.height())
        self._create_view_widgets()
        self.study_drag = StudyDrag(
            self, [self.sidebar.list_view.viewport(), *(view.viewport() for view in self.all_views)],
            self._describe_study_drag, self._finish_study_drag,
        )
        self._setup_toolbar()
        self.toolbar.set_current_mode(self.current_mode_index)
        self._setup_layout_for_mode(self.current_mode_index)
        self.setAcceptDrops(True)
        self._setup_shortcuts()
        self.sidebar.filtered.connect(self._refresh_viewer_status)

        QtCore.QTimer.singleShot(0, self._set_initial_focus_and_border)
        self._apply_theme()
        QtWidgets.QApplication.styleHints().colorSchemeChanged.connect(self._on_system_color_scheme_changed)
        if self._settings_enabled:
            geometry = self.settings.value("window/geometry")
            if isinstance(geometry, QtCore.QByteArray) and not geometry.isEmpty():
                self.restoreGeometry(geometry)

    def showEvent(self, event):
        # Apply the responsive lower bound when the native window exists.  This
        # avoids Qt clamping a saved geometry against a temporary/offscreen
        # screen before the window is ever shown.
        if self.minimumSize() != self._minimum_ui_size:
            self.setMinimumSize(self._minimum_ui_size)
        super().showEvent(event)

    @staticmethod
    def _short_patient_name(value):
        text = re.sub(r"\s+", " ", str(value or "").replace("^", " ")).strip()
        if text.casefold() in {"", "n/a", "none", "неизвестно", "—"}:
            return ""
        parts = text.split()
        if len(parts) == 1:
            return parts[0]
        initials = "".join(f"{part[0].upper()}." for part in parts[1:3] if part)
        return f"{parts[0]} {initials}".strip()

    @staticmethod
    def _display_study_date(value):
        text = str(value or "").strip()
        digits = re.sub(r"\D", "", text)
        if len(digits) == 8:
            if digits[:4].isdigit() and 1900 <= int(digits[:4]) <= 2200:
                return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
            return f"{digits[4:]}-{digits[2:4]}-{digits[:2]}"
        return text if text.casefold() not in {"", "n/a", "none", "—"} else ""

    def _update_window_title(self):
        parts = []
        if self._study_title_context_active:
            loaded = self.view_data[self.last_active_view_index]
            if not loaded.file_path:
                loaded = None
            if loaded is not None:
                patient = self._short_patient_name(loaded.patient_name)
                date = self._display_study_date(loaded.study_date)
                if patient:
                    parts.append(patient)
                if date:
                    parts.append(date)
                if not parts and loaded.study_description not in ("", "N/A", "—"):
                    parts.append(str(loaded.study_description))
            if not parts and self.last_opened_folder:
                folder_name = os.path.basename(os.path.normpath(self.last_opened_folder))
                if folder_name:
                    parts.append(folder_name)
        self.setWindowTitle(" — ".join((self.WINDOW_TITLE, *parts)))

    @staticmethod
    def _resolved_dark_theme(theme_mode):
        if theme_mode == "dark":
            return True
        if theme_mode == "auto":
            try:
                return QtWidgets.QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
            except (AttributeError, TypeError):
                return False
        return False

    def _setup_central_widget(self):
        self.central_widget = QtWidgets.QWidget()
        self.central_widget.setObjectName("centralRoot")
        self.setCentralWidget(self.central_widget)
        self.main_layout = QtWidgets.QHBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.splitter = QtWidgets.QSplitter(Qt.Orientation.Horizontal, self.central_widget)
        self.splitter.setObjectName("mainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)
        self.main_layout.addWidget(self.splitter)

        # Sidebar
        self.sidebar = SidebarWidget()
        self.sidebar.viewSwapToSidebar.connect(self._handle_main_view_to_sidebar_drop)
        self.sidebar.externalPathsDropped.connect(self._handle_external_drop_paths)
        self.sidebar.fileActivated.connect(self._choose_file)
        self.splitter.addWidget(self.sidebar)
        # Compatibility name used by focus-mode restoration; the control now
        # lives inside the sidebar header instead of consuming a divider column.
        self.toggle_handle = self.sidebar.toggle_button

        # Viewport container (with padding around grid)
        self.viewport_container = QtWidgets.QWidget()
        viewport_layout = QtWidgets.QVBoxLayout(self.viewport_container)
        viewport_layout.setContentsMargins(7, 7, 7, 4)
        viewport_layout.setSpacing(4)

        self.stack = QtWidgets.QStackedWidget()
        viewport_layout.addWidget(self.stack, 1)
        self.viewer_footer = QtWidgets.QWidget(self.viewport_container)
        footer = QtWidgets.QHBoxLayout(self.viewer_footer)
        footer.setContentsMargins(4, 0, 4, 0)
        footer.setSpacing(3)
        self.viewer_status = QtWidgets.QLabel()
        self.viewer_status.setObjectName("viewerStatus")
        self.viewer_status.setTextFormat(Qt.TextFormat.PlainText)
        self.viewer_status.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self._setup_footer(footer)
        viewport_layout.addWidget(self.viewer_footer)
        self._notice_timer = QtCore.QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._refresh_viewer_status)
        self.splitter.addWidget(self.viewport_container)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(0, False)
        self.splitter.splitterMoved.connect(lambda _pos, _index: self.sidebar.remember_current_width())

        self.focus_controls = QtWidgets.QFrame(self.viewport_container)
        self.focus_controls.setObjectName("focusControls")
        focus_controls_layout = QtWidgets.QHBoxLayout(self.focus_controls)
        focus_controls_layout.setContentsMargins(2, 2, 2, 2)
        focus_controls_layout.setSpacing(6)

        self.focus_info_button = QtWidgets.QPushButton("Пациент")
        self.focus_info_button.setObjectName("focusInfoButton")
        self.focus_info_button.setToolTip("Информация о пациенте")
        self.focus_info_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.focus_info_button.setIcon(make_icon("info", "#F5F3EF", 20))
        self.focus_info_button.clicked.connect(self.show_study_info_dialog)
        focus_controls_layout.addWidget(self.focus_info_button)

        focus_copy_button = QtWidgets.QPushButton("Копировать")
        focus_copy_button.setProperty("buttonStyle", "ghost")
        focus_copy_button.setProperty("iconOnly", False)
        focus_copy_button.setToolTip("Копировать снимок · Ctrl+C")
        focus_copy_button.setAccessibleName("Копировать снимок")
        focus_copy_button.setIcon(make_icon("copy", "#F5F3EF", 18))
        focus_copy_button.clicked.connect(self.copy_active_image)
        focus_controls_layout.addWidget(focus_copy_button)

        self.focus_exit_button = QtWidgets.QPushButton("Назад")
        self.focus_exit_button.setObjectName("focusExitButton")
        self.focus_exit_button.setToolTip("Вернуться к предыдущей раскладке (Esc)")
        self.focus_exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.focus_exit_button.setIcon(make_icon("minimize-2", "#F5F3EF", 20))
        self.focus_exit_button.clicked.connect(self._exit_single_view_mode)
        focus_controls_layout.addWidget(self.focus_exit_button)
        footer.addWidget(self.focus_controls)
        self.focus_controls.hide()


    def _setup_toolbar(self):
        self.toolbar = TopToolbar(self)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)
        self.toolbar.build_toolbar()
        self.toolbar.modeChanged.connect(self._change_mode)
        self.toolbar.toolChanged.connect(self.set_tool_for_visible_views)
        self.toolbar.presetChanged.connect(self._apply_preset)
        self.toolbar.actionTriggered.connect(self._handle_toolbar_action)

    def _setup_shortcuts(self):
        QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Find, self, self._focus_search)
        fullscreen_shortcut = QtGui.QShortcut(QtGui.QKeySequence("F11"), self, self._toggle_system_fullscreen)
        fullscreen_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        escape_shortcut = QtGui.QShortcut(QtGui.QKeySequence("Escape"), self, self._handle_escape)
        escape_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._fullscreen_shortcut = fullscreen_shortcut
        self._escape_shortcut = escape_shortcut

    def _focus_search(self):
        if self.home and self.home.isVisible():
            return
        if self.focus_mode:
            self._exit_single_view_mode()
        if self.sidebar.is_collapsed:
            self.sidebar.set_collapsed(False)
        self.sidebar.search_bar.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.sidebar.search_bar.selectAll()

    def _handle_toolbar_action(self, action_name):
        if self.home and self.home.isVisible() and action_name not in ("open_folder", "open_file", "settings", "help", "toggle_theme"):
            return
        if action_name == "clear_drawings" and not self._allow_discard(range(MAX_VIEWS)):
            return
        if action_name == "clear_active" and not self._allow_discard([self.last_active_view_index]):
            return
        mapping = {
            "cxr": self._open_cxr,
            "open_file": self.open_file_for_active_view,
            "open_folder": self.open_folder,
            "clear_active": self.clear_active_view_data,
            "clear_all": self.close_study,
            "export": self.export_active_image,
            "export_roi": self.export_roi,
            "copy": self.copy_active_image,
            "copy_all": self.copy_visible_images,
            "info": self.show_study_info_dialog,
            "clear_drawings": self.clear_interactive_overlays,
            "actual_size": self._scale_active,
            "zoom_in": self.zoom_in,
            "zoom_out": self.zoom_out,
            "reset_view": self.reset_view,
            "rotate": self.rotate_image,
            "flip_h": self.flip_horizontal,
            "flip_v": self.flip_vertical,
            "adjustments": self.open_adjustment_dialog,
            "undo": self._undo_action,
            "redo": self._redo_action,
            "settings": self.open_settings,
            "help": self.open_help,
            "focus": self._toggle_system_fullscreen,
            "toggle_theme": self.toggle_theme,
        }
        handler = mapping.get(action_name)
        if handler:
            handler()

    def _change_mode(self, index):
        if index != self.current_mode_index:
            self._setup_layout_for_mode(index)
            self._autofill_visible_views_from_sidebar()
            self.toolbar.set_current_mode(index)

    def _autofill_visible_views_from_sidebar(self):
        """Fill newly visible empty viewports from the current study catalogue."""
        visible_indices = self._get_visible_indices()
        empty_indices = [
            index
            for index in visible_indices
            if not self.view_data[index].file_path
            and index not in self._active_load_token_by_view
        ]
        if not empty_indices:
            return
        occupied = {
            os.path.normcase(os.path.abspath(item.file_path))
            for item in self.view_data
            if item.file_path
        }
        occupied.update(
            os.path.normcase(os.path.abspath(context["file_path"]))
            for context in self._pending_loads.values()
            if not context.get("cancelled") and context.get("file_path")
        )
        candidates = []
        for file_path in self.sidebar.extra_files:
            normalized = os.path.normcase(os.path.abspath(file_path))
            if normalized not in occupied:
                occupied.add(normalized)
                candidates.append(file_path)
                if len(candidates) == len(empty_indices):
                    break
        for view_index, file_path in zip(empty_indices, candidates):
            self._start_file_load(file_path, view_index)

    def _default_open_directory(self):
        if self.last_opened_folder and os.path.isdir(self.last_opened_folder):
            return self.last_opened_folder
        return next(
            (
                os.path.dirname(view_data.file_path)
                for view_data in reversed(self.view_data)
                if view_data.file_path
                and os.path.exists(os.path.dirname(view_data.file_path))
            ),
            "",
        )

    def _save_settings(self):
        if not self._settings_enabled:
            return
        geometry = (
            self._fullscreen_restore_geometry
            if self._system_fullscreen_active and self._fullscreen_restore_geometry is not None
            else self.saveGeometry()
        )
        self.settings.setValue("appearance/dark_theme", self.is_dark_theme)
        self.settings.setValue("appearance/theme_mode", self.app_config.get("theme_mode", "dark" if self.is_dark_theme else "light"))
        self.settings.setValue("appearance/large_ui", self.app_config.get("large_ui", False))
        self.settings.setValue("appearance/font_size", self.app_config.get("font_size", 15))
        self.settings.setValue("viewer/show_metadata", self.app_config.get("show_image_metadata", False))
        self.settings.setValue("viewer/render_quality", self.app_config.get("render_quality", "balanced"))
        self.settings.setValue("viewer/smooth_interpolation", self.app_config.get("smooth_interpolation", True))
        self.settings.setValue("controls/wheel_zoom", self.app_config.get("wheel_zoom", True))
        self.settings.setValue("controls/wl_sensitivity", self.app_config.get("wl_sensitivity", 100))
        self.settings.setValue("annotations/note_color", self.app_config.get("note_color", "#D97757"))
        self.settings.setValue("files/last_folder", self.last_opened_folder)
        self.settings.setValue("window/geometry", geometry)
        self.sidebar.remember_current_width()
        self.settings.setValue("sidebar/width", self.sidebar.expanded_width)
        auto_folded = hasattr(self, "cxr_dock") and self.cxr_dock.restore_sidebar
        self.settings.setValue("sidebar/collapsed", self.sidebar.is_collapsed and not auto_folded)
        self.settings.setValue("view/layout_mode", self.current_mode_index)
        self.settings.sync()

    def _apply_preset(self, index):
        from core.utils import DICOM_PRESETS
        preset_val = tuple(DICOM_PRESETS.values())[index]
        idx = self.last_active_view_index
        if 0 <= idx < MAX_VIEWS:
            vd = self.view_data[idx]
            if not vd.is_loaded() or vd.file_type != "dicom":
                return
            if preset_val:
                vd.wc, vd.ww = preset_val
            else:
                vd.wc, vd.ww = vd.original_window
            try:
                apply_adjustments_pipeline(vd, self.brightness, self.contrast, self.negative_mode)
                self._update_single_view_display(idx)
            except BaseException as exc:
                self._show_load_error(wrap_unexpected_error(exc, vd.file_path or ""))

    def _undo_action(self):
        if 0 <= self.last_active_view_index < MAX_VIEWS:
            self.all_views[self.last_active_view_index].undo_stack.undo()

    def _redo_action(self):
        if 0 <= self.last_active_view_index < MAX_VIEWS:
            self.all_views[self.last_active_view_index].undo_stack.redo()

    def _handle_escape(self):
        if self.study_drag.cancel():
            return
        if self.focus_mode or self._system_fullscreen_active:
            self._exit_single_view_mode()
            return
        if hasattr(self.toolbar, "tool_actions") and ToolManager.TOOL_NONE in self.toolbar.tool_actions:
            self.toolbar.tool_actions[ToolManager.TOOL_NONE].setChecked(True)
            self.set_tool_for_visible_views(ToolManager.TOOL_NONE)

    def _toggle_single_view_for_view(self, view_object):
        view_index = self.get_view_index(view_object)
        if view_index == -1 or not self.view_data[view_index].is_loaded():
            return
        if self.focus_mode:
            self._exit_single_view_mode()
        else:
            self._enter_single_view_mode(view_index)

    def _enter_single_view_mode(self, view_index):
        if not (0 <= view_index < MAX_VIEWS):
            return
        focused_view = self.all_views[view_index]
        if not self.focus_mode:
            self._focus_restore_mode = self.current_mode_index
            self._focus_restore_sidebar_visible = self.sidebar.isVisible()
            self._focus_restore_toolbar_visible = self.toolbar.isVisible()
            self._focus_restore_toggle_visible = self.toggle_handle.isVisible()
        self.focus_mode = True
        self._focus_view_index = view_index
        self.last_active_view_index = view_index
        self.sidebar.hide()
        self.toggle_handle.hide()
        self.toolbar.hide()
        self._show_only_view(view_index)
        self.focus_controls.show()
        self._refresh_viewer_status()
        self.all_views[view_index].setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_only_view(self, view_index):
        while self.view_layout.count():
            item = self.view_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
        focused_view = self.all_views[view_index]
        # Span the complete 2x2 grid.  The previous layout may leave stretch
        # factors on its second row/column; a 1x1 cell would then occupy only
        # one quarter of the available viewport area.
        self.view_layout.addWidget(focused_view, 0, 0, 2, 2)
        focused_view.show()
        for index, view in enumerate(self.all_views):
            if index != view_index:
                view.hide()
        self._update_single_view_display(view_index, preserve_view=not focused_view.auto_fit)

    def _exit_single_view_mode(self):
        if self._system_fullscreen_active:
            self._leave_system_fullscreen()
        if not self.focus_mode:
            return
        restore_mode = self._focus_restore_mode if self._focus_restore_mode is not None else 0
        self.focus_mode = False
        self._focus_view_index = None
        self.focus_controls.hide()
        self.sidebar.setVisible(self._focus_restore_sidebar_visible)
        self.toggle_handle.setVisible(self._focus_restore_toggle_visible)
        self.toolbar.setVisible(self._focus_restore_toolbar_visible)
        self._setup_layout_for_mode(restore_mode)
        self._focus_restore_mode = None

    def _toggle_system_fullscreen(self):
        if self.home and self.home.isVisible():
            return
        if self._system_fullscreen_active:
            started_focus = self._system_fullscreen_started_focus
            self._leave_system_fullscreen()
            if started_focus:
                self._exit_single_view_mode()
            return

        self._system_fullscreen_started_focus = not self.focus_mode
        if not self.focus_mode:
            self._enter_single_view_mode(self.last_active_view_index)
        self._fullscreen_restore_geometry = self.saveGeometry()
        self._fullscreen_restore_maximized = self.isMaximized()
        self._system_fullscreen_active = True
        self.showFullScreen()
        self.focus_controls.show()
        self.focus_controls.raise_()
        QtCore.QTimer.singleShot(0, self._position_focus_overlays)

    def _leave_system_fullscreen(self):
        if not self._system_fullscreen_active:
            return
        self._system_fullscreen_active = False
        self.showNormal()
        if self._fullscreen_restore_geometry is not None:
            self.restoreGeometry(self._fullscreen_restore_geometry)
        if self._fullscreen_restore_maximized:
            self.showMaximized()
        self._fullscreen_restore_geometry = None
        self._fullscreen_restore_maximized = False
        self._system_fullscreen_started_focus = False
        QtCore.QTimer.singleShot(0, self._position_focus_overlays)

    def _position_focus_overlays(self):
        self.viewer_footer.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "cxr_dock") and self.cxr_dock.isVisible():
            self.cxr_dock.adapt_width()
        if hasattr(self, "toolbar"):
            self._refresh_viewer_status()

    def _resize_sidebar(self, collapsed):
        width = GEOMETRY["sidebar_collapsed"] if collapsed else self.sidebar.expanded_width
        self.splitter.setSizes([width, self.width() - width])

    def _set_initial_focus_and_border(self):
        if not self.all_views:
            return
        initial_view_index = self.last_active_view_index
        if not (0 <= initial_view_index < len(self.all_views)) or not self.all_views[initial_view_index].isVisible():
            visible_indices = [i for i, v in enumerate(self.all_views) if v.isVisible()]
            if visible_indices:
                initial_view_index = visible_indices[0]
            else:
                return
        initial_view = self.all_views[initial_view_index]
        initial_view.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_view_border(initial_view_index, True)
        for i, view in enumerate(self.all_views):
            if view.isVisible() and i != initial_view_index:
                self._update_view_border(i, False)

    def _create_view_widgets(self):
        self.view_container_widget = QtWidgets.QWidget()
        self.view_layout = QtWidgets.QGridLayout(self.view_container_widget)
        self.view_layout.setContentsMargins(0, 0, 0, 0)
        self.view_layout.setSpacing(6)
        for i in range(MAX_VIEWS):
            scene = QtWidgets.QGraphicsScene(self)
            view = InteractiveGraphicsView(scene, self)
            view.setObjectName(f"view_{i}")
            view.setMinimumSize(152, 144)
            view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            view.setBackgroundBrush(QtGui.QBrush(QtGui.QColor(theme_tokens(self.is_dark_theme)["viewer_bg"])))
            view.wheel_zoom_enabled = self.app_config.get("wheel_zoom", True)
            view.loadImageRequested.connect(self._handle_load_request)
            view.openFolderRequested.connect(self.open_folder)
            view.viewClicked.connect(self._on_view_clicked)
            copy_shortcut = QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Copy, view)
            copy_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            copy_shortcut.setAutoRepeat(False)
            copy_shortcut.activated.connect(lambda i=i: self.copy_active_image(i))
            view.singleViewToggleRequested.connect(self._toggle_single_view_for_view)
            view.viewDropOccurred.connect(self.swap_view_data)
            view.sidebarFileDropped.connect(self._handle_sidebar_drop)
            view.externalPathsDropped.connect(self._handle_external_drop_paths)
            view.windowLevelStarted.connect(self._on_window_level_started)
            view.windowLevelChanged.connect(self._on_window_level_changed)
            view.windowLevelFinished.connect(self._on_window_level_finished)
            view.frameChangeRequested.connect(self._on_frame_change_requested)
            view.errorDetailsRequested.connect(self._show_error_details)
            view.undo_stack.canUndoChanged.connect(self._undo_available)
            self.all_scenes.append(scene)
            self.all_views.append(view)
            view.setVisible(False)
        self.stack.addWidget(self.view_container_widget)

    def _undo_available(self, *_):
        if not self._is_closing and hasattr(self, "toolbar"):
            self.toolbar.undo_button.setEnabled(self.all_views[self.last_active_view_index].undo_stack.canUndo())

    def _setup_layout_for_mode(self, mode_index):
        self.current_mode_index = mode_index
        indices_to_show = []

        while self.view_layout.count():
            item = self.view_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setVisible(False)

        if mode_index == 0:
            if not (0 <= self.last_active_view_index < MAX_VIEWS):
                self.last_active_view_index = 0
            idx = self.last_active_view_index
            indices_to_show = [idx]
            view = self.all_views[idx]
            self.view_layout.addWidget(view, 0, 0, 2, 2)
            view.setVisible(True)
        elif mode_index == 1:
            indices_to_show = list(range(min(2, MAX_VIEWS)))
            if len(indices_to_show) >= 1:
                v1 = self.all_views[indices_to_show[0]]
                self.view_layout.addWidget(v1, 0, 0, 2, 1)
                v1.setVisible(True)
            if len(indices_to_show) >= 2:
                v2 = self.all_views[indices_to_show[1]]
                self.view_layout.addWidget(v2, 0, 1, 2, 1)
                v2.setVisible(True)
            self.view_layout.setColumnStretch(0, 1)
            self.view_layout.setColumnStretch(1, 1)
            self.view_layout.setRowStretch(0, 1)
            self.view_layout.setRowStretch(1, 0)
        elif mode_index == 2:
            indices_to_show = list(range(min(4, MAX_VIEWS)))
            for i in indices_to_show:
                view = self.all_views[i]
                row, col = divmod(i, 2)
                self.view_layout.addWidget(view, row, col, 1, 1)
                view.setVisible(True)
            self.view_layout.setColumnStretch(0, 1)
            self.view_layout.setColumnStretch(1, 1)
            self.view_layout.setRowStretch(0, 1)
            self.view_layout.setRowStretch(1, 1)

        for i in range(MAX_VIEWS):
            if i not in indices_to_show:
                # A hidden pane still owns its scene, zoom state and undo stack.
                # At most four images are retained. Release them on study close.
                self.all_views[i].setVisible(False)

        self._update_visible_views_display()
        if hasattr(self, 'toolbar') and self.toolbar.tool_group:
            self.set_tool_for_visible_views(self._get_current_tool())

        if 0 <= self.last_active_view_index < len(self.all_views) and self.all_views[self.last_active_view_index].isVisible():
            self._update_view_border(self.last_active_view_index, True)
            for i in indices_to_show:
                if i != self.last_active_view_index:
                    self._update_view_border(i, False)
            QtCore.QTimer.singleShot(0, lambda: self.all_views[self.last_active_view_index].setFocus(Qt.FocusReason.OtherFocusReason))
        elif indices_to_show:
            first_visible_idx = indices_to_show[0]
            self.last_active_view_index = first_visible_idx
            self._update_view_border(first_visible_idx, True)
            for i in indices_to_show:
                if i != first_visible_idx:
                    self._update_view_border(i, False)
            QtCore.QTimer.singleShot(0, lambda: self.all_views[first_visible_idx].setFocus(Qt.FocusReason.OtherFocusReason))
        path = self.view_data[self.last_active_view_index].file_path
        if path:
            self.sidebar.select_file(path)
        self._update_window_title()
        self._refresh_viewer_status()

    def _get_visible_indices(self):
        if self.current_mode_index == 0:
            if not (0 <= self.last_active_view_index < MAX_VIEWS):
                self.last_active_view_index = 0
            return [self.last_active_view_index]
        elif self.current_mode_index == 1:
            return list(range(min(2, MAX_VIEWS)))
        elif self.current_mode_index == 2:
            return list(range(min(4, MAX_VIEWS)))
        return []

    def _get_current_views(self):
        return [v for v in self.all_views if v.isVisible()]

    def get_view_index(self, view_object):
        try:
            return self.all_views.index(view_object)
        except (ValueError, AttributeError):
            return -1

    def _on_view_clicked(self, view_object):
        if self._batch_load_state:
            self._batch_load_state["user_selected"] = True
        self.set_active_view(view_object)

    def set_active_view(self, view_object):
        index = self.get_view_index(view_object)
        if index < 0:
            return
        current = self.last_active_view_index
        if current != index:
            self.last_active_view_index = index
            self._update_view_border(current, False)
            if self.current_mode_index == 0 and not self.focus_mode:
                self._setup_layout_for_mode(0)
        self._update_view_border(index, True)
        path = self.view_data[index].file_path
        if path:
            self.sidebar.select_file(path)
        view_object.setFocus(Qt.FocusReason.OtherFocusReason)
        self._update_window_title()
        self._refresh_viewer_status()

    def _update_view_border(self, index, active):
        if not 0 <= index < len(self.all_views):
            return
        view = self.all_views[index]
        tokens = theme_tokens(self.is_dark_theme)
        state = (self.is_dark_theme, active)
        if getattr(view, "_border_state", None) == state:
            return
        view._border_state = state
        view.image_tag.setProperty("active", active)
        view.image_tag.style().unpolish(view.image_tag)
        view.image_tag.style().polish(view.image_tag)
        border = "#ED8964" if active else tokens["viewer_bg"]
        view.setStyleSheet(
            f"QGraphicsView {{ border: 3px solid {border}; border-radius: 8px; "
            f"background: {tokens['viewer_bg']}; }}"
        )
        view.setBackgroundBrush(QtGui.QBrush(QtGui.QColor(tokens["viewer_bg"])))

    def _handle_load_request(self, view_object):
        index = self.get_view_index(view_object)
        if index != -1:
            self.set_active_view(view_object)
            self.open_file_for_view(index)

    def _describe_study_drag(self, viewport, point, modifiers):
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            return None
        catalogue = self.sidebar.list_view
        if viewport is catalogue.viewport():
            item = catalogue.indexAt(point)
            path = item.data(StudyRoles.FilePathRole)
            if path:
                return None, path, item.data(StudyRoles.PreviewRole)
            return None
        view = viewport.parentWidget()
        index = self.get_view_index(view)
        if index < 0 or index in self._active_load_token_by_view or view.tool_mode != ToolManager.TOOL_NONE:
            return None
        data = self.view_data[index]
        if data.file_path and data.pixmap_item is not None:
            return index, data.file_path, data.pixmap_item.pixmap()
        return None

    def _finish_study_drag(self, source, point):
        source_index, path = source
        target = QtWidgets.QApplication.widgetAt(point)
        if target is None or target.window() is not self:
            return
        if source_index is not None and self.view_data[source_index].file_path != path:
            return
        while target is not self:
            if target is self.sidebar.list_view:
                if source_index is not None:
                    self._handle_main_view_to_sidebar_drop(source_index, path)
                return
            if isinstance(target, InteractiveGraphicsView):
                target_index = self.get_view_index(target)
                if source_index is None:
                    self._handle_sidebar_drop(target_index, path)
                elif source_index != target_index:
                    self.swap_view_data(source_index, target_index)
                return
            target = target.parentWidget()

    def _handle_sidebar_drop(self, target_idx, dropped_file_path):
        if self._is_closing or not 0 <= target_idx < MAX_VIEWS or dropped_file_path not in self.sidebar.extra_files:
            return

        if not self._allow_discard([target_idx]):
            return

        def finalize_sidebar_drop(view_index, _view_data):
            if dropped_file_path not in self.sidebar.extra_files:
                return
            self.set_active_view(self.all_views[target_idx])
            QtCore.QTimer.singleShot(50, lambda: self._update_image_overlay(target_idx))

        self._start_file_load(dropped_file_path, target_idx, on_success=finalize_sidebar_drop)

    def _handle_main_view_to_sidebar_drop(self, source_view_idx, source_file_path):
        if not 0 <= source_view_idx < MAX_VIEWS or self.view_data[source_view_idx].file_path != source_file_path:
            return
        if not self._allow_discard([source_view_idx]):
            return
        if source_file_path not in self.sidebar.extra_files:
            self.sidebar.extra_files.append(source_file_path)
        self._clear_view_data(source_view_idx)
        self._update_single_view_display(source_view_idx)
        self.sidebar.update_sidebar()

    def _open_cxr(self):
        if not hasattr(self, "cxr_dock"):
            from ui.cxr_review import Review, request_consent
            if not request_consent(self):
                return
            self.cxr_dock = Review(self)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.cxr_dock)
        self.cxr_dock.show()
        self.cxr_dock.raise_()
        self.cxr_dock.start()

    def open_file_for_active_view(self):
        self.open_file_for_view(self.last_active_view_index)

    def open_file_for_view(self, view_index):
        if not (0 <= view_index < MAX_VIEWS):
            return
        last_dir = self._default_open_directory()
        filter_parts = []
        filter_parts.append("Все поддерживаемые (*" + " *".join(sorted(SUPPORTED_EXTS)) + ")")
        filter_parts.append("DICOM (*.dcm *.dicom *.ima *.img)")
        if PIL_AVAILABLE:
            filter_parts.append("Изображения (*" + " *".join(sorted(IMAGE_EXTS)) + ")")
        filter_parts.append("Данные JSON (*.json)")
        filter_parts.append("Все файлы (*)")
        file_name, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"Открыть файл для окна {view_index + 1}", last_dir, ";;".join(filter_parts))
        if file_name and self._allow_discard([view_index]):
            if self.home and self.home.isVisible():
                self.load_files([file_name])
                return
            self.last_opened_folder = os.path.dirname(file_name)
            self._scan_token += 1
            self.scan_pool.clear()
            self.sidebar.extra_files = [*self.sidebar.extra_files, file_name]
            self.sidebar.update_sidebar()
            self._start_file_load(
                file_name, view_index,
                on_success=lambda index, _data: self.set_active_view(self.all_views[index]),
            )

    def open_folder(self, start_path=None):
        if start_path and not os.path.isdir(start_path):
            self._notify("warning", "Папка не найдена", "Проверьте её расположение.")
            return
        folder = start_path or QtWidgets.QFileDialog.getExistingDirectory(
            self, "Выбрать папку с исследованием", self._default_open_directory(),
            options=QtWidgets.QFileDialog.Option.ShowDirsOnly,
        )
        if folder:
            self._scan_study([os.path.abspath(folder)])

    def _scan_study(self, paths):
        self._scan_token += 1
        self.scan_pool.clear()
        task = StudyScanTask(self._scan_token, paths)
        task.signals.finished.connect(self._on_study_scanned)
        self.scan_pool.start(task)
        self._notify("info", "Поиск снимков", "Читаю содержимое папки", duration=6000)

    @QtCore.pyqtSlot(int, str, object)
    def _on_study_scanned(self, token, folder, files):
        if self._is_closing or token != self._scan_token:
            return
        if not files:
            self._notify("info", "Снимки не найдены", "В выбранной папке нет поддерживаемых файлов.")
            return
        self._notice_timer.stop()
        self.last_opened_folder = folder
        self._study_title_context_active = True
        self.load_files(files)

    def load_files(self, file_paths):
        if not file_paths:
            return
        if not self._allow_discard(range(MAX_VIEWS)):
            return
        if self.focus_mode:
            self._exit_single_view_mode()
        self._show_workspace()
        first_file = os.path.abspath(file_paths[0])
        if not self._study_title_context_active or not self.last_opened_folder:
            self.last_opened_folder = os.path.dirname(first_file)
        self._study_title_context_active = True
        self._update_window_title()
        sorted_files = file_paths if isinstance(file_paths, SortedStudyFiles) else sort_files_for_mammo(file_paths)
        files_for_main, _files_beyond_first_views = distribute_files(sorted_files)
        self.clear_all_views_data(preserve_title_context=True)
        # The sidebar is a folder catalogue, not an overflow bucket. Active
        # files remain visible so the user always sees the complete study.
        self.sidebar.extra_files = list(sorted_files)
        num_files = len(files_for_main)
        new_mode = determine_mode(num_files)
        self.toolbar.set_current_mode(new_mode)
        self._setup_layout_for_mode(new_mode)
        self._load_files_into_views(files_for_main)
        self.sidebar.search_bar.clear()
        self.sidebar.update_sidebar(sorted_already=True)
        self._refresh_viewer_status()

    def _load_files_into_views(self, files_to_load):
        self._batch_load_id += 1
        batch_id = self._batch_load_id
        self._batch_load_state = {
            "id": batch_id,
            "remaining": min(len(files_to_load), MAX_VIEWS),
            "loaded": [],
            "user_selected": False,
            "cancelled": False,
        }
        if self._batch_load_state["remaining"] == 0:
            return

        for i, file_path in enumerate(files_to_load):
            if i >= MAX_VIEWS:
                break
            self._start_file_load(
                file_path,
                i,
                batch_id=batch_id,
                on_success=lambda view_index, view_data, bid=batch_id: self._on_batch_file_finished(
                    bid, view_index, True
                ),
                on_failure=lambda view_index, error, bid=batch_id: self._on_batch_file_finished(
                    bid, view_index, False
                ),
            )

    def _on_batch_file_finished(self, batch_id, view_index, succeeded):
        state = self._batch_load_state
        if not state or state["id"] != batch_id:
            return
        state["remaining"] -= 1
        if succeeded:
            state["loaded"].append(view_index)
        elif succeeded is None:
            state["cancelled"] = True
        if state["remaining"] == 0:
            if state["loaded"] and not state["user_selected"]:
                self.set_active_view(self.all_views[min(state["loaded"])])
            elif not state["loaded"] and not state["cancelled"]:
                self._notify("error", "Не удалось открыть исследование", "Подробности сохранены в журнале")
            self._batch_load_state = None

    def _load_generic_file(self, file_path, view_index):
        """Synchronous compatibility path used by tests and non-UI callers."""
        if not (0 <= view_index < MAX_VIEWS):
            return False
        try:
            vd = load_generic_file(file_path)
            apply_adjustments_pipeline(vd, self.brightness, self.contrast, self.negative_mode)
            self._clear_view_data(view_index)
            self.view_data[view_index] = vd
            self._update_single_view_display(view_index)
            self._refresh_viewer_status()
            self._study_title_context_active = True
            self._update_window_title()
            return True
        except BaseException as exc:
            error = wrap_unexpected_error(exc, file_path)
            self._show_load_error(error)
            return False

    def _start_file_load(
        self,
        file_path,
        view_index,
        on_success=None,
        on_failure=None,
        frame_index=0,
        window_level_override=None,
        preserve_existing_view=False,
        batch_id=None,
    ):
        if self._is_closing or not (0 <= view_index < MAX_VIEWS):
            return None
        self._next_load_token += 1
        token = self._next_load_token
        self._cancel_pending_load(view_index)

        task = FileLoadTask(
            token,
            file_path,
            frame_index=frame_index,
            brightness=self.brightness,
            contrast=self.contrast,
            negative=self.negative_mode,
            window_level_override=window_level_override,
        )
        task.signals.succeeded.connect(self._on_file_load_succeeded)
        task.signals.failed.connect(self._on_file_load_failed)
        preserved_view_state = None
        if preserve_existing_view:
            current_data = self.view_data[view_index]
            current_view = self.all_views[view_index]
            preserved_view_state = {
                "transform": QtGui.QTransform(current_view.transform()),
                "horizontal_scroll": current_view.horizontalScrollBar().value(),
                "vertical_scroll": current_view.verticalScrollBar().value(),
                "auto_fit": current_view.auto_fit,
                "rotation": current_data.rotation,
                "flip_h": current_data.flip_h,
                "flip_v": current_data.flip_v,
            }
        self._pending_loads[token] = {
            "task": task,
            "file_path": file_path,
            "view_index": view_index,
            "on_success": on_success,
            "on_failure": on_failure,
            "batch_id": batch_id,
            "frame_index": frame_index,
            "tone": (self.brightness, self.contrast, self.negative_mode),
            "preserved_view_state": preserved_view_state,
        }
        self._active_load_token_by_view[view_index] = token
        self._sync_previews()
        self.all_views[view_index].set_loading(True)
        self._refresh_viewer_status()
        logger.debug("Загрузка поставлена в очередь: %s", file_path)
        self.load_pool.start(task)
        return token

    @QtCore.pyqtSlot(int, object)
    def _on_file_load_succeeded(self, token, view_data):
        context = self._pending_loads.pop(token, None)
        if context is None:
            return
        if self._is_closing:
            return
        view_index = context["view_index"]
        if self._active_load_token_by_view.get(view_index) != token:
            return
        self._active_load_token_by_view.pop(view_index, None)
        self._sync_previews()
        try:
            preserved_view_state = context.get("preserved_view_state")
            if preserved_view_state is not None:
                view_data.rotation = preserved_view_state["rotation"]
                view_data.flip_h = preserved_view_state["flip_h"]
                view_data.flip_v = preserved_view_state["flip_v"]
            current_tone = (self.brightness, self.contrast, self.negative_mode)
            if current_tone != context["tone"]:
                update_brightness_contrast_only(view_data, *current_tone)
            self._clear_view_data(view_index)
            self.view_data[view_index] = view_data
            view = self.all_views[view_index]
            view.set_tool_mode(self.toolbar.selected_tool())
            if view_data.qimage is not None and view_data.current_frame_index == 0:
                thumbnail = view_data.qimage.scaled(
                    144, 144, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
                self.sidebar.model.set_preview(view_data.file_path, thumbnail, view_data.number_of_frames)
            self._study_title_context_active = True
            self._update_window_title()
            self._update_single_view_display(
                view_index,
                preserve_view=preserved_view_state is not None,
                preserved_view_state=preserved_view_state,
            )
            self.all_views[view_index].set_loading(False)
            if view_index == self.last_active_view_index:
                self.sidebar.select_file(view_data.file_path)
            self._refresh_viewer_status()
            callback = context.get("on_success")
            if callback:
                callback(view_index, view_data)
            logger.debug("Файл успешно открыт")
        except BaseException as exc:
            self.all_views[view_index].set_loading(False)
            error = wrap_unexpected_error(exc, context["file_path"])
            self._show_load_error(error)
            callback = context.get("on_failure")
            if callback:
                callback(view_index, error)

    @QtCore.pyqtSlot(int, object)
    def _on_file_load_failed(self, token, error):
        context = self._pending_loads.pop(token, None)
        if context is None:
            return
        if self._is_closing:
            return
        view_index = context["view_index"]
        if self._active_load_token_by_view.get(view_index) != token:
            return
        self._active_load_token_by_view.pop(view_index, None)
        self._sync_previews()
        self.all_views[view_index].set_loading(False)
        details = f"{error.user_title}\n\n{error.user_message}\n\nКод ошибки: {error.code}"
        if self.view_data[view_index].file_path:
            self.sidebar.select_file(self.view_data[view_index].file_path)
        elif context["preserved_view_state"] is None:
            self._clear_view_data(view_index)
            self.all_views[view_index].set_error_state(error.user_message, details)
        self._refresh_viewer_status()
        self._show_load_error(error)
        callback = context.get("on_failure")
        if callback:
            callback(view_index, error)

    def _show_load_error(self, error):
        error = wrap_unexpected_error(error, getattr(error, "file_path", ""))
        cause = getattr(error, "cause", None)
        exc_info = (type(cause), cause, cause.__traceback__) if cause is not None else None
        logger.error("Ошибка открытия: %s", error, exc_info=exc_info)

        self._notify(
            "error",
            error.user_title,
            f"{error.user_message} Подробности сохранены в журнале.",
        )

    def _set_status_text(self, text):
        self.viewer_status.setToolTip(text)
        self.viewer_status.setAccessibleName(text)
        width = max(0, self.viewer_status.width())
        self.viewer_status.setText(
            self.viewer_status.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width)
        )

    def _refresh_viewer_status(self):
        if hasattr(self, "cxr_dock") and self.cxr_dock.isVisible():
            self.cxr_dock.sync()
        mode = self._sync_controls()
        feedback = self._notice_timer.isActive()
        if self.viewer_status.property("feedback") != feedback:
            self.viewer_status.setProperty("feedback", feedback)
            self.viewer_status.style().unpolish(self.viewer_status)
            self.viewer_status.style().polish(self.viewer_status)
        if feedback:
            self._set_status_text(self.viewer_status.toolTip())
            return
        if self.home:
            self.home.status.clear()
        if self._different_patients([self.last_active_view_index] if self.focus_mode else self._get_visible_indices()):
            self._set_status_text("Проверьте снимки — данные пациентов различаются")
            return
        if mode in TOOL_GUIDE:
            self._set_status_text(TOOL_GUIDE[mode])
            return
        index = self.last_active_view_index
        data = self.view_data[index]
        loaded = data.is_loaded() and index not in self._active_load_token_by_view
        if loaded:
            height, width = data.original_array.shape[:2]
            fields = [os.path.basename(data.file_path or "Снимок"), f"{width} × {height}"]
            if data.number_of_frames > 1:
                fields.append(f"Кадр {data.current_frame_index + 1} из {data.number_of_frames}")
            self._set_status_text("   ·   ".join(fields))
        elif index in self._active_load_token_by_view:
            self._set_status_text("Загрузка снимка…")
        else:
            self._set_status_text("DICOM, PNG, JPEG, TIFF, WebP и другие изображения")

    def _notify(self, kind, title, content, duration=4000):
        self._set_status_text(f"{title} · {content}" if content else title)
        self._notice_timer.start(duration)
        if self.home and self.home.isVisible():
            self.home.status.setText(self.viewer_status.toolTip())
        self._refresh_viewer_status()

    def _show_error_details(self, details):
        message = QtWidgets.QMessageBox(self)
        message.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        message.setWindowTitle("Подробности ошибки")
        message.setText("Снимок не удалось открыть.")
        message.setInformativeText("Эти сведения можно передать разработчику.")
        log_file = get_log_file()
        message.setDetailedText(f"{details}\n\nЖурнал: {log_file or 'не найден'}")
        message.exec()

    def _update_single_view_display(
        self,
        view_index,
        preserve_view=False,
        preview_source_size=None,
        preserved_view_state=None,
    ):
        if not (0 <= view_index < MAX_VIEWS):
            return
        view = self.all_views[view_index]
        scene = self.all_scenes[view_index]
        vd = self.view_data[view_index]
        if preserved_view_state is not None:
            saved_transform = QtGui.QTransform(preserved_view_state["transform"])
            saved_scroll = (
                preserved_view_state["horizontal_scroll"],
                preserved_view_state["vertical_scroll"],
            )
        else:
            saved_transform = QtGui.QTransform(view.transform()) if preserve_view else None
            saved_scroll = (
                view.horizontalScrollBar().value(),
                view.verticalScrollBar().value(),
            ) if preserve_view else None

        old_pixmap_item = vd.pixmap_item
        qimg = vd.qimage
        if qimg is not None and not qimg.isNull():
            pixmap = QtGui.QPixmap.fromImage(qimg)
            vd.qimage = None
            if pixmap.isNull():
                return
            if old_pixmap_item and old_pixmap_item.scene() == scene:
                old_pixmap_item.setPixmap(pixmap)
                pixmap_item = old_pixmap_item
            else:
                pixmap_item = scene.addPixmap(pixmap)
                vd.pixmap_item = pixmap_item
        elif old_pixmap_item and old_pixmap_item.scene() == scene:
            pixmap_item = old_pixmap_item
        else:
            clear_overlay_items(scene, vd)
            view.set_image_data(None, 1.0, None)
            scene.setSceneRect(QtCore.QRectF(0, 0, 1, 1))
            if view.isVisible():
                view.resetTransform()
            return

        view.set_image_data(vd.adjusted_array, vd.pixel_spacing, pixmap_item, vd)
        pixmap_item.setZValue(0)
        pixmap_item.setTransformationMode(
            Qt.TransformationMode.SmoothTransformation
            if self.app_config.get("smooth_interpolation", True) else Qt.TransformationMode.FastTransformation
        )
        if preview_source_size is None:
            view.set_image_label(f"{view_index+1}   ·   " + os.path.basename(vd.file_path or "Снимок"))
        self._apply_item_transformations(view_index, source_size=preview_source_size)
        scene_rect = pixmap_item.sceneBoundingRect()
        scene.setSceneRect(scene_rect)
        if view.isVisible():
            if preserved_view_state is not None:
                view.auto_fit = preserved_view_state["auto_fit"]
            if preserve_view and saved_transform is not None and saved_scroll is not None:
                view.setTransform(saved_transform)
                view.horizontalScrollBar().setValue(saved_scroll[0])
                view.verticalScrollBar().setValue(saved_scroll[1])
            else:
                view.fit_image()
            view.update_overlay_scaling()
            if preview_source_size is None:
                self._update_image_overlay(view_index)
        view.set_frame_navigation(vd.current_frame_index, vd.number_of_frames)

    def _update_visible_views_display(self):
        for i, view in enumerate(self.all_views):
            if view.isVisible():
                self._update_single_view_display(i, preserve_view=not view.auto_fit)

    def _update_image_overlay(self, view_index):
        if not (0 <= view_index < MAX_VIEWS):
            return
        vd = self.view_data[view_index]
        scene = self.all_scenes[view_index]
        view = self.all_views[view_index]
        if self.app_config.get("show_image_metadata", False):
            update_image_overlay(view_index, vd, scene, view,
                                 self.is_dark_theme, self.brightness, self.contrast, self.negative_mode)
        elif vd.overlay_items:
            clear_overlay_items(scene, vd)

    def _update_adjustments(self):
        try:
            for i in range(MAX_VIEWS):
                vd = self.view_data[i]
                if vd.base_8bit_array is not None:
                    update_brightness_contrast_only(vd, self.brightness, self.contrast, self.negative_mode)
                    if self.all_views[i]:
                        self.all_views[i].set_image_data(vd.adjusted_array, vd.pixel_spacing, vd.pixmap_item, vd)
            for index in self._get_visible_indices():
                self._update_single_view_display(index, preserve_view=True)
        except BaseException as exc:
            active = self.view_data[self.last_active_view_index]
            self._show_load_error(wrap_unexpected_error(exc, active.file_path or ""))

    def _on_window_level_started(self, view_object):
        view_index = self.get_view_index(view_object)
        if not (0 <= view_index < MAX_VIEWS):
            return
        view_data = self.view_data[view_index]
        if view_data.original_array is None:
            return

        if view_data.wc is None or view_data.ww is None:
            raw_min = float(view_data.original_array.min())
            raw_max = float(view_data.original_array.max())
            value_a = raw_min * view_data.rescale_slope + view_data.rescale_intercept
            value_b = raw_max * view_data.rescale_slope + view_data.rescale_intercept
            lower, upper = min(value_a, value_b), max(value_a, value_b)
            view_data.wc = (lower + upper) / 2.0
            view_data.ww = max(1.0, upper - lower)

        self._window_level_state[view_index] = {
            "wc": float(view_data.wc),
            "ww": max(1.0, float(view_data.ww)),
        }

    def _on_frame_change_requested(self, view_object, frame_index):
        view_index = self.get_view_index(view_object)
        if not (0 <= view_index < MAX_VIEWS):
            return
        view_data = self.view_data[view_index]
        if (
            not view_data.file_path
            or view_data.number_of_frames <= 1
        ):
            return
        target_frame = max(0, min(view_data.number_of_frames - 1, int(frame_index)))
        pending_token = self._active_load_token_by_view.get(view_index)
        pending = self._pending_loads.get(pending_token)
        if pending and pending["file_path"] == view_data.file_path and pending["frame_index"] == target_frame:
            return
        if target_frame == view_data.current_frame_index:
            self._cancel_pending_load(view_index)
            view_object.set_frame_navigation(
                view_data.current_frame_index,
                view_data.number_of_frames,
            )
            return

        if not self._allow_discard([view_index]):
            view_object.set_frame_navigation(view_data.current_frame_index, view_data.number_of_frames)
            return
        previous_frame = view_data.current_frame_index
        frame_count = view_data.number_of_frames

        def restore_frame_controls(_view_index, _error):
            self.all_views[view_index].set_frame_navigation(previous_frame, frame_count)

        token = self._start_file_load(
            view_data.file_path,
            view_index,
            on_failure=restore_frame_controls,
            frame_index=target_frame,
            window_level_override=(view_data.wc, view_data.ww) if view_data.wc is not None and (view_data.wc, view_data.ww) != view_data.original_window else None,
            preserve_existing_view=True,
        )
        if token is not None:
            view_object.set_loading(True, f"Открываю кадр {target_frame + 1} из {frame_count}…")

    def _on_window_level_changed(self, view_object, delta_x, delta_y):
        view_index = self.get_view_index(view_object)
        state = self._window_level_state.get(view_index)
        if state is None:
            return
        view_data = self.view_data[view_index]
        width_sensitivity = state["ww"] / max(160, view_object.viewport().width()) * 2.0
        level_sensitivity = state["ww"] / max(160, view_object.viewport().height()) * 2.0
        sensitivity = max(0.4, min(2.0, float(self.app_config.get("wl_sensitivity", 100)) / 100.0))
        width_sensitivity *= sensitivity
        level_sensitivity *= sensitivity
        view_data.ww = max(1.0, state["ww"] + float(delta_x) * width_sensitivity)
        # Moving up decreases the window center and therefore makes the image brighter.
        view_data.wc = state["wc"] + float(delta_y) * level_sensitivity
        self._pending_window_level_view_index = view_index
        if not self._window_level_render_timer.isActive():
            self._window_level_render_timer.start()

    def _on_window_level_finished(self, view_object):
        view_index = self.get_view_index(view_object)
        self._window_level_render_timer.stop()
        self._pending_window_level_view_index = view_index
        self._render_pending_window_level(full_resolution=True)
        self._window_level_state.pop(view_index, None)

    def _render_pending_window_level(self, full_resolution=False):
        view_index = self._pending_window_level_view_index
        self._pending_window_level_view_index = None
        if not (isinstance(view_index, int) and 0 <= view_index < MAX_VIEWS):
            return
        view_data = self.view_data[view_index]
        if not view_data.is_loaded():
            return
        try:
            if full_resolution:
                apply_adjustments_pipeline(
                    view_data,
                    self.brightness,
                    self.contrast,
                    self.negative_mode,
                )
                self._update_single_view_display(view_index, preserve_view=True)
            else:
                view = self.all_views[view_index]
                device_scale = max(1.0, float(view.devicePixelRatioF()))
                viewport_size = max(view.viewport().width(), view.viewport().height(), 512)
                quality = self.app_config.get("render_quality", "balanced")
                limit = {"fast": 768, "balanced": 1408, "high": 2048}.get(quality, 1408)
                preview_size = min(limit, int(viewport_size * device_scale * 1.35))
                preview = create_window_level_preview(
                    view_data,
                    max_size=preview_size,
                    brightness=self.brightness,
                    contrast=self.contrast,
                    negative=self.negative_mode,
                )
                if preview is not None and not preview.isNull():
                    view_data.qimage = preview
                    self._update_single_view_display(
                        view_index,
                        preserve_view=True,
                        preview_source_size=view_data.original_array.shape[:2],
                    )
        except BaseException as exc:
            self._show_load_error(wrap_unexpected_error(exc, view_data.file_path or ""))

    def _apply_item_transformations(self, view_index, source_size=None):
        vd = self.view_data[view_index]
        item = vd.pixmap_item
        if not item:
            return
        if source_size is None:
            center = item.boundingRect().center()
            item.setTransformOriginPoint(center)
            transform = QtGui.QTransform()
            transform.translate(center.x(), center.y())
            transform.rotate(vd.rotation)
            transform.scale(-1 if vd.flip_h else 1, -1 if vd.flip_v else 1)
            transform.translate(-center.x(), -center.y())
            item.setTransform(transform)
            self.all_views[view_index].set_annotation_transform(transform)
            return

        source_height, source_width = source_size
        preview_width = max(1, item.pixmap().width())
        preview_height = max(1, item.pixmap().height())
        scale_transform = QtGui.QTransform.fromScale(
            source_width / preview_width,
            source_height / preview_height,
        )
        source_center = QtCore.QPointF(source_width / 2.0, source_height / 2.0)
        orientation = QtGui.QTransform()
        orientation.translate(source_center.x(), source_center.y())
        orientation.rotate(vd.rotation)
        orientation.scale(-1 if vd.flip_h else 1, -1 if vd.flip_v else 1)
        orientation.translate(-source_center.x(), -source_center.y())
        item.setTransform(scale_transform * orientation)
        self.all_views[view_index].set_annotation_transform(orientation)

    def _update_view_after_transform(self, view_index):
        view = self.all_views[view_index]
        item = self.view_data[view_index].pixmap_item
        if not item or not item.scene():
            return
        scene = item.scene()
        new_bounds = item.sceneBoundingRect()
        scene.setSceneRect(new_bounds)
        self._update_image_overlay(view_index)
        view.fit_image()
        view.update_overlay_scaling()

    def swap_view_data(self, source_idx, target_idx):
        if not (0 <= source_idx < MAX_VIEWS and 0 <= target_idx < MAX_VIEWS):
            return
        if source_idx == target_idx:
            return
        self._cancel_pending_load(source_idx)
        self._cancel_pending_load(target_idx)
        source_annotations = self.all_views[source_idx].detach_annotations()
        target_annotations = self.all_views[target_idx].detach_annotations()
        for view_index in (source_idx, target_idx):
            view = self.all_views[view_index]
            scene = self.all_scenes[view_index]
            view.clear_temporary_drawing_items()
            view.clear_image_data()
            scene.clear()
            view.resetTransform()
            view.horizontalScrollBar().setValue(0)
            view.verticalScrollBar().setValue(0)
            vd = self.view_data[view_index]
            vd.pixmap_item = None
            vd.overlay_items = []
            vd.qimage = None
        self.view_data[source_idx], self.view_data[target_idx] = self.view_data[target_idx], self.view_data[source_idx]
        self.all_views[source_idx].attach_annotations(target_annotations)
        self.all_views[target_idx].attach_annotations(source_annotations)
        # Recreate one QImage/QPixmap at a time. Large mammograms otherwise
        # briefly allocate two extra full-size display buffers during a swap.
        for view_index in (source_idx, target_idx):
            vd = self.view_data[view_index]
            vd.qimage = (
                convert_numpy_to_qimage(vd.adjusted_array)
                if vd.adjusted_array is not None
                else None
            )
            self._update_single_view_display(view_index)
        self.set_active_view(self.all_views[target_idx])

    def _clear_view_data(self, view_index):
        if not (0 <= view_index < MAX_VIEWS):
            return
        view = self.all_views[view_index]
        scene = self.all_scenes[view_index]
        view.clear_all_drawing_items()
        view.clear_image_data()
        if scene:
            all_scene_items = list(scene.items())
            for item in all_scene_items:
                try:
                    if item.scene() == scene:
                        scene.removeItem(item)
                except Exception:
                    pass
            scene.clear()
            scene.setSceneRect(QtCore.QRectF(0, 0, 1, 1))
        view.resetTransform()
        view.setDragMode(QtWidgets.QGraphicsView.DragMode.NoDrag)
        view.setCursor(Qt.CursorShape.ArrowCursor)
        view.image_array_ref = None
        view.pixel_spacing = None
        view.pixmap_item_ref = None
        view._paired_view = None
        view.tool_mode = ToolManager.TOOL_NONE
        self.view_data[view_index] = ViewData()
        view.viewport().update()

    def _cancel_pending_load(self, view_index):
        token = self._active_load_token_by_view.pop(view_index, None)
        context = self._pending_loads.pop(token, None)
        if context:
            self._sync_previews()
            context["task"].cancelled = True
            if context["batch_id"] is not None:
                self._on_batch_file_finished(context["batch_id"], view_index, None)
        if 0 <= view_index < len(self.all_views):
            self.all_views[view_index].set_loading(False)

    def clear_active_view_data(self):
        idx = self.last_active_view_index
        if 0 <= idx < MAX_VIEWS:
            self._cancel_pending_load(idx)
            self._clear_view_data(idx)
            self._update_single_view_display(idx)
            if not any(item.file_path for item in self.view_data):
                self._study_title_context_active = False
            self._update_window_title()
            self._refresh_viewer_status()

    def clear_all_views_data(self, preserve_title_context=False):
        self._scan_token += 1
        self.scan_pool.clear()
        self._batch_load_state = None
        self._notice_timer.stop()
        self._window_level_render_timer.stop()
        self._window_level_state.clear()
        self._pending_window_level_view_index = None
        for i in range(MAX_VIEWS):
            self._cancel_pending_load(i)
            self._clear_view_data(i)
        self.sidebar.extra_files.clear()
        self.sidebar.update_sidebar()
        self.brightness = 0
        self.contrast = 1.0
        self.negative_mode = False
        self.last_active_view_index = 0
        if not preserve_title_context:
            self._study_title_context_active = False
        self._update_window_title()
        if hasattr(self.toolbar, 'tool_actions') and ToolManager.TOOL_NONE in self.toolbar.tool_actions:
            self.toolbar.tool_actions[ToolManager.TOOL_NONE].setChecked(True)
            self.set_tool_for_visible_views(ToolManager.TOOL_NONE)
        self._update_visible_views_display()
        QtCore.QTimer.singleShot(0, self._set_initial_focus_and_border)
        self._refresh_viewer_status()

    def clear_interactive_overlays(self):
        for view in self.all_views:
            view.clear_all_drawing_items()
        self._notify(
            "success",
            "Пометки удалены",
            "Все рисунки, измерения и заметки удалены со всех снимков.",
            duration=2500,
        )

    def _clipboard_frame(self, index, row=0, column=0):
        if index in self._window_level_state:
            self._pending_window_level_view_index = index
            self._render_pending_window_level(full_resolution=True)
        data = self.view_data[index]
        return describe_frame(
            row, column, os.path.basename(data.file_path or "Снимок"),
            data.pixmap_item, self.all_views[index].annotation_items(),
        )

    def copy_active_image(self, index=None):
        index = self.last_active_view_index if index is None or isinstance(index, bool) else index
        if not 0 <= index < MAX_VIEWS:
            return False
        if index in self._active_load_token_by_view or self.view_data[index].pixmap_item is None:
            self._notify("info", "Снимок недоступен", "Откройте снимок и дождитесь загрузки")
            return False
        try:
            image = compose_image_grid([self._clipboard_frame(index)], 1, 1)
            QtWidgets.QApplication.clipboard().setImage(image)
        except (MemoryError, RuntimeError) as exc:
            logger.warning("Ошибка копирования снимка: %s", exc)
            self._notify("error", "Не удалось скопировать снимок", "Попробуйте ещё раз")
            return False
        self._notify("success", "Снимок скопирован", "Вставьте в Word через Ctrl+V", duration=2600)
        return True

    def copy_visible_images(self):
        slots = []
        for position in range(self.view_layout.count()):
            view = self.view_layout.itemAt(position).widget()
            if view is None or view.isHidden():
                continue
            row, column, _, _ = self.view_layout.getItemPosition(position)
            slots.append((row, column, self.get_view_index(view)))
        if any(index in self._active_load_token_by_view for _, _, index in slots):
            self._notify("info", "Снимки ещё загружаются", "Повторите копирование после загрузки")
            return False
        loaded = [(row, column, i) for row, column, i in slots if self.view_data[i].pixmap_item is not None]
        if not loaded:
            self._notify("info", "Нет снимков для копирования", "Откройте исследование")
            return False
        if not self._confirm_combination([i for _, _, i in loaded]):
            return False
        if len(slots) == 1:
            return self.copy_active_image(loaded[0][2])

        try:
            frames = [self._clipboard_frame(index, row, column) for row, column, index in loaded]
            rows = max(row for row, _, _ in slots) + 1
            columns = max(column for _, column, _ in slots) + 1
            QtWidgets.QApplication.clipboard().setImage(compose_image_grid(frames, rows, columns))
        except (MemoryError, RuntimeError) as exc:
            logger.warning("Ошибка копирования раскладки: %s", exc)
            self._notify("error", "Не удалось скопировать раскладку", "Попробуйте ещё раз")
            return False
        self._notify("success", "Снимки скопированы", "Вставьте в Word через Ctrl+V", duration=2600)
        return True

    def export_roi(self):
        index = self.last_active_view_index
        view, data = self.all_views[index], self.view_data[index]
        rect = next((g.roi_bounds for g in reversed(view.measurement_items)
                     if hasattr(g, "roi_bounds") and g.scene() is view.scene()), None)
        if rect is None or data.adjusted_array is None or index in self._active_load_token_by_view:
            self._notify("info", "Сначала выделите область", "Выберите прямоугольник или эллипс в инструментах")
            return
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Сохранить прямоугольный фрагмент без пометок", "Фрагмент.png",
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;BMP (*.bmp);;TIFF (*.tif *.tiff)")
        if not filename:
            return
        r = rect.toAlignedRect()
        fragment = convert_numpy_to_qimage(data.adjusted_array[r.y():r.y()+r.height(), r.x():r.x()+r.width()])
        transform = QtGui.QTransform().rotate(data.rotation).scale(-1 if data.flip_h else 1, -1 if data.flip_v else 1)
        if not fragment.transformed(transform).save(filename, quality=95):
            self._notify("error", "Не удалось сохранить фрагмент", "Проверьте папку и формат")
        else:
            self._notify("success", "Фрагмент сохранён", filename)

    def export_active_image(self):
        idx = self.last_active_view_index
        if not (0 <= idx < MAX_VIEWS) or idx in self._active_load_token_by_view:
            return
        vd = self.view_data[idx]
        scene = self.all_scenes[idx]
        if not vd.pixmap_item or vd.pixmap_item.pixmap().isNull():
            self._notify("warning", "Снимок не выбран", "Сначала откройте снимок, который хотите сохранить.")
            return
        src_rect = scene.itemsBoundingRect()
        if src_rect.isEmpty() or not src_rect.isValid():
            self._notify("error", "Не удалось сохранить", "Не удалось определить область снимка.")
            return
        src_rect.adjust(-10, -10, 10, 10)
        target_size = QtCore.QSize(math.ceil(src_rect.width()), math.ceil(src_rect.height()))
        img = QtGui.QImage(target_size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        bg_color = Qt.GlobalColor.black if self.is_dark_theme else Qt.GlobalColor.white
        img.fill(bg_color)
        painter = QtGui.QPainter(img)
        painter.setRenderHints(
            QtGui.QPainter.RenderHint.Antialiasing | QtGui.QPainter.RenderHint.TextAntialiasing | QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        scene.render(painter, QtCore.QRectF(img.rect()), src_rect)
        painter.end()
        base_name = os.path.splitext(os.path.basename(vd.file_path or f'view_{idx + 1}'))[0]
        default_name = f"{base_name}_export.png"
        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, f"Сохранить снимок {idx + 1}", default_name,
                                                              "PNG (*.png);;JPEG (*.jpg *.jpeg);;BMP (*.bmp)")
        if file_path:
            if not img.save(file_path, quality=100):
                self._notify("error", "Не удалось сохранить", f"Проверьте доступ к папке: {file_path}")
            else:
                self._notify("success", "Снимок сохранён", file_path)

    def set_tool_for_visible_views(self, tool_name):
        self.toolbar.set_tool_for_visible_views(tool_name)
        self._refresh_viewer_status()
        visible_views = self._get_current_views()
        for view in visible_views:
            view.set_tool_mode(tool_name)
        if tool_name == ToolManager.TOOL_ZOOM_CENTER and self.current_mode_index == 1 and len(visible_views) == 2:
            visible_views[0]._paired_view = visible_views[1]
            visible_views[1]._paired_view = visible_views[0]
        else:
            for view in visible_views:
                view._paired_view = None

    def _get_current_tool(self):
        action = self.toolbar.tool_group.checkedAction()
        return action.data() if action and action.data() else ToolManager.TOOL_NONE

    def _get_visible_data_indices(self):
        return [i for i, v in enumerate(self.all_views) if v.isVisible() and self.view_data[i].pixmap_item is not None]

    def zoom_in(self):
        for i in self._get_visible_data_indices():
            view = self.all_views[i]
            view.scale(1.15, 1.15)
            view.update_overlay_scaling()
            self._update_image_overlay(i)

    def zoom_out(self):
        for i in self._get_visible_data_indices():
            view = self.all_views[i]
            view.scale(1 / 1.15, 1 / 1.15)
            view.update_overlay_scaling()
            self._update_image_overlay(i)

    def reset_view(self):
        for i in self._get_visible_data_indices():
            view = self.all_views[i]
            vd = self.view_data[i]
            item = vd.pixmap_item
            if not item:
                continue
            vd.rotation = 0
            vd.flip_h = False
            vd.flip_v = False
            self._apply_item_transformations(i)
            view.resetTransform()
            scene_rect = item.sceneBoundingRect()
            if scene_rect.isValid() and not scene_rect.isEmpty():
                view.fit_image()
            view.update_overlay_scaling()
            self._update_image_overlay(i)

    def rotate_image(self):
        for i in self._get_visible_data_indices():
            vd = self.view_data[i]
            vd.rotation = (vd.rotation + 90) % 360
            self._apply_item_transformations(i)
            self._update_view_after_transform(i)

    def flip_horizontal(self):
        for i in self._get_visible_data_indices():
            vd = self.view_data[i]
            vd.flip_h = not vd.flip_h
            self._apply_item_transformations(i)
            self._update_view_after_transform(i)

    def flip_vertical(self):
        for i in self._get_visible_data_indices():
            vd = self.view_data[i]
            vd.flip_v = not vd.flip_v
            self._apply_item_transformations(i)
            self._update_view_after_transform(i)

    def show_study_info_dialog(self):
        from ui.dialogs.info_dialog import DicomInfoDialog
        idx = self.last_active_view_index
        if not (0 <= idx < MAX_VIEWS):
            return
        vd = self.view_data[idx]
        if not vd.file_path or idx in self._active_load_token_by_view:
            self._notify("info", "Информация пока недоступна", "Сначала откройте снимок пациента.")
            return
        current_zoom = self.all_views[idx].transform().m11() if self.all_views[idx] else 1.0
        dlg = DicomInfoDialog(idx, vd, current_zoom, self.brightness, self.contrast, self.negative_mode, self.is_dark_theme, self)
        dlg.exec()

    def open_adjustment_dialog(self):
        from ui.dialogs.adjustments_dialog import AdjustmentsDialog
        dlg = AdjustmentsDialog(self.brightness, self.contrast, self.negative_mode, self.is_dark_theme, self)
        dlg.brightnessChanged.connect(self._on_brightness_changed)
        dlg.contrastChanged.connect(self._on_contrast_changed)
        dlg.negativeChanged.connect(self._on_negative_changed)
        dlg.valuesApplied.connect(self._on_values_applied)
        dlg.valuesReset.connect(self._on_values_reset)
        dlg.exec()

    def _on_brightness_changed(self, value):
        self.brightness = value
        self._update_adjustments()

    def _on_contrast_changed(self, value):
        self.contrast = value / 100.0
        self._update_adjustments()

    def _on_negative_changed(self, checked):
        self.negative_mode = checked
        self._update_adjustments()

    def _on_values_applied(self, brightness, contrast, negative):
        if (self.brightness, self.contrast, self.negative_mode) == (brightness, contrast / 100., negative):
            return
        self.brightness = brightness
        self.contrast = contrast / 100.0
        self.negative_mode = negative
        self._update_adjustments()

    def _on_values_reset(self):
        self.brightness = 0
        self.contrast = 1.0
        self.negative_mode = False
        self._update_adjustments()

    def toggle_theme(self):
        config = dict(self.app_config)
        config["theme_mode"] = "light" if self.is_dark_theme else "dark"
        self._update_config(config)

    def _apply_theme(self):
        font_size = self.app_config.get("font_size", 15)
        app = QtWidgets.QApplication.instance()
        app.setStyleSheet(build_stylesheet(self.is_dark_theme, font_size))
        palette = app.palette()
        tokens = theme_tokens(self.is_dark_theme)
        for role, name in (
            (QtGui.QPalette.ColorRole.Window, "bg_panel"),
            (QtGui.QPalette.ColorRole.WindowText, "text_primary"),
            (QtGui.QPalette.ColorRole.Base, "bg_input"),
            (QtGui.QPalette.ColorRole.Text, "text_primary"),
            (QtGui.QPalette.ColorRole.Button, "bg_panel"),
            (QtGui.QPalette.ColorRole.ButtonText, "text_primary"),
            (QtGui.QPalette.ColorRole.Highlight, "accent"),
            (QtGui.QPalette.ColorRole.Link, "accent"),
            (QtGui.QPalette.ColorRole.HighlightedText, "text_on_accent"),
        ):
            palette.setColor(role, QtGui.QColor(tokens[name]))
        app.setPalette(palette)
        self._footer_theme()
        if self.home:
            self.home.set_theme(self.is_dark_theme)
        self.toolbar.is_dark_theme = self.is_dark_theme
        self.toolbar.update_toolbar_icons()
        self.sidebar.apply_theme(self.is_dark_theme, font_size)
        for index, view in enumerate(self.all_views):
            view.apply_theme(self.is_dark_theme)
            view.note_color = QtGui.QColor(self.app_config["note_color"])
            view.wheel_zoom_enabled = self.app_config.get("wheel_zoom", True)
            view.set_low_quality_mode(not self.app_config.get("smooth_interpolation", True))
            item = self.view_data[index].pixmap_item
            if item is not None:
                item.setTransformationMode(
                    Qt.TransformationMode.SmoothTransformation
                    if self.app_config.get("smooth_interpolation", True) else Qt.TransformationMode.FastTransformation
                )
            self._update_view_border(index, index == self.last_active_view_index)
            self._update_image_overlay(index)
        self._refresh_viewer_status()

    def open_settings(self):
        from ui.dialogs.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self.app_config, self)
        dlg.settingsChanged.connect(self._update_config)
        dlg.exec()

    def _update_config(self, new_config):
        self.app_config = new_config
        self.is_dark_theme = self._resolved_dark_theme(self.app_config.get("theme_mode", "light"))
        self.app_config["dark_theme"] = self.is_dark_theme
        self._apply_theme()
        self._save_settings()

    def _on_system_color_scheme_changed(self, scheme):
        if self.app_config.get("theme_mode") == "auto":
            self.is_dark_theme = scheme == Qt.ColorScheme.Dark
            self.app_config["dark_theme"] = self.is_dark_theme
            self._apply_theme()

    def open_help(self):
        from ui.dialogs.help_dialog import HelpDialog
        HelpDialog(self).exec()

    def dragEnterEvent(self, event):
        mime_data = event.mimeData()
        if mime_data.hasUrls():
            has_supported_files = any(
                url.isLocalFile() and self._is_supported_drop_path(url.toLocalFile())
                for url in mime_data.urls()
            )
            if has_supported_files:
                event.acceptProposedAction()
            else:
                event.ignore()
        else:
            event.ignore()

    @staticmethod
    def _is_supported_drop_path(path):
        if os.path.isdir(path):
            return True
        return os.path.isfile(path) and supported_file_extension(path) is not None

    @QtCore.pyqtSlot(list)
    def _handle_external_drop_paths(self, paths):
        if self._is_closing:
            return
        existing = [os.path.abspath(os.fspath(path)) for path in paths if os.path.exists(path)]
        if existing:
            self._scan_study(existing)
        else:
            self._notify("warning", "Файл или папка не найдены", "Проверьте расположение данных.")

    def dropEvent(self, event):
        mime_data = event.mimeData()
        if mime_data.hasUrls():
            paths = [url.toLocalFile() for url in mime_data.urls() if url.isLocalFile()]
            if paths:
                self._handle_external_drop_paths(paths)
                event.acceptProposedAction()
                return
        event.ignore()

    def closeEvent(self, event):
        if self._is_closing:
            event.accept()
            return
        if self.home is not None and not self._allow_discard(range(MAX_VIEWS)):
            event.ignore()
            return
        self._is_closing = True
        if hasattr(self, "cxr_dock"):
            self.cxr_dock.pool.clear()
            self.cxr_dock.pool.waitForDone(-1)
            self.cxr_dock.pending.clear()
        self.study_drag.cancel()
        self._batch_load_state = None
        self._save_settings()
        self._window_level_render_timer.stop()
        self._notice_timer.stop()
        for view_index in range(MAX_VIEWS):
            self._cancel_pending_load(view_index)
        for context in tuple(self._pending_loads.values()):
            task = context.get("task")
            if task is None:
                continue
            for signal, slot in (
                (task.signals.succeeded, self._on_file_load_succeeded),
                (task.signals.failed, self._on_file_load_failed),
            ):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        self.scan_pool.clear()
        self.scan_pool.waitForDone(-1)
        self.load_pool.clear()
        if not self.load_pool.waitForDone(3000):
            logger.info("Ожидание завершения активного декодирования перед закрытием")
            self.load_pool.waitForDone(-1)
        self._pending_loads.clear()
        self._active_load_token_by_view.clear()
        self._batch_load_state = None
        self.sidebar.shutdown_background_tasks()
        super().closeEvent(event)
