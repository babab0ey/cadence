"""Measurements on stored samples. Coordinates are in the original image, not the scene."""
from dataclasses import dataclass
import math
import numpy as np


def _spacing(value):
    try:
        if isinstance(value, (str, bytes)) or len(value) != 2:
            return None
        pair = tuple(map(float, value))
        return pair if all(math.isfinite(x) and x > 0 for x in pair) else None
    except (ValueError, TypeError, OverflowError):
        return None


def frame_macro(ds, index, name):
    """Check per-frame then shared functional groups before legacy top-level tags."""
    for group, i in (("PerFrameFunctionalGroupsSequence", index), ("SharedFunctionalGroupsSequence", 0)):
        seq = ds.get(group)
        if seq and 0 <= i < len(seq):
            macro = seq[i].get(name)
            if macro:
                return macro[0]
    return ds


def read_geometry(ds, index):
    # PS3.3 10.7.1.3: distance between rows (y), then between columns (x).
    measures = frame_macro(ds, index, "PixelMeasuresSequence")
    pixel = _spacing(measures.get("PixelSpacing"))
    detector = _spacing(ds.get("ImagerPixelSpacing"))
    if pixel:
        if pixel == detector and not ds.get("PixelSpacingCalibrationType"):
            return pixel, "detector"
        return pixel, "pixel"
    if detector:
        return detector, "detector"
    return None, ""


def units_for(ds, transform):
    # Do not infer HU from modality alone (scouts, derived and multi-energy CT).
    if not all(transform.get(k) is not None and str(transform.get(k)).strip()
               for k in ("RescaleSlope", "RescaleIntercept")):
        return ""
    unit = str(transform.get("RescaleType", "")).strip()
    if unit:
        return unit
    kind = ds.get("ImageType", [])
    if (str(ds.get("SOPClassUID", "")) == "1.2.840.10008.5.1.4.1.1.2"
            and len(kind) >= 3 and kind[0] == "ORIGINAL" and kind[2] != "LOCALIZER"
            and ds.get("MultienergyCTAcquisition", "NO") == "NO"):
        return "HU"
    return ""


def physical_vector(dx, dy, spacing):
    row, col = spacing or (1., 1.)
    return dx * col, dy * row


def unit_label(spacing, source, area=False):
    return ("мм" if spacing else "px") + ("²" if area else "") + (" (детектор)" if source == "detector" else "")


@dataclass(frozen=True)
class Region:
    count: int
    area: float
    mean: float | None = None
    std: float | None = None
    minimum: float | None = None
    maximum: float | None = None


def region_stats(data, bounds, shape="rect", polygon=None):
    """Area and intensity share the same pixel-centre mask. Population standard deviation.

    Clip the mask, not the shape, at image edges. Combine blocks to keep memory
    bounded when selecting a large scan. Padding does not contribute to statistics.
    """
    raw = data.original_array
    height, width = raw.shape[:2]
    x0, y0, x1, y1 = bounds
    if not all(map(math.isfinite, bounds)) or x0 >= x1 or y0 >= y1:
        raise ValueError("Пустая область")
    if shape == "polygon" and polygon:
        edges = list(zip(polygon, polygon[1:] + polygon[:1]))
    elif shape not in ("rect", "ellipse"):
        raise ValueError("Неизвестная форма")
    per_pixel = math.prod(data.pixel_spacing) if data.pixel_spacing else 1.
    scalar = raw.ndim == 2 and data.scalar_stats
    left, top = max(0, math.floor(x0)), max(0, math.floor(y0))
    right, bottom = min(width, math.ceil(x1)), min(height, math.ceil(y1))
    if left >= right or top >= bottom:
        return Region(0, 0.)
    x = np.arange(left, right, dtype=np.float64) + .5
    n, mean, m2, low, high = 0, 0., 0., math.inf, -math.inf
    step = max(1, 262144 // max(1, right-left))
    for start in range(top, bottom, step):
        end = min(start + step, bottom)
        y = np.arange(start, end, dtype=np.float64)[:, None] + .5
        block = raw[start:end, left:right]
        if shape == "ellipse":
            inside = ((2*x-x0-x1)/(x1-x0))**2 + ((2*y-y0-y1)/(y1-y0))**2 <= 1
        elif shape == "polygon":
            inside = np.zeros(block.shape, dtype=bool)
            for (a,b), (c,d) in edges:
                if d != b:
                    inside ^= ((b > y) != (d > y)) & (x < (c-a)*(y-b)/(d-b) + a)
        else:
            inside = ((x >= x0) & (x < x1)) & ((y >= y0) & (y < y1))
        if not scalar:
            n += int(np.count_nonzero(inside))
            continue
        if data.padding_range is not None:
            lo, hi = data.padding_range
            inside &= (block < lo) | (block > hi)
        if block.dtype.kind == "f":
            inside &= np.isfinite(block)
        values = block[inside].astype(np.float64, copy=False)
        if not values.size:
            continue
        values *= data.rescale_slope
        values += data.rescale_intercept
        m = values.size
        avg = float(values.mean())
        delta = avg - mean
        m2 += float(values.var()) * m + delta**2 * n * m / (n+m)
        mean += delta * m / (n+m)
        n += m
        low = min(low, float(values.min()))
        high = max(high, float(values.max()))
    area = n * per_pixel
    if not scalar or n == 0:
        return Region(n, area)
    return Region(n, area, mean, math.sqrt(m2/n), low, high)


def format_region(data, stats):
    unit = unit_label(data.pixel_spacing, data.spacing_source, True)
    area = f"Площадь  {stats.area:.5g} {unit}"
    if stats.mean is None:
        return area + "\nНет числовых данных"
    suffix = " " + data.value_unit if data.value_unit else ""
    return (f"Среднее  {stats.mean:.2f}{suffix}\n"
            f"Ст. откл.  {stats.std:.2f}\n"
            f"Мин.  {stats.minimum:.2f}   Макс.  {stats.maximum:.2f}\n" + area)
