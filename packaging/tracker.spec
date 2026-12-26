# Builds the program: pyinstaller packaging/tracker.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["../overlay.py"],
    datas=[("../assets", "assets"), ("../VERSION", "."), ("icon.ico", "packaging"),
           *collect_data_files("rapidocr")],
    hiddenimports=["rapidocr", "rapidocr.inference_engine.onnxruntime"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Expedition Tracker", icon="icon.ico", console=False)
COLLECT(exe, a.binaries, a.datas, name="Expedition Tracker")
