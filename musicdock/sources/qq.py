"""QQ 音乐：公开搜索接口 + vkey 播放地址。

没有登录态时，vkey 只对部分免费曲目返回地址；付费/会员曲目会明确报错，
不会伪装成“下载失败”。搜索与歌词始终可用。
"""

from __future__ import annotations

import html
import json

import httpx

from ..http import FetchError, dig, fetch, parse_json
from ..models import AudioTarget, LyricResult, Track
from ..quality import quality_from
from .base import MusicSource, SourceError

_SEARCH = "https://c.y.qq.com/soso/fcgi-bin/client_search_cp"
_VKEY = "https://u.y.qq.com/cgi-bin/musicu.fcg"
_LYRIC = "https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg"


class QQSource(MusicSource):
    key = "qq"
    name = "QQ 音乐"
    short = "QQ"
    accent = "#3ba55d"
    default_enabled = False
    supports_lossless = True
    note = "搜索/歌词可用；未登录仅部分免费曲目能取到直链"
    homepage = "https://y.qq.com"

    async def search(
        self, client: httpx.AsyncClient, keyword: str, limit: int
    ) -> list[Track]:
        response = await fetch(
            client,
            "GET",
            _SEARCH,
            params={
                "p": "1",
                "n": str(limit),
                "w": keyword,
                "format": "json",
                "cr": "1",
            },
            headers={"Referer": "https://y.qq.com/"},
            timeout=10.0,
        )
        if response.status_code >= 400:
            raise SourceError(f"QQ 音乐搜索失败（HTTP {response.status_code}）")
        payload = parse_json(response.text)
        songs = dig(payload, "data", "song", "list", default=[]) or []
        tracks: list[Track] = []
        for song in songs:
            if not isinstance(song, dict) or not song.get("songmid"):
                continue
            mid = str(song["songmid"])
            singers = [
                str(s.get("name"))
                for s in (song.get("singer") or [])
                if isinstance(s, dict) and s.get("name")
            ]
            album_mid = str(song.get("albummid") or "")
            size320 = int(song.get("size320") or 0)
            size_lossless = int(song.get("sizeflac") or 0) + int(song.get("sizehires") or 0)
            if size_lossless > 0:
                qualities = ["flac", "320k", "128k"]
            elif size320 > 0:
                qualities = ["320k", "128k"]
            else:
                qualities = ["128k"]
            tracks.append(
                Track(
                    source=self.key,
                    source_id=mid,
                    title=str(song.get("songname") or song.get("title") or "未知曲目"),
                    artists=singers,
                    album=str(song.get("albumname") or ""),
                    duration=int(song.get("interval") or 0),
                    cover_url=(
                        f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{album_mid}.jpg"
                        if album_mid
                        else ""
                    ),
                    qualities=qualities,
                    extra={"mid": mid, "album_mid": album_mid},
                )
            )
        return tracks

    async def resolve(
        self, client: httpx.AsyncClient, track: Track, prefer_lossless: bool = True
    ) -> AudioTarget:
        mid = str(track.extra.get("mid") or track.source_id)
        filenames = []
        if prefer_lossless:
            filenames.append((f"F000{mid}{mid}.flac", "flac", 900))
        filenames.extend(
            [
                (f"M800{mid}{mid}.mp3", "mp3", 320),
                (f"M500{mid}{mid}.mp3", "mp3", 128),
            ]
        )
        last_reason = ""
        for filename, ext, bitrate in filenames:
            target = await self._vkey(client, mid, filename, ext, bitrate)
            if target:
                return target
            last_reason = "需要会员或该曲目未开放公开播放"
        raise SourceError(f"QQ 音乐：{last_reason}")

    async def _vkey(
        self,
        client: httpx.AsyncClient,
        mid: str,
        filename: str,
        ext: str,
        bitrate: int,
    ) -> AudioTarget | None:
        payload = {
            "req_0": {
                "module": "vkey.GetVkeyServer",
                "method": "CgiGetVkey",
                "param": {
                    "guid": "10000",
                    "songmid": [mid],
                    "songtype": [0],
                    "uin": "0",
                    "loginflag": 1,
                    "platform": "20",
                    "filename": [filename],
                },
            }
        }
        try:
            response = await fetch(
                client,
                "GET",
                _VKEY,
                params={"format": "json", "data": json.dumps(payload, ensure_ascii=False)},
                headers={"Referer": "https://y.qq.com/"},
                timeout=10.0,
            )
            data = parse_json(response.text)
        except (FetchError, ValueError):
            return None
        info = dig(data, "req_0", "data", "midurlinfo", 0, default={}) or {}
        purl = str(info.get("purl") or "")
        if not purl.startswith(("http://", "https://")) and purl:
            sip = dig(data, "req_0", "data", "sip", 0, default="") or ""
            purl = str(sip).rstrip("/") + "/" + purl.lstrip("/")
        if not purl.startswith("http"):
            return None
        return AudioTarget(
            url=purl,
            ext=ext,
            bitrate=bitrate,
            quality=quality_from(ext, bitrate),
            provider="QQ 音乐 · vkey 公开接口",
        )

    async def lyrics(
        self, client: httpx.AsyncClient, track: Track
    ) -> LyricResult | None:
        try:
            response = await fetch(
                client,
                "GET",
                _LYRIC,
                params={
                    "songmid": track.source_id,
                    "format": "json",
                    "nobase64": "1",
                    "g_tk": "5381",
                },
                headers={"Referer": "https://y.qq.com/"},
                timeout=10.0,
            )
            payload = parse_json(response.text)
            lrc = str(payload.get("lyric") or "")
            trans = str(payload.get("trans") or "")
        except (FetchError, ValueError):
            return None
        lrc = html.unescape(lrc).replace("\r", "")
        trans = html.unescape(trans).replace("\r", "")
        if not lrc:
            return None
        return LyricResult(lrc=lrc, translated=trans, source="QQ 音乐")
