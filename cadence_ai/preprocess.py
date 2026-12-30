"""Shared offline pixel path. Scalar frontal chest radiographs only."""
import cv2
import numpy as np


def decode(ds):
    photo = str(ds.get("PhotometricInterpretation", ""))
    if photo not in ("MONOCHROME1", "MONOCHROME2") or ds.get("ModalityLUTSequence"):
        raise ValueError("Unsupported photometry or LUT")
    if int(ds.get("NumberOfFrames", 1)) != 1 or ds.Rows * ds.Columns > 30_000_000:
        raise ValueError("Expected bounded single frame")
    image = ds.pixel_array
    if image.ndim != 2 or not (8 <= int(ds.BitsStored) <= 16):
        raise ValueError("Expected 8–16 bit scalar data")
    slope, offset = float(ds.get("RescaleSlope", 1)), float(ds.get("RescaleIntercept", 0))
    if not slope or not np.isfinite([slope, offset]).all():
        raise ValueError("Некорректные параметры преобразования яркости DICOM.")
    # Positive affine rescale cancels in percentile normalization.
    inv = (slope < 0) != (photo == "MONOCHROME1")
    if image.dtype == np.uint8 and "PixelPaddingValue" not in ds:
        gray = 255 - image if inv else image
    else:
        valid = np.ones_like(image, dtype=bool)
        if "PixelPaddingValue" in ds:
            low, high = sorted([int(ds.PixelPaddingValue),
                                int(ds.get("PixelPaddingRangeLimit", ds.PixelPaddingValue))])
            valid = (image < low) | (image > high)
        if not valid.any():
            raise ValueError("В снимке нет пригодных для анализа пикселей.")
        values = image.astype("float32") * slope + offset
        lo, hi = np.percentile(values[valid], [.5, 99.5])
        if hi <= lo:
            raise ValueError("Недостаточно различий в яркости для анализа.")
        values = np.clip((values - float(lo)) * (255.0 / float(hi - lo)), 0, 255)
        gray = np.rint(255 - values if photo == "MONOCHROME1" else values).astype("uint8")
        gray[~valid] = 0
    if int(gray.max()) - int(gray.min()) < 4:
        raise ValueError("Flat image")
    return gray
