import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PyQt6 import QtTest, QtWidgets
from PyQt6.QtCore import Qt

from core.image_loader import load_generic_file
from ui.main_window import DICOMViewer


class ImageClipboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_click_and_copy_current_view_at_native_resolution(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            image = np.zeros((31, 57, 3), dtype=np.uint8)
            image[:15, :25] = [234, 17, 81]
            image[15:, 25:] = [18, 30, 240]
            first, second = folder / "first.png", folder / "second.png"
            Image.new("RGB", (20, 20), "green").save(first)
            Image.fromarray(image).save(second)
            window = DICOMViewer(settings=False)
            self.addCleanup(window.close)
            window.resize(1024, 600)
            window.show()
            window.activateWindow()
            window._setup_layout_for_mode(1)
            self.assertTrue(window._load_generic_file(str(first), 0))
            self.assertTrue(window._load_generic_file(str(second), 1))
            self.app.processEvents()
            view = window.all_views[1]
            QtTest.QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.viewport().rect().center())
            window.rotate_image()
            window.flip_horizontal()
            window.zoom_in()
            QtTest.QTest.keyClick(view.viewport(), Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            clipboard = self.app.clipboard()
            copied = clipboard.image()
            self.assertEqual(copied.width(), 128)
            caption_height = copied.height() - 57
            self.assertGreater(caption_height, 12)
            image_left = (copied.width() - 31) // 2
            expected = np.rot90(np.fliplr(image), k=-1)
            for x, y in ((4, 5), (21, 43), (15, 20)):
                self.assertEqual(copied.pixelColor(image_left + x, caption_height + y).getRgb()[:3], tuple(expected[y, x]))

            self.assertTrue(clipboard.mimeData().hasImage())
            search = window.sidebar.search_bar
            search.setText("файл")
            search.setFocus()
            search.selectAll()
            QtTest.QTest.keyClick(search, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(clipboard.text(), "файл")

    def test_tiff_frame_preserves_color(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "sequence.tiff"
            Image.new("RGB", (16, 11), "red").save(
                path, save_all=True, append_images=[Image.new("RGB", (16, 11), "blue")]
            )
            data = load_generic_file(path, frame_index=1)
            self.assertEqual((data.current_frame_index, data.number_of_frames), (1, 2))
            self.assertEqual(tuple(data.original_array[0, 0]), (0, 0, 255))
