# -*- mode: python ; coding: utf-8 -*-

import os
from PyInstaller.utils.hooks import copy_metadata


decoder_metadata = []
for package in ("pylibjpeg", "pylibjpeg-libjpeg", "pylibjpeg-openjpeg", "pyjpegls"):
    decoder_metadata += copy_metadata(package)

a = Analysis(
    ["main.py"],
    binaries=[],
    datas=decoder_metadata + [
        ("resources/cadence.png", "resources"),
        ("resources/morning.png", "resources"),
        ("resources/cadence.ico", "resources"),
        ("resources/fonts", "resources/fonts"),
        ("resources/lucide", "resources/lucide"),
        ("LICENSE", "."),
    ],
    hiddenimports=["libjpeg", "openjpeg", "jpeg_ls"],
    excludes=["cv2", "matplotlib", "pandas", "pyarrow", "pygame", "scipy", "tkinter", "pydicom.data.test_files"],
    noarchive=False,
    optimize=0,
)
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
