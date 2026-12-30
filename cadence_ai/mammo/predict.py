"""Offline research inference, one ipsilateral mammography pair at a time."""
from pathlib import Path
import numpy as np,pydicom,hashlib,json,onnxruntime as ort
from .preprocess import dicom_pixels,crop,view,box_map,H,W
def sigmoid(x):return 1/(1+np.exp(-np.clip(x,-40,40)))
def sm(x):
 y=np.exp(x-x.max());return y/y.sum()
def decode(loc):
 import cv2
 out=[]
 for c,heat in enumerate(loc[:10]):
  p=sigmoid(heat)
  peaks=(p==cv2.dilate(p,np.ones((3,3),np.uint8)))
  y,x=np.nonzero(peaks)
  for j in np.argsort(-p[y,x])[:100]:
   u,v=x[j],y[j]
   f=loc[10:,v,u]
   xy=(np.array([u,v])+sigmoid(f[:2]))*8
   half=np.exp(np.clip(f[2:],-1,5.1))*4
   out.append([c,float(p[v,u]),*(xy-half).tolist(),*(xy+half).tolist()])
 return sorted(out,key=lambda a:-a[1])[:100]
class Predictor:
 def __init__(self,folder=None,threads=6):
  folder=Path(folder or Path(__file__).parent/'models')
  self.cfg=json.loads((folder/'config.json').read_text(encoding='utf8'))
  file=folder/'model.onnx'
  with file.open('rb') as f:
   if hashlib.file_digest(f,'sha256').hexdigest()!=self.cfg['sha256']:raise ValueError('ONNX checksum')
  opt=ort.SessionOptions();opt.intra_op_num_threads=threads;opt.inter_op_num_threads=1
  opt.add_session_config_entry('session.intra_op.allow_spinning','0')
  self.m=ort.InferenceSession(str(file),opt,providers=['CPUExecutionProvider'])
  self.previous=None
  if self.cfg.get('combination','solo')!='solo':
   old=folder/'previous.onnx'
   with old.open('rb') as f:
    if hashlib.file_digest(f,'sha256').hexdigest()!=self.cfg['previous_sha256']:raise ValueError('Previous ONNX checksum')
   self.previous=ort.InferenceSession(str(old),opt,providers=['CPUExecutionProvider'])
 def run_view(self,x):
  y=self.m.run(None,{'ffdm':x})
  if not all(np.isfinite(t).all() for t in y):raise ValueError('Nonfinite output')
  a=decode(y[1][0])
  if self.previous is not None:
   from .blend import merge
   h=self.previous.run(['local'],{'ffdm':x})[0]
   if not np.isfinite(h).all():raise ValueError('Nonfinite localization')
   a=merge(a,decode(h[0]),self.cfg['combination'])
  return y[0],a
 def analyze(self,paths,preset="balanced"):
  if preset not in ('balanced','high_sensitivity'):raise ValueError('preset')
  ds=[p if isinstance(p,pydicom.dataset.Dataset) else pydicom.dcmread(p) for p in paths]
  if any(str(d.get('Modality',''))!='MG' or str(d.get('PresentationIntentType','FOR PRESENTATION'))=='FOR PROCESSING' for d in ds):
   raise ValueError('Expected digital mammograms for presentation')
  if len(ds)!=2 or {view(d) for d in ds}!={'MLO','CC'}:raise ValueError('Provide CC and MLO views')
  sides={str(d.get('ImageLaterality') or d.get('Laterality','')) for d in ds}
  if len(sides)!=1 or not sides.issubset({'L','R'}) or len({d.StudyInstanceUID for d in ds})!=1 or len({str(d.get('PatientID','')) for d in ds})!=1:raise ValueError('Expected same study, patient and side')
  cfg=self.cfg;z=[];marks=[]
  for d in ds:
   x,_=dicom_pixels(d);a,g=crop(x)
   y=self.run_view(a[None,None].astype('float32')/65535)
   z.append(y[0][0])
   if len(y)>1:
    from .localization import policy
    for c,s,*b in policy(y[1],cfg['scheme']):
     par=cfg['localization'][c]
     if par.get(preset) is None or s<par[preset]:continue
     xy=box_map(b,g,True)
     xy=np.clip(xy,0,[d.Columns,d.Rows,d.Columns,d.Rows]).tolist()
     if xy[2]>xy[0] and xy[3]>xy[1]:marks.append(dict(view=view(d),label=par['label'],score=s,box_xyxy=xy,low_support=par['low_support']))
  p=np.mean(z,axis=0)
  result=dict(side=next(iter(sides)),model=cfg['variant'],warning=cfg['limitations'],findings=marks)
  if cfg['variant']=='cmmd':
   risk=sigmoid(p[0]/cfg['temperature'])
   result['biopsy_score']=float(risk)
  else:
   b=sm(p[:5]/cfg['bi_temperature']+np.asarray(cfg['bi_shift']));den=sm(p[5:9]/cfg['density_temperature']+np.asarray(cfg['density_shift']))
   risk=.5*sigmoid(p[9]/cfg['high_temperature'])+.5*b[3:].sum()
   risk=float(sigmoid(np.log(np.clip(risk,1e-7,1-1e-7)/np.clip(1-risk,1e-7,1))+cfg['risk_shift']))
   result.update(birads_1_5=b.tolist(),density_A_D=den.tolist(),high_birads_score=float(risk))
  t=cfg['thresholds'][preset]
  result['flag']=bool(risk>=t) if t is not None else None
  return result
