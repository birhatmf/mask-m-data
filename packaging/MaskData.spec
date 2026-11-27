# -*- mode: python ; coding: utf-8 -*-
import os
import shutil
import sys

from PyInstaller.utils.hooks import collect_all


project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
zxing_data, zxing_binaries, zxing_hidden = collect_all("zxingcpp")
pil_data, pil_binaries, pil_hidden = collect_all("PIL")

datas = zxing_data + pil_data
binaries = zxing_binaries + pil_binaries
hiddenimports = zxing_hidden + pil_hidden + ["pytesseract", "docx", "xlrd", "xlwt", "numpy"]

for optional_pkg in ("onnxruntime", "tokenizers", "rapidocr"):
    try:
        pkg_data, pkg_bins, pkg_hidden = collect_all(optional_pkg)
        datas += pkg_data
        binaries += pkg_bins
        hiddenimports += pkg_hidden
    except Exception:
        pass

# Yerel ONNX modelleri (varsa) pakete doğrudan gömülür (tam çevrimdışı dağıtım).
bundled_models = os.environ.get("MASK_DATA_MODELS_DIR") or os.path.join(project_root, "models")
if os.path.isdir(bundled_models):
    datas.append((bundled_models, "models"))

# shortcut: bundles the build machine's Tesseract + language data; release builds
# should ship a pinned tesseract binary per platform instead of the local one.
tesseract = os.environ.get("MASK_DATA_TESSERACT_CMD") or shutil.which("tesseract")
if tesseract:
    binaries.append((tesseract, "."))
    tessdata = os.path.abspath(os.path.join(os.path.dirname(tesseract), "..", "share", "tessdata"))
    for language in ("tur", "eng"):
        traineddata = os.path.join(tessdata, f"{language}.traineddata")
        if os.path.exists(traineddata):
            datas.append((traineddata, "tessdata"))

a = Analysis(
    [os.path.join(project_root, "packaging", "desktop_entry.py")],
    pathex=[project_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MaskData",
    console=False,
)
bundle = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="MaskData",
)

if sys.platform == "darwin":
    app = BUNDLE(
        bundle,
        name="Mask Data.app",
        bundle_identifier="local.mask-data.desktop",
        info_plist={
            "CFBundleDisplayName": "Mask Data",
            "CFBundleShortVersionString": "0.1.0",
            "NSHighResolutionCapable": True,
        },
    )
