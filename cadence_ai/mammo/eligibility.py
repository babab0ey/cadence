"""Only FFDM for presentation. Pair by DICOM tags, never by file ordering."""
from dataclasses import dataclass
from pydicom.uid import DigitalMammographyXRayImageStorageForPresentation


@dataclass(frozen=True)
class Frame:
    study: str
    patient: str
    instance: str
    side: str
    view: str
    reason: str


def _has_view_modifier(ds):
    # Some FFDM exports write one empty Item instead of a zero-length SQ.
    # Ignore only items with no elements. Unknown or partial codes still block.
    return any(len(item) > 0 for item in (ds.get("ViewModifierCodeSequence") or []))


def describe(ds):
    def tag(k):
        return str(ds.get(k, "") or "").strip()

    side = tag("ImageLaterality") or tag("Laterality")
    view = tag("ViewPosition").upper()
    coded = set()
    special = _has_view_modifier(ds)
    for code in ds.get("ViewCodeSequence", []) or []:
        special |= _has_view_modifier(code)
        meaning = "".join(c for c in str(code.get("CodeMeaning", "")).lower() if c.isalpha())
        if meaning in ("craniocaudal", "cc"):
            coded.add("CC")
        elif meaning in ("mediolateraloblique", "mlo"):
            coded.add("MLO")
    if not view and len(coded) == 1:
        view = next(iter(coded))
    try:
        h, w = int(ds.get("Rows", 0)), int(ds.get("Columns", 0))
        frames = int(ds.get("NumberOfFrames", 1))
    except (ValueError, TypeError, OverflowError):
        h = w = frames = 0
    reason = ""
    if (tag("Modality") != "MG" or tag("SOPClassUID") != DigitalMammographyXRayImageStorageForPresentation
            or tag("PresentationIntentType") not in ("", "FOR PRESENTATION")
            or tag("BodyPartExamined").upper() not in ("", "BREAST", "BREASTS")
            or frames != 1 or tag("SamplesPerPixel") != "1"):
        reason = "нужна однокадровая цифровая маммограмма MG для просмотра."
    elif tag("ContrastBolusAgent") or any(t in tag("ImageType").upper() for t in
                                        ("SUBTRACT", "RECOMBINED", "SYNTHESIZED", "TOMO")):
        reason = "контрастные, синтезированные снимки и томосинтез не поддерживаются."
    elif special:
        reason = "нужны стандартные проекции CC и MLO без специальных укладок."
    elif view not in ("CC", "MLO") or (coded and coded != {view}):
        reason = "нужна стандартная проекция CC или MLO без противоречий в тегах."
    elif side not in ("L", "R") or (tag("Laterality") in ("R", "L") and tag("Laterality") != side):
        reason = "не удалось однозначно определить сторону L или R по тегам."
    elif not tag("StudyInstanceUID") or not tag("SOPInstanceUID"):
        reason = "нет идентификатора исследования или снимка."
    elif tag("PhotometricInterpretation") not in ("MONOCHROME1", "MONOCHROME2"):
        reason = "требуется монохромный снимок."
    elif max(h, w) < 1024 or min(h, w) < 512:
        reason = "размер снимка меньше 1024 × 512 пикселей по длинной и короткой стороне."
    return Frame(tag("StudyInstanceUID"), tag("PatientID"), tag("SOPInstanceUID"), side, view, reason)


def pair_error(frames):
    if len(frames) != 2:
        return "нужна пара снимков одной стороны в проекциях CC и MLO."
    for frame in frames:
        if frame.reason:
            return frame.reason
    a, b = frames
    if (a.study, a.patient, a.side) != (b.study, b.patient, b.side):
        return "сторона, пациент или исследование не совпадают."
    if a.view == b.view or a.instance == b.instance:
        return "нужны два разных снимка CC и MLO."
    return ""
