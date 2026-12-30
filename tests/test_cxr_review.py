import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile,time,unittest,hashlib,json
from unittest.mock import patch
from PyQt6 import QtWidgets as W,QtGui as G,QtCore as C,QtTest
from ui.main_window import DICOMViewer
from ui.cxr_review import KEY, request_consent, NOTICE
from cadence_ai.selftest import sample
from cadence_ai.engine import Engine,BASE,CONFIG_SHA
from cadence_ai.eligibility import validate
from core.workspace_manager import sort_files_for_mammo

class TestBundle(unittest.TestCase):
    @unittest.skipUnless((BASE/"models/cxr_anatomy_seg.onnx").is_file(), "Нужны веса ОГК из выпуска")
    def test_hashes_and_reject_corruption(self):
        folder=BASE/'models'
        raw=(folder/'frozen.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),CONFIG_SHA)
        self.assertEqual(raw,(BASE/'candidate.json').read_bytes())
        cfg=json.loads(raw)
        self.assertEqual(set(cfg['models']),{'cxr_anatomy_seg','cxr_opacity','cxr_pathology_det','deep','cxr_teacher','global50'})
        for name in cfg['models']:
            p=folder/(name+'.onnx')
            with p.open('rb') as f:
                self.assertEqual(hashlib.file_digest(f,'sha256').hexdigest(),cfg['hashes'][p.name])
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'frozen.json'
            p.write_bytes(raw+b' ')
            with self.assertRaises(ValueError):Engine(tmp)
            p.write_bytes(raw)
            (Path(tmp)/(next(iter(cfg['models']))+'.onnx')).write_bytes(b'broken')
            with self.assertRaises(ValueError):Engine(tmp)

    def test_tag_gate(self):
        for tag,bad in [('Modality','CT'),('Modality','MR'),('Modality','US'),('Modality','MG'),
                        ('ViewPosition','LATERAL'),('ViewPosition','LL'),('ViewPosition',''),
                        ('BodyPartExamined','ARM'),('BodyPartExamined',''),('BodyPartExamined','CHEST AP'),
                        ('NumberOfFrames',2),('PhotometricInterpretation','RGB')]:
            ds=sample()
            setattr(ds,tag,bad)
            with self.subTest(tag=tag,bad=bad), self.assertRaises(ValueError):validate(ds)

class TestCxr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.folder=Path(self.dir.name)
        self.path=self.folder/'synthetic.dcm'
        sample().save_as(self.path,enforce_file_format=True)
        self.w=DICOMViewer(settings=False)
        self.w.resize(1366,768)
        self.w.show()
        self.w._show_workspace()
        self.app.processEvents()
        self.assertTrue(self.w._load_generic_file(str(self.path),0))
        self.v=self.w.all_views[0]
        self.w.set_active_view(self.v)
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.app.processEvents()
        self.dir.cleanup()

    def wait_done(self,condition):
        deadline=time.monotonic()+50
        while condition():
            QtTest.QTest.qWait(20)
            self.assertLess(time.monotonic(),deadline)

    def open_ai(self):
        with patch("ui.cxr_review.request_consent",return_value=True):
            self.w.toolbar.ai_button.click()
        return self.w.cxr_dock

    def test_consent(self):
        def prefs():
            return C.QSettings(str(self.folder/'settings.ini'),C.QSettings.Format.IniFormat)
        self.w.settings=prefs()
        self.w.settings.setValue("ai/accepted_cxr11_mammo1",True)
        self.assertIn("ИИ НЕ заменяет работу врача", NOTICE)
        self.assertIn("нет лицензии", NOTICE)
        self.assertIn("автор не несёт ответственности", NOTICE)
        answers=[]
        def answer(yes):
            dialog=W.QApplication.activeModalWidget()
            button=dialog.findChild(W.QPushButton,'enableAI')
            answers.append((dialog.objectName(),button.isEnabled() if button else None,
                            any(l.text()==NOTICE for l in dialog.findChildren(W.QLabel))))
            if not yes:dialog.reject()
            else:
                dialog.findChild(W.QCheckBox,'acknowledge').click()
                button.click()
        C.QTimer.singleShot(30,lambda:answer(False))
        self.w._open_cxr()
        self.assertFalse(hasattr(self.w,'cxr_dock'))
        self.assertFalse(prefs().contains(KEY))
        self.w._clear_view_data(0)
        C.QTimer.singleShot(30,lambda:answer(True))
        self.w._open_cxr()
        self.assertTrue(self.w.cxr_dock.isVisible())
        self.assertTrue(prefs().value(KEY,False,type=bool))
        self.w.settings=prefs()
        with patch('ui.cxr_review.information',side_effect=AssertionError):
            self.assertTrue(request_consent(self.w))
        C.QTimer.singleShot(30,lambda:answer(False))
        self.w.cxr_dock.about.click()
        self.assertEqual(answers,[('cxrNotice',False,True)]*2+[('cxrNotice',None,True)])

    def test_viewer_supplies_cyrillic_even_without_main(self):
        self.w._clear_view_data(0)
        dock=self.open_ai()
        letters="АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
        for widget in (self.w.toolbar.ai_button,self.w.sidebar,dock.report,dock.scope,dock.run_button):
            metrics=widget.fontMetrics()
            missing=[c for c in letters+letters.lower()+"Cadence 124●▶" if not metrics.inFontUcs4(ord(c))]
            self.assertEqual(missing,[],widget.objectName())

    def test_unsupported_ui(self):
        self.w._clear_view_data(0)
        dock=self.open_ai()
        for attr,bad,reason in [('Modality','CT','КТ'),('Modality','MR','МРТ'),('Modality','US','УЗИ'),
                                ('ViewPosition','LATERAL','Боковая'),('BodyPartExamined','ARM','область')]:
            ds=sample()
            setattr(ds,attr,bad)
            ds.save_as(self.path,enforce_file_format=True)
            self.assertTrue(self.w._load_generic_file(str(self.path),0))
            dock.start()
            self.assertIn(reason,dock.msg.text())
            self.assertFalse(dock.pending)
            self.assertFalse(dock.run_button.isEnabled())
        self.assertIsNone(dock.session.engine)

    def test_late_result(self):
        with patch("ui.cxr_review.Session.analyze",return_value={"stale":True}):
            dock=self.open_ai()
            self.assertTrue(dock.pending)
            self.w._clear_view_data(0)
            self.wait_done(lambda:dock.pending)
            self.assertIsNone(self.w.view_data[0].cxr_result)
            self.assertFalse(dock.save.isEnabled())

    def test_mammography(self):
        names=["RMLO2.dcm","LMLO3.dcm","RCC0.dcm","LCC1.dcm"]
        self.assertEqual(sort_files_for_mammo(names[::-1]),names)
        paths=[]
        for i,name in enumerate(names):
            ds=sample()
            ds.Modality='MG'
            ds.BodyPartExamined='BREAST'
            ds.ImageLaterality=name[0]
            ds.ViewPosition='MLO' if i<2 else 'CC'
            path=str(self.folder/names[3-i])
            ds.save_as(path,enforce_file_format=True)
            paths.append(path)
        self.w.load_files(paths[::-1])
        self.wait_done(lambda:self.w._active_load_token_by_view)
        self.assertEqual([d.file_path for d in self.w.view_data],paths)
        for i,v in enumerate(self.w.all_views):
            self.assertIs(self.w.view_layout.itemAtPosition(*divmod(i,2)).widget(),v)
        dock=self.open_ai()
        dock.all_visible()
        self.assertFalse(dock.pending)
        self.assertIn('Маммография',dock.msg.text())

    @unittest.skipUnless((BASE/"models/cxr_anatomy_seg.onnx").is_file(), "Нужны веса ОГК из выпуска")
    def test_cpu_4_views_and_overlays(self):
        w=self.w
        w.toolbar.mode_buttons[2].click()
        for i in range(1,4):
            ds=sample(12,1 if i%2 else 2)
            ds.ViewPosition='AP' if i%2 else 'PA'
            ds.Modality='CR' if i%2 else 'DX'
            path=str(self.folder/f'view{i}.dcm')
            ds.save_as(path,enforce_file_format=True)
            self.assertTrue(w._load_generic_file(path,i))
        w.set_active_view(self.v)
        dock=self.open_ai()
        dock.all_visible()
        self.assertEqual(len(dock.pending),4)
        pulse=[]
        C.QTimer.singleShot(30,lambda:pulse.append(len(dock.pending)))
        self.wait_done(lambda:dock.pending)
        self.assertTrue(pulse[0])
        for i,data in enumerate(w.view_data):
            rep=data.cxr_result
            self.assertIsNotNone(rep,data.cxr_message)
            self.assertEqual(rep['module'],'cxr_v1_1')
            self.assertEqual(rep['dicom_meta']['view_position'],'AP' if i%2 else 'PA')
            self.assertEqual(len(rep['checklist']),9)
            self.assertEqual(len(rep['image_scores']),19)
            rep['anatomy_contours']['heart']=[[[150,100],[700,400],[520,620]]]
            rep['findings'].append(dict(id='test',class_ru='Зона',evidence=[dict(bbox_xyxy=[130,130,600,500])]))
        for net in dock.session.engine.nets.values():
            self.assertEqual(net.get_providers(),['CPUExecutionProvider'])
        self.assertIn('Качество',dock.report.toPlainText())
        self.assertIn('Плевральный',dock.prob.toPlainText())
        with patch.object(W.QFileDialog,'getSaveFileName',return_value=(str(self.folder/'result.json'),'JSON')):
            dock.export()
        self.assertNotIn('never_export_this',(self.folder/'result.json').read_text(encoding='utf-8'))
        dock.layers[3].setChecked(True)
        for mode,count in [(0,1),(1,2),(2,4)]:
            w.toolbar.mode_buttons[mode].click()
            self.app.processEvents()
            self.assertEqual(w.current_mode_index,mode)
            self.assertEqual(dock.multi.isVisible(),count>1)
            visible=[v for v in w.all_views if v.isVisible()]
            self.assertEqual(len(visible),count)
            for v in visible:
                self.assertTrue(dock.current(v))
                self.assertGreater(v.width(),100)
                self.assertFalse(dock.geometry().intersects(C.QRect(v.mapTo(w,C.QPoint()),v.size())))
                on=v.viewport().grab().toImage()
                dock.layers[3].setChecked(False)
                self.assertNotEqual(on,v.viewport().grab().toImage())
                dock.layers[3].setChecked(True)
                self.assertEqual(len(v.annotation_items()),0)
        v=self.v
        def capture_scene():
            canvas=G.QImage(300,300,G.QImage.Format.Format_ARGB32)
            canvas.fill(0)
            painter=G.QPainter(canvas)
            v.scene().render(painter)
            painter.end()
            return canvas
        exported=capture_scene()
        dock.layers[0].setChecked(False)
        self.assertEqual(exported,capture_scene())
        dock.layers[0].setChecked(True)
        def verify_box():
            img=v.viewport().grab().toImage()
            item=w.view_data[0].pixmap_item
            # The pixmap is downsampled during interactive W/L, unlike source coordinates.
            point=C.QPointF(600*item.pixmap().width()/992,320*item.pixmap().height()/800)
            expected=v.mapFromScene(item.sceneTransform().map(point))
            self.assertTrue(img.rect().contains(expected))
            colors=[img.pixelColor(expected.x()+delta,expected.y()) for delta in range(-2,3)]
            self.assertTrue(any(c.red()>220 and c.blue()<135 and c.green()>160 for c in colors))
        verify_box()
        v.scale(1.6,1.6)
        v.translate(12,7)
        verify_box()
        old=(w.view_data[0].ww,w.view_data[0].wc)
        w._on_window_level_started(v)
        w._on_window_level_changed(v,20,-15)
        self.assertNotEqual(old,(w.view_data[0].ww,w.view_data[0].wc))
        QtTest.QTest.qWait(50)
        verify_box()
        w._on_window_level_finished(v)
        verify_box()
        self.assertTrue(dock.current(v))
        for rotation in (0,90,180,270):
            w.view_data[0].rotation=rotation
            w.view_data[0].flip_h=True
            w._apply_item_transformations(0)
            w._update_view_after_transform(0)
            point=C.QPointF(150,100)
            self.assertEqual(v._annotation_transform.map(point),w.view_data[0].pixmap_item.sceneTransform().map(point))
            self.assertFalse(v.viewport().grab().isNull())
        before=w.view_data[0].cxr_result
        w.swap_view_data(0,1)
        self.assertIs(w.all_views[1].measurement_data.cxr_result,before)
        self.assertTrue(dock.current(w.all_views[1]))
        w.resize(800,530)
        self.app.processEvents()
        self.assertTrue(w.sidebar.is_collapsed)
        self.assertTrue(all(v.width()>100 and dock.current(v) for v in w.all_views))
        dock.hide()
        self.assertFalse(dock.current(v))

    def test_file_replaced_before_worker(self):
        ds=sample()
        ds.ViewPosition="AP"
        ds.save_as(self.path,enforce_file_format=True)
        dock=self.open_ai()
        self.wait_done(lambda:dock.pending)
        self.assertIn("изменился",dock.msg.text())
        self.assertIsNone(dock.session.engine)
