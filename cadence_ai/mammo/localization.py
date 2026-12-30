"""Lesion-level localization. No diagnosis or activity inferred from a proposal."""
import numpy as np
def policy(items,mode):
    if mode=='fine':ids=set(range(10))
    elif mode=='pooled':ids={4}
    elif mode=='grouped':ids=set(range(4))
    else:raise ValueError(mode)
    keep=[]
    for c,p,*b in sorted(items,key=lambda q:-float(q[1])):
        c=int(c)
        if c not in ids:continue
        box=np.array(b)
        if keep:
            arr=np.array([v[2:] for v in keep])
            inter=np.maximum(0,np.minimum(box[2:],arr[:,2:])-np.maximum(box[:2],arr[:,:2])).prod(1)
            overlap=inter/np.maximum(np.prod(box[2:]-box[:2])+np.prod(arr[:,2:]-arr[:,:2],1)-inter,1e-8)
            if np.max(overlap)>.35:continue
        keep.append([c,float(p),*b])
        if len(keep)>=12:break
    return keep
