"""GEX India desktop app: the engine + UI in one native macOS window (WKWebView via pywebview).

    .venv/bin/python backend/desktop.py      (or double-click "GEX India.app")

If a GEX India server is already running on port 8000 (e.g. ./start.sh), the window attaches to it
instead of starting a second engine, so Dhan is never polled twice and snapshots aren't duplicated.
Logs go to data/app.log.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.chdir(HERE)

from config import DATA_DIR, ROOT  # noqa: E402

PORT = 8000
LOG = DATA_DIR / "app.log"


def _setup_logging() -> None:
    h = logging.handlers.RotatingFileHandler(LOG, maxBytes=2_000_000, backupCount=2)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per Dhan request is noise


def _gex_server_on(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.5) as r:
            return "mode" in json.loads(r.read())
    except Exception:
        return False


def _port_free(port: int) -> bool:
    # SO_REUSEADDR like uvicorn, so a just-closed previous run (TIME_WAIT) doesn't look busy
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_port() -> int:
    """A stable port (web storage - last page, symbol, chart settings - is kept per port)."""
    for p in range(PORT, PORT + 11):
        if _port_free(p):
            return p
    raise RuntimeError("ports 8000-8010 are all in use")


def _start_server(port: int):
    import uvicorn

    from main import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False))
    t = threading.Thread(target=server.run, name="gex-server", daemon=True)
    t.start()
    for _ in range(150):  # up to ~15 s
        if server.started:
            return server, t
        if not t.is_alive():
            break
        time.sleep(0.1)
    raise RuntimeError(f"GEX engine failed to start; see {LOG}")


def _name_app() -> None:
    """Show 'GEX India' in the menu bar / Dock instead of 'Python'."""
    try:
        from Foundation import NSBundle

        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = "GEX India"
    except Exception:
        pass


def main() -> None:
    _setup_logging()
    log = logging.getLogger("gex.desktop")
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        sys.exit("frontend/dist is missing: run ./start.sh once (it builds the UI), then reopen the app.")

    server = thread = None
    if _gex_server_on(PORT):
        port = PORT
        log.info("attaching to the GEX server already running on :%d", port)
    else:
        port = _pick_port()
        server, thread = _start_server(port)
        log.info("engine started on :%d", port)

    import webview

    _name_app()
    webview.create_window(
        "GEX India", f"http://127.0.0.1:{port}/", width=1480, height=920, min_size=(1100, 700),
        background_color="#05060a", text_select=True,
    )
    # keep localStorage (last page / symbol / chart settings) between launches
    webview.start(private_mode=False, storage_path=str(DATA_DIR / "webview"))  # blocks until closed

    if server is not None:
        server.should_exit = True
        thread.join(timeout=5)
    log.info("closed")


if __name__ == "__main__":
    main()
