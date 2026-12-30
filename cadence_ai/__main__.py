import argparse,json
from pathlib import Path
from .engine import Engine
p=argparse.ArgumentParser(description="Аудит прямой рентгенограммы ОГК. Только для исследований.")
p.add_argument('dicom',type=Path)
p.add_argument('-o','--output',type=Path,required=True)
p.add_argument('--preset',choices=['balanced','high_sensitivity'],default='balanced')
p.add_argument('--threads',type=int,choices=range(1,33),default=8)
a=p.parse_args()
if a.output.suffix.lower()!='.json' or a.output.resolve()==a.dicom.resolve():
    p.error("Выберите отдельный JSON-файл")
try:
    result=Engine(threads=a.threads).analyze(a.dicom,a.preset)
    with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
except FileExistsError:p.error("Файл результата уже существует")
except ValueError as e:p.error(str(e))
except Exception as e:p.error("Ошибка чтения или расчёта — "+type(e).__name__)
