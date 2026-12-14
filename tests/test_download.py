import asyncio
import os
import stat
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_text_master import download as dl


def test_parse_collection_url():
    url = (
        "https://space.bilibili.com/625746694/channel/collectiondetail"
        "?sid=3632835&spm_id_from=333.788.0.0"
    )
    assert dl.parse_collection_url(url) == (625746694, 3632835)
    assert dl.parse_collection_url("https://space.bilibili.com/42/channel/collectiondetail?sid=7") == (42, 7)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://www.bilibili.com/video/BV1xx",
        "https://space.bilibili.com/abc/channel/collectiondetail?sid=1",
        "https://space.bilibili.com/123/channel/collectiondetail",
        "https://space.bilibili.com/123/channel/collectiondetail?sid=abc",
    ],
)
def test_parse_collection_url_rejects_invalid(url):
    with pytest.raises(ValueError):
        dl.parse_collection_url(url)


def test_parse_credentials_text_handles_equals_and_comments():
    text = """
# 注释
SESSDATA=abc=def==
bili_jct = token
buvid3=buv

"""
    values = dl.parse_credentials_text(text)
    assert values["sessdata"] == "abc=def=="
    assert values["bili_jct"] == "token"
    assert values["buvid3"] == "buv"

    with pytest.raises(ValueError, match="格式错误"):
        dl.parse_credentials_text("broken-line")
    with pytest.raises(ValueError, match="sessdata"):
        dl.validate_credentials({"bili_jct": "x"})


def test_default_credentials_path(tmp_path):
    windows = dl.default_credentials_path(
        env={"APPDATA": str(tmp_path)}, platform="win32", home=tmp_path
    )
    assert windows == tmp_path / "video-text-master" / "bilibili_credentials.txt"

    linux = dl.default_credentials_path(
        env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")}, platform="linux", home=tmp_path
    )
    assert linux == tmp_path / "xdg" / "video-text-master" / "bilibili_credentials.txt"

    mac = dl.default_credentials_path(env={}, platform="darwin", home=tmp_path)
    assert mac == tmp_path / "Library" / "Application Support" / "video-text-master" / "bilibili_credentials.txt"

    override = dl.default_credentials_path(
        env={"VIDEO_TEXT_MASTER_CONFIG_DIR": str(tmp_path / "custom")},
        platform="linux",
        home=tmp_path,
    )
    assert override == tmp_path / "custom" / "bilibili_credentials.txt"


def test_save_and_load_credentials(tmp_path):
    path = tmp_path / "config" / "bilibili_credentials.txt"
    values = {"sessdata": "abc=def", "bili_jct": "token", "buvid3": "buv"}
    dl.save_credentials(path, values)

    assert path.is_file()
    assert not [item for item in path.parent.iterdir() if item.name.endswith(".tmp")]
    loaded = dl.load_credentials(path)
    assert loaded["sessdata"] == "abc=def"
    assert loaded["bili_jct"] == "token"
    assert loaded["buvid3"] == "buv"

    with pytest.raises(ValueError):
        dl.save_credentials(path, {"sessdata": "only"})


def test_save_credentials_does_not_chmod_existing_parent(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX 权限语义")
    parent = tmp_path / "shared"
    parent.mkdir(mode=0o755)
    os.chmod(parent, 0o755)
    dl.save_credentials(parent / "bilibili_credentials.txt", {"sessdata": "s", "bili_jct": "j"})
    assert stat.S_IMODE(parent.stat().st_mode) == 0o755


def test_save_credentials_restricts_default_config_dir(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("POSIX 权限语义")
    config_dir = tmp_path / "config"
    monkeypatch.setenv("VIDEO_TEXT_MASTER_CONFIG_DIR", str(config_dir))
    path = dl.default_credentials_path()
    dl.save_credentials(path, {"sessdata": "s", "bili_jct": "j"})
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_cookies_from_credential():
    credential = SimpleNamespace(sessdata="s", bili_jct="j", buvid3="b")
    assert dl.cookies_from_credential(credential) == {
        "SESSDATA": "s",
        "bili_jct": "j",
        "buvid3": "b",
    }
    assert dl.cookies_from_credential({"sessdata": "s"}) == {"SESSDATA": "s"}


def test_pages_needed():
    assert dl.pages_needed(0, 20) == 1
    assert dl.pages_needed(20, 20) == 1
    assert dl.pages_needed(21, 20) == 2
    assert dl.pages_needed(41, 20) == 3
    with pytest.raises(ValueError):
        dl.pages_needed(1, 0)


def test_build_season_archives_params():
    params = dl.build_season_archives_params(123, 456, 2, 50)
    assert params["mid"] == "123"
    assert params["season_id"] == "456"
    assert params["page_num"] == "2"
    assert params["page_size"] == "50"


def test_parse_and_merge_archives():
    payload = {
        "code": 0,
        "data": {
            "archives": [
                {"bvid": "BV1", "title": "一"},
                {"bvid": "BV2", "title": ""},
                {"title": "没有 BV"},
            ]
        },
    }
    parsed = dl.parse_archives_payload(payload)
    assert parsed == [
        {"bvid": "BV1", "title": "一"},
        {"bvid": "BV2", "title": "BV2"},
    ]
    merged = dl.merge_archives(parsed, [{"bvid": "BV2", "title": "重复"}, {"bvid": "BV3", "title": "三"}])
    assert [item["bvid"] for item in merged] == ["BV1", "BV2", "BV3"]
    assert dl.parse_archives_payload({}) == []


def test_select_streams():
    videos = [
        {"id": 80, "bandwidth": 100, "baseUrl": "low"},
        {"id": 120, "bandwidth": 300, "baseUrl": "best"},
        {"id": 120, "bandwidth": 200, "baseUrl": "same-id"},
    ]
    assert dl.select_video_stream(videos, "best")["baseUrl"] == "best"
    assert dl.select_video_stream(videos, "80")["baseUrl"] == "low"
    assert dl.select_video_stream(videos, "120")["baseUrl"] == "best"
    with pytest.raises(ValueError, match="可用"):
        dl.select_video_stream(videos, "999")
    with pytest.raises(ValueError, match="未知画质"):
        dl.select_video_stream(videos, "1080p")
    with pytest.raises(RuntimeError):
        dl.select_video_stream([], "best")

    audios = [{"bandwidth": 10}, {"bandwidth": 20}]
    assert dl.select_audio_stream(audios)["bandwidth"] == 20
    with pytest.raises(RuntimeError):
        dl.select_audio_stream([])


def test_extract_duration():
    assert dl.extract_duration({"dash": {"duration": 12.5}}) == 12.5
    assert dl.extract_duration({"timelength": "5000"}) == 5.0
    assert dl.extract_duration({}) is None
    assert dl.extract_duration({"dash": {"duration": 0}, "timelength": 0}) is None


def test_build_merge_args_is_shell_free(tmp_path):
    video_url = "https://cdn.example.com/video.m4s?token=a&dead=1&x=%20"
    audio_url = "https://cdn.example.com/audio.m4s?token=b&dead=2"
    output = tmp_path / "out part.mp4"
    args = dl.build_merge_args("ffmpeg", video_url, audio_url, output)

    assert args[0] == "ffmpeg"
    assert video_url in args
    assert audio_url in args
    assert args[args.index("-c") + 1] == "copy"
    assert args[-1] == str(output)
    assert "-progress" in args
    assert args.count("-referer") == 2
    assert args.count("-user_agent") == 2
    assert any("&dead=1" in arg for arg in args)


def test_redact_url():
    text = "失败: https://cdn.example.com/a.m4s?token=SECRET&dead=1 其它"
    redacted = dl.redact_url(text)
    assert "SECRET" not in redacted
    assert "https://cdn.example.com/a.m4s" in redacted
    assert dl.redact_url("没有链接") == "没有链接"


class FakeDriver:
    def __init__(self, cookie_pages):
        self.cookie_pages = list(cookie_pages)
        self.index = 0
        self.quit_called = False

    def get(self, url):
        self.url = url

    def get_cookies(self):
        page = self.cookie_pages[min(self.index, len(self.cookie_pages) - 1)]
        self.index += 1
        return page

    def quit(self):
        self.quit_called = True


def test_login_with_browser_success(monkeypatch):
    driver = FakeDriver(
        [
            [],
            [
                {"name": "SESSDATA", "value": "sess"},
                {"name": "bili_jct", "value": "jct"},
                {"name": "buvid3", "value": "buv"},
            ],
        ]
    )
    ticks = iter([0, 1, 2, 3])
    values = dl.login_with_browser(
        timeout=10,
        poll_interval=1,
        driver_factory=lambda: driver,
        clock=lambda: next(ticks),
        sleep=lambda seconds: None,
        log_func=lambda message: None,
    )
    assert values == {"sessdata": "sess", "bili_jct": "jct", "buvid3": "buv"}
    assert driver.quit_called


def test_login_with_browser_timeout():
    driver = FakeDriver([[]])
    ticks = iter([0, 1, 2, 3, 4])
    with pytest.raises(TimeoutError):
        dl.login_with_browser(
            timeout=2,
            poll_interval=1,
            driver_factory=lambda: driver,
            clock=lambda: next(ticks),
            sleep=lambda seconds: None,
            log_func=lambda message: None,
        )
    assert driver.quit_called


def test_login_with_browser_driver_error():
    def factory():
        raise FileNotFoundError("chrome not found")

    with pytest.raises(RuntimeError, match="Chrome"):
        dl.login_with_browser(driver_factory=factory, log_func=lambda message: None)


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status
        self.text = str(payload)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


def test_fetch_season_archives_parses_payload():
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(
            {"code": 0, "data": {"archives": [{"bvid": "BV1", "title": "一"}]}}
        )

    result = dl.fetch_season_archives(
        1, 2, 1, page_size=20, cookies={"SESSDATA": "s"}, get=fake_get, log_func=lambda m: None
    )
    assert result == [{"bvid": "BV1", "title": "一"}]
    assert calls[0][1]["params"]["page_num"] == "1"
    assert calls[0][1]["cookies"] == {"SESSDATA": "s"}


def test_fetch_season_archives_rejects_api_error():
    fake_get = lambda url, **kwargs: FakeResponse({"code": -400, "message": "无权限"})
    with pytest.raises(RuntimeError, match="无权限"):
        dl.fetch_season_archives(1, 2, 1, get=fake_get, log_func=lambda m: None)


def test_fetch_collection_archives_paginates(monkeypatch):
    class FakeUser:
        def __init__(self, uid, credential):
            self.uid = uid
            self.credential = credential

        async def get_channel_list(self):
            return {
                "items_lists": {
                    "seasons_list": [
                        {
                            "meta": {"season_id": 123, "name": "测试合集", "total": 3},
                            "archives": [{"bvid": "BV1", "title": "一"}],
                        }
                    ]
                }
            }

    monkeypatch.setitem(
        sys.modules, "bilibili_api", types.SimpleNamespace(user=types.SimpleNamespace(User=FakeUser))
    )

    def fake_get(url, **kwargs):
        page = int(kwargs["params"]["page_num"])
        archives = {
            1: [{"bvid": "BV1", "title": "一"}, {"bvid": "BV2", "title": "二"}],
            2: [{"bvid": "BV3", "title": "三"}],
        }.get(page, [])
        return FakeResponse({"code": 0, "data": {"archives": archives}})

    credential = SimpleNamespace(sessdata="s", bili_jct="j", buvid3="b")
    videos = asyncio.run(
        dl.fetch_collection_archives(
            credential, 1, 123, page_size=2, get=fake_get, log_func=lambda message: None
        )
    )
    assert [video["bvid"] for video in videos] == ["BV1", "BV2", "BV3"]


def test_fetch_collection_archives_missing_season(monkeypatch):
    class FakeUser:
        def __init__(self, uid, credential):
            pass

        async def get_channel_list(self):
            return {"items_lists": {"seasons_list": [{"meta": {"season_id": 999}, "archives": []}]}}

    monkeypatch.setitem(
        sys.modules, "bilibili_api", types.SimpleNamespace(user=types.SimpleNamespace(User=FakeUser))
    )
    with pytest.raises(RuntimeError, match="未找到合集"):
        asyncio.run(
            dl.fetch_collection_archives(
                None, 1, 123, get=lambda *args, **kwargs: None, log_func=lambda message: None
            )
        )


class FakeStream:
    def __init__(self, lines=(), data=b"", on_readline=None):
        self.lines = list(lines)
        self.data = data
        self.on_readline = on_readline

    async def readline(self):
        if self.on_readline is not None:
            self.on_readline()
        if self.lines:
            return self.lines.pop(0)
        return b""

    async def read(self):
        await asyncio.sleep(0)
        return self.data


class FakeProcess:
    def __init__(self, lines=(), returncode=0, stderr=b"", on_readline=None):
        self.stdout = FakeStream(lines, on_readline=on_readline)
        self.stderr = FakeStream(data=stderr)
        self.returncode = None
        self.final_returncode = returncode
        self.terminated = False

    async def wait(self):
        if self.returncode is None:
            self.returncode = self.final_returncode
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.terminated = True
        self.returncode = -9


class FakeVideo:
    instances = []

    def __init__(self, bvid, credential=None):
        self.bvid = bvid
        self.credential = credential
        FakeVideo.instances.append(self)

    async def get_download_url(self, qn):
        return {
            "dash": {
                "duration": 10.0,
                "video": [{"id": 80, "bandwidth": 100, "baseUrl": "http://example.test/video"}],
                "audio": [{"bandwidth": 100, "baseUrl": "http://example.test/audio"}],
            }
        }


def install_fake_bilibili(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "bilibili_api",
        types.SimpleNamespace(video=types.SimpleNamespace(Video=FakeVideo)),
    )


def install_fake_process(monkeypatch, *, returncode=0, stderr=b"", lines=(), on_readline=None):
    calls = []

    async def fake_exec(*args, **kwargs):
        calls.append(args)
        part = Path(args[-1])
        if returncode == 0:
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"fake-mp4-data")
        proc = FakeProcess(lines=lines or [b"out_time_ms=5000000\n"], returncode=returncode, stderr=stderr)
        if on_readline is not None:
            proc.stdout.on_readline = on_readline
        proc.part = part
        return proc

    monkeypatch.setattr(dl.asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_download_video_success_atomic_rename_and_skip(tmp_path, monkeypatch):
    install_fake_bilibili(monkeypatch)
    calls = install_fake_process(monkeypatch)
    output = tmp_path / "downloads"
    logs = []

    path = asyncio.run(
        dl.download_video(
            {"bvid": "BV1", "title": "测试/视频:1"},
            output_dir=output,
            ffmpeg="ffmpeg",
            probe=lambda item: 10.0,
            log_func=logs.append,
        )
    )
    assert path.name == "测试视频1_BV1.mp4"
    assert path.is_file()
    assert not [item for item in output.iterdir() if ".part" in item.name]
    assert len(calls) == 1
    assert any("下载完成" in line for line in logs)

    second = asyncio.run(
        dl.download_video(
            {"bvid": "BV1", "title": "测试/视频:1"},
            output_dir=output,
            ffmpeg="ffmpeg",
            probe=lambda item: 10.0,
            log_func=logs.append,
        )
    )
    assert second == path
    assert len(calls) == 1


def test_download_video_same_title_different_bvid_does_not_overwrite(tmp_path, monkeypatch):
    install_fake_bilibili(monkeypatch)
    install_fake_process(monkeypatch)
    output = tmp_path / "downloads"

    first = asyncio.run(
        dl.download_video(
            {"bvid": "BV1", "title": "同名标题"},
            output_dir=output,
            ffmpeg="ffmpeg",
            probe=lambda item: 10.0,
            log_func=lambda message: None,
        )
    )
    second = asyncio.run(
        dl.download_video(
            {"bvid": "BV2", "title": "同名标题"},
            output_dir=output,
            ffmpeg="ffmpeg",
            probe=lambda item: 10.0,
            log_func=lambda message: None,
        )
    )
    assert first != second
    assert first.is_file() and second.is_file()
    assert first.name.endswith("_BV1.mp4")
    assert second.name.endswith("_BV2.mp4")


def test_download_video_nonzero_exit_cleans_part(tmp_path, monkeypatch):
    install_fake_bilibili(monkeypatch)
    install_fake_process(monkeypatch, returncode=1, stderr=b"ffmpeg failed")
    output = tmp_path / "downloads"

    with pytest.raises(RuntimeError, match="退出码 1"):
        asyncio.run(
            dl.download_video(
                {"bvid": "BV1", "title": "失败"},
                output_dir=output,
                ffmpeg="ffmpeg",
                probe=lambda item: 10.0,
                log_func=lambda message: None,
            )
        )
    assert not output.exists() or not list(output.iterdir())


def test_download_video_probe_failure_cleans_part(tmp_path, monkeypatch):
    install_fake_bilibili(monkeypatch)
    install_fake_process(monkeypatch)
    output = tmp_path / "downloads"

    with pytest.raises(RuntimeError, match="时长校验"):
        asyncio.run(
            dl.download_video(
                {"bvid": "BV1", "title": "损坏"},
                output_dir=output,
                ffmpeg="ffmpeg",
                probe=lambda item: None,
                log_func=lambda message: None,
            )
        )
    assert not list(output.iterdir())


def test_download_video_cancel_terminates_process(tmp_path, monkeypatch):
    import threading

    from video_text_master.core import CancelledError

    install_fake_bilibili(monkeypatch)
    cancel = threading.Event()
    install_fake_process(monkeypatch, on_readline=cancel.set)
    output = tmp_path / "downloads"
    processes = []

    original_exec = dl.asyncio.create_subprocess_exec

    async def capture_exec(*args, **kwargs):
        proc = await original_exec(*args, **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(dl.asyncio, "create_subprocess_exec", capture_exec)
    with pytest.raises(CancelledError):
        asyncio.run(
            dl.download_video(
                {"bvid": "BV1", "title": "取消"},
                output_dir=output,
                ffmpeg="ffmpeg",
                probe=lambda item: 10.0,
                log_func=lambda message: None,
                cancel_event=cancel,
            )
        )
    assert processes and processes[0].terminated
    assert not list(output.glob("*.part*"))


def test_download_all_continues_and_counts_failures(tmp_path, monkeypatch):
    async def fake_download(video_info, **kwargs):
        if video_info["bvid"] == "bad":
            raise RuntimeError("boom")
        return tmp_path / "ok.mp4"

    monkeypatch.setattr(dl, "download_video", fake_download)
    succeeded, failures = asyncio.run(
        dl.download_all(
            [{"bvid": "bad", "title": "坏"}, {"bvid": "good", "title": "好"}],
            output_dir=tmp_path,
            log_func=lambda message: None,
        )
    )
    assert succeeded == 1
    assert len(failures) == 1
    assert failures[0][0] == "bad"