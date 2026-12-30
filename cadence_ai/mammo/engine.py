"""CPU adapter for the pinned mammography release."""
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from .eligibility import describe, pair_error
from .predict import Predictor

REVISION = "ebc1507c1d9240c50465b5b6ecc36c1bf35873ef"
CONFIG_SHA = "dd18ad6dee6a7944205768fd897c015e706db8319e09a6341109b3ce666abcdc"
MODELS = Path(__file__).parent / "models"
LABELS = {
    "Mass": "Образование",
    "Suspicious Calcification": "Подозрительные кальцинаты",
    "Focal Asymmetry": "Очаговая асимметрия",
    "Architectural Distortion": "Нарушение архитектоники",
    "Asymmetry": "Асимметрия",
    "Suspicious Lymph Node": "Подозрительный лимфоузел",
    "Skin Thickening": "Утолщение кожи",
    "Global Asymmetry": "Глобальная асимметрия",
    "Skin Retraction": "Втяжение кожи",
    "Nipple Retraction": "Втяжение соска",
}


class Engine:
    def __init__(self, folder=MODELS, threads=6):
        folder = Path(folder)
        if hashlib.sha256((folder / "config.json").read_bytes()).hexdigest() != CONFIG_SHA:
            raise ValueError("Нарушена целостность конфигурации маммографии.")
        try:
            self.model = Predictor(folder, threads)
        except ValueError as exc:
            raise ValueError("Нарушена целостность модели маммографии.") from exc

    def analyze(self, datasets, preset="balanced"):
        if preset not in ("balanced", "high_sensitivity"):
            raise ValueError("Неизвестный режим чувствительности.")
        frames = [describe(ds) for ds in datasets]
        error = pair_error(frames)
        if error:
            raise ValueError(error)
        start = perf_counter()
        try:
            result = self.model.analyze(datasets, preset)
        except ValueError as exc:
            raise ValueError("Проверьте качество, область молочной железы и теги обеих проекций.") from exc
        for key in ("birads_1_5", "density_A_D"):
            values = np.asarray(result[key])
            if not np.isfinite(values).all() or not np.isclose(values.sum(), 1):
                raise ValueError("Ошибка расчёта вероятностей.")
        result.update(
            module="mammo_v1", combination="wbf", revision=REVISION, preset=preset,
            threshold=self.model.cfg["thresholds"][preset],
            limitations=self.model.cfg["limitations"],
            inference_ms=round((perf_counter() - start) * 1000, 1),
            warning="Исследовательская оценка по паре CC и MLO. Не заменяет заключение врача.",
        )
        for finding in result["findings"]:
            finding["class_ru"] = LABELS[finding["label"]]
        json.dumps(result, allow_nan=False)
        return result
