"""FFDM only. Original pixel coordinates. Canonical chest wall on left."""
import numpy as np, cv2,hashlib
from pydicom.pixels import apply_modality_lut, apply_voi_lut
cv2.setNumThreads(1)
H,W=1280,896
def dicom_pixels(d):
 if d.get('Modality')!='MG' or int(d.get('NumberOfFrames',1))!=1 or d.PhotometricInterpretation not in ('MONOCHROME1','MONOCHROME2'):raise ValueError('unsupported FFDM')
 a=d.pixel_array
 if a.ndim!=2:raise ValueError('grayscale')
 digest=hashlib.sha256(a.tobytes()).hexdigest()
 pad=d.get('PixelPaddingValue')
 invalid=None
 if pad is not None:
  lo,hi=sorted([int(pad),int(d.get('PixelPaddingRangeLimit',pad))])
  invalid=(a>=lo)&(a<=hi)
 identity=not d.get('ModalityLUTSequence') and float(d.get('RescaleSlope',1))==1 and float(d.get('RescaleIntercept',0))==0
 x=a if identity else apply_modality_lut(a,d)
 if d.get("VOILUTSequence") and x.dtype.kind=='f':
  x=np.rint(x).astype('int32')
 if d.get('VOILUTSequence') or ('WindowCenter' in d and 'WindowWidth' in d):
  x=apply_voi_lut(x,d,index=0,prefer_lut=True)
 x=np.asarray(x,np.float32)
 if d.PhotometricInterpretation=='MONOCHROME1':x=np.subtract(x.max(),x)
 if invalid is not None:
  if not x.flags.writeable:x=x.copy()
  x[invalid]=x.min()
 return x,digest
def crop(x):
 h,w=x.shape
 if max(h,w)<1024 or min(h,w)<512:raise ValueError('low resolution')
 small=cv2.resize(x,(320,384),interpolation=cv2.INTER_AREA)
 lo,hi=np.percentile(small,[.3,99.95])
 if not hi>lo:raise ValueError('flat')
 gray=np.clip((small-lo)*(255/(hi-lo)),0,255).astype('uint8')
 th,_=cv2.threshold(gray,0,255,cv2.THRESH_OTSU)
 binary=(gray>max(3,min(24,th*.18))).astype('uint8')
 binary=cv2.morphologyEx(binary,cv2.MORPH_CLOSE,np.ones((9,9),np.uint8))
 _,map_,stats,_=cv2.connectedComponentsWithStats(binary)
 if len(stats)<2:raise ValueError('no tissue')
 k=1+int(stats[1:,-1].argmax())
 a,b,c,e,area=stats[k]
 if area<.035*gray.size:raise ValueError('poor ROI')
 mask=map_==k
 flip=bool(mask[:,-80:].sum()>mask[:,:80].sum())
 l=max(0,int((a-10)*w/320));r=min(w,int((a+c+10)*w/320))
 t=max(0,int((b-12)*h/384));u=min(h,int((b+e+12)*h/384))
 if r-l<.23*w or u-t<.32*h:l,t,r,u=0,0,w,h
 ratio=min(W/(r-l),H/(u-t))
 nw,nh=round((r-l)*ratio),round((u-t)*ratio)
 y=cv2.resize(x[t:u,l:r],(nw,nh),interpolation=cv2.INTER_AREA if ratio<=1 else cv2.INTER_LINEAR)
 if flip:y=y[:,::-1]
 # Keep high contrast detail, including small bright objects, up to original maximum.
 upper=max(float(hi),min(float(y.max()),float(hi+.20*(hi-lo))))
 z=np.zeros((H,W),np.uint16)
 off=(H-nh)//2
 z[off:off+nh,:nw]=np.rint(np.clip((y-lo)/(upper-lo),0,1)*65535).astype('uint16')
 return z,[l,t,r,u,nw,nh,off,flip]
def box_map(b,g,inverse=False):
 l,t,r,u,nw,nh,off,flip=g
 x,y,X,Y=b
 if inverse:
  if flip:x,X=nw-X,nw-x
  return [l+x*(r-l)/nw,t+(y-off)*(u-t)/nh,l+X*(r-l)/nw,t+(Y-off)*(u-t)/nh]
 x,X=(x-l)*nw/(r-l),(X-l)*nw/(r-l)
 if flip:x,X=nw-X,nw-x
 return [x,off+(y-t)*nh/(u-t),X,off+(Y-t)*nh/(u-t)]
def view(d):
 v=str(d.get("ViewPosition","")).upper()
 if v not in ('CC','MLO'):
  for code in d.get("ViewCodeSequence",[]):
   desc=''.join(c for c in str(code.get('CodeMeaning','')).lower() if c.isalpha())
   if desc in ('craniocaudal','cc'):v='CC'
   if desc in ('mediolateraloblique','mlo'):v='MLO'
 return v
