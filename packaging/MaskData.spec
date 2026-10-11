# -*- mode: python ; coding: utf-8 -*-
import os
import sys

from PyInstaller.utils.hooks import collect_all


project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
zxing_data, zxing_binaries, zxing_hidden = collect_all("zxingcpp")

a = Analysis(
    [os.path.join(project_root, "packaging", "desktop_entry.py")],
    pathex=[project_root],
    binaries=zxing_binaries,
    datas=zxing_data,
    hiddenimports=zxing_hidden,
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
