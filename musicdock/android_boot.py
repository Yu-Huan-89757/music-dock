"""Android（Chaquopy）启动入口。

Kotlin 侧只做一件事：起一个前台服务，然后把 Python 拉起来。
这个模块必须在**导入 musicdock.config 之前**把环境变量摆好——配置在模块
加载时就把路径算成常量了，晚了改不回来。

和桌面端的差异只有三处，都不涉及业务逻辑：

1. 静态文件不在包旁边，路径由 Kotlin 从 assets 解压后传进来；
2. 数据库和下载目录落在 App 私有目录 / `Android/data/<包名>/files`，
   不申请任何存储权限；
3. 不起浏览器，也不打印地址——界面就是宿主 App 的 WebView。
"""

from __future__ import annotations

import os
import sys
import threading
import traceback
from pathlib import Path

DEFAULT_PORT = 8765


def append_log(message: str) -> None:
    """把启动信息写到 App 私有目录的 musicdock.log（排错文档里承诺过这个文件）。

    Android 上 print 会进 logcat，但用户不方便取；这里额外留一份文件副本。
    写日志永远不能反过来让服务起不来，所以异常一律吞掉。
    """
    try:
        home = os.getenv("MUSICDOCK_HOME")
        if not home:
            return
        target = Path(home) / "musicdock.log"
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as stream:
            from datetime import datetime

            stream.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except OSError:
        pass


def prepare_environment(
    web_dir: str | Path,
    port: int = DEFAULT_PORT,
    home_dir: str | Path | None = None,
    music_dir: str | Path | None = None,
) -> dict[str, str]:
    """在导入 musicdock 之前调用；返回注入的变量，方便日志里核对。

    `home_dir` / `music_dir` 由 Kotlin 侧的 `filesDir` / `getExternalFilesDir`
    传进来，比自己从 `ANDROID_PRIVATE` 猜路径可靠得多。
    """
    home = Path(home_dir) if home_dir else Path(os.getenv("ANDROID_PRIVATE") or "/tmp")
    external = Path(music_dir) if music_dir else home / "Music"

    for directory in (home, external, home / "cache"):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    values = {
        "MUSICDOCK_ANDROID": "1",
        "MUSICDOCK_HOME": str(home),
        "MUSICDOCK_MUSIC_DIR": str(external),
        "MUSICDOCK_ANDROID_EXTERNAL": str(external.parent),
        "MUSICDOCK_WEB_DIR": str(web_dir),
        "MUSICDOCK_HOST": "127.0.0.1",
        "MUSICDOCK_PORT": str(port),
        "PYTHONUTF8": "1",
    }
    os.environ.update(values)
    return values


def start_server(
    web_dir: str | Path,
    port: int = DEFAULT_PORT,
    home_dir: str | Path | None = None,
    music_dir: str | Path | None = None,
) -> None:
    """在当前线程里阻塞地跑 uvicorn；Kotlin 侧把它放在后台线程。"""
    values = prepare_environment(web_dir, port, home_dir, music_dir)

    # musicdock.config 在 import 时读环境变量，所以这行必须放在上面之后
    import uvicorn

    from musicdock.config import ensure_dirs

    try:
        ensure_dirs()
        message = f"启动于 127.0.0.1:{port}；曲库目录 {values['MUSICDOCK_MUSIC_DIR']}"
        print(f"[MusicDock] {message}")
        append_log(message)
        uvicorn.run(
            "musicdock.api:app",
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    except BaseException:
        # Kotlin 侧也会收到异常并弹通知；这里留一份完整堆栈在文件里
        append_log("服务异常退出:\n" + traceback.format_exc())
        raise


def start_background(
    web_dir: str | Path,
    port: int = DEFAULT_PORT,
    home_dir: str | Path | None = None,
    music_dir: str | Path | None = None,
) -> threading.Thread:
    """给 Kotlin 的便捷入口：起一个守护线程，返回它便于等待就绪。"""
    thread = threading.Thread(
        target=start_server,
        args=(web_dir, port, home_dir, music_dir),
        name="musicdock-server",
        daemon=True,
    )
    thread.start()
    return thread


def wait_until_ready(port: int = DEFAULT_PORT, timeout: float = 40.0) -> bool:
    """轮询健康检查，供 Kotlin 侧在显示 WebView 之前调用。"""
    import time
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(0.35)
    return False


if __name__ == "__main__":  # 便于在 Termux 里手工验证
    target = sys.argv[1] if len(sys.argv) > 1 else str(Path.cwd() / "web")
    start_server(target)
