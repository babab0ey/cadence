import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageDraw
from PyQt6 import QtCore, QtGui, QtTest, QtWidgets
from PyQt6.QtCore import Qt

from tools.note import TextNoteItem
from ui.main_window import DICOMViewer


class StudyInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.colors = ["#DC2040", "#30BA40", "#2040C8", "#E0AA21"]
        self.paths = []
        for i, color in enumerate(self.colors):
            path = str(Path(directory.name) / f"Frame {i + 1}.png")
            image = Image.new("RGB", (36, 24), color)
            if i == 0:
                ImageDraw.Draw(image).rectangle((0, 0, 8, 6), fill="white")
            image.save(path)
            self.paths.append(path)

        self.window = DICOMViewer(settings=False)
        self.addCleanup(self.window.close)
        self.window.resize(1280, 800)
        self.window.move(24, 24)
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()

    def load(self, mode, count):
        self.window._setup_layout_for_mode(mode)
        self.window.sidebar.extra_files = self.paths
        self.window.sidebar.update_sidebar()
        for i in range(count):
            self.assertTrue(self.window._load_generic_file(self.paths[i], i))
        self.app.processEvents()

    def test_copy_button_combines_four_cells_in_their_display_order(self):
        self.load(2, 4)
        button = self.window.toolbar._copy_all_button
        self.assertTrue(button.isVisible())
        self.assertLess(button.x(), self.window.toolbar._copy_button.x())
        button.click()
        image = self.app.clipboard().image()
        self.assertEqual(image.width(), 264)
        height = (image.height() - 8) // 2
        top_sample = height - 12
        for point, color in zip([(64, top_sample), (200, top_sample),
                                 (64, height + 8 + top_sample), (200, height + 8 + top_sample)], self.colors):
            self.assertEqual(image.pixelColor(*point), QtGui.QColor(color))

    def test_copy_shortcut_combines_two_frames_and_preserves_rotation(self):
        self.load(1, 2)
        self.window.rotate_image()
        view = self.window.all_views[0]
        view.setFocus()
        QtTest.QTest.keyClick(view.viewport(), Qt.Key.Key_C,
                              Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        image = self.app.clipboard().image()
        self.assertEqual(image.width(), 264)
        caption_height = image.height() - 36
        self.assertEqual(image.pixelColor(129, caption_height + 18), QtGui.QColor("black"))
        self.assertEqual(image.pixelColor(64, caption_height + 32), QtGui.QColor(self.colors[0]))
        self.assertEqual(image.pixelColor(200, caption_height + 18), QtGui.QColor(self.colors[1]))
        self.assertEqual(image.pixelColor(72, caption_height + 4), QtGui.QColor("white"))

    def test_clipboard_includes_names_and_committed_annotations(self):
        for path in self.paths[:2]:
            Image.new("RGB", (480, 320), "#303030").save(path)
        self.paths[0] = str(Path(self.paths[0]).with_name("Синтетический снимок № 1.png"))
        Image.new("RGB", (480, 320), "#303030").save(self.paths[0])
        self.load(1, 2)
        view = self.window.all_views[0]
        scene = view.scene()
        pen = view._pen_tool
        pen.on_press(QtCore.QPointF(40, 35), scene, 1)
        pen.on_move(QtCore.QPointF(94, 35), scene, 1)
        pen.on_release(QtCore.QPointF(110, 35), scene, 1)
        ruler = view._ruler_tool
        ruler.on_press(QtCore.QPointF(140, 50), scene, 1)
        ruler.on_move(QtCore.QPointF(250, 50), scene, 1)
        ruler.on_release(QtCore.QPointF(250, 50), scene, 1)
        note = TextNoteItem("Проверка заметки", color=Qt.GlobalColor.cyan)
        note.setPos(150, 88)
        scene.addItem(note)
        view.text_notes.append(note)
        view._register_current_annotations()
        pixmap_item = self.window.view_data[0].pixmap_item
        metadata = QtWidgets.QGraphicsRectItem(0, 0, 30, 30, pixmap_item)
        metadata.setBrush(QtGui.QColor("magenta"))
        helper = scene.addRect(360, 20, 30, 30)
        helper.setBrush(QtGui.QColor("yellow"))

        first_frame = self.window._clipboard_frame(0)
        self.assertEqual(first_frame.name, Path(self.paths[0]).name)
        self.assertIn(note, first_frame.items)
        self.assertNotIn(metadata, first_frame.items)
        self.assertNotIn(helper, first_frame.items)

        self.assertTrue(self.window.copy_active_image(0))
        single = self.app.clipboard().image()
        caption_height = single.height() - 320
        self.assertEqual(single.width(), 480)
        self.assertTrue(any(single.pixelColor(x, y).lightness() > 200
                            for y in range(caption_height) for x in range(240)))
        self.assertEqual(single.pixelColor(70, caption_height + 35), QtGui.QColor("lime"))
        self.assertEqual(single.pixelColor(171, caption_height + 50), QtGui.QColor("red"))
        self.assertEqual(single.pixelColor(15, caption_height + 15), QtGui.QColor("#303030"))
        self.assertEqual(single.pixelColor(370, caption_height + 30), QtGui.QColor("#303030"))
        self.assertTrue(any(single.pixelColor(x, y).green() > 180 and single.pixelColor(x, y).blue() > 180
                            for y in range(caption_height + 88, caption_height + 120) for x in range(150, 360)))

        self.window.rotate_image()
        self.assertTrue(self.window.copy_visible_images())
        combined = self.app.clipboard().image()
        caption_height = combined.height() - 480
        self.assertEqual(combined.width(), 648)
        # The pen line rotates into the correct image coordinate and stays
        # on its own frame. Working scene items stay intact after copying.
        line_pixels = [combined.pixelColor(x, caption_height + 70) for x in range(282, 288)]
        self.assertTrue(any(color.green() > 160 and color.red() < 60 for color in line_pixels),
                        [color.name() for color in line_pixels])
        self.assertEqual(combined.pixelColor(612, caption_height + 70), QtGui.QColor("#303030"))
        self.assertTrue(metadata.isVisible())
        self.assertIs(note.scene(), scene)

    def test_empty_study_leaves_clipboard_intact(self):
        self.app.clipboard().setText("Сохранённый текст")
        self.assertFalse(self.window.copy_visible_images())
        self.assertEqual(self.app.clipboard().text(), "Сохранённый текст")

    def start_sidebar_drag(self):
        catalogue = self.window.sidebar.list_view
        viewport = catalogue.viewport()
        start = catalogue.visualRect(catalogue.model().index(1, 0)).center()
        QtTest.QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        target = self.window.all_views[0].viewport()
        destination = target.mapToGlobal(target.rect().center())
        move = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove, QtCore.QPointF(viewport.mapFromGlobal(destination)),
            QtCore.QPointF(destination), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.app.sendEvent(viewport, move)
        self.assertTrue(self.window.study_drag.preview.isVisible())
        return viewport, destination

    def test_sidebar_drag_release_hides_preview_before_loading(self):
        self.load(1, 2)
        for _ in range(2):
            viewport, destination = self.start_sidebar_drag()
            QtTest.QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=viewport.mapFromGlobal(destination))
            self.assertFalse(self.window.study_drag.preview.isVisible())
            self.assertIn(0, self.window._active_load_token_by_view)
            for _ in range(200):
                if not self.window._pending_loads:
                    break
                QtTest.QTest.qWait(5)
            self.assertEqual(self.window.view_data[0].file_path, self.paths[1])
            self.assertFalse(self.window.study_drag.preview.isVisible())

    def test_escape_hides_preview_and_release_does_not_drop(self):
        self.load(1, 2)
        viewport, destination = self.start_sidebar_drag()
        QtTest.QTest.keyClick(viewport, Qt.Key.Key_Escape)
        self.assertFalse(self.window.study_drag.preview.isVisible())
        QtTest.QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=viewport.mapFromGlobal(destination))
        self.assertFalse(self.window._pending_loads)
        self.assertEqual(self.window.view_data[0].file_path, self.paths[0])

    def test_drag_between_views_swaps_before_the_next_mouse_move(self):
        self.window.resize(1000, 620)
        self.app.processEvents()
        self.load(1, 2)
        source, target = (view.viewport() for view in self.window.all_views[:2])
        QtTest.QTest.mousePress(source, Qt.MouseButton.LeftButton, pos=source.rect().center())
        destination = target.mapToGlobal(QtCore.QPoint(32, 90))
        move = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove, QtCore.QPointF(source.mapFromGlobal(destination)),
            QtCore.QPointF(destination), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.app.sendEvent(source, move)
        self.assertTrue(self.window.study_drag.preview.isVisible())
        QtTest.QTest.mouseRelease(source, Qt.MouseButton.LeftButton, pos=source.mapFromGlobal(destination))
        self.assertFalse(self.window.study_drag.preview.isVisible())
        self.assertEqual([data.file_path for data in self.window.view_data[:2]], self.paths[1::-1])
