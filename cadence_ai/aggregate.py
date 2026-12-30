"""Russian review checklist. No automatic normal conclusion or diagnosis."""
import numpy as np
from .cxr_geometry import measure
from .postprocess import decode,decode_multiclass

RU={"Atelectasis":"Признаки ателектаза","Calcification":"Кальцификация","Cardiomegaly":"Увеличение сердечной тени",
    "Consolidation":"Консолидация","Diffuse Nodule":"Диффузные очаговые тени","Effusion":"Плевральный выпот",
    "Emphysema":"Эмфизематозные изменения","Fibrosis":"Фиброзные изменения","Fracture":"Линия перелома",
    "Mass":"Объёмная тень","Nodule":"Очаговая тень","Pleural Thickening":"Утолщение плевры",
    "Pneumothorax":"Признаки пневмоторакса","Infiltration":"Инфильтративные изменения",
    "Pneumonia":"Затемнение по метке Pneumonia","Edema":"Признаки отёка","Hernia":"Грыжа",
    "No Finding":"Без находок по метке NIH","Opacity":"Затемнение"}
SECTIONS=[
    ("quality","Качество и симметричность",[],"Проверьте вдох, экспозицию, ротацию и границы полей."),
    ("fields","Прозрачность лёгочных полей",["Opacity","Atelectasis","Infiltration","Consolidation","Pneumonia","Mass","Nodule","Diffuse Nodule","Emphysema","Calcification"],"Сверьте прозрачность и локальные тени."),
    ("pattern","Лёгочный рисунок",["Edema","Fibrosis"],"Есть только косвенные признаки. Рисунок оценивает врач."),
    ("hila","Корни лёгких",[],"Маски ориентировочные. Для структуры и расширения корней нет целевой разметки."),
    ("diaphragm","Диафрагма и синусы",["Effusion","Hernia"],"Точки куполов и синусов рассчитаны по границе лёгкого. Проверьте их вручную."),
    ("heart","Сердце и крупные сосуды",["Cardiomegaly"],"КТИ приблизительный. Патология аорты отдельно не оценивалась."),
    ("mediastinum","Средостение",[],"Сверьте положение оси и укладку. Причина отклонения не определяется."),
    ("pleura","Плевра",["Pleural Thickening","Effusion","Pneumothorax"],"Проверьте также верхушки и синусы."),
    ("bones","Костный каркас и мягкие ткани",["Fracture"],"Чувствительность к переломам ограничена. Мягкие ткани оцените вручную.")]

def prob(par,x):
    if not par['available']:return None
    return float(1/(1+np.exp(-np.clip(par['a']*float(x)+par['b'],-40,40))))

def region(masks,box,valid):
    if not valid:return 'Требуется ручная локализация',False
    h,w=masks.shape[1:]
    l,t,r,b=np.rint(box*[w,h,w,h]).astype(int)
    area=masks[4:6,t:b,l:r].sum(axis=(1,2))
    if not area.any():return 'Вне масок лёгких, проверить вручную',False
    side=int(area.argmax())
    y=np.nonzero(masks[side+4])[0]
    fraction=((t+b)/2-y.min())/max(1,np.ptp(y))
    level='верхняя' if fraction<1/3 else 'нижняя' if fraction>2/3 else 'средняя'
    return ('Левое' if side==0 else 'Правое')+' лёгкое, '+level+' треть',True

def aggregate(gray,view,preset,cfg,anatomy,det,opacity,logits):
    h,w=gray.shape
    masks=anatomy[0]>0
    geo=measure(gray,masks,view)
    valid=geo['quality_check']['lung_masks_usable']
    scores={};active={};unavailable=[];excluded=0
    def add(k,p,par,model,box=None):
        nonlocal excluded
        if p is None or p<par[preset] or k=='No Finding':return
        item=active.setdefault(k,dict(id='f'+str(len(active)+1),class_en=k,class_ru=RU[k],roi_verified=False,
             evidence=[],low_support_warning=False,bbox_xyxy=None,anatomical_zone_ru="Без точной локализации"))
        e=dict(source=model,score_calibrated=round(p,6),threshold=par[preset],low_support=par.get('low_support',False))
        if box is not None:
            zone,overlap=region(masks,box,valid)
            if valid and not overlap and k in ('Consolidation','Opacity','Effusion'):
                if not item['evidence']:del active[k]
                excluded+=1
                return
            rect=np.rint(box*[w,h,w,h]).astype(int).tolist()
            e.update(bbox_xyxy=rect,anatomical_zone_ru=zone,score_type='matched_box')
            if item['bbox_xyxy'] is None:item.update(bbox_xyxy=rect,anatomical_zone_ru=zone)
        else:e['score_type']='image_label'
        item['evidence'].append(e)
        item['low_support_warning']|=e['low_support']
    for k,x in zip(cfg['classes'],logits[0],strict=True):
        par=cfg['classifier'][view][k]
        p=prob(par,x)
        if p is None:unavailable.append(k)
        scores[k]=p
        add(k,p,par,'1C')
    for k,raw in zip(cfg['classes'][:15],det,strict=True):
        par=cfg['detector'][view][k]
        if not par['available']:continue
        for score,b in raw:
            s=np.clip(score,1e-6,1-1e-6)
            add(k,prob(par,np.log(s/(1-s))),par,'1B',b)
    op=cfg['opacity'][view]
    z,maps=opacity
    scores['Opacity']=prob(op['presence'],z[0])
    add('Opacity',scores['Opacity'],op['presence'],'RSNA')
    for s,b in decode(z,maps)[1][0]:
        s=np.clip(s,1e-6,1-1e-6)
        add('Opacity',prob(op['localization'],np.log(s/(1-s))),op['localization'],'RSNA',b)
    checks=[]
    for sid,title,keys,note in SECTIONS:
        found=[active[k] for k in keys if k in active]
        values=[x['class_ru'] for x in found]
        if sid=='quality':values+=geo['quality_check']['warnings_ru']
        if sid=='heart' and geo['measurements']:
            ctr=geo['measurements'][0]
            note=f"КТИ по маскам {ctr['value']:.3f}. "+ctr['note_ru']+' Аорту оцените вручную.'
            if 'Cardiomegaly' in active:note+=' Сопоставьте сигнал модели с контурами и проекцией.'
        if sid=='mediastinum' and set(active).intersection(['Effusion','Atelectasis','Pneumothorax']):
            note+=' Сопоставьте ось с отмеченными изменениями плевры и полей.'
        checks.append(dict(section_id=sid,title_ru=title,status='attention' if values else 'manual_review',
            details_ru=('Проверить — '+', '.join(values)+'. ' if values else '')+note,
            finding_ids=[x['id'] for x in found],unavailable=[k for k in keys if k in unavailable]))
    return dict(**geo,checklist=checks,findings=list(active.values()),image_scores=scores,
        unavailable_classes=unavailable,boxes_filtered=excluded,
        unavailable_localizations=[k for k,c in cfg['detector'][view].items() if not c['available']],
        overall_status='attention_required' if active else 'manual_review',
        overall_summary_ru=(f"Сигналов для проверки — {len(active)}. " if active else "Нет сигналов выше доступных порогов. ")+
            "Автоматическое заключение о норме не формируется.")
