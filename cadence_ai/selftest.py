"""Run with python -m cadence_ai.selftest. Synthetic data, no network."""
from pathlib import Path
import tempfile,json
import numpy as np
from pydicom.dataset import FileDataset,FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian,generate_uid,DigitalXRayImageStorageForPresentation
from .engine import Engine
from .preprocess import decode
from .cxr_geometry import measure

def sample(bits=12,mono=2):
    meta=FileMetaDataset()
    meta.TransferSyntaxUID=ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID=DigitalXRayImageStorageForPresentation
    meta.MediaStorageSOPInstanceUID=generate_uid()
    d=FileDataset(None,{},file_meta=meta,preamble=bytes(128))
    d.SOPClassUID=meta.MediaStorageSOPClassUID
    d.SOPInstanceUID=meta.MediaStorageSOPInstanceUID
    d.Modality='DX'
    d.ViewPosition='PA'
    d.PatientName='PRIVATE^SYNTHETIC'
    d.PatientID='never_export_this'
    d.BodyPartExamined='CHEST'
    d.PhotometricInterpretation='MONOCHROME'+str(mono)
    d.PixelSpacing=[.15,.17]
    d.Rows=800;d.Columns=992;d.SamplesPerPixel=1
    d.BitsStored=bits;d.BitsAllocated=8 if bits==8 else 16
    d.HighBit=bits-1;d.PixelRepresentation=0
    a=np.random.default_rng(42).integers(0,2**bits,(800,992),dtype=np.uint8 if bits==8 else np.uint16)
    if mono==1:a=(2**bits-1)-a
    d.PixelData=a.tobytes()
    return d

def run(folder=None,n=6):
    for bits in (8,12,16):
        a,b=sample(bits,1),sample(bits,2)
        assert np.max(np.abs(decode(a).astype('int16')-decode(b)))<=1
    d=sample()
    d.PixelPaddingValue=0
    d.RescaleSlope=-1
    assert decode(d).shape==(800,992)
    m=np.zeros((14,128,128),bool)
    m[4,10:112,73:114]=True
    m[5,10:112,14:55]=True
    m[8,50:98,40:90]=True
    g=measure(decode(d),m,'PA')
    assert g['measurements'][0]['value']==.5
    assert not measure(decode(d),m&False,'AP')['measurements']
    engine=Engine(folder) if folder else Engine()
    for attr,bad in [('Modality','CT'),('BodyPartExamined','HAND'),('ViewPosition','LL'),('NumberOfFrames',2),('PhotometricInterpretation','RGB')]:
        case=sample()
        setattr(case,attr,bad)
        try:engine.analyze(case)
        except ValueError:pass
        else:raise AssertionError(attr)
    times=[]
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(n+1):
            ds=sample(12,1+i%2)
            ds.ViewPosition='AP' if i%2 else 'PA'
            filename=Path(tmp)/'synthetic.dcm'
            ds.save_as(filename,enforce_file_format=True)
            data=engine.analyze(filename,'balanced' if i%2 else 'high_sensitivity')
            encoded=json.dumps(data,ensure_ascii=False,allow_nan=False)
            assert 'PRIVATE' not in encoded and 'never_export_this' not in encoded
            assert len(data['checklist'])==9 and len(data['image_scores'])==19
            for f in data['findings']:
                if f['bbox_xyxy']:
                    x,y,u,v=f['bbox_xyxy']
                    assert 0<=x<=u<=992 and 0<=y<=v<=800
            if i:times.append(data['inference_ms'])
    return dict(passed=True,selected=engine.cfg['selected'],runs=n,p50_ms=float(np.median(times)),p95_ms=float(np.percentile(times,95)),
                input='synthetic DICOM 992x800 12-bit PA/AP MONOCHROME1/2',threads=8,provider='CPUExecutionProvider')

if __name__=='__main__':print(json.dumps(run(),indent=2))
