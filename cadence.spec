# -*- mode: python ; coding: utf-8 -*-

import os
import hashlib
import json
from pathlib import Path
from importlib.metadata import distribution
from PyInstaller.utils.hooks import copy_metadata, collect_dynamic_libs


decoder_metadata = []
for package in ("pylibjpeg", "pylibjpeg-libjpeg", "pylibjpeg-openjpeg", "pyjpegls"):
    decoder_metadata += copy_metadata(package)

ai_files = []
for folder, config, expected in (
    ("cadence_ai/models", "frozen.json", "c8a0185294e1bf11be13d980130cea144e1b7e664af7728dcd2087976659cb24"),
    ("cadence_ai/mammo/models", "config.json", "dd18ad6dee6a7944205768fd897c015e706db8319e09a6341109b3ce666abcdc"),
):
    settings_path = Path(folder) / config
    raw = settings_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise SystemExit(f"Изменена конфигурация {settings_path}")
    cfg = json.loads(raw)
    hashes = ({name + ".onnx": cfg["hashes"][name + ".onnx"] for name in cfg["models"]}
              if config == "frozen.json" else
              {"model.onnx": cfg["sha256"], "previous.onnx": cfg["previous_sha256"]})
    ai_files.append((str(settings_path), folder))
    for name, digest in hashes.items():
        path = Path(folder) / name
        if not path.is_file():
            raise SystemExit(f"Нет файла {path}. Инструкция в docs/RELEASING.md")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise SystemExit(f"Контрольная сумма не совпадает для {path}")
        ai_files.append((str(path), folder))

notices = []
for package in ("onnxruntime", "opencv-python-headless", "PyQt6", "PyQt6-Qt6", "numpy",
                "pydicom", "pillow", "pylibjpeg", "pylibjpeg-libjpeg", "pylibjpeg-openjpeg", "pyjpegls"):
    for item in distribution(package).files or ():
        if item.name.lower().startswith(("license", "thirdpartynotices", "copying")) and item.locate().is_file():
            notices.append((str(item.locate()), "licenses/" + package + "/" + item.parent.name))

a = Analysis(
    ["main.py"],
    binaries=collect_dynamic_libs("onnxruntime"),
    datas=decoder_metadata + ai_files + notices + [
        ("cadence_ai/candidate.json", "cadence_ai"),
        ("resources/cadence.png", "resources"),
        ("resources/morning.png", "resources"),
        ("resources/cadence.ico", "resources"),
        ("resources/fonts", "resources/fonts"),
        ("resources/lucide", "resources/lucide"),
        ("LICENSE", "."),
    ],
    hiddenimports=["libjpeg", "openjpeg", "jpeg_ls", "cadence_ai.engine", "onnxruntime.capi.onnxruntime_pybind11_state"],
    excludes=["onnx", "torch", "huggingface_hub", "pytest", "IPython", "matplotlib", "pandas", "pyarrow", "pygame", "scipy", "tkinter", "pydicom.data.test_files"],
    noarchive=False,
    optimize=0,
)
# Omit pydicom's sample charset files and standalone example palettes.
a.datas = [item for item in a.datas if not item[0].lower().endswith((".dcm", ".dicom"))]
pyz = PYZ(a.pure)

settings = dict(
    name="Cadence",
    debug=False,
    upx=False,
    console=False,
    icon="resources/cadence.ico",
    version="resources/version_info.txt",
)
if os.environ.get("CADENCE_PORTABLE_DIR") == "1":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **settings)
    coll = COLLECT(exe, a.binaries, a.datas, name="Cadence", upx=False)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **settings)
