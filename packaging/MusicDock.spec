# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：产出 dist/MusicDock/MusicDock.exe（onedir，免安装即可运行）。

在 packaging/ 目录下执行：
    python -m PyInstaller MusicDock.spec --noconfirm
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()  # packaging 目录

# uvicorn 用 "musicdock.api:app" 这种字符串导入，静态分析看不到，
# 必须把整个包的所有子模块显式收进来，否则打包后起不来。
HIDDEN_IMPORTS = collect_submodules("musicdock") + [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

a = Analysis(
    [str(ROOT / "musicdock_app.py")],
    pathex=[str(ROOT.parent)],
    binaries=[],
    datas=[
        (str(ROOT.parent / "web"), "web"),
        (str(ROOT.parent / "assets"), "assets"),
    ],
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "unittest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MusicDock",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # 窗口程序：不弹黑框
    disable_windowed_traceback=False,
    icon=str(ROOT / "musicdock.ico") if sys.platform.startswith("win") else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MusicDock",
)

if sys.platform == "darwin":
    # macOS 用 .app：同一个 COLLECT 目录加一层 Bundle，图标与 info.plist 单独给
    app = BUNDLE(
        coll,
        name="MusicDock.app",
        icon=str(ROOT / "musicdock.icns"),
        bundle_identifier="com.ruic.musicdock",
        info_plist={
            "CFBundleName": "MusicDock",
            "CFBundleDisplayName": "音乐坞",
            "CFBundleIdentifier": "com.ruic.musicdock",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1.0.0",
            "CFBundlePackageType": "APPL",
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.music",
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "MIT License",
        },
    )
