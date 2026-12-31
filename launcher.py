"""Loopback-only desktop (pywebview) and fallback browser launcher for the portable build."""
import ctypes
import http.client
import json
import multiprocessing
import os
import signal
import socket
import sys
import threading
import time
import webbrowser

HOST = "127.0.0.1"
WINDOW_TITLE = "DropSense · by Alan Zhang"


def safe_stdio():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
            except OSError:
                pass


def focus_existing_window():
    """Bring an already-open pywebview desktop window to the foreground on Windows."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return True
    except OSError:
        pass
    return False


def is_studio(port):
    connection = http.client.HTTPConnection(HOST, port, timeout=0.8)
    try:
        connection.request("GET", "/api/state")
        response = connection.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(4_000_000))
        return isinstance(body, dict) and (
            body.get("studio") in ("DropSense", "PoE2FilterStudio")
            or {"policy", "tiers", "jewelry", "base_pricing_health", "i18n_items"} <= body.keys()
        )
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def choose_port(first, reuse_running=True):
    if not 1 <= first <= 65535:
        raise ValueError("端口号无效")
    for port in range(first, min(first + 11, 65536)):
        if reuse_running and is_studio(port):
            return port, True
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
                return port, False
            except OSError:
                continue
    raise OSError("没有可用端口，请设置 POE2_STUDIO_PORT")


def wait_ready(port, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((HOST, port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.08)
    return False


def open_when_ready(port, url):
    if wait_ready(port):
        webbrowser.open(url)


def apply_window_icon(icon_path):
    if os.name != "nt" or not icon_path.is_file():
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = 0
        for _ in range(40):
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if hwnd:
                break
            time.sleep(0.05)
        if not hwnd:
            return
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        big = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        small = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, big)
        if small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, small)
    except OSError:
        pass


def run_desktop_window(server, port, url, runtime_root, icon_path):
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    profile = runtime_root / "webview_profile"
    profile.mkdir(parents=True, exist_ok=True)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if not wait_ready(port):
        server.should_exit = True
        raise RuntimeError("Local backend did not start in time")

    webview.create_window(
        WINDOW_TITLE,
        url,
        width=1380,
        height=880,
        min_size=(960, 660),
        background_color="#0c0e11",
        text_select=True,
    )
    threading.Thread(target=apply_window_icon, args=(icon_path,), daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(profile))
    finally:
        server.should_exit = True
        thread.join(timeout=2.5)


def main():
    safe_stdio()
    no_browser = os.getenv("POE2_STUDIO_NO_BROWSER") == "1"
    force_browser = os.getenv("POE2_STUDIO_BROWSER") == "1" or "--browser" in sys.argv
    use_desktop = not no_browser and not force_browser

    # If a desktop window is already open, just restore and focus it.
    if use_desktop and focus_existing_window():
        return

    port, running = choose_port(int(os.getenv("POE2_STUDIO_PORT", "8765")), reuse_running=not use_desktop)
    url = f"http://{HOST}:{port}"
    if running:
        if sys.stdout:
            print(f"DropSense 已在运行，请访问 {url}")
        if not no_browser:
            webbrowser.open(url)
        return

    import uvicorn
    from app import profile, storage
    from app.service import filename
    profile.initialize(storage.FRESH, profile.discover(), filename)
    from app.server import app
    from app.storage import BUNDLE_ROOT, RUNTIME_ROOT

    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.SIG_IGN)

    # log_config=None avoids uvicorn's sys.stdout.isatty() crash under console=False.
    config = uvicorn.Config(app, host=HOST, port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)

    if use_desktop:
        try:
            run_desktop_window(server, port, url, RUNTIME_ROOT, BUNDLE_ROOT / "assets/app.ico")
            return
        except Exception:
            # Gracefully fall back to system browser if WebView2 / pywebview is unavailable.
            if not server.started:
                config = uvicorn.Config(app, host=HOST, port=port, log_level="warning", log_config=None)
                server = uvicorn.Server(config)

    if sys.stdout:
        print(f"DropSense 正在启动：{url}")
        print(f"数据目录：{RUNTIME_ROOT}")
        print("关闭此窗口即可退出程序")
    if not no_browser:
        threading.Thread(target=open_when_ready, args=(port, url), daemon=True).start()
    server.run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
