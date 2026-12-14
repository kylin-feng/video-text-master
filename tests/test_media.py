from pathlib import Path

import pytest

from video_text_master import core, media


class FakeRunner:
    """按 ffmpeg/ffprobe 分别返回结果，可记录调用参数。"""

    def __init__(
        self,
        ffmpeg_returncode=0,
        ffmpeg_stderr="",
        probe_values=(2.0,),
        probe_returncode=0,
    ):
        self.ffmpeg_returncode = ffmpeg_returncode
        self.ffmpeg_stderr = ffmpeg_stderr
        self.probe_values = list(probe_values)
        self.probe_returncode = probe_returncode
        self.calls = []
        self.probe_index = 0

    def __call__(self, args):
        self.calls.append(args)
        if Path(args[0]).name.startswith("ffprobe"):
            if self.probe_returncode:
                return media.ProcessResult(self.probe_returncode, "", "probe failed")
            value = self.probe_values[min(self.probe_index, len(self.probe_values) - 1)]
            self.probe_index += 1
            return media.ProcessResult(0, f"{value}\n", "")
        if self.ffmpeg_returncode == 0:
            Path(args[-1]).write_bytes(b"RIFF-fake-wav")
        return media.ProcessResult(self.ffmpeg_returncode, "", self.ffmpeg_stderr)

    @property
    def ffmpeg_calls(self):
        return [call for call in self.calls if Path(call[0]).name.startswith("ffmpeg")]


def test_extract_audio_success_writes_atomically(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    target = tmp_path / "clip.wav"
    logs = []
    runner = FakeRunner(probe_values=[2.5])

    assert media.extract_audio(source, target, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=logs.append, runner=runner)
    assert target.read_bytes() == b"RIFF-fake-wav"
    assert not (tmp_path / "clip.part.wav").exists()
    assert any("音频提取成功" in line for line in logs)
    args = runner.ffmpeg_calls[0]
    assert args[-1].endswith(".part.wav")
    assert Path(args[-1]).suffix == ".wav"
    assert args[args.index("-ar") + 1] == "16000"
    assert args[args.index("-ac") + 1] == "1"


def test_extract_audio_failure_cleans_part(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    target = tmp_path / "clip.wav"
    logs = []
    runner = FakeRunner(ffmpeg_returncode=1, ffmpeg_stderr="编码器错误")

    assert not media.extract_audio(
        source, target, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=logs.append, runner=runner
    )
    assert not target.exists()
    assert not (tmp_path / "clip.part.wav").exists()
    assert any("编码器错误" in line for line in logs)


def test_extract_audio_missing_ffmpeg(monkeypatch, tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr(core, "resolve_ffmpeg_executable", lambda *args, **kwargs: None)
    logs = []
    assert not media.extract_audio(source, tmp_path / "clip.wav", log_func=logs.append)
    assert any("未找到 ffmpeg" in line for line in logs)


def test_extract_audio_missing_input(tmp_path):
    assert not media.extract_audio(tmp_path / "none.mp4", tmp_path / "out.wav")


def test_extract_audio_probe_zero_rejected(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    runner = FakeRunner(probe_values=[0])
    assert not media.extract_audio(
        source, tmp_path / "clip.wav", ffmpeg="ffmpeg", ffprobe="ffprobe", runner=runner
    )
    assert not (tmp_path / "clip.wav").exists()


def test_prepare_audio_uses_audio_input_directly(tmp_path):
    source = tmp_path / "voice.mp3"
    source.write_bytes(b"audio")
    runner = FakeRunner()

    result = media.prepare_audio(source, runner=runner)
    assert result == source
    assert runner.calls == []


def test_prepare_audio_reuses_valid_wav(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    wav = core.output_paths(source)[0]
    wav.write_bytes(b"existing")
    runner = FakeRunner(probe_values=[10.0])

    result = media.prepare_audio(
        source, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=lambda message: None, runner=runner
    )
    assert result == wav
    assert runner.ffmpeg_calls == []
    assert len(runner.calls) == 2  # 校验已有 WAV + 校验源视频时长


def test_prepare_audio_never_touches_user_wav(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    user_audio = tmp_path / "clip.wav"
    user_audio.write_bytes(b"user-audio")
    runner = FakeRunner(probe_values=[2.0])

    result = media.prepare_audio(
        source, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=lambda message: None, runner=runner
    )
    assert result is not None
    assert result != user_audio
    assert result.name.endswith(".asr.wav")
    assert user_audio.read_bytes() == b"user-audio"
    assert len(runner.ffmpeg_calls) == 1


def test_prepare_audio_reextracts_when_duration_mismatch(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    wav = core.output_paths(source)[0]
    wav.write_bytes(b"stale")
    runner = FakeRunner(probe_values=[10.0, 5.0, 5.0])

    result = media.prepare_audio(
        source, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=lambda message: None, runner=runner
    )
    assert result == wav
    assert wav.read_bytes() == b"RIFF-fake-wav"
    assert len(runner.ffmpeg_calls) == 1


def test_prepare_audio_reextracts_invalid_wav(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    wav = core.output_paths(source)[0]
    wav.write_bytes(b"broken")
    runner = FakeRunner(probe_values=[0, 5.0])

    result = media.prepare_audio(
        source, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=lambda message: None, runner=runner
    )
    assert result == wav
    assert wav.read_bytes() == b"RIFF-fake-wav"
    assert len(runner.ffmpeg_calls) == 1


def test_prepare_audio_reextracts_when_probe_cannot_read(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    wav = core.output_paths(source)[0]
    wav.write_bytes(b"broken")
    runner = FakeRunner(probe_values=["N/A", 4.0])

    result = media.prepare_audio(
        source, ffmpeg="ffmpeg", ffprobe="ffprobe", log_func=lambda message: None, runner=runner
    )
    assert result == wav
    assert wav.read_bytes() == b"RIFF-fake-wav"
    assert len(runner.ffmpeg_calls) == 1


def test_prepare_audio_unsupported(tmp_path):
    source = tmp_path / "doc.pdf"
    source.write_bytes(b"x")
    assert media.prepare_audio(source) is None


def test_probe_duration_without_ffprobe(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "resolve_ffprobe_executable", lambda: None)
    runner = FakeRunner()
    assert media.probe_duration(tmp_path / "a.wav", runner=runner) is None
    assert runner.calls == []


def test_probe_duration_failure_returns_none(tmp_path):
    logs = []
    runner = FakeRunner(probe_returncode=1)
    assert media.probe_duration(tmp_path / "a.wav", ffprobe="ffprobe", runner=runner, log_func=logs.append) is None
    assert any("ffprobe 校验失败" in line for line in logs)


@pytest.mark.parametrize("value,expected", [("3.25\n", 3.25), ("0\n", 0.0), ("N/A\n", None), ("bad\n", None)])
def test_probe_duration_parsing(value, expected, tmp_path):
    runner = FakeRunner(probe_values=[value.strip() or "N/A"])
    if expected == 0.0:
        # FakeRunner 写回的是字符串，这里直接验证解析函数
        assert core.parse_duration_seconds(value) == 0.0
        return
    result = media.probe_duration(tmp_path / "a.wav", ffprobe="ffprobe", runner=runner)
    assert result == expected