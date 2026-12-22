import math
import os
import unittest
import tempfile
from pathlib import Path
import numpy as np
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6 import QtCore, QtWidgets
from core.image_loader import load_dicom_file
from core.measurements import read_geometry, region_stats, units_for, format_region
from models.view_data import ViewData
from ui.main_window import DICOMViewer
from tools.measure_label import MeasurementLabel


def test_frame(path, spacing=(2, .5), detector=None):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=bytes(128))
    ds.SOPClassUID = meta.MediaStorageSOPClassUID = CTImageStorage
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID = generate_uid()
    ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
    ds.Modality = "CT"
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.SamplesPerPixel = 1
    ds.Rows, ds.Columns = 10, 14
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit, ds.PixelRepresentation = 15, 1
    ds.RescaleIntercept, ds.RescaleSlope = -1000., 2.
    if spacing:
        ds.PixelSpacing = list(spacing)
    if detector:
        ds.ImagerPixelSpacing = list(detector)
    pixels = np.full((10,14), 100, dtype="<i2")
    pixels[0,0] = 500
    pixels[:,10:] = -25
    ds.PixelData = pixels.tobytes()
    ds.save_as(str(path))
    return ds


class Measurements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "исследование.dcm"
        self.ds = test_frame(self.file)
        self.data = load_dicom_file(str(self.file))

    def test_ct_ellipse_excludes_corner_and_preserves_area(self):
        result = region_stats(self.data, (0,0,10,10), "ellipse")
        self.assertEqual(result.count, 80)
        self.assertEqual((result.mean, result.std, result.minimum, result.maximum), (-800., 0., -800., -800.))
        self.assertAlmostEqual(result.area, 80)
        self.assertIn("HU", format_region(self.data, result))

    def test_negative_slope_signed_samples_and_population_std(self):
        self.data.rescale_slope = -1.5
        a = self.data.original_array.astype(float) * -1.5 - 1000
        result = region_stats(self.data, (0,0,14,10))
        np.testing.assert_allclose([result.mean, result.std, result.minimum, result.maximum],
                                   [a.mean(), a.std(), a.min(), a.max()])

    def test_area_uses_product_and_channel_count_does_not_change_it(self):
        self.data.pixel_spacing = (2., .25)
        self.data.original_array = np.zeros((10,14,3), np.uint8)
        stats = region_stats(self.data, (0,0,10,10))
        self.assertEqual(stats.area, 50)
        self.assertIsNone(stats.mean)

    def test_padding_and_nonfinite(self):
        self.data.original_array = np.array([[0, -1, 100, np.nan, np.inf]])
        self.data.padding_range = (-1, 0)
        s = region_stats(self.data, (0,0,5,1))
        self.assertEqual((s.count, s.mean, s.area), (1, -800., 1.))

    def test_detector_unit_unknown_and_one(self):
        for spacing, detector, expected, suffix in [
            ((1.,1.), None, (1.,1.), "мм²"),
            (None, None, None, "px²"),
            (None, (.2,.3), (.2,.3), "мм² (детектор)"),
            ((0.,.5), None, None, "px²"),
        ]:
            test_frame(self.file, spacing, detector)
            d = load_dicom_file(str(self.file))
            self.assertEqual(d.pixel_spacing, expected)
            self.assertIn(suffix, format_region(d, region_stats(d,(0,0,10,10))))

    def test_frame_specific_spacing_and_scaling_precedence(self):
        group = Dataset()
        pixel, rescale = Dataset(), Dataset()
        pixel.PixelSpacing = [.2, .4]
        group.PixelMeasuresSequence = [pixel]
        rescale.RescaleSlope, rescale.RescaleIntercept = 4., -300.
        rescale.RescaleType = "US"
        group.PixelValueTransformationSequence = [rescale]
        self.ds.PerFrameFunctionalGroupsSequence = [group]
        self.ds.save_as(str(self.file))
        d = load_dicom_file(str(self.file))
        self.assertEqual(d.pixel_spacing, (.2,.4))
        self.assertEqual(d.value_unit, "US")
        self.assertEqual(region_stats(d,(1,1,5,5)).mean,100)

    def test_no_assumption_of_hu_for_localizers_or_multienergy(self):
        self.ds.ImageType = ["ORIGINAL","PRIMARY","LOCALIZER"]
        self.assertEqual(units_for(self.ds,self.ds),"")
        self.ds.ImageType = ["ORIGINAL","PRIMARY","AXIAL"]
        self.ds.MultienergyCTAcquisition = "YES"
        self.assertEqual(units_for(self.ds,self.ds),"")

    def window(self):
        w = DICOMViewer(settings=False)
        self.addCleanup(w.close)
        w.show()
        self.assertTrue(w._load_generic_file(str(self.file),0))
        return w

    def test_view_real_ellipse_after_tone_rotation_flip_and_zoom(self):
        w = self.window()
        v = w.all_views[0]
        for op in (lambda: None, lambda: w._on_values_applied(50,165,True), w.rotate_image,
                   w.flip_horizontal, w.flip_vertical, w.zoom_in):
            op()
            def p(x,y):
                return v.pixmap_item_ref.mapToScene(QtCore.QPointF(x,y))
            tool = v._roi_ellipse_tool
            tool.on_press(p(0,0),v.scene(),.45)
            tool.on_move(p(9,9),v.scene(),.45)
            tool.on_release(p(10,10),v.scene(),.45)
            stats = v.measurement_items[-1].region
            self.assertEqual(stats.mean,-800)
            self.assertEqual(stats.count,80)
            self.assertAlmostEqual(stats.area,80)
            rect = v._roi_rect_tool
            rect.on_press(p(10,0),v.scene(),2.)
            rect.on_release(p(14,10),v.scene(),2.)
            self.assertEqual(v.measurement_items[-1].region.mean,-1050)
            self.assertEqual(v.measurement_items[-1].region.count,40)

    def test_ruler_angle_and_rotation(self):
        w = self.window()
        v = w.all_views[0]
        for op in (lambda: None, w.rotate_image, w.flip_vertical):
            op()
            def p(x,y):
                return v.pixmap_item_ref.mapToScene(QtCore.QPointF(x,y))
            def text():
                return next(i.text() for i in v.measurement_items[-1].childItems() if isinstance(i,MeasurementLabel))
            for point, expected in [(p(6,0),"3 мм"),(p(0,6),"12 мм"),(p(6,2),"5 мм")]:
                r = v._ruler_tool
                r.on_press(p(0,0),v.scene(),1.)
                r.on_move(point,v.scene(),1.)
                r.on_release(point,v.scene(),1.)
                self.assertIn(expected, text())
            for q in (p(5,1),p(1,1),p(5,5)):
                v._angle_tool.on_press(q,v.scene(),1.)
            self.assertIn("76.0°",text())
