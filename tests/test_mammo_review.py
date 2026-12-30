import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from pydicom.dataset import Dataset
from pydicom.uid import generate_uid
from PyQt6 import QtCore as C, QtWidgets as W, QtTest

from cadence_ai.mammo.engine import Engine, CONFIG_SHA, MODELS
from cadence_ai.mammo.eligibility import describe, pair_error
from cadence_ai.mammo.preprocess import dicom_pixels, crop, box_map
from cadence_ai.mammo.selftest import sample
from cadence_ai.selftest import sample as cxr
from ui.main_window import DICOMViewer


class TestMammo(unittest.TestCase):
    def test_release_configs(self):
        from cadence_ai.engine import BASE, CONFIG_SHA as cxr_sha
        frozen = (BASE / "models/frozen.json").read_bytes()
        self.assertEqual(hashlib.sha256(frozen).hexdigest(), cxr_sha)
        self.assertEqual(frozen, (BASE / "candidate.json").read_bytes())
        self.assertEqual(hashlib.sha256((MODELS / "config.json").read_bytes()).hexdigest(), CONFIG_SHA)

    @unittest.skipUnless((MODELS / "model.onnx").is_file(), "Нужны веса маммографии из выпуска")
    def test_hashes_and_reject_corrupt_member(self):
        raw = (MODELS / "config.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), CONFIG_SHA)
        config = json.loads(raw)
        self.assertEqual(config["combination"], "wbf")
        for file, key in (("model.onnx", "sha256"), ("previous.onnx", "previous_sha256")):
            with (MODELS / file).open("rb") as f:
                self.assertEqual(hashlib.file_digest(f, "sha256").hexdigest(), config[key])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "config.json").write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                Engine(p)
            (p / "config.json").write_bytes(raw)
            (p / "model.onnx").write_bytes(b"broken")
            with self.assertRaises(ValueError):
                Engine(p)
            shutil.copyfile(MODELS / "model.onnx", p / "model.onnx")
            (p / "previous.onnx").write_bytes(b"broken")
            with self.assertRaises(ValueError):
                Engine(p)

    def test_pair_gate(self):
        study = generate_uid()
        a, b = [sample(study, "R", v) for v in ("MLO", "CC")]
        def check():
            return pair_error([describe(a), describe(b)])
        self.assertFalse(check())
        for key, value in (("Modality","CT"),("ImageLaterality","L"),("Laterality","L"),
                           ("ViewPosition","MLO"),("ViewPosition","ML"),("BodyPartExamined","CHEST"),
                           ("PatientID","other"),("StudyInstanceUID",generate_uid()),
                           ("SOPInstanceUID",a.SOPInstanceUID),("StudyInstanceUID",""),
                           ("SOPClassUID",cxr().SOPClassUID),("NumberOfFrames",2),
                           ("PresentationIntentType","FOR PROCESSING"),("ImageType",["TOMO"]),
                           ("ContrastBolusAgent","agent"),("Rows",450),("PhotometricInterpretation","RGB")):
            with self.subTest(key=key, value=value):
                b = sample(study, "R", "CC")
                setattr(b, key, value)
                self.assertTrue(check())
        b = sample(study, "R", "CC")
        code = Dataset()
        code.CodeMeaning = "medio-lateral oblique"
        b.ViewCodeSequence = [code]
        self.assertTrue(check())
        del b.ViewPosition
        code.CodeMeaning = "cranio-caudal"
        self.assertFalse(check())
        modifier = Dataset()
        modifier.CodeMeaning = "Spot compression"
        code.ViewModifierCodeSequence = [modifier]
        self.assertTrue(check())

    def test_ffdm_empty_modifier_items_and_real_modifiers(self):
        import pydicom
        from io import BytesIO
        study = generate_uid()
        for side in "LR":
            frames = []
            for view, value, meaning in (("CC", "R-10242", "cranio-caudal"),
                                         ("MLO", "R-10226", "medio-lateral oblique")):
                ds = sample(study, side, view, 1)
                ds.ImageType = ["DERIVED", "PRIMARY", ""]
                code = Dataset()
                code.CodingSchemeDesignator = "SNM3"
                code.CodeValue = value
                code.CodeMeaning = meaning
                code.ViewModifierCodeSequence = [Dataset()]
                ds.ViewCodeSequence = [code]
                stream = BytesIO()
                ds.save_as(stream, enforce_file_format=True)
                stream.seek(0)
                frames.append(describe(pydicom.dcmread(stream)))
                ds.ViewModifierCodeSequence = [Dataset()]
                self.assertFalse(describe(ds).reason)
                modifier = Dataset()
                modifier.CodeValue = "UNKNOWN"
                for parent in (ds, code):
                    parent.ViewModifierCodeSequence = [Dataset(), modifier]
                    self.assertIn("специальных", describe(ds).reason)
                    parent.ViewModifierCodeSequence = [Dataset()]
                ds.ViewPosition = "ML"
                self.assertTrue(describe(ds).reason)
            self.assertFalse(pair_error(frames))

    def test_coordinates_and_monochrome(self):
        study = generate_uid()
        for side in "RL":
            a, b = [sample(study, side, "CC", mono) for mono in (1, 2)]
            first, geometry = crop(dicom_pixels(a)[0])
            second, _ = crop(dicom_pixels(b)[0])
            np.testing.assert_array_equal(first, second)
            self.assertEqual(geometry[-1], side == "R")
            box = [240, 160, 610, 840]
            np.testing.assert_allclose(box_map(box_map(box, geometry), geometry, True), box)


class TestMammoUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.w = DICOMViewer(settings=False)
        self.addCleanup(self.w.close)
        self.w.resize(1366, 768)
        self.w.show()
        self.w._show_workspace()
        self.study = generate_uid()
        self.paths = []
        for i, name in enumerate(("RMLO", "LMLO", "RCC", "LCC")):
            ds = sample(self.study, name[0], name[1:], 1 if i < 2 else 2)
            path = str(self.folder / f"view{3-i}.dcm")
            ds.save_as(path, enforce_file_format=True)
            self.paths.append(path)
        self.w.load_files(self.paths[::-1])
        self.wait(lambda: self.w._active_load_token_by_view)
        self.w.set_active_view(self.w.all_views[0])
        self.app.processEvents()
        self.assertEqual([d.file_path for d in self.w.view_data], self.paths)

    def wait(self, busy):
        deadline = time.monotonic() + 50
        while busy():
            QtTest.QTest.qWait(20)
            self.assertLess(time.monotonic(), deadline)

    def open(self):
        with patch("ui.cxr_review.request_consent", return_value=True):
            self.w._open_cxr()
        return self.w.cxr_dock

    @unittest.skipUnless((MODELS / "model.onnx").is_file(), "Нужны веса маммографии из выпуска")
    def test_wbf_two_pairs_cpu_overlays_and_export(self):
        w = self.w
        dock = self.open()
        dock.all_visible()
        self.assertEqual(len(set(dock.pending.values())), 2)
        pulse = []
        C.QTimer.singleShot(20, lambda: pulse.append(bool(dock.pending)))
        self.wait(lambda: dock.pending)
        self.assertEqual(pulse, [True])
        self.assertIn("BI-RADS", dock.report.toPlainText())
        self.assertIn("Плотность", dock.prob.toPlainText())
        self.assertFalse(dock.layers[2].isVisible())
        for net in (dock.session.mammo.model.m, dock.session.mammo.model.previous):
            self.assertEqual(net.get_providers(), ["CPUExecutionProvider"])
        for i, side in enumerate("RL"):
            rep = dock.result(i)
            self.assertIsNotNone(rep, w.view_data[i].cxr_message)
            self.assertIs(rep, dock.result(i+2))
            self.assertEqual((rep["side"], rep["combination"], rep["preset"]), (side, "wbf", "balanced"))
        path = self.folder / "pair.json"
        with patch.object(W.QFileDialog, "getSaveFileName", return_value=(str(path), "JSON")):
            dock.export()
        text = path.read_text("utf8")
        self.assertEqual(json.loads(text), dock.result(0))
        for token in ("PRIVATE", "never_export_this", self.study, self.paths[0]):
            self.assertNotIn(token, text)
        dock.preset.setCurrentIndex(1)
        dock.start()
        self.wait(lambda: dock.pending)
        self.assertEqual(dock.result(2)["preset"], "high_sensitivity")
        self.assertEqual(dock.result(3)["preset"], "balanced")
        for i in range(2):
            dock.result(i)["findings"] = [dict(view="MLO", class_ru="Зона", low_support=False,
                                                 box_xyxy=[190, 300, 641, 750])]
        for mode, count in enumerate((1, 2, 4)):
            w.toolbar.mode_buttons[mode].click()
            self.app.processEvents()
            visible = [v for v in w.all_views if v.isVisible()]
            self.assertEqual(len(visible), count)
            for view in visible:
                self.assertTrue(dock.current(view))
                self.assertFalse(dock.geometry().intersects(C.QRect(view.mapTo(w,C.QPoint()),view.size())))
                view.scale(1.15, 1.15)
                view.translate(3, 5)
                before = view.viewport().grab().toImage()
                dock.layers[0].setChecked(False)
                changed = before != view.viewport().grab().toImage()
                dock.layers[0].setChecked(True)
                self.assertEqual(changed, view.measurement_data.mammo_frame.view == "MLO")
        w.swap_view_data(0, 1)
        self.assertIs(dock.result(0), dock.result(3))
        self.assertEqual(dock.result(1)["side"], "R")
        w.swap_view_data(1, 0)
        w._clear_view_data(2)
        dock.sync(True)
        self.assertIsNone(dock.result(0))
        self.assertFalse(dock.current(w.all_views[0]))
        self.assertIsNotNone(dock.result(1))

    @unittest.skipUnless((MODELS.parents[1] / "models/cxr_anatomy_seg.onnx").is_file(), "Нужны веса ОГК из выпуска")
    def test_mismatch_then_cxr(self):
        w = self.w
        sample(generate_uid(), "R", "CC").save_as(self.paths[2], enforce_file_format=True)
        self.assertTrue(w._load_generic_file(self.paths[2], 2))
        w.set_active_view(w.all_views[0])
        dock = self.open()
        self.assertFalse(dock.pending)
        self.assertIn("RCC", dock.msg.text())
        self.assertFalse(dock.run_button.isEnabled())
        path = self.folder / "chest.dcm"
        cxr().save_as(path, enforce_file_format=True)
        self.assertTrue(w._load_generic_file(str(path), 0))
        w.set_active_view(w.all_views[0])
        dock.start()
        self.wait(lambda: dock.pending)
        self.assertTrue(dock.layers[2].isVisible())
        self.assertEqual(dock.result(0)["module"], "cxr_v1_1")

    def test_partner_changed_on_disk_or_during_job(self):
        sample(generate_uid(), "R", "CC").save_as(self.paths[2], enforce_file_format=True)
        dock = self.open()
        self.wait(lambda: dock.pending)
        self.assertIsNone(dock.session.mammo)
        self.assertIn("изменился", dock.msg.text())
        sample(self.study, "R", "CC").save_as(self.paths[2], enforce_file_format=True)
        self.w._load_generic_file(self.paths[2], 2)
        self.w.set_active_view(self.w.all_views[0])
        with patch.object(dock.session, "analyze_pair", return_value={"stale": True}):
            dock.start()
            self.assertTrue(dock.pending)
            self.w._clear_view_data(2)
            self.wait(lambda: dock.pending)
        self.assertIsNone(self.w.view_data[0].cxr_result)
        self.assertFalse(dock.save.isEnabled())
