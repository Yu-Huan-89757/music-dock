"""FastAPI 应用：搜索、歌词、下载队列、曲库与设置。"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import APP_CN, APP_NAME, HOST, MUSIC_DIR, PORT, ensure_dirs
from .cover import cover_extension, cover_mime, fetch_image
from .download import DownloadManager
from .http import make_client
from .library import Library
from .lyrics import LyricsService
from . import mediastore
from .models import Track
from .netinfo import network_info
from .platform_utils import open_folder, remove_file, reveal_path
from .playlist import fetch_playlist
from .search import SearchService
from .tagging import read_cover, read_lyrics
from .textutils import sanitize_filename
import httpx

from .sources import BY_KEY, get_source, source_infos
from .sources import mirrors
from .sources.base import SourceError

def _resolve_web_dir() -> Path:
    """找前端静态文件。

    优先级：MUSICDOCK_WEB_DIR → PyInstaller 的 _MEIPASS/web → 项目根目录 web/。
    Android 上静态文件在 APK 的 assets 里，由 Kotlin 侧解压后把路径塞进环境变量，
    所以这里必须有环境变量分支，不能只靠 `__file__` 推。
    """
    override = os.getenv("MUSICDOCK_WEB_DIR")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_dir():
            return candidate
    base = getattr(sys, "_MEIPASS", None)
    if base:
        bundled = Path(base) / "web"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parent.parent / "web"


WEB_DIR = _resolve_web_dir()
_AUDIO_TYPES = {
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "aiff": "audio/aiff",
}


class DownloadRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    quality: str = "lossless"


class PlaylistRequest(BaseModel):
    url: str


class SettingsUpdate(BaseModel):
    save_dir: str | None = None
    concurrency: int | None = Field(default=None, ge=1, le=4)
    mirror_enabled: bool | None = None
    quality_pref: str | None = None
    auto_export: bool | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    library = Library()
    settings = library.settings()
    mirrors.set_enabled(settings.get("mirror_enabled", "1") == "1")
    search = SearchService()
    lyrics = LyricsService()
    manager = DownloadManager(
        library=library,
        search=search,
        lyrics=lyrics,
        concurrency=int(settings.get("concurrency", "2") or 2),
    )
    await manager.start()
    app.state.library = library
    app.state.search = search
    app.state.lyrics = lyrics
    app.state.manager = manager
    app.state.started_at = time.time()
    try:
        yield
    finally:
        await manager.stop()


def create_app() -> FastAPI:
    app = FastAPI(
        title="MusicDock API",
        description="本地优先的多音源音乐搜索与下载工作台",
        version=__version__,
        lifespan=lifespan,
    )
    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.middleware("http")
    async def revalidate_shell_assets(request: Request, call_next):
        """前端外壳每次都要回源校验。

        服务跑在本机，回源成本几乎为零；不设 Cache-Control 时 WebView 会按
        启发式规则缓存旧 JS/CSS，升级 APK 后界面还是老样子。ETag 仍在，
        没变化时走 304，不会多传字节。
        """
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.get("/", include_in_schema=False)
    async def index():
        target = WEB_DIR / "index.html"
        if not target.exists():
            raise HTTPException(status_code=404, detail="前端文件缺失")
        return FileResponse(target)

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest():
        """PWA 清单必须挂在根路径，浏览器只认 start_url 同源下的这一份。"""
        target = WEB_DIR / "manifest.webmanifest"
        if not target.exists():
            raise HTTPException(status_code=404, detail="清单文件缺失")
        return FileResponse(target, media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker():
        """Service Worker 放在根路径才能拿到 `/` 的作用域。

        顺带把缓存范围限制在 App 外壳：`/api/` 一律不缓存，否则曲库和队列
        会显示过期数据。
        """
        target = WEB_DIR / "sw.js"
        if not target.exists():
            raise HTTPException(status_code=404, detail="Service Worker 缺失")
        return FileResponse(
            target,
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
        )

    @app.get("/api/health")
    async def health(request: Request):
        manager: DownloadManager = request.app.state.manager
        library: Library = request.app.state.library
        info = network_info(HOST, PORT)
        return {
            "app": APP_NAME,
            "app_cn": APP_CN,
            "version": __version__,
            "uptime": int(time.time() - request.app.state.started_at),
            "sources": len(BY_KEY),
            "active_jobs": len(manager.snapshot()["active"]),
            "library": library.stats(),
            "music_dir": str(manager.library.settings().get("save_dir", MUSIC_DIR)),
            "mirror_enabled": mirrors.mirror_available(),
            "platform": info["platform"],
            "android": info["android"],
        }

    @app.get("/api/net")
    async def net(request: Request):
        """手机端「我的」页：本机地址、监听范围与一句人话说明。"""
        library: Library = request.app.state.library
        info = network_info(HOST, PORT)
        info["save_dir"] = library.settings().get("save_dir", str(MUSIC_DIR))
        info["exported"] = library.exported_count()
        return info

    @app.get("/api/sources")
    async def sources():
        return {"sources": source_infos()}

    @app.get("/api/search")
    async def search(
        request: Request,
        q: str = Query(..., min_length=1, max_length=100),
        sources: str = "",
        limit: int = Query(12, ge=1, le=30),
    ):
        keys = [key.strip() for key in sources.split(",") if key.strip()] or None
        search_service: SearchService = request.app.state.search
        async with make_client() as client:
            return await search_service.search_all(client, q.strip(), keys, limit)

    @app.get("/api/search/stream")
    async def search_stream(
        request: Request,
        q: str = Query(..., min_length=1, max_length=100),
        sources: str = "",
        limit: int = Query(12, ge=1, le=30),
    ):
        keys = [key.strip() for key in sources.split(",") if key.strip()] or None
        search_service: SearchService = request.app.state.search

        async def event_generator():
            async with make_client() as client:
                try:
                    async for event in search_service.stream(client, q.strip(), keys, limit):
                        if await request.is_disconnected():
                            break
                        yield _sse(event)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    yield _sse({"type": "error", "message": f"搜索中断：{exc}"})

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/track/{uid:path}")
    async def track_detail(request: Request, uid: str):
        track = _require_track(request, uid)
        return {"track": track.to_dict()}

    @app.get("/api/lyrics/{uid:path}")
    async def lyrics(request: Request, uid: str):
        track = _require_track(request, uid)
        service: LyricsService = request.app.state.lyrics
        async with make_client() as client:
            payload = await service.get(client, track)
        return {"track": track.to_dict(), "lyrics": payload}

    @app.get("/api/preview/{uid:path}")
    async def preview(request: Request, uid: str):
        """试听代理：替浏览器补上 Referer/Range，避免第三方直链防盗链。

        无损/高码率优先；打开上游流时顺手验证可播放性（HTTP 状态与内容类型），
        播不了自动降级重试另一条链路，最大程度避免「点播放没反应」。
        """
        track = _require_track(request, uid)
        source = get_source(track.source)

        async def open_stream(prefer_lossless: bool):
            """解析音源并打开上游流；不可播抛 HTTPException，失败时释放资源。"""
            client = make_client()
            upstream = None
            try:
                target = await asyncio.wait_for(
                    source.resolve(client, track, prefer_lossless=prefer_lossless),
                    timeout=10,
                )
                headers = dict(target.headers or {})
                range_header = request.headers.get("range")
                if range_header:
                    headers["Range"] = range_header
                upstream_request = client.build_request(
                    "GET",
                    target.url,
                    headers=headers,
                    # read 超时按「到下一段数据的间隔」计，流式转发不受影响；
                    # 收紧总时长，坏直链尽快暴露，别让播放器干等半分钟。
                    timeout=httpx.Timeout(30.0, connect=8.0, read=12.0),
                )
                upstream = await client.send(upstream_request, stream=True)
                content_type = (upstream.headers.get("content-type") or "").lower()
                if upstream.status_code >= 400 or content_type.startswith("text/"):
                    # 404/403 防盗链，或镜像返回了过期 HTML 页：当作不可播
                    raise HTTPException(
                        status_code=502,
                        detail=f"试听源不可播放（HTTP {upstream.status_code} · {content_type or '无类型'}）",
                    )
                passthrough = {}
                for key in ("content-type", "content-length", "content-range", "accept-ranges", "cache-control"):
                    value = upstream.headers.get(key)
                    if value:
                        passthrough[key] = value
                return client, upstream, passthrough
            except BaseException:
                if upstream is not None:
                    await upstream.aclose()
                await client.aclose()
                raise

        last_error: Exception | None = None
        opened = None
        # 先试无损/高码率链路，不可播再降级到普通链路
        for prefer_lossless in (True, False):
            try:
                opened = await open_stream(prefer_lossless)
                break
            except HTTPException as exc:
                last_error = exc
            except Exception as exc:
                last_error = exc

        if opened is None:
            detail = str(last_error) if last_error else "这首暂时没有可播放的音源"
            raise HTTPException(status_code=502, detail=detail)

        client, upstream, passthrough = opened

        async def body():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()
                await client.aclose()

        return StreamingResponse(body(), status_code=upstream.status_code, headers=passthrough)

    @app.post("/api/downloads")
    async def enqueue_downloads(request: Request, payload: DownloadRequest):
        if not payload.items:
            raise HTTPException(status_code=400, detail="没有选择歌曲")
        if len(payload.items) > 100:
            raise HTTPException(status_code=400, detail="一次最多 100 首")
        search_service: SearchService = request.app.state.search
        manager: DownloadManager = request.app.state.manager
        tracks: list[Track] = []
        for item in payload.items:
            track = _resolve_item(search_service, item)
            if track and track.source in BY_KEY:
                tracks.append(track)
        if not tracks:
            raise HTTPException(status_code=404, detail="搜索结果已过期，请重新搜索")
        jobs, skipped = manager.enqueue(tracks, payload.quality)
        return {"jobs": jobs, "count": len(jobs), "skipped": skipped}

    @app.get("/api/downloads")
    async def download_snapshot(request: Request):
        manager: DownloadManager = request.app.state.manager
        return manager.snapshot()

    @app.delete("/api/downloads/{job_id}")
    async def cancel_download(request: Request, job_id: str):
        manager: DownloadManager = request.app.state.manager
        if not manager.cancel(job_id):
            raise HTTPException(status_code=404, detail="任务不存在或已结束")
        return {"canceled": job_id}

    @app.get("/api/events")
    async def events(request: Request):
        manager: DownloadManager = request.app.state.manager

        async def generator():
            queue = manager.subscribe()
            try:
                yield _sse({"type": "snapshot", "data": manager.snapshot()})
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield _sse(event)
            finally:
                manager.unsubscribe(queue)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/library")
    async def library_list(
        request: Request,
        q: str = "",
        limit: int = Query(200, ge=1, le=1000),
    ):
        library: Library = request.app.state.library
        return {
            "items": library.list(limit=limit, query=q.strip()),
            "stats": library.stats(),
        }

    @app.delete("/api/library/{item_id}")
    async def library_delete(request: Request, item_id: int, delete_file: bool = True):
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        if delete_file:
            # 移入系统曲库的歌，文件本体就在系统曲库；删 MediaStore 条目 = 删文件。
            # 删不掉不影响删本地文件，只是系统曲库会留个孤儿条目。
            mediastore.remove(str(item.get("mediastore_uri") or ""))
            path = Path(item["path"])
            suffix = path.suffix.lower().lstrip(".")
            if path.is_file() and suffix in _AUDIO_TYPES:
                try:
                    # Windows 上文件正在被播放器读或被杀毒扫描时会短暂锁住，
                    # remove_file 会退避重试；仍然失败就明确告诉前端，别只丢一个 500。
                    remove_file(path)
                except OSError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "文件正被其它程序占用（可能还在播放），"
                            "请先停止播放再删除。"
                            f"（{exc.strerror or exc}）"
                        ),
                    ) from exc
                # 同名的 .lrc 和封面图是归档时一起落的，删歌时一起收走；
                # 封面可能正被看图工具打开，删不掉就算了，不影响删歌。
                for extra in (".lrc", ".jpg", ".jpeg", ".png", ".webp", ".gif"):
                    try:
                        remove_file(path.with_suffix(extra))
                    except OSError:
                        pass
        library.delete(item_id)
        return {"deleted": item_id}

    @app.get("/api/library/{item_id}/stream")
    async def library_stream(request: Request, item_id: int):
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        path = Path(item["path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="音频文件已被移动或删除")
        return _stream_file(path, request)

    @app.get("/api/library/{item_id}/download")
    async def library_download(request: Request, item_id: int):
        """给手机存离线副本用：强制 attachment，文件名带歌手和歌名。"""
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        path = Path(item["path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="音频文件已被移动或删除")
        ext = path.suffix.lower().lstrip(".") or "mp3"
        filename = sanitize_filename(f"{item['artist_text']} - {item['title']}") + f".{ext}"
        return FileResponse(
            path,
            media_type=_AUDIO_TYPES.get(ext, "application/octet-stream"),
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{quote(filename)}"; '
                    f"filename*=UTF-8''{quote(filename)}"
                )
            },
        )

    @app.post("/api/library/{item_id}/export")
    async def library_export(request: Request, item_id: int):
        """移入系统音乐库（移动语义，磁盘只保留一份）。

        Python 和 Kotlin 在同一个进程里，所以这里直接调桥写 MediaStore，
        不用前端再回传一次；移完顺手记账（新路径 + 歌词入库），
        App 自己的播放也改走系统曲库里的那份文件。
        """
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        if item.get("exported"):
            return {
                "item": item,
                "uri": str(item.get("mediastore_uri") or ""),
                "exported": library.exported_count(),
            }
        try:
            uri, data_path = mediastore.move(
                Path(item["path"]),
                title=str(item["title"]),
                artists=list(item["artists"]),
                album=str(item.get("album") or ""),
            )
        except mediastore.ExportError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        lyrics_text = _read_lrc_text(Path(item["path"]))
        updated = library.mark_exported(
            item_id, uri, path=Path(data_path), lyrics_text=lyrics_text or None
        )
        return {"item": updated, "uri": uri, "exported": library.exported_count()}

    @app.post("/api/library/export-all")
    async def library_export_all(request: Request):
        """批量移入系统曲库：逐首处理，单首失败不影响其它，最后统一汇报。"""
        library: Library = request.app.state.library
        pending = [item for item in library.list(limit=1000) if not item.get("exported")]
        done: list[int] = []
        failed: list[dict[str, Any]] = []
        for item in pending:
            try:
                uri, data_path = mediastore.move(
                    Path(item["path"]),
                    title=str(item["title"]),
                    artists=list(item["artists"]),
                    album=str(item.get("album") or ""),
                )
            except mediastore.ExportError as exc:
                failed.append({"id": item["id"], "title": item["title"], "error": str(exc)})
                continue
            lyrics_text = _read_lrc_text(Path(item["path"]))
            library.mark_exported(
                int(item["id"]), uri, path=Path(data_path), lyrics_text=lyrics_text or None
            )
            done.append(int(item["id"]))
        return {
            "exported": len(done),
            "failed": failed,
            "total": library.exported_count(),
        }

    @app.get("/api/library/{item_id}/lyrics")
    async def library_lyrics(request: Request, item_id: int):
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        # 文件移进系统曲库后 .lrc 伴生文件跟不过去，所以下载/移入时会把歌词存进库
        stored = str(item.get("lyrics_text") or "")
        if stored.strip():
            return {"lrc": stored, "source": "下载时保存", "matched": False}
        path = Path(item["path"])
        lrc = ""
        source = ""
        if path.is_file():
            lrc_path = path.with_suffix(".lrc")
            if lrc_path.is_file():
                try:
                    lrc = lrc_path.read_text(encoding="utf-8")
                    source = "本地文件"
                except OSError:
                    lrc = ""
            if not lrc.strip():
                lrc = read_lyrics(path)
                source = "内嵌标签" if lrc else ""
        if not lrc.strip():
            # 下载时没配到歌词的，播放时再按标题 + 歌手在线找一次
            track = Track(
                source=str(item["source"]),
                source_id=str(item["source_id"]),
                title=str(item["title"]),
                artists=list(item["artists"]),
                album=str(item.get("album") or ""),
                duration=int(item.get("duration") or 0),
                cover_url=str(item.get("cover_url") or ""),
            )
            try:
                service: LyricsService = request.app.state.lyrics
                async with make_client() as client:
                    payload = await asyncio.wait_for(
                        service.get(client, track), timeout=15
                    )
                lrc = str(payload.get("lrc") or "")
                source = str(payload.get("source") or "") if lrc else ""
            except Exception:
                lrc = ""
        return {"lrc": lrc, "source": source, "matched": False}

    @app.get("/api/library/{item_id}/cover")
    async def library_cover(request: Request, item_id: int):
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        path = Path(item["path"])
        data = read_cover(path) if path.is_file() else b""
        if not data and item.get("cover_url"):
            async with make_client() as client:
                data = await fetch_image(client, str(item["cover_url"]))
        if not data:
            raise HTTPException(status_code=404, detail="这首没有可用封面")
        ext = cover_extension(data) or "jpg"
        filename = sanitize_filename(f"{item['artist_text']} - {item['title']}") + f".{ext}"
        quoted = quote(filename)
        return Response(
            content=data,
            media_type=cover_mime(ext),
            headers={
                "Content-Disposition": (
                    f'attachment; filename="cover.{ext}"; filename*=UTF-8\'\'{quoted}'
                )
            },
        )

    @app.get("/api/cover")
    async def remote_cover(url: str = Query(..., min_length=8)):
        """把音源给的远程封面转给本地。

        Android WebView 只允许 127.0.0.1 明文；网易云等音源的封面仍是
        http://p*.music.126.net，直接在 <img> 里加载会被系统拦掉。走本地
        代理后 WebView 只访问本机，http 上游由 Python 侧 httpx 去取。
        """
        if not url.lower().startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="封面地址必须是 http(s)")
        async with make_client() as client:
            data = await fetch_image(client, url)
        if not data:
            raise HTTPException(status_code=404, detail="封面获取失败")
        ext = cover_extension(data) or "jpg"
        return Response(
            content=data,
            media_type=cover_mime(ext),
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.post("/api/library/{item_id}/reveal")
    async def reveal_in_folder(request: Request, item_id: int):
        library: Library = request.app.state.library
        item = library.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="记录不存在")
        path = Path(item["path"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="文件不存在")
        try:
            reveal_path(path)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"无法打开文件夹：{exc}") from exc
        return {"ok": True}

    @app.post("/api/open-folder")
    async def open_music_folder(request: Request):
        library: Library = request.app.state.library
        folder = Path(library.settings().get("save_dir", MUSIC_DIR)).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            open_folder(folder)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"无法打开文件夹：{exc}") from exc
        return {"ok": True, "path": str(folder)}

    @app.post("/api/playlist")
    async def playlist(request: Request, payload: PlaylistRequest):
        search_service: SearchService = request.app.state.search
        async with make_client() as client:
            try:
                result = await fetch_playlist(client, payload.url.strip())
            except SourceError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        tracks = result.pop("_tracks", [])
        search_service.remember(tracks)
        return result

    @app.get("/api/settings")
    async def get_settings(request: Request):
        library: Library = request.app.state.library
        values = library.settings()
        return {
            "save_dir": values.get("save_dir", str(MUSIC_DIR)),
            "concurrency": int(values.get("concurrency", "2") or 2),
            "mirror_enabled": mirrors.mirror_available(),
            "quality_pref": values.get("quality_pref", "lossless"),
            "auto_export": values.get("auto_export", "1") == "1",
            "music_dir": str(MUSIC_DIR),
            "version": __version__,
        }

    @app.put("/api/settings")
    async def update_settings(request: Request, payload: SettingsUpdate):
        library: Library = request.app.state.library
        updates: dict[str, str] = {}
        if payload.save_dir is not None:
            folder = Path(payload.save_dir).expanduser()
            if not folder.is_absolute():
                raise HTTPException(status_code=400, detail="请填写绝对路径")
            try:
                folder.mkdir(parents=True, exist_ok=True)
                probe = folder / ".musicdock-write-test"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink(missing_ok=True)
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"目录不可写：{exc}") from exc
            updates["save_dir"] = str(folder)
        if payload.concurrency is not None:
            updates["concurrency"] = str(payload.concurrency)
        if payload.mirror_enabled is not None:
            mirrors.set_enabled(payload.mirror_enabled)
            updates["mirror_enabled"] = "1" if payload.mirror_enabled else "0"
        if payload.quality_pref is not None:
            if payload.quality_pref not in {"lossless", "best", "standard"}:
                raise HTTPException(status_code=400, detail="未知的音质偏好")
            updates["quality_pref"] = payload.quality_pref
        if payload.auto_export is not None:
            updates["auto_export"] = "1" if payload.auto_export else "0"
        library.save_settings(updates)
        values = library.settings()
        return {
            "save_dir": values.get("save_dir"),
            "concurrency": int(values.get("concurrency", "2") or 2),
            "mirror_enabled": mirrors.mirror_available(),
            "quality_pref": values.get("quality_pref", "lossless"),
            "auto_export": values.get("auto_export", "1") == "1",
            "restart_required": payload.concurrency is not None,
        }

    return app


def _read_lrc_text(audio_path: Path) -> str:
    """读音频同名的 .lrc 伴生文件；没有就返回空串。"""
    lrc_path = audio_path.with_suffix(".lrc")
    if not lrc_path.is_file():
        return ""
    try:
        return lrc_path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _require_track(request: Request, uid: str) -> Track:
    search_service: SearchService = request.app.state.search
    track = search_service.get(uid)
    if not track:
        raise HTTPException(status_code=404, detail="结果已过期，请重新搜索")
    return track


def _resolve_item(search_service: SearchService, item: dict[str, Any]) -> Track | None:
    uid = str(item.get("uid") or "")
    if uid:
        cached = search_service.get(uid)
        if cached:
            return cached
    if item.get("source") and item.get("source_id"):
        return Track.from_dict(item)
    return None


def _stream_file(path: Path, request: Request) -> StreamingResponse | FileResponse:
    size = path.stat().st_size
    media_type = _AUDIO_TYPES.get(path.suffix.lower().lstrip("."), "application/octet-stream")
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(
            path,
            media_type=media_type,
            headers={"Accept-Ranges": "bytes", "Content-Length": str(size)},
        )
    parsed = _parse_range(range_header, size)
    if not parsed:
        return StreamingResponse(
            iter(()),
            status_code=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
        )
    start, end = parsed
    length = end - start + 1
    return StreamingResponse(
        _iter_file(path, start, end),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
        },
    )


def _parse_range(header: str, size: int) -> tuple[int, int] | None:
    match = re.match(r"bytes=(\d*)-(\d*)", header.strip())
    if not match:
        return None
    start_text, end_text = match.groups()
    if start_text == "" and end_text == "":
        return None
    if start_text == "":
        suffix = int(end_text)
        if suffix <= 0:
            return None
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
    if start >= size or start > end:
        return None
    return start, min(end, size - 1)


def _iter_file(path: Path, start: int, end: int):
    remaining = end - start + 1
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(256 * 1024, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


app = create_app()
