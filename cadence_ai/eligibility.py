"""Metadata gate shared by CLI, viewer and the inference worker."""
def issue(modality, body, view, frames=1):
    m, b, v = (str(x or "").strip().upper() for x in (modality, body, view))
    if m not in ("CR", "DX"):
        label = {"CT":"КТ", "MR":"МРТ", "US":"УЗИ", "MG":"Маммография"}.get(m, m or "не указана")
        return f"Модальность {label} не поддерживается. Нужна рентгенограмма CR или DX."
    if b not in ("CHEST", "THORAX", "CHEST PA", "CHEST AP"):
        if b in ("", "N/A"):
            return "В DICOM не указана область тела (BodyPartExamined). Нужен снимок грудной клетки."
        return "Другая область тела. Поддерживаются только органы грудной клетки (CHEST или THORAX)."
    if v not in ("PA", "AP"):
        if v in ("LL", "RL", "LAT", "LATERAL"):
            return "Боковая проекция не поддерживается. Нужна прямая PA или AP."
        if not v:
            return "В DICOM не указана проекция (ViewPosition). Нужна прямая PA или AP."
        return "Проекция не поддерживается. Нужна прямая PA или AP."
    if b.startswith("CHEST ") and not b.endswith(v):
        return "Проекции в тегах DICOM противоречат друг другу."
    if str(frames) != "1":
        return "Многокадровое исследование не поддерживается. Нужен одиночный кадр."
    return ""

def validate(ds):
    reason = issue(ds.get("Modality"), ds.get("BodyPartExamined"), ds.get("ViewPosition"), ds.get("NumberOfFrames", 1))
    if reason:
        raise ValueError(reason)
    if ds.get("PhotometricInterpretation") not in ("MONOCHROME1", "MONOCHROME2") or ds.get("ModalityLUTSequence"):
        raise ValueError("Нужен монохромный снимок без Modality LUT.")
    if not (8 <= int(ds.get("BitsStored", 0)) <= 16):
        raise ValueError("Поддерживаются только снимки 8–16 бит.")
    h,w = int(ds.get("Rows",0)),int(ds.get("Columns",0))
    if min(h,w)<256 or max(h,w)>2*min(h,w) or w*h>30_000_000:
        raise ValueError("Неподходящий размер снимка.")
    return str(ds.ViewPosition).strip().upper()
