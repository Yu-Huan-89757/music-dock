"""跨平台的小动作：在文件管理器里定位文件、打开下载目录。

- macOS：`open -R` 定位、`open` 打开目录
- Windows：Shell 接口 `SHOpenFolderAndSelectItems` 定位，`os.startfile` 打开目录
- Linux：没有统一的「选中文件」，定位退化成打开所在目录
- Android：没有「文件管理器选中」这回事，交给 Kotlin 侧用 Intent 打开，
  拿不到桥就明确失败——不要假装成功。

Windows 上不要用 `explorer /select,<路径>` 拼命令行：explorer.exe 自己解析命令行，
路径带空格时连窗口都不开，不带空格时只打开目录、不选中文件（Win11 实测）。
直接调资源管理器内部用的 Shell 接口，两种情况都能正确选中。

另外提供两个带重试的文件操作：Windows 上文件被占用（正在播放、杀毒扫描）时，
删除/改名会短暂失败并抛 `PermissionError`，退避重试一般就过去了。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from .netinfo import is_android

# Windows 上「文件被占用」的错误码：ERROR_SHARING_VIOLATION / ERROR_LOCK_VIOLATION /
# ERROR_ACCESS_DENIED（杀毒软件正在扫描时常见）
_WINDOWS_BUSY_CODES = {5, 32, 33}


def _android_bridge() -> object | None:
    """拿 Kotlin 侧的 MusicDockBridge 静态类；非 Android 或没打包时返回 None。"""
    if not is_android():
        return None
    try:
        from java import jclass  # type: ignore - 只有 Chaquopy 里有

        return jclass("com.ruic.musicdock.MusicDockBridge")
    except Exception:
        return None


def reveal_command(path: Path, platform: str | None = None) -> list[str] | None:
    """「在文件管理器里选中这个文件」的命令；无实现时返回 None。

    Windows 上这只是兜底：优先走 `_reveal_windows` 的 Shell 接口。
    """
    platform = platform or sys.platform
    if platform == "android":
        return None
    if platform == "darwin":
        return ["open", "-R", str(path)]
    if platform.startswith("win"):
        # explorer 要求 /select, 和路径连写，不能拆成两个参数
        return ["explorer", f"/select,{path}"]
    if platform.startswith("linux"):
        return ["xdg-open", str(path.parent)]
    return None


def open_folder_command(path: Path, platform: str | None = None) -> list[str] | None:
    """「打开目录」的命令；Windows 返回 None，改用 os.startfile。"""
    platform = platform or sys.platform
    if platform == "android":
        return None
    if platform == "darwin":
        return ["open", str(path)]
    if platform.startswith("win"):
        return None
    if platform.startswith("linux"):
        return ["xdg-open", str(path)]
    return None


def _reveal_windows(path: Path) -> bool:
    """调 Shell 接口在资源管理器里选中文件；失败返回 False。"""
    if not hasattr(sys, "platform") or not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)

        shell32.SHParseDisplayName.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        shell32.SHParseDisplayName.restype = ctypes.c_long
        shell32.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p,
            wintypes.UINT,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

        # 资源管理器的选中逻辑要在 STA 套间里跑；如果调用线程已经在别的套间，
        # CoInitializeEx 返回 RPC_E_CHANGED_MODE，此时直接用当前套间也够用。
        init_hr = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
        owns_com = init_hr in (0, 1)  # S_OK / S_FALSE
        pidl = ctypes.c_void_p()
        try:
            parse_hr = shell32.SHParseDisplayName(
                str(path), None, ctypes.byref(pidl), 0, None
            )
            if parse_hr != 0 or not pidl.value:
                return False
            open_hr = shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
            return open_hr == 0
        finally:
            if pidl.value:
                ole32.CoTaskMemFree(pidl)
            if owns_com:
                ole32.CoUninitialize()
    except Exception:
        return False


def reveal_path(path: Path) -> None:
    if is_android():
        bridge = _android_bridge()
        if bridge is not None and bool(bridge.reveal(str(path))):
            return
        raise OSError("手机上没有「在文件夹中选中」这回事，可以到系统文件管理器里按目录找。")
    if sys.platform.startswith("win"):
        if _reveal_windows(path):
            return
        command = reveal_command(path)
        if command is None:
            raise OSError(f"当前系统不支持定位文件：{sys.platform}")
        subprocess.Popen(command)
        return
    command = reveal_command(path)
    if command is None:
        raise OSError(f"当前系统不支持定位文件：{sys.platform}")
    subprocess.Popen(command)


def open_folder(path: Path) -> None:
    if is_android():
        # Android 只能打开「音乐目录」这种有意义的位置；随便一个子目录用 Intent
        # 也打不开，所以桥返回 false 时给出人话提示。
        bridge = _android_bridge()
        if bridge is not None and bool(bridge.openFolder(str(path))):
            return
        raise OSError("当前版本还不能在手机上打开目录，请用系统文件管理器查看。")
    command = open_folder_command(path)
    if command is not None:
        subprocess.Popen(command)
        return
    if sys.platform.startswith("win") and hasattr(os, "startfile"):
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    raise OSError(f"当前系统不支持打开目录：{sys.platform}")


def _is_busy(exc: OSError) -> bool:
    """判断是不是「文件被占用」这类可重试的错误。"""
    if not isinstance(exc, PermissionError):
        return False
    if not sys.platform.startswith("win"):
        return False
    return getattr(exc, "winerror", None) in _WINDOWS_BUSY_CODES


def remove_file(path: Path, attempts: int = 6, delay: float = 0.25) -> None:
    """删除文件；文件不存在视为成功，被占用时退避重试。"""
    attempts = max(1, attempts)
    for index in range(attempts):
        try:
            path.unlink(missing_ok=True)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if not _is_busy(exc) or index == attempts - 1:
                raise
            time.sleep(delay * (index + 1))


def replace_file(source: Path, target: Path, attempts: int = 6, delay: float = 0.25) -> None:
    """原子改名；Windows 上被杀毒软件短暂锁住时退避重试。"""
    attempts = max(1, attempts)
    for index in range(attempts):
        try:
            os.replace(source, target)
            return
        except OSError as exc:
            if not _is_busy(exc) or index == attempts - 1:
                raise
            time.sleep(delay * (index + 1))
