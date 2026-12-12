"""Android 启动入口：环境变量注入顺序、目录默认值。"""

import os
from pathlib import Path

from musicdock import android_boot


def test_prepare_environment_sets_paths(tmp_path: Path, monkeypatch):
    web = tmp_path / "web"
    home = tmp_path / "home"
    music = tmp_path / "external" / "Music"
    web.mkdir()

    for key in (
        "MUSICDOCK_ANDROID",
        "MUSICDOCK_HOME",
        "MUSICDOCK_MUSIC_DIR",
        "MUSICDOCK_WEB_DIR",
    ):
        monkeypatch.delenv(key, raising=False)

    values = android_boot.prepare_environment(web, 8765, home, music)

    assert values["MUSICDOCK_ANDROID"] == "1"
    assert values["MUSICDOCK_HOME"] == str(home)
    assert values["MUSICDOCK_MUSIC_DIR"] == str(music)
    assert values["MUSICDOCK_WEB_DIR"] == str(web)
    # 只监听回环：手机上不需要从其它设备访问
    assert values["MUSICDOCK_HOST"] == "127.0.0.1"

    # 目录必须真的建出来，否则 config.ensure_dirs 之外的地方会踩空
    assert home.is_dir()
    assert music.is_dir()


def test_prepare_environment_is_exported(tmp_path: Path, monkeypatch):
    web = tmp_path / "web"
    web.mkdir()
    monkeypatch.delenv("MUSICDOCK_ANDROID", raising=False)

    android_boot.prepare_environment(web, 9000, tmp_path / "h", tmp_path / "m")

    assert os.environ["MUSICDOCK_ANDROID"] == "1"
    assert os.environ["MUSICDOCK_PORT"] == "9000"


def test_wait_until_ready_returns_false_without_server():
    # 用一个几乎不可能在监听的端口，超时应该快速返回 False 而不是抛异常
    assert android_boot.wait_until_ready(port=1, timeout=0.4) is False


def test_append_log_writes_to_home(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MUSICDOCK_HOME", str(tmp_path))
    android_boot.append_log("启动失败：测试")

    log_file = tmp_path / "musicdock.log"
    assert log_file.is_file()
    assert "启动失败：测试" in log_file.read_text(encoding="utf-8")
