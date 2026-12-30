import os
import re
from collections import defaultdict
from functools import lru_cache
import pydicom
from pydicom.misc import is_dicom
from core.utils import DICOM_EXTS, IMAGE_EXTS, JSON_EXTS, SUPPORTED_EXTS
from models.view_data import ViewData


MAX_VIEWS = 4


def create_empty_view_data():
    return ViewData()


_PROJECTIONS = [
        "RMLO", "LMLO", "RCC", "LCC",
        "RXCCL", "LXCCL", "RXCCM", "LXCCM",
        "RML", "LML", "RM", "LM",
        "MAG", "CV", "AX", "TAN", "RL", "FB", "TL",
        "PA", "AP", "LAT", "LL", "LATERAL",
        "CHEST", "CXR", "LUNGS",
        "RAP", "LAP", "RLAT", "LLAT",
        "R", "L",
        "CERVICAL", "THORACIC", "LUMBAR", "SPINE",
        "C1", "C2", "C3", "C4", "C5", "C6", "C7",
        "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10", "T11", "T12",
        "L1", "L2", "L3", "L4", "L5",
        "PELVIS", "HIP", "RHIP", "LHIP",
        "SKULL", "HEAD", "CRANIUM",
        "FRONT", "BACK", "SIDE", "OBLIQUE"
    ]
_PROJECTION_ORDER = {value: index for index, value in enumerate(_PROJECTIONS)}
_PROJECTION_PATTERN = re.compile(
    r"(?<![A-Z])(" + "|".join(sorted(_PROJECTIONS, key=len, reverse=True)) + r")(?![A-Z0-9])"
)
_NATURAL_NUMBER = re.compile(r"(\d+)")
_BREAST_NAME = re.compile(r"(?<![A-Z])([RL])[\s._-]*(MLO|CC)(?![A-Z])")


@lru_cache(maxsize=4096)
def _breast_header(path, stamp):
    """Only non-identifying projection tags. Warm this cache in StudyScanTask."""
    try:
        ds = pydicom.dcmread(path, stop_before_pixels=True, force=True,
                            specific_tags=["Modality", "ImageLaterality", "Laterality",
                                           "ViewPosition", "ViewCodeSequence"])
        if ds.get("Modality") != "MG":
            return ""
        side = str(ds.get("ImageLaterality") or ds.get("Laterality", "")).upper()
        view = str(ds.get("ViewPosition", "")).upper().strip()
        if view in _PROJECTIONS[:4]:
            return view
        if view not in ("MLO", "CC"):
            for code in ds.get("ViewCodeSequence", []):
                meaning = re.sub("[^A-Z]", "", str(code.get("CodeMeaning", "")).upper())
                if meaning in ("MEDIOLATERALOBLIQUE", "MLO"):
                    view = "MLO"
                elif meaning in ("CRANIOCAUDAL", "CC"):
                    view = "CC"
        return side + view if side in ("R", "L") and view in ("MLO", "CC") else ""
    except Exception:
        return ""


def breast_projection(path):
    if os.path.splitext(path)[1].lower() in DICOM_EXTS | {""}:
        try:
            st = os.stat(path)
            code = _breast_header(os.fspath(path), (st.st_size, st.st_mtime_ns))
            if code:
                return code
        except OSError:
            pass
    match = _BREAST_NAME.search(os.path.splitext(os.path.basename(path))[0].upper())
    return "".join(match.groups()) if match else ""


def get_mammo_sort_key(file_path):
    stem = os.path.splitext(os.path.basename(file_path))[0].upper()
    priorities = (_PROJECTION_ORDER[match] for match in _PROJECTION_PATTERN.findall(stem))
    natural = tuple(int(part) if part.isdigit() else part for part in _NATURAL_NUMBER.split(stem))
    projection = breast_projection(file_path)
    rank = _PROJECTION_ORDER[projection] if projection else min(priorities, default=len(_PROJECTIONS))
    return rank, natural, os.fspath(file_path)


def sort_files_for_mammo(file_paths):
    ordered = sorted(file_paths, key=get_mammo_sort_key)
    first, rest = {}, []
    for path in ordered:
        code = breast_projection(path)
        if code and code not in first:
            first[code] = path
        else:
            rest.append(path)
    return list(first.values()) + rest if len(first) == 4 else ordered


def supported_file_extension(path):
    if os.path.basename(path).upper() == "DICOMDIR":
        return None
    extension = os.path.splitext(path)[1].lower()
    if extension in SUPPORTED_EXTS:
        return extension
    if not extension:
        try:
            if is_dicom(path):
                return ".dcm"
        except OSError:
            pass
    return None


def scan_folder_for_files(folder_path):
    files_by_ext = defaultdict(list)
    try:
        for root, _, files in os.walk(folder_path):
            for filename in files:
                full_path = os.path.join(root, filename)
                ext = supported_file_extension(full_path)
                if ext is not None:
                    files_by_ext[ext].append(full_path)
    except Exception as e:
        print(f"Ошибка сканирования папки {folder_path}: {e}")
    return files_by_ext


def distribute_files(sorted_files):
    dicom_files, other_files = [], []
    for path in sorted_files:
        group = dicom_files if supported_file_extension(path) in DICOM_EXTS else other_files
        group.append(path)
    ordered_files = dicom_files + other_files
    return ordered_files[:MAX_VIEWS], ordered_files[MAX_VIEWS:]


def determine_mode(num_files):
    if num_files >= 3:
        return 2
    elif num_files == 2:
        return 1
    return 0


def get_projection_info(vd):
    view_pos = vd.view_position.strip().upper()
    if view_pos:
        return view_pos
    series_desc = vd.series_description.strip().upper()
    if series_desc:
        mammo_keys = ['CC', 'MLO', 'XCCL', 'LM', 'ML', 'SIO']
        for key in mammo_keys:
            if key in series_desc:
                return series_desc
    if vd.file_path:
        filename = os.path.basename(vd.file_path).upper()
        match = re.search(r'\b(L|R)?(CC|MLO|XCCL)\b', filename)
        if match:
            return match.group(0)
    return ""


def collect_study_files(paths):
    """Expand directories and a dropped file's companion study, retaining explicit files."""
    directories = []
    explicit = []
    for path in paths:
        if os.path.isdir(path):
            directories.append(path)
        elif supported_file_extension(path) is not None:
            explicit.append(path)
            directories.append(os.path.dirname(path))
    files = {os.path.normcase(path): path for path in explicit}
    for directory in dict.fromkeys(directories):
        for group in scan_folder_for_files(directory).values():
            for path in group:
                files.setdefault(os.path.normcase(path), path)
    first = paths[0]
    return (first if os.path.isdir(first) else os.path.dirname(first)), list(files.values())
