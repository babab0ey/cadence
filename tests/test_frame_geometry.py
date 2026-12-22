"""End-to-end tests with small synthetic multiframe datasets (no patient data)."""
import math
import os
import tempfile
import unittest
from pathlib import Path
import numpy as np
from pydicom.dataset import Dataset
from pydicom.uid import EnhancedCTImageStorage, EnhancedMRImageStorage
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6 import QtCore, QtTest, QtWidgets
from tests.test_measurements import test_frame
from core.image_loader import load_dicom_file
from core.measurements import region_stats, read_geometry
from models.view_data import ViewData
from tools.measure_label import MeasurementLabel
from ui.main_window import DICOMViewer


def enhanced(path, mr=False, shared=False):
    ds = test_frame(path, None)
    ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = EnhancedMRImageStorage if mr else EnhancedCTImageStorage
    ds.Modality = "MR" if mr else "CT"
    del ds.RescaleIntercept, ds.RescaleSlope
    ds.NumberOfFrames = 2
    frames = np.full((2,10,14), 50, dtype="<i2")
    frames[1] = 60
    ds.PixelData = frames.tobytes()
    common = Dataset()
    groups = []
    for i, (row, col, slope, offset) in enumerate(((.5, 1., 2., -1000.), (2., .2, 3., -100.))):
        group = Dataset()
        pixel, scale, voi = Dataset(), Dataset(), Dataset()
        pixel.PixelSpacing = [row,col]
        scale.RescaleSlope, scale.RescaleIntercept = slope,offset
        scale.RescaleType = "US" if mr else "HU"
        voi.WindowCenter, voi.WindowWidth = (20 + i*50), (100 + i*10)
        group.FrameVOILUTSequence = [voi]
        if not shared or i == 0:
            holder = common if shared else group
            holder.PixelMeasuresSequence = [pixel]
            holder.PixelValueTransformationSequence = [scale]
        groups.append(group)
    ds.SharedFunctionalGroupsSequence = [common]
    ds.PerFrameFunctionalGroupsSequence = groups
    ds.save_as(str(path))


class FrameGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "exam.dcm"
        self.w = DICOMViewer(settings=False)
        self.addCleanup(self.w.close)
        self.w.show()
        self.app.processEvents()
        self.v = self.w.all_views[0]

    def test_ct_mr_real_frame_switch_in_both_directions(self):
        for mr in (False, True):
            enhanced(self.file, mr)
            self.assertTrue(self.w._load_generic_file(str(self.file),0))
            for i in (0,1,0):
                self.w._on_frame_change_requested(self.v, i)
                for _ in range(100):
                    if not self.w._pending_loads:
                        break
                    QtTest.QTest.qWait(10)
                vd = self.v.measurement_data
                self.assertEqual(vd.current_frame_index,i)
                self.assertEqual(vd.value_unit, "US" if mr else "HU")
                self.assertEqual(vd.pixel_spacing, [(0.5,1.), (2.,.2)][i])
                self.assertEqual(vd.wc,[20.,70.][i])
                self.assertEqual(vd.ww,[100.,110.][i])
                self.assertEqual(vd.rescale_slope, [2.,3.][i])
                self.assertEqual(vd.rescale_intercept, [-1000.,-100.][i])
                stats = region_stats(vd,(0,0,10,10))
                self.assertEqual(stats.mean, [-900,80][i])
                self.assertAlmostEqual(stats.area,[50,40][i])

    def test_shared_functional_groups(self):
        for mr in (True,False):
            enhanced(self.file, mr, shared=True)
            data = load_dicom_file(str(self.file),1)
            self.assertEqual(data.pixel_spacing, (.5,1.))
            self.assertEqual(region_stats(data,(0,0,10,10)).mean, -880.)

    def ruler_label(self,x,y):
        pix = self.v.pixmap_item_ref
        start = pix.mapToScene(QtCore.QPointF(0,0))
        end = pix.mapToScene(QtCore.QPointF(x,y))
        r = self.v._ruler_tool
        r.on_press(start,self.v.scene(),1.)
        r.on_move(end,self.v.scene(),1.)
        r.on_release(end,self.v.scene(),1.)
        return next(i.text().strip() for i in self.v.measurement_items[-1].childItems() if isinstance(i,MeasurementLabel))

    def test_half_by_one_mm_after_quarter_turn(self):
        test_frame(self.file,(.5,1.))
        self.assertTrue(self.w._load_generic_file(str(self.file),0))
        for op in (lambda: None,self.w.rotate_image):
            op()
            self.assertEqual(self.ruler_label(6,0),"6 мм")
            self.assertEqual(self.ruler_label(0,6),"3 мм")
            self.assertEqual(self.ruler_label(3,8),"5 мм")
            roi = self.v._roi_rect_tool
            point = self.v.pixmap_item_ref.mapToScene
            roi.on_press(point(QtCore.QPointF(1,1)),self.v.scene(),1.)
            roi.on_release(point(QtCore.QPointF(7,9)),self.v.scene(),1.)
            self.assertEqual(self.v.measurement_items[-1].region.area,24.)

    def test_ruler_units(self):
        for pixel,detector,label in [(None,None,"6 px"),((1,1),None,"6 мм"),(None,(.2,.25),"1.5 мм (детектор)")]:
            test_frame(self.file,pixel,detector)
            self.assertTrue(self.w._load_generic_file(str(self.file),0))
            self.assertEqual(self.ruler_label(6,0),label)
        for value in (1., [.5], [1,2,3], [0,1], [1,-2], [1,math.inf], [math.nan,.2]):
            self.assertEqual(read_geometry({"PixelSpacing":value},0), (None,""))

    def test_edge_stats_area_share_exact_pixel_mask(self):
        arr = np.arange(60).reshape(6,10)
        data = ViewData(original_array=arr,pixel_spacing=(.5,1.),padding_range=(0,0))
        for bounds in [(-3,-2,5,4),(7,3,14,9),(.25,-1,6.8,2.4),(-5,2,-1,7)]:
            x0,y0,x1,y1=bounds
            for shape in ("rect","ellipse"):
                expected = []
                for row,col in np.ndindex(arr.shape):
                    x,y=col+.5,row+.5
                    hit = x0 <= x < x1 and y0 <= y < y1
                    if shape=="ellipse":
                        hit = ((x-(x0+x1)/2)/((x1-x0)/2))**2 + ((y-(y0+y1)/2)/((y1-y0)/2))**2 <= 1
                    if hit and arr[row,col] != 0:
                        expected.append(arr[row,col])
                result=region_stats(data,bounds,shape)
                self.assertEqual(result.count,len(expected))
                self.assertEqual(result.area,len(expected)*.5)
                if expected:
                    np.testing.assert_allclose([result.mean,result.std,result.minimum,result.maximum],
                                               [np.mean(expected),np.std(expected),min(expected),max(expected)])
                else:
                    self.assertIsNone(result.mean)

    def test_partial_ellipse_in_rotated_view(self):
        test_frame(self.file,(.5,1.))
        self.assertTrue(self.w._load_generic_file(str(self.file),0))
        self.w.rotate_image()
        self.w.flip_vertical()
        point = self.v.pixmap_item_ref.mapToScene
        ellipse = self.v._roi_ellipse_tool
        ellipse.on_press(point(QtCore.QPointF(5,5)),self.v.scene(),1.)
        ellipse.on_release(point(QtCore.QPointF(-5,-5)),self.v.scene(),1.)
        stats = self.v.measurement_items[-1].region
        self.assertEqual(stats.count,20)
        self.assertEqual(stats.area,10)
        self.assertAlmostEqual(stats.mean,-760.)

