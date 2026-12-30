"""Common NumPy postprocessing for FP32 and ONNX outputs. No calibrated scores."""
import numpy as np


def iou(box, boxes):
    def area(d):
        return d.clip(min=0).prod(-1)
    inter = area(np.minimum(box[2:],boxes[:,2:]) - np.maximum(box[:2],boxes[:,:2]))
    total = area(box[2:]-box[:2]) + area(boxes[:,2:]-boxes[:,:2])
    return inter / np.maximum(total - inter,1e-8)


def decode(logits, maps):
    size = maps.shape[-1]
    y,x = np.mgrid[:size,:size]
    grid = (np.stack([x,y],-1).reshape(1,-1,2).astype("float32") + .5)/size
    a = maps.reshape(len(maps),5,-1).transpose(0,2,1)
    center = grid + .18*np.tanh(a[...,1:3])
    wh = np.array([.22,.31],dtype="float32")*np.exp(np.clip(a[...,3:5],-3,1.3))
    boxes = np.concatenate([center-wh/2,center+wh/2],axis=2).clip(0,1)
    score = 1/(1+np.exp(-np.clip(a[...,0],-30,30)))
    presence = 1/(1+np.exp(-np.clip(logits,-30,30)))
    scores = score*presence[:,None]
    results = []
    for s,b in zip(scores,boxes):
        order = np.argsort(-s)[:40]
        keep = []
        while len(order) and len(keep)<6:
            i = order[0]
            if (b[i,2:]>b[i,:2]).all():
                keep.append((float(s[i]),b[i]))
            order = order[1:]
            if len(order):
                order = order[iou(b[i],b[order])<.3]
        results.append(keep)
    return presence,results


def decode_multiclass(raw):
    """Same 20 local candidates and class-wise NMS as the GPU evaluator."""
    side=raw.shape[-1]
    yy,xx=np.mgrid[:side,:side]
    grid=(np.stack([xx,yy],-1).reshape(-1,2).astype('float32')+.5)/side
    result=[]
    for head in raw.reshape(-1,5,side*side):
        order=np.argsort(-head[0],kind="stable")[:20]
        center=grid[order]+.18*np.tanh(head[1:3].T[order])
        wh=np.array([.22,.31],np.float32)*np.exp(np.clip(head[3:].T[order],-3,1.4))
        boxes=np.concatenate([center-wh/2,center+wh/2],axis=1).clip(0,1)
        keep=[]
        for i,k in enumerate(order):
            if keep and np.max(iou(boxes[i],np.stack([b for _,b in keep])))>.3:continue
            keep.append((float(head[0,k]),boxes[i]))
            if len(keep)==5:break
        result.append(keep)
    return result
