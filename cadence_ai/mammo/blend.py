"""Deterministic lesion proposal fusion. Scores are not diagnoses."""
import numpy as np
from .localization import policy
def merge(a,b,mode):
 if mode=='solo':return a
 # Old and new candidates were calibrated separately. Retain the native
 # confidences and learn the operating points of the union on cal only.
 priority={2,3,4,7}
 if mode=='specialist':
  q=[v for v in a if int(v[0]) not in priority]+[v for v in b if int(v[0]) in priority]
  return sorted(q,key=lambda v:-float(v[1]))[:100]
 if mode!='wbf':raise ValueError('unknown combination')
 x=policy(a,'fine');y=policy(b,'fine');matches=set();pred=[]
 for c,p,*r in x:
  r=np.asarray(r);best=.4;hit=None
  for i,(k,t,*u) in enumerate(y):
   if i in matches or k!=c:continue
   u=np.asarray(u)
   inter=np.maximum(0,np.minimum(r[2:],u[2:])-np.maximum(r[:2],u[:2])).prod()
   ratio=inter/max(np.prod(r[2:]-r[:2])+np.prod(u[2:]-u[:2])-inter,1e-8)
   if ratio>best:hit=i;best=ratio
  w=.35 if c in priority else .65
  if hit is None:pred.append([c,float(p*(.55+.45*w)),*r]);continue
  matches.add(hit)
  _,q,*u=y[hit]
  score=float(w*p+(1-w)*q)
  pred.append([c,score,*((w*p*r+(1-w)*q*np.asarray(u))/max(score,1e-12))])
 for i,(c,p,*u) in enumerate(y):
  if i not in matches:pred.append([c,float(p*(.55+.45*(.65 if c in priority else .35))),*u])
 return sorted(pred,key=lambda v:-float(v[1]))
