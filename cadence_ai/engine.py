from pathlib import Path
import hashlib,json,time
import cv2,numpy as np,onnxruntime as ort,pydicom
from .preprocess import decode
from .aggregate import aggregate
from .fusion import fuse,rescore,sigmoid
from .postprocess import decode_multiclass
from .eligibility import validate
CONFIG_SHA='c8a0185294e1bf11be13d980130cea144e1b7e664af7728dcd2087976659cb24'

DISCLAIMER="Вспомогательный инструмент анализа. Не является медицинским изделием и не заменяет заключение врача-рентгенолога."
BASE=Path(__file__).resolve().parent

class Engine:
    def __init__(self,folder=BASE/'models',threads=8):
        folder=Path(folder)
        data=(folder/'frozen.json').read_bytes()
        if hashlib.sha256(data).hexdigest()!=CONFIG_SHA:
            raise ValueError("Нарушена целостность конфигурации v1.1")
        self.cfg=json.loads(data)
        options=ort.SessionOptions()
        options.intra_op_num_threads=threads
        options.inter_op_num_threads=1
        # Sequential ORT sessions share a CPU. Let idle pools sleep.
        options.add_session_config_entry("session.intra_op.allow_spinning","0")
        options.add_session_config_entry("session.inter_op.allow_spinning","0")
        self.nets={}
        for name in self.cfg['models']:
            p=folder/(name+'.onnx')
            with p.open('rb') as stream:
                digest=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest!=self.cfg['hashes'][p.name]:
                raise ValueError(f'Нарушена целостность {name}')
            self.nets[name]=ort.InferenceSession(str(p),options,providers=['CPUExecutionProvider'])

    def analyze(self,source,preset='balanced'):
        if preset not in ('balanced','high_sensitivity'):raise ValueError('Неизвестный пресет')
        t=time.perf_counter()
        ds=source if isinstance(source,pydicom.dataset.Dataset) else pydicom.dcmread(source)
        v=validate(ds)
        gray=decode(ds)
        h,w=gray.shape
        if min(h,w)<256 or max(h,w)>2*min(h,w):raise ValueError('Неподходящий размер снимка')
        spacing=ds.get('PixelSpacing')
        if spacing is not None:
            spacing=list(map(float,spacing))
            if len(spacing)!=2 or not np.isfinite(spacing).all() or min(spacing)<=0:spacing=None
        y=cv2.resize(gray,(512,512),interpolation=cv2.INTER_AREA)
        z=cv2.resize(gray,(768,768),interpolation=cv2.INTER_AREA)
        side=self.cfg['side']
        cls=y if side==512 else np.rint(cv2.resize(y.astype('float32'),(side,side),interpolation=cv2.INTER_LINEAR))
        def run(name,a,first=False):
            sess=self.nets[name]
            inp=np.ascontiguousarray(a,dtype='float32')[None,None]/255
            if sess.get_inputs()[0].shape[1]==3:inp=np.repeat(inp,3,axis=1)
            pred=sess.run([sess.get_outputs()[0].name] if first else None,{sess.get_inputs()[0].name:inp})
            if not all(np.isfinite(u).all() for u in pred):raise ValueError('Численная ошибка модели')
            return pred[0] if first else pred
        anatomy=run('cxr_anatomy_seg',y,True)
        opacity=run('cxr_opacity',z)
        logits=0
        for tag,tta,weight in self.cfg['ensemble']:
            name='cxr_teacher' if tag=='teacher' else tag
            vec=run(name,cls,True)
            if tta:vec=(vec+run(name,cls[:,::-1],True))/2
            logits=logits+weight*vec
        recipe=self.cfg['localization']
        high=cv2.resize(gray,(1024,1024),interpolation=cv2.INTER_AREA)
        boxes=[]
        for tag in recipe['models']:
            if tag=='expert50':
                raw=run(tag,cv2.resize(high,(896,896),interpolation=cv2.INTER_AREA),True)
            else:
                raw=run('cxr_pathology_det',z,True) if tag=='base' else run(tag,high,True)
            boxes.append([[(float(sigmoid(s)),b) for s,b in label] for label in decode_multiclass(raw)])
        det=rescore(fuse(boxes,recipe['weights']),logits[0],recipe['beta'])
        findings=aggregate(gray,v,preset,self.cfg,anatomy,det,opacity,logits)
        return dict(schema_version='1.1',module='cxr_v1_1',disclaimer=DISCLAIMER,preset=preset,
          inference_ms=round((time.perf_counter()-t)*1000,1),
          ood_check=dict(is_valid_modality_and_view=True,detected_view=v,
            warning_ru="Проверены теги и размеры. Независимой проверки области тела по пикселям нет."),
          dicom_meta=dict(body_part='CHEST',view_position=v,photometric=str(ds.PhotometricInterpretation),
            orig_size=[w,h],pixel_spacing_mm=spacing),**findings)
