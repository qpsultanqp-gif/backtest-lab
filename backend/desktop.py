"""Desktop launcher for Backtest Lab (built by SA 94).

Opens the app in its own native window (pywebview: Microsoft Edge WebView2 on Windows, which is
built into Windows 10/11). The local server listens on 127.0.0.1 only and stops when the window
closes. If a native window cannot be created (e.g. WebView2 missing), it falls back to the default
browser plus a small control window. Data lives in %LOCALAPPDATA%\\BacktestLab (override BT_DATA_DIR).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "Backtest Lab"
WINDOW_TITLE = "Backtest Lab  -  built by SA 94"
PREFERRED_PORT = int(os.environ.get("BT_PORT", "8765"))

SPLASH = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#070b16;color:#e8eefb;font-family:'Segoe UI',system-ui,sans-serif}
.w{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;
background:radial-gradient(800px 400px at 70% 0%,rgba(109,124,255,.25),transparent 60%),radial-gradient(700px 400px at 0% 100%,rgba(34,211,238,.15),transparent 60%)}
.m{width:96px;height:96px;border-radius:26px;display:grid;place-items:center;font-weight:800;font-size:28px;color:#fff;
background:linear-gradient(135deg,#a855f7,#6d7cff 55%,#22d3ee);box-shadow:0 18px 50px -14px rgba(109,124,255,.9)}
h1{margin:0;font-size:30px;letter-spacing:-.01em}p{margin:0;color:#8fa2c8}
.b{width:220px;height:5px;border-radius:9px;background:#1a2643;overflow:hidden}
.b i{display:block;height:100%;width:40%;border-radius:9px;background:linear-gradient(90deg,#6d7cff,#22d3ee);animation:s 1.2s ease-in-out infinite}
@keyframes s{0%{margin-left:-40%}100%{margin-left:100%}}.f{position:fixed;bottom:22px;letter-spacing:.3em;font-size:11px;color:#55678c;font-weight:700}
</style></head><body><div class="w"><div class="m">SA94</div><h1>Backtest Lab</h1><p>Starting the research engine…</p><div class="b"><i></i></div>
<div class="f">BUILT BY SA 94</div></div></body></html>"""


def _setup_logging() -> Path:
    from backtester.config import get_settings

    log = get_settings().data_dir / "backtest-lab.log"
    if sys.stdout is None or sys.stderr is None or getattr(sys, "frozen", False):
        f = open(log, "a", buffering=1, encoding="utf-8")
        sys.stdout = f
        sys.stderr = f
    return log


def _ours(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            data = json.loads(r.read())
            return data.get("ok") is True and "timeframes" in data
    except Exception:
        return False


def _free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_port() -> int:
    if _free(PREFERRED_PORT):
        return PREFERRED_PORT
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self):
        import uvicorn

        from backtester.api import app

        self.port = _pick_port()
        self.url = f"http://127.0.0.1:{self.port}/"
        cfg = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_config=None, access_log=False, lifespan="on")
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self, wait: float = 20.0) -> bool:
        self.thread.start()
        t0 = time.time()
        while time.time() - t0 < wait:
            if self.server.started:
                return True
            time.sleep(0.05)
        return False

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


def run_native(srv: Server) -> bool:
    """Native app window. Returns False if no native window could be created."""
    try:
        import webview
    except Exception:
        print("pywebview not available:", traceback.format_exc(), flush=True)
        return False
    from backtester.config import get_settings

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    except Exception:
        pass
    window = webview.create_window(WINDOW_TITLE, html=SPLASH, width=1480, height=940, min_size=(1100, 700),
                                   background_color="#070b16", maximized=True, text_select=True)

    def maximize_native() -> None:
        """Maximize via the Win32 API (pywebview's flag is ignored by some WebView2/DPI setups)."""
        if sys.platform != "win32":
            try:
                window.maximize()
            except Exception:
                print("maximize failed:", traceback.format_exc(), flush=True)
            return
        import ctypes

        user32 = ctypes.windll.user32
        for _ in range(40):
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if hwnd:
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
                print("window maximized", flush=True)
                return
            time.sleep(0.25)
        print("maximize: window handle not found", flush=True)

    def boot():
        maximize_native()
        ok = srv.start()
        if ok:
            window.load_url(srv.url)
            time.sleep(0.5)
            maximize_native()
        else:
            window.load_html("<body style='background:#070b16;color:#fda4af;font-family:Segoe UI;padding:40px'>"
                             "<h2>Backtest Lab could not start its local server.</h2><p>See backtest-lab.log in "
                             f"{get_settings().data_dir}</p></body>")

    try:
        webview.start(boot, private_mode=False, storage_path=str(get_settings().data_dir / "webview"))
    except Exception:
        print("native window failed:", traceback.format_exc(), flush=True)
        return False
    srv.stop()
    return True


def run_browser_fallback(srv: Server) -> None:
    if not srv.thread.is_alive():
        srv.start()
    if os.environ.get("BT_NO_BROWSER") != "1":
        webbrowser.open(srv.url)
    if os.environ.get("BT_HEADLESS") == "1":
        try:
            while srv.thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            srv.stop()
        return
    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:
        print(f"{APP_NAME} running at {srv.url} - press Ctrl+C to stop.", flush=True)
        try:
            while srv.thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            srv.stop()
        return
    root = tk.Tk()
    root.title(WINDOW_TITLE)
    root.configure(bg="#0b1122")
    frm = ttk.Frame(root, padding=18)
    frm.grid()
    ttk.Label(frm, text=f"{APP_NAME} is running in your browser", font=("Segoe UI", 12, "bold")).grid(column=0, row=0, columnspan=2, sticky="w")
    ttk.Label(frm, text=f"{srv.url}\nThe native window needs Microsoft Edge WebView2 (built into Windows 10/11).\n"
                        "Closing this window stops the app.   Built by SA 94").grid(column=0, row=1, columnspan=2, sticky="w", pady=8)
    ttk.Button(frm, text="Open app", command=lambda: webbrowser.open(srv.url)).grid(column=0, row=2, sticky="w")

    def quit_():
        srv.stop()
        root.destroy()

    ttk.Button(frm, text="Quit", command=quit_).grid(column=1, row=2, sticky="e")
    root.protocol("WM_DELETE_WINDOW", quit_)
    root.mainloop()


def main() -> None:
    if not _free(PREFERRED_PORT) and _ours(PREFERRED_PORT):
        webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return
    _setup_logging()
    srv = Server()
    if os.environ.get("BT_HEADLESS") == "1" or os.environ.get("BT_BROWSER") == "1":
        run_browser_fallback(srv)
        return
    if not run_native(srv):
        run_browser_fallback(srv)


if __name__ == "__main__":
    main()
