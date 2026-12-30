"""Mask-derived measurements, with coordinates in original image pixels."""
import cv2
import numpy as np

NAMES="left_clavicle right_clavicle left_scapula right_scapula left_lung right_lung left_hilum right_hilum heart aorta diaphragm mediastinum trachea spine".split()

def component(mask):
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if n==1:return mask.astype(bool)
    return labels==(1+np.argmax(stats[1:,cv2.CC_STAT_AREA]))

def span(mask):
    yy,xx=np.nonzero(mask)
    if not len(xx):return None
    return int(xx.min()),int(xx.max()+1),int(yy.min()),int(yy.max()+1)

def measure(gray,masks,view,with_contours=True):
    masks=np.asarray(masks)>0
    H,W=gray.shape
    h,w=masks.shape[1:]
    def point(x,y):
        return [min(W-1,max(0,int(round(x*W/w)))),min(H-1,max(0,int(round(y*H/h))))]
    left,right,heart=[component(masks[i]) for i in [4,5,8]]
    union=left|right
    bounds=span(union)
    valid=bool(min(left.sum(),right.sum())>.025*h*w and union.mean()<.85)
    warnings=[]
    if not valid:warnings.append("Ненадёжные маски лёгких")
    if valid and np.nonzero(left)[1].mean()<np.nonzero(right)[1].mean():
        warnings.append("Проверьте ориентацию и метки сторон")
        valid=False
    quality=dict(lung_masks_usable=valid,warnings_ru=warnings)
    measurements=[]
    details={}
    if valid:
        x0,x1,y0,y1=bounds
        width=x1-x0
        quality.update(symmetry_ratio=round(float(min(left.sum(),right.sum())/max(left.sum(),right.sum())),4),
                       inspiration_height_width=round((y1-y0)*H*w/(h*width*W),4),
                       apex_near_edge=bool(y0<=2),base_near_edge=bool(y1>=h-2 or x0<=1 or x1>=w-1))
        quality["coverage_ok"]=not (quality["apex_near_edge"] or quality["base_near_edge"])
        if not quality["coverage_ok"]:warnings.append("Проверьте охват верхушек и синусов")
        # Use fixed resolution for comparable edge energy.
        im=cv2.resize(gray,(512,512),interpolation=cv2.INTER_AREA)
        lung=cv2.resize(union.astype('uint8'),(512,512),interpolation=cv2.INTER_NEAREST)>0
        quality["sharpness_laplacian_variance"]=round(float(cv2.Laplacian(im,cv2.CV_32F)[lung].var()),3)
        thumb=cv2.resize(im,(w,h),interpolation=cv2.INTER_AREA)
        for tag,z in (("lung",union),("heart",heart)):
            a=thumb[z]
            if len(a):quality[tag+"_clipped_fraction"]=round(float(((a<=3)|(a>=252)).mean()),5)
        ax=next((float(np.median(np.nonzero(masks[k])[1])) for k in (13,12) if masks[k].sum()>20),None)
        if ax is not None:
            details["midline_x_px"]=point(ax,0)[0]
            ls,rs=[span(component(masks[k])) for k in [0,1]]
            if ls and rs and ls[0]>ax>rs[1]:
                quality["clavicle_distance_ratio"]=round((ls[0]-ax)/(ax-rs[1]),4)
            for name,k in (("trachea",12),("mediastinum",11)):
                region=masks[k,:max(1,(y0+y1)//2)]
                if region.sum()>15:
                    details[name+"_offset_fraction"]=round(float((np.median(np.nonzero(region)[1])-ax)/width),4)
                    details[name+"_upper_width_fraction"]=round(float(np.max(region.sum(1))/width),4)
        if heart.sum()>.01*h*w:
            # Same horizontal span as frozen JSRT evaluation.
            l,r,t,b=span(masks[8])
            u,v,_,_=span(masks[4]|masks[5])
            line1=[point(l,(t+b)/2),point(r,(t+b)/2)]
            line2=[point(u,y0+.72*(y1-y0)),point(v,y0+.72*(y1-y0))]
            measurements.append(dict(id="ctr",name_ru="Приближение КТИ по маскам",unit="ratio",
                value=round((r-l)/(v-u),4),status="review" if view=="PA" else "projection_limited",
                note_ru="Знаменатель рассчитан по размаху масок лёгких."+
                         (" В AP возможна проекционная ошибка." if view=="AP" else " Сверьте границы вручную."),
                editable_points=line1+line2,
                lines=[dict(label=k,p1=a,p2=b) for k,(a,b) in zip(["heart_width","lung_span"],[line1,line2])]))
        else:warnings.append("Маска сердца недостаточна для расчёта")
        for side,z in (("left",left),("right",right)):
            l,r,t,b=span(z)
            cols=np.arange(l,r)
            bottom=h-1-np.argmax(z[::-1,l:r],axis=0)
            central=(cols>=l+.28*(r-l))&(cols<l+.72*(r-l))
            lateral=(cols>l+.63*(r-l)) if side=="left" else (cols<l+.37*(r-l))
            if not (central.any() and lateral.any()):continue
            i=np.argmin(np.where(central,bottom,h))
            j=np.argmax(np.where(lateral,bottom,-1))
            g=dict(dome_approx=point(cols[i]+.5,bottom[i]+.5),sinus_approx=point(cols[j]+.5,bottom[j]+.5),
                   base_depth_fraction=round(float((bottom[j]-bottom[i])/h),4))
            contour=max(cv2.findContours(z.astype('uint8'),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)[0],key=cv2.contourArea)[:,0]
            q=np.argmin(np.linalg.norm(contour-[cols[j],bottom[j]],axis=1))
            a,c=(contour[[(q-7)%len(contour),(q+7)%len(contour)]]-contour[q])*[W/w,H/h]
            den=np.linalg.norm(a)*np.linalg.norm(c)
            if den:g["corner_angle_proxy_deg"]=round(float(np.degrees(np.arccos(np.clip(a@c/den,-1,1)))),1)
            details[side]=g
    quality["passed"]=valid and not warnings
    contours={}
    if with_contours:
        for key,z in zip(NAMES,masks):
            curves=cv2.findContours(z.astype("uint8"),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
            contours[key]=[[point(x+.5,y+.5) for x,y in cv2.approxPolyDP(c,.65,True)[:,0]]
                           for c in curves if cv2.contourArea(c)>10]
    return dict(quality_check=quality,measurements=measurements,geometry=details,anatomy_contours=contours)
