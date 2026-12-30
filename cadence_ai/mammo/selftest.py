"""Exercise both release networks on four generated FFDM files, offline."""
import json
from pathlib import Path
import tempfile
from time import perf_counter

import numpy as np
import pydicom
from pydicom.uid import DigitalMammographyXRayImageStorageForPresentation, generate_uid
from ..selftest import sample as cxr_sample
from .engine import Engine


def sample(study, side, view, mono=2):
    ds = cxr_sample(12, mono)
    ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = DigitalMammographyXRayImageStorageForPresentation
    ds.StudyInstanceUID = study
    ds.Modality, ds.BodyPartExamined = "MG", "BREAST"
    ds.PresentationIntentType = "FOR PRESENTATION"
    ds.ImageLaterality, ds.ViewPosition = side, view
    ds.Rows, ds.Columns = 1280, 896
    y, x = np.ogrid[-1:1:1280j, 0:1:896j]
    radius = (x / .8)**2 + (y + (.23 * x if view == "MLO" else 0))**2
    noise = np.random.default_rng(128 + (side == "L") + 2 * (view == "CC")).normal(0, 140, radius.shape)
    image = np.where(radius < .86, 3600 - 3000 * radius + noise, 0).clip(0, 4095).astype("<u2")
    if side == "R":
        image = image[:, ::-1]
    ds.PixelData = (4095 - image if mono == 1 else image).tobytes()
    return ds


def run(n=4):
    engine = Engine()
    for net in (engine.model.m, engine.model.previous):
        assert net.get_providers() == ["CPUExecutionProvider"]
    study = generate_uid()
    times = []
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for side in "RL":
            pair = []
            for i, view in enumerate(("MLO", "CC")):
                path = Path(tmp) / (side + view + ".dcm")
                sample(study, side, view, i+1).save_as(path, enforce_file_format=True)
                pair.append(path)
            files.append(pair)
        for i in range(n+1):
            start = perf_counter()
            for side, pair in zip("RL", files, strict=True):
                result = engine.analyze([pydicom.dcmread(p) for p in pair],
                                        "high_sensitivity" if i % 2 else "balanced")
                encoded = json.dumps(result, allow_nan=False)
                assert all(x not in encoded for x in ("never_export_this", "PRIVATE", study))
                assert result["side"] == side and result["combination"] == "wbf"
                assert len(result["birads_1_5"]) == 5 and len(result["density_A_D"]) == 4
                assert result["flag"] == (result["high_birads_score"] >= result["threshold"])
                for mark in result["findings"]:
                    x, y, X, Y = mark["box_xyxy"]
                    assert mark["view"] in ("CC", "MLO") and 0 <= x < X <= 896 and 0 <= y < Y <= 1280
            if i:
                times.append(1000 * (perf_counter()-start))
    return dict(passed=True, selected="mammo/v1 WBF", runs=n, provider="CPUExecutionProvider",
                input="4 synthetic DICOM 896x1280 12-bit CC/MLO MONOCHROME1/2", threads=6,
                p50_ms=round(float(np.median(times)), 1), p95_ms=round(float(np.percentile(times, 95)), 1))


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
