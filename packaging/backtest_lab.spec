# PyInstaller spec for Backtest Lab. Build from the repository root:
#   pyinstaller --noconfirm --clean packaging/backtest_lab.spec
# Produces dist/BacktestLab.exe on Windows (dist/BacktestLab elsewhere).
import os
import sys
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
dist_ui = os.path.join(ROOT, "frontend", "dist")
if not os.path.exists(os.path.join(dist_ui, "index.html")):
    raise SystemExit("frontend/dist is missing - build the UI first (npm run build in frontend/).")

hidden = (collect_submodules("uvicorn") + collect_submodules("backtester")
          + ["multipart", "python_multipart", "email.mime.multipart"])
try:  # native window (pywebview -> Edge WebView2 on Windows); optional elsewhere
    import webview  # noqa: F401
    hidden += collect_submodules("webview")
    if sys.platform == "win32":
        hidden += ["clr", "clr_loader", "pythonnet"]
except ImportError:
    print("pywebview not installed: the build will fall back to the browser window")

a = Analysis(
    [os.path.join(ROOT, "backend", "desktop.py")],
    pathex=[os.path.join(ROOT, "backend")],
    datas=[
        (dist_ui, os.path.join("frontend", "dist")),
        (os.path.join(ROOT, "backend", "fixtures"), os.path.join("backend", "fixtures")),
    ],
    hiddenimports=hidden,
    excludes=["matplotlib", "IPython", "pytest", "scipy", "PyQt5", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="BacktestLab",
    console=False,          # windowed: the app shows its own small control window
    icon=os.path.join(SPECPATH, "icon.ico"),
    upx=False,
    version=os.path.join(SPECPATH, "version_info.txt") if sys.platform == "win32" else None,
)
