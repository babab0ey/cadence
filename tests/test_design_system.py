import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import QtCore, QtTest, QtWidgets

from models.view_data import ViewData
from resources.design_tokens import DARK, GEOMETRY, LIGHT, build_stylesheet
from ui.dialogs.info_dialog import DicomInfoDialog, PatientField
from ui.dialogs.settings_dialog import SettingsDialog
from ui.main_window import DICOMViewer


class DesignSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_required_palette_and_accessible_geometry(self):
        def luminance(color):
            channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

        for palette in (LIGHT, DARK):
            for background, text in (("accent", "text_on_accent"), ("bg_panel", "text_secondary")):
                low, high = sorted((luminance(palette[background]), luminance(palette[text])))
                self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5)
            self.assertLess(luminance(palette["viewer_bg"]), 0.015)
        self.assertGreaterEqual(GEOMETRY["font_base"], 15)
        self.assertIn("font-size: 19px", build_stylesheet(False, 19))

    def test_every_application_icon_button_has_a_tooltip(self):
        window = DICOMViewer(settings=False)
        missing = []
        for button in window.findChildren(QtWidgets.QAbstractButton):
            if button.text().strip() or button.toolTip().strip():
                continue
            if button.objectName() == "qt_toolbar_ext_button" or type(button).__name__ == "Indicator":
                continue
            missing.append(button.objectName() or type(button).__name__)
        self.assertEqual(missing, [])
        window.close()

    def test_patient_fields_and_copy_all_are_human_readable(self):
        vd = ViewData(
            file_path="study.dcm",
            patient_name="Иванова Мария",
            patient_id="12345",
            study_description="Маммография",
            series_description="Правая проекция",
        )
        dialog = DicomInfoDialog(0, vd, 1.0, 0, 1.0, False, False)
        fields = dialog.findChildren(PatientField)
        self.assertGreaterEqual(len(fields), 20)
        fields[0].copy_value()
        self.assertEqual(self.app.clipboard().text(), fields[0].value_text)
        dialog.copy_all()
        copied = self.app.clipboard().text()
        self.assertIn("Пациент", copied)
        self.assertIn("Иванова Мария", copied)
        self.assertIn("Оборудование", copied)
        dialog.close()

    def test_patient_report_block_supports_mouse_selection_and_ctrl_c(self):
        vd = ViewData(
            file_path="study.dcm",
            patient_name="Иванова Мария",
            patient_id="12345",
            institution_name="Городская клиника",
            series_description="Серия, которая не нужна для отчёта",
        )
        dialog = DicomInfoDialog(0, vd, 1.0, 0, 1.0, False, False)
        editor = dialog.report_text_edit
        self.assertTrue(editor.isReadOnly())
        self.assertTrue(editor.textInteractionFlags() & QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        editor.selectAll()
        editor.copy()
        copied = self.app.clipboard().text()
        self.assertIn("Иванова Мария", copied)
        self.assertIn("Городская клиника", copied)
        self.assertIn("Пол: N/A\nИсследование", copied)
        self.assertNotIn("Серия, которая не нужна для отчёта", copied)

        dialog.copy_report()
        self.assertEqual(self.app.clipboard().text(), editor.toPlainText())
        dialog.close()

    def test_empty_state_buttons_stay_visible_on_hover_and_offer_folder_or_file(self):
        window = DICOMViewer(settings=False)
        window.show()
        self.app.processEvents()
        overlay = window.all_views[0]._state_overlay
        folder_requests = []
        file_requests = []
        # Remove the production file-dialog slots: this test verifies the
        # empty-state routing itself without opening modal native dialogs.
        window.all_views[0].openFolderRequested.disconnect()
        window.all_views[0].loadImageRequested.disconnect()
        window.all_views[0].openFolderRequested.connect(lambda: folder_requests.append(True))
        window.all_views[0].loadImageRequested.connect(lambda _view: file_requests.append(True))

        self.assertIsNone(overlay.open_button.graphicsEffect())
        QtTest.QTest.mouseMove(overlay.open_button, overlay.open_button.rect().center())
        self.app.processEvents()
        self.assertTrue(overlay.open_button.isVisible())
        overlay.open_button.click()
        overlay.open_file_button.click()

        self.assertEqual(folder_requests, [True])
        self.assertEqual(file_requests, [True])
        window.close()

    def test_settings_offer_light_dark_and_auto(self):
        dialog = SettingsDialog({"theme_mode": "light", "dark_theme": False})
        self.assertEqual(set(dialog.theme_buttons), {"light", "dark", "auto"})
        self.assertEqual(dialog.sensitivity_slider.minimum(), 40)
        self.assertEqual(dialog.sensitivity_slider.maximum(), 200)
        dialog.close()


if __name__ == "__main__":
    unittest.main()
