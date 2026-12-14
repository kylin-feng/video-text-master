from pathlib import Path

import pytest

from video_text_master.core import PolishError
from video_text_master.pipeline import JobConfig, run_job, text_path_for


def test_text_path_for():
    source = Path("a/b/video.mp4")
    assert text_path_for(source) == Path("a/b/video_mp4.txt")
    out_path = text_path_for(source, "out")
    assert out_path.parent == Path("out")
    assert out_path.name.startswith("video_") and out_path.suffix == ".txt"
    assert text_path_for(Path("notes.txt"), "out") == Path("notes.txt")
    assert text_path_for(Path("notes.txt")) == Path("notes.txt")


def test_batch_transcribe_success(tmp_path):
    first = tmp_path / "one.mp4"
    second = tmp_path / "two.mp3"
    first.write_bytes(b"v")
    second.write_bytes(b"a")
    progress = []
    logs = []

    def fake_prepare(path, output_dir=None, **kwargs):
        return Path(path)

    def fake_transcribe(audio, text_path, **kwargs):
        Path(text_path).parent.mkdir(parents=True, exist_ok=True)
        Path(text_path).write_text(f"文字-{Path(audio).stem}", encoding="utf-8")
        return True

    stats = run_job(
        JobConfig(files=(first, second)),
        log_func=logs.append,
        progress_func=progress.append,
        prepare_audio_func=fake_prepare,
        transcribe_func=fake_transcribe,
    )
    assert stats.succeeded == 2
    assert stats.failed == 0
    assert (tmp_path / "one_mp4.txt").read_text(encoding="utf-8") == "文字-one"
    assert (tmp_path / "two_mp3.txt").read_text(encoding="utf-8") == "文字-two"
    assert progress[-1] == 100
    assert any("转写成功" in line for line in logs)


def test_batch_continues_after_failure(tmp_path):
    bad = tmp_path / "bad.mp4"
    good = tmp_path / "good.mp4"
    bad.write_bytes(b"v")
    good.write_bytes(b"v")
    calls = []

    def fake_prepare(path, output_dir=None, **kwargs):
        if Path(path).name == "bad.mp4":
            return None
        return Path(path)

    def fake_transcribe(audio, text_path, **kwargs):
        calls.append(Path(audio).name)
        Path(text_path).write_text("ok", encoding="utf-8")
        return True

    stats = run_job(
        JobConfig(files=(bad, good)),
        log_func=lambda message: None,
        prepare_audio_func=fake_prepare,
        transcribe_func=fake_transcribe,
    )
    assert stats.failed == 1
    assert stats.succeeded == 1
    assert calls == ["good.mp4"]


def test_transcribe_failure_is_counted(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")

    stats = run_job(
        JobConfig(files=(media,)),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=lambda audio, text, **kwargs: False,
    )
    assert stats.failed == 1
    assert stats.succeeded == 0


def test_output_dir_keeps_same_stem_files_apart(tmp_path):
    first = tmp_path / "a" / "01.mp4"
    second = tmp_path / "b" / "01.mp4"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"v")
    second.write_bytes(b"v")
    output_dir = tmp_path / "out"
    texts = []

    def fake_transcribe(audio, text_path, **kwargs):
        texts.append(Path(text_path))
        Path(text_path).parent.mkdir(parents=True, exist_ok=True)
        Path(text_path).write_text("ok", encoding="utf-8")
        return True

    stats = run_job(
        JobConfig(files=(first, second), output_dir=str(output_dir)),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=fake_transcribe,
    )
    assert stats.succeeded == 2
    assert len(texts) == 2
    assert texts[0] != texts[1]
    assert texts[0].parent == output_dir
    assert all(path.exists() for path in texts)


def test_same_stem_multiple_extensions_do_not_overwrite(tmp_path):
    files = [tmp_path / "lecture.mp4", tmp_path / "lecture.mkv", tmp_path / "lecture.mp3"]
    for path in files:
        path.write_bytes(b"media")
    texts = []

    def fake_transcribe(audio, text_path, **kwargs):
        texts.append(Path(text_path))
        Path(text_path).write_text(str(text_path.name), encoding="utf-8")
        return True

    stats = run_job(
        JobConfig(files=tuple(files)),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=fake_transcribe,
    )
    assert stats.succeeded == 3
    assert len({str(path) for path in texts}) == 3
    assert all(path.exists() for path in texts)
    assert all(path.name.startswith("lecture_") for path in texts)


def test_run_job_avoids_input_output_conflict(tmp_path):
    video = tmp_path / "lecture.mp4"
    user_audio = tmp_path / "lecture_mp4.asr.wav"
    video.write_bytes(b"v")
    user_audio.write_bytes(b"user-audio")
    calls = []

    def fake_prepare(path, output_dir=None, audio_path=None, **kwargs):
        calls.append((Path(path), Path(audio_path) if audio_path is not None else None))
        return Path(path)

    def fake_transcribe(audio, text_path, **kwargs):
        Path(text_path).write_text("ok", encoding="utf-8")
        return True

    stats = run_job(
        JobConfig(files=(video, user_audio)),
        log_func=lambda message: None,
        prepare_audio_func=fake_prepare,
        transcribe_func=fake_transcribe,
    )
    assert stats.succeeded == 2
    video_audio = next(audio for source, audio in calls if source == video)
    assert video_audio is not None
    assert video_audio != user_audio
    assert user_audio.read_bytes() == b"user-audio"


def test_polish_enabled_after_transcribe(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")
    polish_calls = []

    def fake_transcribe(audio, text_path, **kwargs):
        Path(text_path).write_text("原文", encoding="utf-8")
        return True

    def fake_polish(source, target, **kwargs):
        polish_calls.append((Path(source), Path(target), kwargs["api_key"]))
        Path(target).write_text("润色", encoding="utf-8")
        return "润色"

    stats = run_job(
        JobConfig(
            files=(media,),
            enable_polish=True,
            api_key="sk-valid",
        ),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=fake_transcribe,
        polish_func=fake_polish,
    )
    assert stats.succeeded == 1
    assert stats.polished == 1
    assert polish_calls[0][2] == "sk-valid"
    assert polish_calls[0][1].name == "a_mp4_polished.txt"


def test_polish_failure_keeps_original(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")

    def fake_transcribe(audio, text_path, **kwargs):
        Path(text_path).write_text("原文", encoding="utf-8")
        return True

    def failing_polish(source, target, **kwargs):
        raise PolishError("接口 500")

    stats = run_job(
        JobConfig(files=(media,), enable_polish=True, api_key="sk-valid"),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=fake_transcribe,
        polish_func=failing_polish,
    )
    assert stats.succeeded == 1
    assert stats.polished == 0
    assert stats.polish_failed == 1
    assert (tmp_path / "a_mp4.txt").read_text(encoding="utf-8") == "原文"


def test_polish_without_valid_key_is_skipped(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")
    called = []

    stats = run_job(
        JobConfig(files=(media,), enable_polish=True, api_key="sk-xxxx"),
        log_func=lambda message: None,
        prepare_audio_func=lambda path, output_dir=None, **kwargs: Path(path),
        transcribe_func=lambda audio, text, **kwargs: (
            Path(text).write_text("原文", encoding="utf-8") or True
        ),
        polish_func=lambda *args, **kwargs: called.append(True),
    )
    assert stats.succeeded == 1
    assert stats.polish_failed == 1
    assert called == []


def test_polish_mode_uses_existing_txt(tmp_path):
    source = tmp_path / "a.mp4"
    source.write_bytes(b"v")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    txt = text_path_for(source, output_dir)
    txt.write_text("原文", encoding="utf-8")
    calls = []

    def fake_polish(text_path, target, **kwargs):
        calls.append((Path(text_path), Path(target)))
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_text("已润色", encoding="utf-8")
        return "已润色"

    stats = run_job(
        JobConfig(files=(source,), mode="polish", api_key="sk-valid", output_dir=str(output_dir)),
        log_func=lambda message: None,
        polish_func=fake_polish,
    )
    assert stats.polished == 1
    assert stats.succeeded == 1
    assert calls[0][0] == txt
    assert calls[0][1].parent == output_dir
    assert calls[0][1].name.endswith("_polished.txt")
    assert "成功 1 个" in stats.summary()


def test_polish_mode_missing_txt_counts_failure(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")
    stats = run_job(
        JobConfig(files=(media,), mode="polish", api_key="sk-valid"),
        log_func=lambda message: None,
        polish_func=lambda *args, **kwargs: pytest.fail("不应调用润色"),
    )
    assert stats.failed == 1
    assert stats.polished == 0


def test_cancel_before_start(tmp_path):
    media = tmp_path / "a.mp4"
    media.write_bytes(b"v")
    cancel = __import__("threading").Event()
    cancel.set()
    prepare_calls = []
    stats = run_job(
        JobConfig(files=(media,)),
        log_func=lambda message: None,
        cancel_event=cancel,
        prepare_audio_func=lambda *args, **kwargs: prepare_calls.append(True),
        transcribe_func=lambda *args, **kwargs: True,
    )
    assert stats.cancelled is True
    assert prepare_calls == []


def test_unsupported_file(tmp_path):
    text = tmp_path / "note.txt"
    text.write_text("x", encoding="utf-8")
    stats = run_job(JobConfig(files=(text,)), log_func=lambda message: None)
    assert stats.failed == 1


def test_empty_job(tmp_path):
    stats = run_job(JobConfig(files=()), log_func=lambda message: None)
    assert stats.total == 0
    assert stats.succeeded == 0
    assert "成功 0 个" in stats.summary()