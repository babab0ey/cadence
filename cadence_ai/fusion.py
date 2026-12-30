"""Shared deterministic fusion for offline and GPU pipelines."""
import numpy as np

def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-35,35)))

def fuse_class(a,b,weights,threshold=.45):
    # Greedy match, one box per detector per cluster. Confidence discount for singletons.
    if not b or not a:
        return [(s*.65,r) for s,r in (a or b)]
    left=np.stack([r for _,r in a])
    right=np.stack([r for _,r in b])
    def area(r):return np.prod(np.maximum(r,0),-1)
    inter=area(np.minimum(left[:,None,2:],right[:,2:])-np.maximum(left[:,None,:2],right[:,:2]))
    iou=inter/np.maximum(area(left[:,2:]-left[:,:2])[:,None]+area(right[:,2:]-right[:,:2])-inter,1e-8)
    used=set()
    merged=[]
    wa,wb=weights
    for i,(s,r) in enumerate(a):
        j=int(iou[i].argmax())
        if iou[i,j]<threshold:
            merged.append((s*.65,r))
            continue
        t,q=b[j]
        used.add(j)
        iou[:,j]=-1
        score=wa*s+wb*t
        merged.append((float(score),(wa*s*r+wb*t*q)/max(score,1e-12)))
    merged.extend((s*.65,r) for j,(s,r) in enumerate(b) if j not in used)
    merged.sort(key=lambda t:-t[0])
    return merged[:5]

def fuse(predictions,weights):
    if len(predictions)==1:return predictions[0]
    return [fuse_class(a,b,weights) for a,b in zip(*predictions,strict=True)]

def rescore(proposals,logits,beta):
    # Image score changes ranking across images only. No spatial constraints from CAM.
    scale=sigmoid(np.asarray(logits,dtype=float))**beta
    return [[(float(s*scale[k]),b) for s,b in candidates] for k,candidates in enumerate(proposals)]
