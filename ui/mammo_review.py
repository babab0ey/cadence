"""Pair resolution and presentation for the mammography review dock."""
from cadence_ai.mammo.eligibility import pair_error

SIDES = {"R": "Правая", "L": "Левая"}


def pair(host, i):
    data = host.view_data[i]
    frame = data.mammo_frame
    if not frame or frame.reason:
        return (), "Маммография — " + (frame.reason if frame else "нужны теги DICOM.")
    matches = [
        (j, other) for j, other in enumerate(host.view_data)
        if other.mammo_frame and
        (other.mammo_frame.study, other.mammo_frame.patient, other.mammo_frame.side)
        == (frame.study, frame.patient, frame.side)
    ]
    if any(j in host._active_load_token_by_view for j, _ in matches):
        return (), "Дождитесь загрузки обеих проекций."
    if len(matches) > 2:
        return (), "Маммография — несколько снимков одной стороны. Оставьте одну пару CC и MLO."
    if len(matches) < 2:
        missing = "MLO" if frame.view == "CC" else "CC"
        return (), (f"Маммография — {frame.side}{frame.view}. Откройте {frame.side}{missing} "
                    "того же пациента и исследования в соседнем окне.")
    members = tuple(d for _, d in matches)
    error = pair_error([d.mammo_frame for d in members])
    if error:
        return (), "Маммография — " + error
    return members, ""


def present(dock, data, report):
    frame = data.mammo_frame
    dock.preset.setCurrentIndex(dock.preset.findData(report["preset"]))
    score = report["high_birads_score"]
    flag = "Порог достигнут" if report["flag"] else "Ниже порога"
    counts = len(report["findings"])
    dock.msg.setText(f"{SIDES[frame.side]} · CC + MLO   /   {report['inference_ms']:.0f} мс")
    html = [
        f"<p><b>Оценка BI-RADS 4–5 · {score:.1%}</b><br>{flag} ({report['threshold']:.2%}). "
        "Это оценка категории, не вероятность рака.</p>",
        f"<p><b>Зоны внимания · {counts}</b></p>",
    ]
    for view in (frame.view, "CC" if frame.view == "MLO" else "MLO"):
        findings = [f for f in report["findings"] if f["view"] == view]
        description = "<br>".join(f["class_ru"] + (" · мало примеров" if f["low_support"] else "")
                                  for f in findings)
        html.append(f"<p><b>{frame.side}{view}</b>{' · текущее окно' if view == frame.view else ''}"
                    f"<br>{description or 'Нет рамок выше порога'}</p>")
    if report["preset"] == "high_sensitivity":
        html.append("<p>В этом режиме часты ложные сигналы. На части теста VinDr-Mammo "
                    "порог BI-RADS 4–5 дал 136 ложных тревог на 173 стороны с BI-RADS 1–3.</p>")
    html.append("<p>Отсутствие рамок не исключает патологию. Проверьте обе проекции.</p>")
    dock.report.setHtml("".join(html))
    scores = ["<p>Оценки для одной стороны по двум проекциям. Категорию определяет врач.</p>"]
    for title, names, values in (("BI-RADS", "12345", report["birads_1_5"]),
                                  ("Плотность", "ABCD", report["density_A_D"])):
        scores.append(f"<p><b>{title}</b></p>")
        for name, value in zip(names, values, strict=True):
            scores.append(f"{name} &nbsp; {value:.1%}<br>")
    dock.prob.setHtml("".join(scores))
