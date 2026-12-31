"""Loopback-only console launcher for the portable build."""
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


def is_studio(port):
    connection = http.client.HTTPConnection(HOST, port, timeout=0.8)
    try:
        connection.request("GET", "/api/state")
        response = connection.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(4_000_000))
        return isinstance(body, dict) and (
            body.get("studio") == "PoE2FilterStudio"
            or {"policy", "tiers", "jewelry", "base_pricing_health", "i18n_items"} <= body.keys()
        )
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def choose_port(first):
    if not 1 <= first <= 65535:
        raise ValueError("端口号无效")
    for port in range(first, min(first + 11, 65536)):
        if is_studio(port):
            return port, True
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
                return port, False
            except OSError:
                continue
    raise OSError("没有可用端口，请设置 POE2_STUDIO_PORT")


def open_when_ready(port, url):
    for _ in range(150):
        try:
            with socket.create_connection((HOST, port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    else:
        return
    webbrowser.open(url)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    port, running = choose_port(int(os.getenv("POE2_STUDIO_PORT", "8765")))
    url = f"http://{HOST}:{port}"
    browser = os.getenv("POE2_STUDIO_NO_BROWSER") != "1"
    if running:
        print(f"PoE2 Filter Studio 已在运行，请访问 {url}")
        if browser:
            webbrowser.open(url)
        return

    import uvicorn
    from app.server import app
    from app.storage import RUNTIME_ROOT

    print(f"PoE2 Filter Studio 正在启动：{url}")
    print(f"数据目录：{RUNTIME_ROOT}")
    print("关闭此窗口即可退出程序")
    if browser:
        threading.Thread(target=open_when_ready, args=(port, url), daemon=True).start()
    # Uvicorn replays Ctrl+Break after completing its graceful shutdown.
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.SIG_IGN)
    uvicorn.run(app, host=HOST, port=port, log_level="warning")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
