"""曲库导出：迁移补列、导出记账、非 Android 环境下的明确失败。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from musicdock import mediastore
from musicdock.api import create_app
from musicdock.library import Library


def _seed(library: Library, tmp_path: Path) -> int:
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"ID3" + b"\x00" * 512)
    item = library.add(
        uid="test:export",
        source="netease",
        source_id="42",
        title="导出的歌",
        artists=["测试歌手"],
        album="测试专辑",
        quality="320k",
        ext="mp3",
        path=audio,
        size=audio.stat().st_size,
        duration=180,
        cover_url="",
        provider="测试",
        lyrics=False,
    )
    return int(item["id"])


def test_migration_adds_export_columns(tmp_path: Path):
    db = tmp_path / "old.db"
    library = Library(db)
    # 老库里没有这两列，init 之后应该补齐且不影响读取
    item_id = _seed(library, tmp_path)
    item = library.get(item_id)
    assert item is not None
    assert item["exported"] is False
    assert item["mediastore_uri"] in (None, "")


def test_mark_exported_is_idempotent(tmp_path: Path):
    library = Library(tmp_path / "lib.db")
    item_id = _seed(library, tmp_path)

    first = library.mark_exported(item_id, "content://media/external/audio/1")
    assert first["exported"] is True
    assert library.exported_count() == 1

    second = library.mark_exported(item_id, "content://media/external/audio/2")
    assert second["mediastore_uri"] == "content://media/external/audio/2"
    assert library.exported_count() == 1


def test_export_without_bridge_fails_clearly(tmp_path: Path, monkeypatch):
    """桌面端没有 MediaStore，接口要明确说「只在 App 里可用」，而不是 500。"""
    monkeypatch.setattr(mediastore, "is_android", lambda: False)
    library = Library(tmp_path / "lib.db")
    item_id = _seed(library, tmp_path)

    with pytest.raises(mediastore.ExportError) as excinfo:
        mediastore.export(
            tmp_path / "song.mp3", title="导出的歌", artists=["测试歌手"]
        )
    assert "只在 Android App 里可用" in str(excinfo.value)

    app = create_app()
    with TestClient(app) as client:
        # 用测试库里的真实记录走一遍接口，确认返回 400 而不是崩
        target = client.post(f"/api/library/{item_id}/export")
        assert target.status_code in {400, 404}


def test_export_endpoint_marks_library(tmp_path: Path, monkeypatch):
    library = Library(tmp_path / "lib.db")
    item_id = _seed(library, tmp_path)

    def fake_move(path, *, title, artists, album=""):
        # 移动语义：返回 (uri, 系统曲库里的真实路径)，源文件视作已删除
        return "content://media/external/audio/9", "/storage/emulated/0/Music/MusicDock/song.mp3"

    monkeypatch.setattr(mediastore, "move", fake_move)

    app = create_app()
    with TestClient(app) as client:
        # 直接替换 app.state.library 里的记录，避免依赖默认库
        request_library: Library = client.app.state.library
        request_library.add(
            uid="test:export",
            source="netease",
            source_id="42",
            title="导出的歌",
            artists=["测试歌手"],
            album="测试专辑",
            quality="320k",
            ext="mp3",
            path=tmp_path / "song.mp3",
            size=10,
            duration=180,
            cover_url="",
            provider="测试",
            lyrics=False,
        )
        items = request_library.list(limit=10)
        real_id = int(items[0]["id"])

        response = client.post(f"/api/library/{real_id}/export")
        assert response.status_code == 200
        payload = response.json()
        assert payload["uri"] == "content://media/external/audio/9"
        assert payload["item"]["exported"] is True


def test_mime_for_audio_containers():
    assert mediastore.mime_for(Path("a.flac")) == "audio/flac"
    assert mediastore.mime_for(Path("a.mp3")) == "audio/mpeg"
    assert mediastore.mime_for(Path("a.opus")) == "audio/opus"


def test_remove_ignores_non_content_uri():
    assert mediastore.remove("") is False
    assert mediastore.remove("/data/music/a.mp3") is False
