# -*- mode: python ; coding: utf-8 -*-
import os
import shutil
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules


project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
src_root = os.path.join(project_root, "src")

zxing_data, zxing_binaries, zxing_hidden = collect_all("zxingcpp")
pil_data, pil_binaries, pil_hidden = collect_all("PIL")

datas = zxing_data + pil_data + [
    (os.path.join(src_root, "mask_data", "static"), os.path.join("mask_data", "static")),
]
binaries = zxing_binaries + pil_binaries
hiddenimports = (
    zxing_hidden
    + pil_hidden
    + collect_submodules("uvicorn")
    + [
        "fastapi",
        "starlette",
        "starlette.staticfiles",
        "starlette.responses",
        "multipart",
        "python_multipart",
        "anyio._backends._asyncio",
        "pydantic",
        "fitz",
        "pymupdf",
        "openpyxl",
        "pytesseract",
        "docx",
        "xlrd",
        "xlwt",
        "numpy",
        "mask_data.web",
        "mask_data.launcher",
        "mask_data.os_integration",
        "mask_data.audit",
        "mask_data.policy",
    ]
)

for optional_pkg in ("onnxruntime", "tokenizers", "rapidocr"):
    try:
        pkg_data, pkg_bins, pkg_hidden = collect_all(optional_pkg)
        datas += pkg_data
        binaries += pkg_bins
        hiddenimports += pkg_hidden
    except Exception:
        pass

# macOS Finder Quick Action şablonu (varsa)
macos_workflow = os.path.join(project_root, "integrations", "macos", "Mask Data ile Filtrele.workflow")
if sys.platform == "darwin" and os.path.isdir(macos_workflow):
    datas.append((macos_workflow, os.path.join("integrations", "macos", "Mask Data ile Filtrele.workflow")))

# Yerel ONNX modelleri:
# - MASK_DATA_MODELS_DIR verilmişse veya repo/models varsa gömülür.
# - MASK_DATA_BUNDLE_MODELS=1 ise ~/.mask-data/models/ner (backup hariç) gömülür.
bundled_models = os.environ.get("MASK_DATA_MODELS_DIR") or os.path.join(project_root, "models")
if os.path.isdir(bundled_models):
    datas.append((bundled_models, "models"))
elif os.environ.get("MASK_DATA_BUNDLE_MODELS") == "1":
    user_ner = os.path.expanduser(os.path.join("~", ".mask-data", "models", "ner"))
    if os.path.isdir(user_ner):
        datas.append((user_ner, os.path.join("models", "ner")))

# Tesseract varsa (opsiyonel yedek OCR motoru)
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
    pathex=[src_root, project_root],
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
    upx=False,
    name="MaskData",
)

if sys.platform == "darwin":
    app = BUNDLE(
        bundle,
        name="Mask Data.app",
        bundle_identifier="local.mask-data.desktop",
        info_plist={
            "CFBundleDisplayName": "Mask Data",
            "CFBundleShortVersionString": "1.0.0",
            "NSHighResolutionCapable": True,
        },
    )
