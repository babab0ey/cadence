import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6 import QtCore, QtTest, QtWidgets
from tests.test_measurements import test_frame
from ui.main_window import DICOMViewer
from resources.design_tokens import register_inter_font


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        register_inter_font()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.files = []
        for i in range(4):
            path = Path(temp.name) / f"Тест {i}.dcm"
            test_frame(path)
            self.files.append(str(path))
        self.w = DICOMViewer(settings=False)
        self.addCleanup(self.cleanup_window)
        self.w.resize(1280,720)
        self.w.show_home()
        self.w.show()
        self.app.processEvents()

    def cleanup_window(self):
        self.w.clear_all_views_data()
        self.w.close()
        self.app.processEvents()

    def load(self):
        self.w.load_files(self.files)
        for _ in range(200):
            if not self.w._pending_loads:
                break
            QtTest.QTest.qWait(10)
        self.app.processEvents()
        self.assertFalse(self.w._pending_loads)
        self.assertTrue(all(d.has_pixmap() for d in self.w.view_data))

    def test_start_study_close_and_open_single(self):
        w = self.w
        self.assertFalse(w.home.print_panel.art.isNull())
        self.assertTrue(w.home.folder.isVisible())
        self.load()
        self.assertFalse(w.home.isVisible())
        self.assertTrue(w.toolbar.isVisible())
        w.sidebar.close_action.click()
        self.assertTrue(w.home.isVisible())
        self.assertFalse(w.sidebar.extra_files)
        with patch.object(QtWidgets.QFileDialog,"getOpenFileName",return_value=(self.files[1],"")):
            w.home.file.click()
        self.assertEqual(w.current_mode_index,0)
        self.assertEqual(w.sidebar.extra_files,[self.files[1]])

    def test_layout_and_thumbnail_preserve_annotations(self):
        self.load()
        w=self.w
        v=w.all_views[3]
        v._roi_rect_tool.on_press(QtCore.QPointF(1,1),v.scene(),1.)
        v._roi_rect_tool.on_release(QtCore.QPointF(8,8),v.scene(),1.)
        region=v.measurement_items[0]
        w._change_mode(0)
        w._change_mode(2)
        w._choose_file(self.files[3])
        self.assertEqual(w.last_active_view_index,3)
        self.assertIs(v.measurement_items[0],region)
        self.assertIs(region.scene(),v.scene())
        self.assertFalse(w._pending_loads)
        with patch.object(w,"_allow_discard",return_value=False):
            w.close_study()
            self.assertTrue(w.toolbar.isVisible())
        v.undo_stack.undo()
        self.assertFalse(v.measurement_items)

    def test_mixed_patient_cancel_keeps_clipboard(self):
        self.load()
        self.app.clipboard().setText("не менять")
        for i,d in enumerate(self.w.view_data):
            d.patient_id = str(i)
        self.assertTrue(self.w._different_patients(range(4)))
        QtCore.QTimer.singleShot(20,lambda: self.app.activeModalWidget().reject())
        self.assertFalse(self.w.copy_visible_images())
        self.assertEqual(self.app.clipboard().text(),"не менять")

    def test_scaled_toolbar(self):
        w = self.w
        self.load()
        for size in (15,17,19):
            w._update_config(dict(w.app_config,font_size=size))
            for width in (1280,1024,853,800):
                w.resize(width,560)
                self.app.processEvents()
                t=w.toolbar
                self.assertTrue(t.more_button.isVisible())
                self.assertLessEqual(t.more_button.geometry().right(), t.width())
                if width==1280:
                    self.assertEqual(t._copy_all_button.text(),"Копировать все")
                    self.assertEqual(t._copy_button.text(),"Копировать")
                    self.assertTrue(t.tools_button.text())

    def test_fit_does_not_change_rotation(self):
        self.load()
        w=self.w
        w.rotate_image()
        w.plus.click()
        self.assertFalse(w.all_views[0].auto_fit)
        w.fit.click()
        self.assertTrue(w.all_views[0].auto_fit)
        self.assertEqual(w.view_data[0].rotation,90)
        w.pan.click()
        self.assertEqual(w.all_views[0].tool_mode,"pan")
        w.finish_tool.click()
        self.assertEqual(w.all_views[0].tool_mode,"none")
