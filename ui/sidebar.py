"""Virtualized, collapsible study catalogue."""

import os
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from core.tasks import SidebarPreviewTask
from core.workspace_manager import sort_files_for_mammo
from resources.design_tokens import GEOMETRY, STATUS, theme_tokens
from resources.icons import make_icon, make_pixmap


class StudyRoles:
    FilePathRole = int(Qt.ItemDataRole.UserRole) + 1
    PreviewRole = FilePathRole + 1
    StatusRole = FilePathRole + 2
    FrameCountRole = FilePathRole + 3
    ErrorRole = FilePathRole + 4


@dataclass
class StudyEntry:
    file_path: str
    preview: QtGui.QImage | None = None
    status: str = "idle"
    frame_count: int = 1
    error: str = ""


class StudyListModel(QtCore.QAbstractListModel):
    """A lazy model: only delegate-visible rows request decoded previews."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries = []
        self._row_by_path = {}
        self.thumbnail_pool = QtCore.QThreadPool(self)
        self.thumbnail_pool.setMaxThreadCount(2)
        self._tasks = {}
        self._cached_paths = OrderedDict()
        self._shutting_down = False
        self.loading_paths = set()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._entries)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._entries)):
            return None
        entry = self._entries[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return os.path.basename(entry.file_path)
        if role == Qt.ItemDataRole.ToolTipRole:
            return os.path.basename(entry.file_path)
        if role == StudyRoles.FilePathRole:
            return entry.file_path
        if role == StudyRoles.PreviewRole:
            return entry.preview
        if role == StudyRoles.StatusRole:
            return entry.status
        if role == StudyRoles.FrameCountRole:
            return entry.frame_count
        if role == StudyRoles.ErrorRole:
            return entry.error
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid():
            flags |= Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        return flags

    def mimeTypes(self):
        return ["text/plain"]

    def mimeData(self, indexes):
        mime = QtCore.QMimeData()
        if indexes:
            path = indexes[0].data(StudyRoles.FilePathRole)
            if path:
                mime.setText(f"sidebar_file_{path}")
        return mime

    def set_files(self, file_paths):
        paths = list(dict.fromkeys(file_paths))
        if paths == list(self._row_by_path):
            return
        previous = {entry.file_path: entry for entry in self._entries}
        self.beginResetModel()
        self._entries = [previous.get(path) or StudyEntry(path) for path in paths]
        self._row_by_path = {entry.file_path: row for row, entry in enumerate(self._entries)}
        self._cached_paths = OrderedDict.fromkeys(path for path in self._cached_paths if path in self._row_by_path)
        self.endResetModel()

    def ensure_preview(self, row):
        if self._shutting_down or not 0 <= row < len(self._entries):
            return
        entry = self._entries[row]
        if entry.preview is not None:
            self._cached_paths.move_to_end(entry.file_path)
        if entry.file_path in self.loading_paths or entry.status != "idle" or entry.file_path in self._tasks:
            return
        task = SidebarPreviewTask(entry.file_path, max_size=144)
        task.signals.succeeded.connect(self._preview_ready)
        task.signals.failed.connect(self._preview_failed)
        # Repaints on task completion request the next visible rows. Scrolling
        # never queues a long run of off-screen full-resolution decodes.
        if self.thumbnail_pool.tryStart(task):
            self._tasks[entry.file_path] = task
            entry.status = "loading"
        else:
            task.signals.deleteLater()

    @QtCore.pyqtSlot(str, object, int)
    def _preview_ready(self, file_path, image, frame_count):
        self._tasks.pop(file_path, None)
        if self._shutting_down:
            return
        self.set_preview(file_path, image, frame_count)
        self.parent().list_view.viewport().update()

    def set_preview(self, file_path, image, frame_count):
        row = self._row_by_path.get(file_path)
        if row is None:
            return
        entry = self._entries[row]
        entry.preview = image
        entry.frame_count = max(1, int(frame_count or 1))
        entry.status = "ok"
        self._cached_paths[file_path] = None
        self._cached_paths.move_to_end(file_path)
        if len(self._cached_paths) > 160:
            evicted_path, _ = self._cached_paths.popitem(last=False)
            evicted = self._entries[self._row_by_path[evicted_path]]
            evicted.preview = None
            evicted.status = "idle"
        index = self.index(row, 0)
        self.dataChanged.emit(index, index)

    @QtCore.pyqtSlot(str, str)
    def _preview_failed(self, file_path, error):
        if self._shutting_down:
            return
        row = self._row_by_path.get(file_path)
        self._tasks.pop(file_path, None)
        self.parent().list_view.viewport().update()
        if row is None or row >= len(self._entries):
            return
        entry = self._entries[row]
        if entry.preview is not None:
            return
        entry.status = "error"
        entry.error = error
        index = self.index(row, 0)
        self.dataChanged.emit(index, index)

    def shutdown(self):
        """Drain preview work before the owning window is destroyed."""
        self._shutting_down = True
        self.thumbnail_pool.clear()
        if not self.thumbnail_pool.waitForDone(1000):
            self.thumbnail_pool.waitForDone(-1)
        self._tasks.clear()

    def index_for_path(self, file_path):
        row = self._row_by_path.get(file_path, -1)
        return self.index(row, 0) if row >= 0 else QtCore.QModelIndex()


class StudyFilterModel(QtCore.QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._query = ""

    def set_query(self, query):
        self._query = query.casefold().strip()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        if not self._query:
            return True
        index = self.sourceModel().index(source_row, 0, source_parent)
        return self._query in str(index.data(Qt.ItemDataRole.DisplayRole) or "").casefold()


class StudyItemDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.collapsed = False
        self.dark = False
        self.font_size = 15
        self.positions = {}

    def sizeHint(self, option, index):
        return QtCore.QSize(40 if self.collapsed else 156, 48 if self.collapsed else 74)

    def paint(self, painter, option, index):
        proxy = index.model()
        source_index = proxy.mapToSource(index)
        model = proxy.sourceModel()
        status = index.data(StudyRoles.StatusRole)
        if status == "idle":
            QtCore.QTimer.singleShot(0, lambda i=QtCore.QPersistentModelIndex(source_index): model.ensure_preview(i.row()) if i.isValid() else None)

        tokens = theme_tokens(self.dark)
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        margin = 1 if self.collapsed else 9
        rect = option.rect.adjusted(margin, 2, -margin, -2)
        selected = bool(option.state & QtWidgets.QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QtWidgets.QStyle.StateFlag.State_HasFocus)
        if selected or hovered or focused:
            fill = tokens["accent_light"] if selected else tokens["bg_hover"]
            stroke = tokens["accent"] if focused else fill
            painter.setBrush(QtGui.QColor(fill))
            painter.setPen(QtGui.QPen(QtGui.QColor(stroke)))
            painter.drawRoundedRect(QtCore.QRectF(rect), 8, 8)
        side = 34 if self.collapsed else 54
        inset = (rect.width() - side) // 2 if self.collapsed else 8
        thumb = QtCore.QRect(rect.left() + inset, rect.center().y() - side // 2, side, side)
        painter.setBrush(QtGui.QColor(tokens["viewer_bg"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QtCore.QRectF(thumb), 5, 5)
        image = index.data(StudyRoles.PreviewRole)
        if image is not None and not image.isNull():
            size = image.size().scaled(thumb.size() - QtCore.QSize(4, 4), Qt.AspectRatioMode.KeepAspectRatio)
            target = QtCore.QRect(QtCore.QPoint(), size)
            target.moveCenter(thumb.center())
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(target, image)
        else:
            icon = "image-off" if status == "error" else "image"
            target = QtCore.QRect(0, 0, 16, 16)
            target.moveCenter(thumb.center())
            painter.drawPixmap(target, make_pixmap(icon, "#C2B9AD", 16))

        if not self.collapsed:
            x = thumb.right() + 12
            width = max(0, rect.right() - x - 6)
            position = self.positions.get(index.data(StudyRoles.FilePathRole))
            name = index.data(Qt.ItemDataRole.DisplayRole) or ""
            font = QtGui.QFont(option.font)
            font.setPixelSize(self.font_size)
            font.setWeight(QtGui.QFont.Weight.DemiBold if selected else QtGui.QFont.Weight.Medium)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(tokens["text_primary"]))
            name_rect = QtCore.QRect(x, rect.top() + 9, width, 26)
            title = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, width)
            painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter, title)

            font.setPixelSize(max(12, self.font_size - 2))
            font.setWeight(QtGui.QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(tokens["text_secondary"]))
            extension = Path(name).suffix.lstrip(".").upper() or "DICOM"
            frames = index.data(StudyRoles.FrameCountRole) or 1
            description = "DICOM" if extension in ("DCM", "IMA") else extension
            if position:
                description = f"Окно {position}"
                if selected:
                    painter.setPen(QtGui.QColor(tokens["accent"]))
            if frames > 1:
                description += f"  ·  {frames} кадр."
            if status == "error":
                description = "Превью недоступно"
            painter.drawText(
                QtCore.QRect(x, rect.top() + 35, width, 24), Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(description, Qt.TextElideMode.ElideRight, width),
            )
        painter.restore()


class StudyListView(QtWidgets.QListView):
    viewDropped = QtCore.pyqtSignal(int, str)
    externalPathsDropped = QtCore.pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("studyList")
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def dragEnterEvent(self, event):
        text = event.mimeData().text() if event.mimeData().hasText() else ""
        if text.startswith(("main_view_file_", "sidebar_file_")) or event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dropEvent(self, event):
        text = event.mimeData().text() if event.mimeData().hasText() else ""
        match = re.match(r"^main_view_file_(\d+)_(.+)$", text)
        if match:
            self.viewDropped.emit(int(match.group(1)), match.group(2))
            event.acceptProposedAction()
            return
        if event.mimeData().hasUrls():
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if paths:
                self.externalPathsDropped.emit(paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class SidebarWidget(QtWidgets.QWidget):
    fileDroppedToView = QtCore.pyqtSignal(int, str)
    viewSwapToSidebar = QtCore.pyqtSignal(int, str)
    fileActivated = QtCore.pyqtSignal(str)
    filtered = QtCore.pyqtSignal()
    collapsedChanged = QtCore.pyqtSignal(bool)
    externalPathsDropped = QtCore.pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarRoot")
        self._extra_files = []
        self._collapsed = False
        self._expanded_width = 240
        self._dark = False
        self._setup_ui()

    def _setup_ui(self):
        self.setMinimumWidth(GEOMETRY["sidebar_min"])
        self.setMaximumWidth(GEOMETRY["sidebar_max"])
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.brand = QtWidgets.QWidget(self)
        self.brand.setObjectName("sidebarBrand")
        brand_layout = QtWidgets.QHBoxLayout(self.brand)
        brand_layout.setContentsMargins(12, 8, 8, 8)
        brand_layout.setSpacing(8)
        self.brand_icon = QtWidgets.QLabel()
        self.brand_icon.setFixedSize(36, 36)
        brand_layout.addWidget(self.brand_icon)
        self.wordmark = QtWidgets.QLabel("Cadence")
        self.wordmark.setObjectName("wordmark")
        brand_layout.addWidget(self.wordmark, 1)
        self.toggle_button = QtWidgets.QToolButton()
        self.toggle_button.setProperty("buttonStyle", "ghost")
        self.toggle_button.setProperty("iconOnly", True)
        self.toggle_button.clicked.connect(self.toggle_collapsed)
        brand_layout.addWidget(self.toggle_button)
        layout.addWidget(self.brand)

        self.header = QtWidgets.QWidget(self)
        header_layout = QtWidgets.QHBoxLayout(self.header)
        header_layout.setContentsMargins(16, 16, 12, 8)
        header_layout.setSpacing(4)
        self.title_label = QtWidgets.QLabel("Снимки")
        self.title_label.setProperty("role", "sectionTitle")
        self.title_label.setWordWrap(True)
        header_layout.addWidget(self.title_label, 1)
        self.count_label = QtWidgets.QLabel("0 файлов")
        self.count_label.setProperty("role", "caption")
        header_layout.addWidget(self.count_label)
        layout.addWidget(self.header)

        search_wrap = QtWidgets.QWidget()
        search_layout = QtWidgets.QHBoxLayout(search_wrap)
        search_layout.setContentsMargins(12, 4, 12, 8)
        self.search_bar = QtWidgets.QLineEdit()
        self.search_bar.setPlaceholderText("Найти файл")
        self.search_bar.setAccessibleName("Поиск по файлам")
        self.search_bar.setClearButtonEnabled(True)
        self._search_action = self.search_bar.addAction(QtGui.QIcon(), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self._search_action.setToolTip("Поиск по файлам")
        for action_button in self.search_bar.findChildren(QtWidgets.QToolButton):
            action_button.setToolTip(
                "Поиск по файлам" if action_button.defaultAction() is self._search_action else "Очистить поиск"
            )
        search_layout.addWidget(self.search_bar)
        self._search_wrap = search_wrap
        layout.addWidget(search_wrap)

        self.model = StudyListModel(self)
        self.thumbnail_pool = self.model.thumbnail_pool
        self.proxy_model = StudyFilterModel(self)
        self.proxy_model.setSourceModel(self.model)
        self.delegate = StudyItemDelegate(self)
        self.list_view = StudyListView(self)
        self.list_view.setModel(self.proxy_model)
        self.list_view.setItemDelegate(self.delegate)
        self.list_view.viewDropped.connect(self.viewSwapToSidebar)
        self.list_view.externalPathsDropped.connect(self.externalPathsDropped)
        self.list_view.activated.connect(self._activate_index)
        self.list_view.clicked.connect(self._activate_index)

        self.empty_widget = QtWidgets.QWidget()
        empty_layout = QtWidgets.QVBoxLayout(self.empty_widget)
        empty_layout.setContentsMargins(16, 20, 16, 20)
        self.empty_icon = QtWidgets.QLabel()
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label = QtWidgets.QLabel("Файлы не найдены")
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setWordWrap(True)
        empty_layout.addWidget(self.empty_label)
        empty_layout.addStretch()

        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self.list_view)
        self.stack.addWidget(self.empty_widget)
        layout.addWidget(self.stack, 1)
        layout.setContentsMargins(0, 0, 0, 4)

        self.guide = QtWidgets.QLabel("Дважды нажмите на снимок, чтобы рассмотреть его крупнее.")
        self.guide.setWordWrap(True)
        self.guide.setObjectName("sidebarGuide")
        layout.addWidget(self.guide)
        self.bottom = QtWidgets.QWidget()
        self.bottom.setObjectName("sidebarBottom")
        actions = QtWidgets.QHBoxLayout(self.bottom)
        actions.setContentsMargins(6, 8, 6, 4)
        actions.setSpacing(2)
        self.close_action = QtWidgets.QPushButton("Закрыть снимки")
        self.close_action.setToolTip("Закрыть исследование и вернуться на начальный экран")
        self.help_action = QtWidgets.QPushButton()
        self.help_action.setToolTip("Как пользоваться · F1")
        self.help_action.setAccessibleName("Как пользоваться")
        self.help_action.setProperty("iconOnly", True)
        for action in (self.close_action, self.help_action):
            action.setProperty("buttonStyle", "ghost")
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            actions.addWidget(action)
        layout.addWidget(self.bottom)
        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.filter_sidebar)
        self.search_bar.textChanged.connect(lambda _text: self._search_timer.start())
        self.apply_theme(False)
        self._update_empty_state()

    @property
    def extra_files(self):
        return self._extra_files

    @extra_files.setter
    def extra_files(self, files):
        self._extra_files = list(files)

    @property
    def is_collapsed(self):
        return self._collapsed

    @property
    def expanded_width(self):
        return max(GEOMETRY["sidebar_min"], min(GEOMETRY["sidebar_max"], self._expanded_width))

    def restore_state(self, width, collapsed=False):
        self._expanded_width = max(GEOMETRY["sidebar_min"], min(GEOMETRY["sidebar_max"], int(width)))
        if collapsed:
            # Mark the restored transition as already collapsed so its stored
            # expanded width is not replaced by the splitters' startup width.
            self._collapsed = True
        self.set_collapsed(bool(collapsed), animate=False)
        if not collapsed:
            self.resize(self._expanded_width, self.height())

    def remember_current_width(self):
        if not self._collapsed and GEOMETRY["sidebar_min"] <= self.width() <= GEOMETRY["sidebar_max"]:
            self._expanded_width = self.width()

    def toggle_collapsed(self):
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed, animate=True):
        collapsed = bool(collapsed)
        if collapsed == self._collapsed and animate:
            return
        if collapsed and not self._collapsed:
            self.remember_current_width()
        self._collapsed = collapsed
        self.header.setVisible(not collapsed)
        self.bottom.setVisible(not collapsed)
        self._update_guide()
        self.wordmark.setVisible(not collapsed)
        self.brand_icon.setVisible(not collapsed)
        self.brand.layout().setContentsMargins(6 if collapsed else 12, 8, 4 if collapsed else 8, 8)
        self._search_wrap.setVisible(not collapsed)
        self.empty_label.setVisible(not collapsed)
        self.delegate.collapsed = collapsed
        self.list_view.setContentsMargins(0 if collapsed else 8, 0, 0 if collapsed else 8, 0)
        self.list_view.setToolTip("Файлы исследования" if collapsed else "")
        tooltip = "Развернуть панель исследований" if collapsed else "Свернуть панель исследований"
        self.toggle_button.setToolTip(tooltip)
        self.toggle_button.setAccessibleName(tooltip)
        self._update_icons()
        if collapsed:
            self.setFixedWidth(GEOMETRY["sidebar_collapsed"])
        else:
            self.setMinimumWidth(GEOMETRY["sidebar_min"])
            self.setMaximumWidth(GEOMETRY["sidebar_max"])
        self.list_view.doItemsLayout()
        self.collapsedChanged.emit(collapsed)

    def toggle_visibility(self, _toggle_handle=None):
        self.toggle_collapsed()

    def update_sidebar(self, filter_text="", sorted_already=False):
        if not sorted_already:
            self._extra_files = sort_files_for_mammo(list(dict.fromkeys(self._extra_files)))
        self.model.set_files(self._extra_files)
        if filter_text:
            self.search_bar.setText(filter_text)
        self.filter_sidebar()

    def filter_sidebar(self):
        query = self.search_bar.text().strip()
        self.proxy_model.set_query(query)
        visible = self.proxy_model.rowCount()
        total = self.model.rowCount()
        self.count_label.setText(
            f"{visible} из {total}" if query else f"{total} {self._file_word(total)}"
        )
        self.empty_label.setText(
            f"Ничего не найдено по запросу «{query}»" if query else "Откройте папку или перетащите её сюда"
        )
        self._update_empty_state()
        self.filtered.emit()

    @staticmethod
    def _file_word(count):
        if count % 10 == 1 and count % 100 != 11:
            return "файл"
        if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
            return "файла"
        return "файлов"

    def _update_guide(self):
        self.guide.setVisible(not self._collapsed and self.height() >= 640 and 0 < self.model.rowCount() <= 4 and self.width() >= 220)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_guide()

    def _update_empty_state(self):
        self._update_guide()
        self.stack.setCurrentWidget(self.empty_widget if self.proxy_model.rowCount() == 0 else self.list_view)

    def _activate_index(self, proxy_index):
        path = proxy_index.data(StudyRoles.FilePathRole)
        if path:
            self.fileActivated.emit(path)

    def select_file(self, file_path):
        source = self.model.index_for_path(file_path)
        if not source.isValid():
            return
        proxy = self.proxy_model.mapFromSource(source)
        if proxy.isValid():
            self.list_view.setCurrentIndex(proxy)
            self.list_view.scrollTo(proxy, QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible)

    def shutdown_background_tasks(self):
        self._search_timer.stop()
        self.model.shutdown()

    def apply_theme(self, dark, font_size=15):
        self._dark = bool(dark)
        self.delegate.dark = self._dark
        self.delegate.font_size = font_size
        self._update_icons()
        self.list_view.viewport().update()

    def _update_icons(self):
        tokens = theme_tokens(self._dark)
        self.help_action.setIcon(make_icon("circle-help", tokens["text_secondary"], 19))
        self.close_action.setIcon(make_icon("x", tokens["text_secondary"], 18))
        chevron = "panel-left-open" if self._collapsed else "panel-left-close"
        self.toggle_button.setIcon(make_icon(chevron, tokens["text_secondary"], 20))
        self.toggle_button.setIconSize(QtCore.QSize(20, 20))
        self._search_action.setIcon(make_icon("search", tokens["text_secondary"], 18))
        icon_path = Path(__file__).resolve().parents[1] / "resources" / "cadence.png"
        self.brand_icon.setPixmap(QtGui.QIcon(str(icon_path)).pixmap(36, 36))

