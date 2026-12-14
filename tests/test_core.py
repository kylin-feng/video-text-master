from pathlib import Path
import os

import pytest

from video_text_master import core


def test_media_kind_and_supported():
    assert core.media_kind("a.MP4") == "video"
    assert core.media_kind("a.mp3") == "audio"
    assert core.media_kind("a.txt") is None
    assert core.is_supported_media("a.flac")
    assert not core.is_supported_media("a.pdf")


def test_file_dialog_types_include_audio_and_text():
    patterns = " ".join(pattern for _, pattern in core.file_dialog_types())
    for token in ("*.mp3", "*.wav", "*.m4a", "*.flac", "*.txt", "*.mp4"):
        assert token in patterns


def test_collect_media_files_filters_and_sorts(tmp_path):
    (tmp_path / "b.mp3").write_bytes(b"x")
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.wav").write_bytes(b"x")

    top = core.collect_media_files(tmp_path)
    assert [Path(item).name for item in top] == ["a.mp4", "b.mp3"]

    recursive = core.collect_media_files(tmp_path, recursive=True)
    assert [Path(item).name for item in recursive] == ["a.mp4", "b.mp3", "c.wav"]
    assert core.collect_media_files(tmp_path / "missing") == []


def test_output_paths_same_dir_and_output_dir(tmp_path):
    audio, text = core.output_paths(tmp_path / "demo.mkv")
    assert audio == tmp_path / "demo_mkv.asr.wav"
    assert text == tmp_path / "demo_mkv.txt"

    out = tmp_path / "out"
    audio2, text2 = core.output_paths(tmp_path / "demo.mkv", out)
    assert audio2.parent == out
    assert text2.parent == out
    assert audio2.name.startswith("demo_") and audio2.name.endswith(".asr.wav")
    assert text2.name.startswith("demo_") and text2.suffix == ".txt"

    other = tmp_path / "other" / "demo.mkv"
    audio3, text3 = core.output_paths(other, out)
    assert audio3 != audio2
    assert text3 != text2


def test_output_paths_same_stem_in_different_dirs(tmp_path):
    first = tmp_path / "a" / "01.mp4"
    second = tmp_path / "b" / "01.mp4"
    out = tmp_path / "out"
    first_paths = core.output_paths(first, out)
    second_paths = core.output_paths(second, out)
    assert first_paths[0] != second_paths[0]
    assert first_paths[1] != second_paths[1]
    assert first_paths[1].name.startswith("01_")
    assert second_paths[1].name.startswith("01_")


def test_output_paths_same_stem_multiple_extensions(tmp_path):
    paths = [
        core.output_paths(tmp_path / "lecture.mp4"),
        core.output_paths(tmp_path / "lecture.mkv"),
        core.output_paths(tmp_path / "lecture.mp3"),
    ]
    audio_paths = {item[0] for item in paths}
    text_paths = {item[1] for item in paths}
    assert len(audio_paths) == 3
    assert len(text_paths) == 3
    assert all(path.name != "lecture.wav" for path in audio_paths)
    assert all(path.name != "lecture.txt" for path in text_paths)
    assert all(path.name.endswith(".asr.wav") for path in audio_paths)


def test_plan_output_paths_avoids_input_conflict(tmp_path):
    video = tmp_path / "lecture.mp4"
    user_audio = tmp_path / "lecture_mp4.asr.wav"
    video.write_bytes(b"v")
    user_audio.write_bytes(b"user audio")

    plan = core.plan_output_paths([video, user_audio])
    video_audio = plan[0][1]
    video_text = plan[0][2]
    assert video_audio != user_audio
    assert video_audio.name.endswith(".asr.wav")
    assert video_text.name.endswith(".txt")
    assert len({item[1] for item in plan}) == 2
    assert len({item[2] for item in plan}) == 2


def test_durations_match():
    assert core.durations_match(10.0, 10.5)
    assert core.durations_match(10.0, 8.0)
    assert core.durations_match(None, 10.0)
    assert core.durations_match(10.0, None)
    assert not core.durations_match(10.0, 20.0)
    assert not core.durations_match(10.0, 0)


@pytest.mark.parametrize(
    "requested,available,expected",
    [
        ("auto", True, "cuda"),
        ("auto", False, "cpu"),
        ("cpu", True, "cpu"),
        ("cuda", True, "cuda"),
        ("cuda", False, "cpu"),
    ],
)
def test_select_device(requested, available, expected):
    assert core.select_device(requested, available) == expected
    assert core.fp16_for_device(expected) is (expected == "cuda")


def test_render_prompt_supports_json_braces():
    template = '以 JSON 返回：{"format": "json", "text": "{text}"}'
    rendered = core.render_prompt(template, "你好")
    assert '"text": "你好"' in rendered
    assert core.render_prompt("润色下面内容", "你好").endswith("你好")


def test_invalid_api_key_placeholders():
    assert not core.is_valid_api_key("")
    assert not core.is_valid_api_key("  ")
    assert not core.is_valid_api_key("sk-xxxxxxxxxxxxxxxx")
    assert core.is_valid_api_key("sk-real-looking-key")


def test_chunk_text_respects_limit_and_keeps_content():
    text = "。".join(f"第{i}句话内容比较长" for i in range(120)) + "。"
    chunks = core.chunk_text(text, max_chars=80)
    assert chunks
    assert all(len(chunk) <= 80 for chunk in chunks)
    normalize = lambda value: "".join(value.split())
    assert normalize("".join(chunks)) == normalize(text)
    assert core.chunk_text("   ") == []
    assert core.chunk_text("短文本") == ["短文本"]


def test_chunk_text_splits_without_newlines():
    text = "字" * 250
    chunks = core.chunk_text(text, max_chars=100)
    assert [len(chunk) for chunk in chunks] == [100, 100, 50]


@pytest.mark.parametrize("text", ["。" * 2500, "！？；" * 900, "。。abc" * 700])
def test_chunk_text_punctuation_only_or_leading(text):
    chunks = core.chunk_text(text, max_chars=100)
    assert chunks
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert "".join(chunks).replace("\n", "") == text


def test_atomic_write_text_creates_parent_and_overwrites(tmp_path):
    target = tmp_path / "nested" / "out.txt"
    core.atomic_write_text(target, "第一版")
    assert target.read_text(encoding="utf-8") == "第一版"
    core.atomic_write_text(target, "第二版")
    assert target.read_text(encoding="utf-8") == "第二版"
    assert not [path for path in target.parent.iterdir() if path.name.endswith(".tmp")]


def test_atomic_write_text_cleans_temp_on_replace_failure(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"

    def failing_replace(source, destination):
        raise OSError("模拟磁盘错误")

    monkeypatch.setattr(core.os, "replace", failing_replace)
    with pytest.raises(OSError, match="模拟磁盘错误"):
        core.atomic_write_text(target, "内容")
    assert not target.exists()
    assert not [path for path in tmp_path.iterdir() if path.name.endswith(".tmp")]


def test_part_path_keeps_extension():
    assert core.part_path_for("a/b.mp4") == Path("a/b.part.mp4")
    assert core.part_path_for(Path("a/b.wav")) == Path("a/b.part.wav")


def test_unique_path_and_polish_output_path(tmp_path):
    target = tmp_path / "a.txt"
    assert core.unique_path(target) == target
    target.write_text("x", encoding="utf-8")
    assert core.unique_path(target) == tmp_path / "a_1.txt"

    source_a = tmp_path / "one" / "video.txt"
    source_b = tmp_path / "two" / "video.txt"
    source_a.parent.mkdir()
    source_b.parent.mkdir()
    same_dir = core.polish_output_path(source_a)
    assert same_dir == source_a.parent / "video_polished.txt"

    out = tmp_path / "out"
    name_a = core.polish_output_path(source_a, out)
    name_b = core.polish_output_path(source_b, out)
    assert name_a != name_b
    assert name_a.parent == out
    assert core.polish_output_path(source_a, out) == name_a

    hashed_text = core.output_paths(tmp_path / "lecture.mp4", out)[1]
    polished = core.polish_output_path(hashed_text, out)
    assert polished.name.startswith(f"{hashed_text.stem}_")
    assert polished.name.endswith("_polished.txt")


def test_parse_progress_and_duration():
    assert core.parse_progress_seconds("out_time_ms=1500000") == 1.5
    assert core.parse_progress_seconds("out_time_us=2500000") == 2.5
    assert core.parse_progress_seconds("out_time=00:01:02.500") == 62.5
    assert core.parse_progress_seconds("out_time=N/A") is None
    assert core.parse_progress_seconds("frame=1") is None
    assert core.parse_duration_seconds("12.5\n") == 12.5
    assert core.parse_duration_seconds("0\n") == 0.0
    assert core.parse_duration_seconds("N/A\n") is None
    assert core.progress_percent(5, 10) == 50
    assert core.progress_percent(20, 10) == 100
    assert core.progress_percent(1, 0) == 0


def test_sanitize_filename():
    assert core.sanitize_filename("a/b\\c:d*e?f") == "abcdef"
    assert core.sanitize_filename("  ...  ") == "untitled"
    assert core.sanitize_filename("CON") == "_CON"
    assert len(core.sanitize_filename("字" * 200, max_length=20)) == 20
    assert core.sanitize_filename("访谈 第1期 (上)") == "访谈 第1期 (上)"


def test_resolve_ffmpeg_prefers_base_dir(tmp_path):
    fake = tmp_path / "ffmpeg.exe"
    fake.write_bytes(b"")
    assert core.resolve_ffmpeg_executable([tmp_path], which=lambda name: None) == str(fake)

    missing_dir = tmp_path / "empty"
    missing_dir.mkdir()
    assert (
        core.resolve_ffmpeg_executable([missing_dir], which=lambda name: "/usr/bin/ffmpeg")
        == "/usr/bin/ffmpeg"
    )
    assert core.resolve_ffmpeg_executable([missing_dir], which=lambda name: None) is None


def test_require_ffmpeg_raises_helpful_error(monkeypatch):
    monkeypatch.setattr(core, "resolve_ffmpeg_executable", lambda *args, **kwargs: None)
    with pytest.raises(core.FFmpegNotFoundError, match="未找到 ffmpeg"):
        core.require_ffmpeg()


def test_ensure_ffmpeg_on_path(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg.exe"
    fake.write_bytes(b"")
    monkeypatch.setenv("PATH", "")
    assert core.ensure_ffmpeg_on_path(str(fake)) == str(fake.resolve())
    core.ensure_ffmpeg_on_path(str(fake))
    entries = [entry for entry in os.environ["PATH"].split(os.pathsep) if entry]
    assert entries.count(str(tmp_path.resolve())) == 1


def test_build_command_args(tmp_path):
    extract = core.build_extract_audio_args("ffmpeg", "in.mp4", "out.wav")
    assert extract[0] == "ffmpeg"
    assert "-vn" in extract
    assert extract[extract.index("-ac") + 1] == "1"
    assert extract[extract.index("-ar") + 1] == "16000"
    assert extract[-1] == "out.wav"

    probe = core.build_probe_duration_args("ffprobe", tmp_path / "a.wav")
    assert probe[0] == "ffprobe"
    assert "format=duration" in probe