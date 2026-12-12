"""跨平台动作与 Windows 自启参数的单元测试。"""

from pathlib import Path

import pytest

from musicdock import platform_utils
from musicdock.cli import build_parser
from musicdock.platform_utils import (
    open_folder_command,
    remove_file,
    replace_file,
    reveal_command,
)


def test_reveal_command_per_platform(tmp_path: Path):
    path = tmp_path / "song.mp3"

    darwin = reveal_command(path, "darwin")
    assert darwin is not None and darwin[:2] == ["open", "-R"] and darwin[2] == str(path)

    windows = reveal_command(path, "win32")
    assert windows is not None
    assert windows[0] == "explorer"
    # explorer 只认 /select,<路径> 连写，不能拆成两个参数
    assert windows[1] == f"/select,{path}"

    assert reveal_command(path, "linux") == ["xdg-open", str(path.parent)]
    assert reveal_command(path, "freebsd") is None


def test_open_folder_command_per_platform(tmp_path: Path):
    assert open_folder_command(tmp_path, "darwin") == ["open", str(tmp_path)]
    # Windows 用 os.startfile，不拼命令
    assert open_folder_command(tmp_path, "win32") is None
    assert open_folder_command(tmp_path, "linux") == ["xdg-open", str(tmp_path)]
    assert open_folder_command(tmp_path, "freebsd") is None


def test_serve_accepts_log_file(tmp_path: Path):
    args = build_parser().parse_args(
        ["serve", "--no-open", "--log-file", str(tmp_path / "musicdock.log")]
    )
    assert args.no_open is True
    assert str(args.log_file).endswith("musicdock.log")


def test_remove_file_ignores_missing(tmp_path: Path):
    remove_file(tmp_path / "never-existed.mp3")  # 不存在也算成功


def test_remove_file_retries_while_locked(monkeypatch, tmp_path: Path):
    target = tmp_path / "song.mp3"
    target.write_bytes(b"x")
    calls = {"count": 0}
    real_unlink = Path.unlink

    def flaky(self, missing_ok: bool = False):
        calls["count"] += 1
        if calls["count"] < 3:
            raise PermissionError(13, "文件被其它程序占用")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(platform_utils, "_is_busy", lambda exc: isinstance(exc, PermissionError))
    monkeypatch.setattr(platform_utils.time, "sleep", lambda *_: None)
    monkeypatch.setattr(Path, "unlink", flaky)

    remove_file(target, attempts=5)
    assert calls["count"] == 3


def test_remove_file_gives_up_after_attempts(monkeypatch, tmp_path: Path):
    target = tmp_path / "song.mp3"
    target.write_bytes(b"x")
    monkeypatch.setattr(platform_utils, "_is_busy", lambda exc: isinstance(exc, PermissionError))
    monkeypatch.setattr(platform_utils.time, "sleep", lambda *_: None)

    def always_locked(self, missing_ok: bool = False):
        raise PermissionError(13, "文件被其它程序占用")

    monkeypatch.setattr(Path, "unlink", always_locked)
    with pytest.raises(PermissionError):
        remove_file(target, attempts=3)


def test_replace_file_retries_and_lands(monkeypatch, tmp_path: Path):
    source = tmp_path / "a.part.mp3"
    target = tmp_path / "a.mp3"
    source.write_bytes(b"payload")
    calls = {"count": 0}
    real_replace = platform_utils.os.replace

    def flaky(src, dst):
        calls["count"] += 1
        if calls["count"] < 2:
            raise PermissionError(32, "另一个程序正在使用此文件")
        return real_replace(src, dst)

    monkeypatch.setattr(platform_utils, "_is_busy", lambda exc: isinstance(exc, PermissionError))
    monkeypatch.setattr(platform_utils.time, "sleep", lambda *_: None)
    monkeypatch.setattr(platform_utils.os, "replace", flaky)

    replace_file(source, target, attempts=4)
    assert target.read_bytes() == b"payload"
    assert not source.exists()

