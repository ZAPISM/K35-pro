# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for K35.exe (onedir, windowed).
# Build via packaging\build_installer.ps1 or:
#   .venv\Scripts\python.exe -m PyInstaller --noconfirm --clean ^
#       --distpath build\pyinstaller\dist --workpath build\pyinstaller\work packaging\k35.spec

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
ICON = ROOT / "packaging" / "k35.ico"

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "frontend" / "dist"), "frontend/dist"),
        (str(ICON), "assets"),
    ],
    hiddenimports=[
        # Loaded dynamically by uvicorn through its config strings.
        "uvicorn.logging",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan.on",
        "backend.app.main",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "PIL", "numpy", "pytest", "watchfiles", "websockets", "wsproto",
        "httptools", "uvloop", "tkinter.test", "test",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="K35",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon=str(ICON),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="K35",
)
