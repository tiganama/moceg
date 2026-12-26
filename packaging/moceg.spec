# PyInstaller spec for the standalone Moceg Analytics command-line binary (one file, no Python needed).
#   pip install ".[excel,binary]"
#   pyinstaller packaging/moceg.spec --noconfirm
# Produces dist/moceg (Linux, macOS) or dist/moceg.exe (Windows).
import os
import subprocess
import sys

from PyInstaller.utils.hooks import collect_submodules

# The binary contains other projects' software, whose licences ask for their text to come along.
licenses = os.path.join(workpath, "LICENSES.txt")
os.makedirs(workpath, exist_ok=True)
subprocess.run([sys.executable, os.path.join(SPECPATH, "collect_licenses.py"), licenses], check=True)

hidden = collect_submodules("moceg") + ["openpyxl"]
a = Analysis(["launcher.py"], pathex=[], hiddenimports=hidden, datas=[(licenses, "moceg")],
             excludes=["tkinter", "matplotlib", "IPython", "pytest", "sklearn", "scipy"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="moceg", console=True, upx=False,
          strip=False, runtime_tmpdir=None)
