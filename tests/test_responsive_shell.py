import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtTest, QtWidgets

from ui.main_window import DICOMViewer
from ui.top_toolbar import PERMANENT_PRIMARY_ORDER


class ResponsiveShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.window = DICOMViewer(settings=False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()

    def _resize(self, width, height):
        self.window.resize(width, height)
        self.app.processEvents()
        self.window.toolbar._update_responsive_state()

    def test_patient_info_is_first_and_primary_actions_never_overflow(self):
        self.assertEqual(PERMANENT_PRIMARY_ORDER[0], "info")
        for width, height in ((1920, 1080), (1366, 768), (1280, 800), (1024, 600), (800, 500)):
            self._resize(width, height)
            buttons = self.window.toolbar._primary_buttons
            self.assertTrue(all(buttons[action_id].isVisible() for action_id in PERMANENT_PRIMARY_ORDER))
            positions = [self.window.toolbar._layout.indexOf(buttons[action_id]) for action_id in PERMANENT_PRIMARY_ORDER]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(positions[0], 0)

    def test_tools_group_on_small_displays_and_expand_on_desktop(self):
        for width, height, expanded in ((1024, 600, False), (1920, 1080, True), (900, 560, False)):
            self._resize(width, height)
            toolbar = self.window.toolbar
            self.assertTrue(toolbar.more_button.isVisible())
            self.assertEqual(toolbar.tools_button.isVisible(), not expanded)
            self.assertTrue(all(button.isVisible() == expanded for button in toolbar._wide_buttons))
            self.assertFalse(toolbar.findChild(QtWidgets.QToolButton, "qt_toolbar_ext_button").isVisible())

    def test_window_minimum_and_sidebar_compact_state(self):
        self.assertLessEqual(self.window.minimumWidth(), 800)
        self.assertLessEqual(self.window.minimumHeight(), 500)
        self.window.sidebar.set_collapsed(True, animate=False)
        self.assertEqual(self.window.sidebar.width(), 48)
        self.assertFalse(self.window.sidebar.search_bar.isVisible())
        self.assertTrue(self.window.sidebar.toggle_button.isVisible())
        self.window.sidebar.set_collapsed(False, animate=False)
        self.assertGreaterEqual(self.window.sidebar.minimumWidth(), 180)
        self.assertLessEqual(self.window.sidebar.maximumWidth(), 360)

    def test_sidebar_collapsed_state_persists(self):
        self.window.close()
        with tempfile.TemporaryDirectory(prefix="responsive settings ") as temp_dir:
            path = Path(temp_dir) / "viewer.ini"
            settings = QtCore.QSettings(str(path), QtCore.QSettings.Format.IniFormat)
            first = DICOMViewer(settings=settings)
            first.sidebar.restore_state(332, collapsed=True)
            first._save_settings()
            first.close()
            restored = DICOMViewer(settings=QtCore.QSettings(str(path), QtCore.QSettings.Format.IniFormat))
            self.assertTrue(restored.sidebar.is_collapsed)
            self.assertEqual(restored.sidebar.expanded_width, 332)
            restored.close()

    def test_loading_message_disappears_after_loading(self):
        view = self.window.all_views[0]
        view.set_loading(True)
        self.assertTrue(view._loading_overlay.isVisible())
        self.assertIsNone(view._loading_overlay.graphicsEffect())
        view.set_loading(False)
        self.assertFalse(view._loading_overlay.isVisible())


if __name__ == "__main__":
    unittest.main()
