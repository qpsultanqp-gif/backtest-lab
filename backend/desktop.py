"""Desktop launcher for the packaged Windows .exe (also works on macOS/Linux from source).

Starts the local server on 127.0.0.1 only, opens the app in the default browser and shows a
small control window. Closing that window (or "Quit") stops the server. Data is stored in
%LOCALAPPDATA%\\BacktestLab (override with BT_DATA_DIR).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "Backtest Lab"
PREFERRED_PORT = int(os.environ.get("BT_PORT", "8765"))


def _setup_logging() -> Path:
    from backtester.config import get_settings

    log = get_settings().data_dir / "backtest-lab.log"
    # a windowed .exe has no console: send output to a log file instead of None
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


def main() -> None:
    # Already running? Just open it (single instance on the preferred port).
    if not _free(PREFERRED_PORT) and _ours(PREFERRED_PORT):
        webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return

    log_path = _setup_logging()
    import uvicorn

    from backtester.api import app

    port = _pick_port()
    url = f"http://127.0.0.1:{port}/"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False, lifespan="on")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(150):
        if server.started:
            break
        time.sleep(0.1)
    if not server.started:
        print("Server failed to start", flush=True)
    elif os.environ.get("BT_NO_BROWSER") != "1":
        webbrowser.open(url)

    def stop() -> None:
        server.should_exit = True
        t.join(timeout=5)

    if os.environ.get("BT_HEADLESS") == "1":
        try:
            while t.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            stop()
        return

    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:  # no Tk available: keep running until Ctrl+C
        print(f"{APP_NAME} running at {url} - press Ctrl+C to stop.", flush=True)
        try:
            while t.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            stop()
        return

    from backtester.config import get_settings

    root = tk.Tk()
    root.title(APP_NAME)
    root.resizable(False, False)
    frm = ttk.Frame(root, padding=16)
    frm.grid()
    status = "is running" if server.started else "could not start (see log)"
    ttk.Label(frm, text=f"{APP_NAME} {status}", font=("Segoe UI", 12, "bold")).grid(column=0, row=0, columnspan=3, sticky="w")
    ttk.Label(frm, text=url).grid(column=0, row=1, columnspan=3, sticky="w", pady=(4, 2))
    ttk.Label(frm, text="Research tool only - hypothetical results, no live trading.\n"
                        "Closing this window stops the app.", foreground="#555").grid(column=0, row=2, columnspan=3, sticky="w", pady=(2, 10))
    ttk.Button(frm, text="Open in browser", command=lambda: webbrowser.open(url)).grid(column=0, row=3, padx=(0, 6))

    def open_data():
        d = str(get_settings().data_dir)
        if hasattr(os, "startfile"):
            os.startfile(d)  # type: ignore[attr-defined]
        else:
            webbrowser.open(Path(d).as_uri())

    ttk.Button(frm, text="Open data folder", command=open_data).grid(column=1, row=3, padx=6)

    def quit_():
        stop()
        root.destroy()

    ttk.Button(frm, text="Quit", command=quit_).grid(column=2, row=3, padx=(6, 0))
    root.protocol("WM_DELETE_WINDOW", quit_)
    root.mainloop()


if __name__ == "__main__":
    main()
