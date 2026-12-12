"""MusicDock 桌面版入口（安装包里双击的那个 exe）。

双击后：如果服务已经在跑，就只把浏览器叫到前面；否则起服务并打开浏览器。
打包成窗口程序（没有控制台），所以日志一律写到 ~/.musicdock/musicdock.log，
启动异常用系统消息框报出来，而不是闪一下就没了。
"""

from __future__ import annotations

import ctypes
import os
import sys
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "MusicDock"
HOST = "127.0.0.1"
PORT = int(os.getenv("MUSICDOCK_PORT", "8765"))
APP_URL = f"http://{HOST}:{PORT}"


def _server_alive() -> bool:
    try:
        with urllib.request.urlopen(f"{APP_URL}/api/health", timeout=1.5) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _message_box(message: str, title: str = APP_NAME, error: bool = False) -> None:
    if not sys.platform.startswith("win"):
        print(message, file=sys.stderr)
        return
    flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, flags)
    except Exception:
        print(message, file=sys.stderr)


def main() -> int:
    if _server_alive():
        # 已经是常驻服务：不重复起进程，直接把界面打开
        webbrowser.open(APP_URL)
        return 0

    log_path = Path.home() / ".musicdock" / "musicdock.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from musicdock.cli import main as cli_main

        # 交给 CLI：它会建目录、起 uvicorn、1.2 秒后自动打开浏览器
        return cli_main(["serve", "--log-file", str(log_path)])
    except Exception as exc:  # 打包后没有控制台，异常必须弹窗
        _message_box(
            f"{APP_NAME} 启动失败：{type(exc).__name__}: {exc}\n\n"
            f"详细日志：{log_path}",
            error=True,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
