# -*- mode: python ; coding: utf-8 -*-
# Ricetta PyInstaller per StudyCode: una cartella dist\StudyCode con StudyCode.exe dentro
# (avvio veloce, niente estrazione in %TEMP%). Si usa da build_exe.bat.
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "studycode" / "__init__.py").read_text()).group(1)

datas = [(str(ROOT / "studycode" / "ui"), "studycode/ui")]
datas += collect_data_files("webview")                     # script JS e DLL di WebView2
binaries = collect_dynamic_libs("webview")
hiddenimports = (
    collect_submodules("studycode")                        # i parser si caricano per nome
    + ["tree_sitter", "tree_sitter_python", "tree_sitter_javascript"]
)
if sys.platform == "win32":
    hiddenimports += ["webview.platforms.winforms", "webview.platforms.edgechromium", "clr"]

a = Analysis(
    [str(ROOT / "packaging" / "avvio.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "playwright", "IPython", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)

version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct,
                                                     StringTable, VarFileInfo, VarStruct, VSVersionInfo)
    nums = tuple(int(x) for x in (VERSION.split(".") + ["0", "0", "0"])[:4])
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("041004B0", [
                StringStruct("CompanyName", "StudyCode contributors"),
                StringStruct("FileDescription", "StudyCode - esploratore di codice"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "StudyCode"),
                StringStruct("LegalCopyright", "MIT License"),
                StringStruct("OriginalFilename", "StudyCode.exe"),
                StringStruct("ProductName", "StudyCode"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0410, 1200])]),
        ],
    )

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StudyCode",
    console=False,               # finestra senza console (come pythonw)
    icon=str(ROOT / "packaging" / "studycode.ico"),
    version=version_file,
    upx=False,                   # niente compressione: meno falsi positivi degli antivirus
)
coll = COLLECT(exe, a.binaries, a.datas, name="StudyCode", upx=False)
