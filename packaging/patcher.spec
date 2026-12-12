# PyInstaller recipe for the one-file Windows app.
#
#   python tools/prebuild_payloads.py --out dist/payloads     (Linux, MIPS GCC)
#   pyinstaller --noconfirm packaging/patcher.spec              (Windows)
#
# The bundle holds this repository's code, its tables and the compiled
# payloads.  It never holds anything from a ROM.
import os
from pathlib import Path

REPO = Path(SPECPATH).resolve().parent
PAYLOADS = Path(os.environ.get("MM64_PAYLOADS", REPO / "dist" / "payloads"))
if not (PAYLOADS / "payloads.json").is_file():
    raise SystemExit(f"no prebuilt payloads in {PAYLOADS}; run tools/prebuild_payloads.py")

datas = [
    (str(REPO / "tables"), "tables"),
    (str(PAYLOADS), "payloads"),
    (str(REPO / "patcher" / "VERSION"), "patcher"),
    (str(REPO / "patcher" / "icon.ico"), "patcher"),
]

# Windows "Details" tab of the .exe's properties.
version = (REPO / "patcher" / "VERSION").read_text().strip()
nums = (tuple(int(x) for x in version.split(".")[:3]) + (0, 0, 0, 0))[:4]
VERSION_INFO = Path(workpath) / "version_info.txt"
VERSION_INFO.parent.mkdir(parents=True, exist_ok=True)
VERSION_INFO.write_text(
    f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('ProductName', 'Minigame Master 64 Patcher'),
      StringStruct('FileDescription', 'Minigame Master 64 Patcher'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('OriginalFilename', 'Minigame Master 64 Patcher.exe'),
      StringStruct('LegalCopyright', 'Contains no game data')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""",
    encoding="utf-8",
)

a = Analysis(
    [str(REPO / "packaging" / "mm64_patcher.py")],
    pathex=[str(REPO)],
    datas=datas,
    hiddenimports=["build", "patcher.app"],
    excludes=["unittest", "pydoc", "doctest", "pdb", "lib2to3", "test"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="Minigame Master 64 Patcher",
    icon=str(REPO / "patcher" / "icon.ico"),
    version=str(VERSION_INFO),
    console=False,
    upx=False,
)
