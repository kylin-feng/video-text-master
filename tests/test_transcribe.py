import pytest

from video_text_master import transcribe


class FakeModel:
    def __init__(self, result, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def transcribe(self, path, **kwargs):
        self.calls.append((path, kwargs))
        if self.error:
            raise self.error
        return self.result


@pytest.fixture(autouse=True)
def _clear_cache():
    transcribe.clear_model_cache()
    yield
    transcribe.clear_model_cache()


def test_transcribe_success_cpu(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    target = tmp_path / "nested" / "out.txt"
    model = FakeModel({"text": " 你好世界 "})
    logs = []

    ok = transcribe.transcribe_media(
        media,
        target,
        model=model,
        device="auto",
        cuda_available_func=lambda: False,
        log_func=logs.append,
    )
    assert ok
    assert target.read_text(encoding="utf-8") == "你好世界"
    assert model.calls[0][1]["fp16"] is False
    assert any("device" in line.lower() or "设备" in line for line in logs)


def test_transcribe_cuda_uses_fp16_and_loader(tmp_path):
    model = FakeModel({"text": "GPU"})
    calls = []

    def loader(name, device):
        calls.append((name, device))
        return model

    ok = transcribe.transcribe_media(
        tmp_path / "missing.wav",
        tmp_path / "out.txt",
        model_name="small",
        loader=loader,
        device="auto",
        cuda_available_func=lambda: True,
        log_func=lambda message: None,
    )
    assert not ok  # 文件不存在，先于加载返回 False
    assert calls == []


def test_transcribe_cuda_path_with_existing_file(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    target = tmp_path / "out.txt"
    model = FakeModel({"text": "GPU"})
    calls = []

    def loader(name, device):
        calls.append((name, device))
        return model

    ok = transcribe.transcribe_media(
        media,
        target,
        model_name="small",
        loader=loader,
        device="auto",
        cuda_available_func=lambda: True,
        log_func=lambda message: None,
    )
    assert ok
    assert calls == [("small", "cuda")]
    assert model.calls[0][1]["fp16"] is True


def test_transcribe_cuda_requested_falls_back_to_cpu(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    model = FakeModel({"text": "CPU"})
    calls = []

    def loader(name, device):
        calls.append((name, device))
        return model

    assert transcribe.transcribe_media(
        media,
        tmp_path / "out.txt",
        loader=loader,
        device="cuda",
        cuda_available_func=lambda: False,
        log_func=lambda message: None,
    )
    assert calls == [("medium", "cpu")]
    assert model.calls[0][1]["fp16"] is False


def test_transcribe_missing_file(tmp_path):
    assert not transcribe.transcribe_media(tmp_path / "none.wav", tmp_path / "out.txt")
    assert not (tmp_path / "out.txt").exists()


def test_transcribe_empty_text_does_not_write(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    target = tmp_path / "out.txt"
    target.write_text("旧内容", encoding="utf-8")
    model = FakeModel({"text": "   "})
    logs = []

    assert not transcribe.transcribe_media(
        media, target, model=model, log_func=logs.append
    )
    assert target.read_text(encoding="utf-8") == "旧内容"
    assert any("没有" in line for line in logs)


def test_transcribe_loader_error(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    logs = []

    def loader(name, device):
        raise RuntimeError("模型下载失败")

    assert not transcribe.transcribe_media(
        media, tmp_path / "out.txt", loader=loader, log_func=logs.append
    )
    assert any("模型下载失败" in line for line in logs)


def test_transcribe_model_error(tmp_path):
    media = tmp_path / "audio.wav"
    media.write_bytes(b"wav")
    model = FakeModel(None, error=RuntimeError("显存不足"))
    logs = []

    assert not transcribe.transcribe_media(
        media, tmp_path / "out.txt", model=model, log_func=logs.append
    )
    assert any("显存不足" in line for line in logs)
    assert not (tmp_path / "out.txt").exists()


def test_model_cache_loads_once(monkeypatch):
    calls = []

    def fake_loader(name, device):
        calls.append((name, device))
        return object()

    monkeypatch.setattr(transcribe, "_default_loader", fake_loader)
    first = transcribe.get_model("medium", "cpu")
    second = transcribe.get_model("medium", "cpu")
    third = transcribe.get_model("small", "cpu")
    assert first is second
    assert third is not first
    assert calls == [("medium", "cpu"), ("small", "cpu")]