"""导出到系统音乐库。

Android 的公共曲库只能通过 `MediaStore` 写入，而 `MediaStore` 只有原生侧能调，
所以这里做一层薄封装：Python 负责准备参数、记账，Kotlin 负责真正落库。

不申请任何存储权限：Android 10 起，应用往 `MediaStore` 写**自己创建**的文件
不需要权限，卸载时系统会自动清理这些条目。代价是同一首歌会有两份文件
（App 目录一份、系统曲库一份），设置页里要把这件事说清楚。
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from .netinfo import is_android
from .platform_utils import remove_file

_BRIDGE_CLASS = "com.ruic.musicdock.MusicDockBridge"

# Android 上不能靠 mimetypes 猜（CPython 自带的映射表不含部分容器）
_MIME = {
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
    "wav": "audio/wav",
    "aiff": "audio/aiff",
}


class ExportError(RuntimeError):
    """导出失败，消息直接给用户看。"""


def _bridge():
    if not is_android():
        return None
    try:
        from java import jclass  # type: ignore - 只有 Chaquopy 里有

        return jclass(_BRIDGE_CLASS)
    except Exception:
        return None


def available() -> bool:
    return _bridge() is not None


def mime_for(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext in _MIME:
        return _MIME[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "audio/mpeg"


def export(
    path: Path, *, title: str, artists: list[str], album: str = ""
) -> str:
    """把文件写进系统曲库，返回 MediaStore 的 content:// URI。

    重复导出同一首时桥会更新已有条目而不是再插一条，所以这里可以放心重试。
    """
    bridge = _bridge()
    if bridge is None:
        raise ExportError(
            "当前运行环境不支持导出到系统音乐库；这个功能只在 Android App 里可用。"
        )
    if not path.is_file():
        raise ExportError("音频文件不存在，可能已被移动或删除")

    artist_text = "、".join(a for a in artists if a) or "未知艺术家"
    try:
        uri = bridge.exportAudio(
            str(path), title or "未知曲目", artist_text, album or "", mime_for(path)
        )
    except Exception as exc:
        raise ExportError(f"写入系统曲库失败：{exc}") from exc

    text = str(uri or "")
    if not text:
        raise ExportError("系统曲库没有返回记录地址，导出可能没成功")
    return text


def move(
    path: Path, *, title: str, artists: list[str], album: str = ""
) -> tuple[str, str]:
    """把文件**移动**进系统曲库，返回 (content:// URI, 真实路径)。

    与 :func:`export` 的复制语义不同，move 保证磁盘上最终只有一份：
    复制成功后删掉源文件；源文件删不掉（比如正在播放）就回滚——
    删掉刚写进系统曲库的条目再抛错，避免留下两份。
    """
    bridge = _bridge()
    if bridge is None:
        raise ExportError(
            "当前运行环境不支持系统音乐库；这个功能只在 Android App 里可用。"
        )
    if not path.is_file():
        raise ExportError("音频文件不存在，可能已被移动或删除")

    artist_text = "、".join(a for a in artists if a) or "未知艺术家"
    try:
        raw = str(
            bridge.exportAudioDetailed(
                str(path), title or "未知曲目", artist_text, album or "", mime_for(path)
            )
        )
    except Exception as exc:
        raise ExportError(f"写入系统曲库失败：{exc}") from exc

    lines = raw.splitlines()
    if len(lines) < 2 or not lines[0].startswith("content://") or not lines[1]:
        raise ExportError("系统曲库没有返回文件路径，移动可能没成功")
    uri, data_path = lines[0], lines[1]

    try:
        remove_file(path)
    except OSError as exc:
        # 删不掉源文件就回滚系统曲库条目，宁可留在 App 目录也别占双倍空间
        try:
            remove(uri)
        except Exception:
            pass
        raise ExportError(f"文件正在被占用，无法移动到系统曲库：{exc}") from exc

    return uri, data_path


def remove(uri: str) -> bool:
    """从系统曲库删掉导出的副本；没有桥或 uri 为空时安静返回 False。"""
    text = (uri or "").strip()
    if not text.startswith("content://"):
        return False
    bridge = _bridge()
    if bridge is None:
        return False
    try:
        return bool(bridge.deleteAudio(text))
    except Exception:
        return False
