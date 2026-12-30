"""Study navigation and compact controls for the viewer."""
import os
from PyQt6 import QtCore, QtWidgets
from PyQt6.QtCore import Qt
from resources.icons import make_icon
from resources.design_tokens import theme_tokens
from tools.tool_manager import ToolManager
from ui.sidebar import StudyRoles


class StudyWorkflow:
    home = None

    def show_home(self):
        if hasattr(self, "cxr_dock"):
            self.cxr_dock.hide()
        if self.home is None:
            from ui.home import HomePage
            self.home = HomePage(self)
            self.main_layout.addWidget(self.home)
        if self.focus_mode:
            self._exit_single_view_mode()
        self.splitter.hide()
        self.toolbar.hide()
        self.home.status.clear()
        self.home.show()
        QtCore.QTimer.singleShot(0, self.home.folder.setFocus)

    def _show_workspace(self):
        if self.home and not self.home.isHidden():
            self.home.hide()
            self.toolbar.show()
            self.splitter.show()
            self._notice_timer.stop()
            self.toolbar._update_responsive_state()

    def _allow_discard(self, indices):
        if not any(self.all_views[i].annotation_items() for i in indices):
            return True
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Пометки на снимках")
        box.setText("Продолжить без сохранения пометок?")
        box.setInformativeText("Рисунки и измерения исчезнут. Чтобы оставить их, вернитесь к снимкам и сохраните нужные изображения.")
        back = box.addButton("Вернуться", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        discard = box.addButton("Продолжить", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(back)
        box.exec()
        return box.clickedButton() is discard

    def close_study(self):
        if self._allow_discard(range(len(self.all_views))):
            self.clear_all_views_data()
            self.show_home()

    def _choose_file(self, path):
        # A click selects an existing view without reloading or erasing its marks.
        for i in self._get_visible_indices():
            if self.view_data[i].file_path == path:
                self._on_view_clicked(self.all_views[i])
                return
        target = self.last_active_view_index
        pending = self._pending_loads.get(self._active_load_token_by_view.get(target))
        if pending and pending["file_path"] == path:
            return
        for i, data in enumerate(self.view_data):
            if data.file_path == path and i not in self._active_load_token_by_view:
                if self.current_mode_index == 0:
                    self.set_active_view(self.all_views[i])
                else:
                    self.swap_view_data(i, target)
                return
        if not self._allow_discard([target]):
            self.sidebar.select_file(self.view_data[target].file_path)
            return
        if self._batch_load_state:
            self._batch_load_state["user_selected"] = True
        self._start_file_load(path, target, on_success=lambda i, _: self.set_active_view(self.all_views[i]))

    def _different_patients(self, indices):
        records = [self.view_data[i] for i in indices if self.view_data[i].file_type == "dicom"]
        for field in ("patient_id", "patient_name", "patient_birth_date"):
            values = {str(getattr(d, field)).strip().casefold().replace("^", " ") for d in records}
            if len(values.difference({"", "n/a", "—", "none"})) > 1:
                return True
        return False

    def _confirm_combination(self, indices):
        if not self._different_patients(indices):
            return True
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Проверьте снимки")
        box.setText("На снимках различаются данные пациентов.")
        box.setInformativeText("Проверьте имя, дату рождения и идентификатор. Объединить эти снимки в одну картинку?")
        back = box.addButton("Вернуться", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        combine = box.addButton("Объединить", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(back)
        box.exec()
        return box.clickedButton() is combine

    def _step_file(self, step):
        model = self.sidebar.proxy_model
        row = self.sidebar.list_view.currentIndex().row()
        next_row = row + step
        if 0 <= next_row < model.rowCount():
            index = model.index(next_row, 0)
            self.sidebar.list_view.setCurrentIndex(index)
            self._choose_file(index.data(StudyRoles.FilePathRole))

    def _setup_footer(self, layout):
        self.viewer_footer.setObjectName("viewerFooter")
        self.footer_icons = []

        def button(label, icon, tooltip, slot):
            b = QtWidgets.QPushButton(label)
            b.setProperty("iconOnly", not label)
            b.setProperty("buttonStyle", "ghost")
            b.setIconSize(QtCore.QSize(18, 18))
            b.setToolTip(tooltip)
            b.setAccessibleName(tooltip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda: slot())
            self.footer_icons.append((b, icon))
            layout.addWidget(b)
            return b

        self.prev_file = button("", "chevron-left", "Предыдущий файл", lambda: self._step_file(-1))
        self.next_file = button("", "chevron-right", "Следующий файл", lambda: self._step_file(1))
        layout.addWidget(self.viewer_status, 1)
        self.finish_tool = button("Готово", "check", "Вернуться к курсору · Esc",
                                  lambda: self.set_tool_for_visible_views(ToolManager.TOOL_NONE))
        self.finish_tool.setProperty("buttonStyle", "primary")
        self.minus = button("", "minus", "Уменьшить выбранный снимок", lambda: self._scale_active(1/1.2))
        self.fit = button("Вписать", "maximize", "Показать выбранный снимок целиком", self._fit_active)
        self.plus = button("", "plus", "Увеличить выбранный снимок", lambda: self._scale_active(1.2))
        self.pan = button("Сдвиг", "move", "Перемещать увеличенный снимок левой кнопкой",
                          lambda: self.set_tool_for_visible_views("pan"))
        self.save = button("Сохранить", "save", "Сохранить выбранный снимок с пометками · Ctrl+S", self.export_active_image)
        self.sidebar.close_action.clicked.connect(self.close_study)
        self.sidebar.help_action.clicked.connect(self.open_help)

    def _footer_theme(self):
        tokens = theme_tokens(self.is_dark_theme)
        for button, name in self.footer_icons:
            color = tokens["text_on_accent" if button is self.finish_tool else "text_primary"]
            button.setIcon(make_icon(name, color, 18))

    def _sync_controls(self):
        visible = [self._focus_view_index] if self.focus_mode else self._get_visible_indices()
        positions = {self.view_data[i].file_path: i + 1 for i in visible if self.view_data[i].file_path}
        if self.sidebar.delegate.positions != positions:
            self.sidebar.delegate.positions = positions
            self.sidebar.list_view.viewport().update()
        idx = self.last_active_view_index
        ready = self.view_data[idx].pixmap_item is not None and idx not in self._active_load_token_by_view
        self.toolbar._copy_button.setEnabled(ready)
        self.toolbar._copy_all_button.setEnabled(bool(positions) and not any(i in self._active_load_token_by_view for i in visible))
        self.toolbar.undo_button.setEnabled(self.all_views[idx].undo_stack.canUndo())
        self.toolbar._primary_buttons["info"].setEnabled(ready)
        self.toolbar._primary_buttons["focus"].setEnabled(ready)
        wide = self.viewport_container.width() >= 760
        mode = self.toolbar.selected_tool()
        editing = mode != ToolManager.TOOL_NONE
        for b in (self.minus, self.plus, self.fit, self.pan, self.save):
            b.setEnabled(ready)
            b.setVisible(not editing and not self.focus_mode)
        self.pan.setText("Сдвиг" if wide else "")
        self.save.setText("Сохранить" if wide else "")
        if self.viewport_container.width() < 575:
            self.pan.hide()
            self.save.hide()
        self.finish_tool.setVisible(editing)
        count = self.sidebar.proxy_model.rowCount()
        row = self.sidebar.list_view.currentIndex().row()
        for b in (self.prev_file, self.next_file):
            b.setVisible(count > 1 and not editing and not self.focus_mode)
        self.prev_file.setEnabled(row > 0)
        self.next_file.setEnabled(row < count - 1)
        return mode

    def _fit_active(self):
        view = self.all_views[self.last_active_view_index]
        view.fit_image()
        view.update_overlay_scaling()
        self._update_image_overlay(self.last_active_view_index)

    def _scale_active(self, factor=None):
        view = self.all_views[self.last_active_view_index]
        if view.pixmap_item_ref is None:
            return
        current = view.transform().m11()
        target = 1.0 / view.devicePixelRatioF() if factor is None else current * factor
        if .001 <= target <= 128 and current > 0:
            view.scale(target / current, target / current)
            view.update_overlay_scaling()
            self._update_image_overlay(self.last_active_view_index)

    def _sync_previews(self):
        pending = {c["file_path"] for c in self._pending_loads.values()}
        if pending != self.sidebar.model.loading_paths:
            self.sidebar.model.loading_paths = pending
            self.sidebar.list_view.viewport().update()


TOOL_GUIDE = {
    "pan": "Сдвиг  ·  Зажмите левую кнопку и двигайте снимок",
    "pen": "Перо  ·  Рисуйте левой кнопкой мыши",
    "note": "Заметка  ·  Нажмите там, где нужен текст",
    "angle": "Угол  ·  Укажите три точки по очереди",
    "ruler": "Линейка  ·  Проведите линию от начала до конца",
    "roi_ellipse": "Эллипс  ·  Растяните овал вокруг участка",
    "roi": "Область  ·  Обведите нужный участок рамкой",
}
