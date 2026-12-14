import importlib.metadata as metadata
import importlib.util
import os
from pathlib import Path

from video_text_master import __version__

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_build_module():
    spec = importlib.util.spec_from_file_location("build_exe_module", REPO_ROOT / "build_exe.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_metadata_args_skips_missing_distributions():
    build = load_build_module()

    def fake_distribution(name):
        if name == "torch":
            return object()
        raise metadata.PackageNotFoundError(name)

    args = build.metadata_args(("torch", "whisper", "ffmpeg", "tokenizers"), fake_distribution)
    assert args == ["--copy-metadata=torch"]


def test_metadata_names_use_real_distribution_names():
    build = load_build_module()
    assert "openai-whisper" in build.METADATA_NAMES
    assert "whisper" not in build.METADATA_NAMES
    assert "ffmpeg" not in build.METADATA_NAMES
    assert "tokenizers" not in build.METADATA_NAMES


def test_build_params_bundles_ffmpeg_with_absolute_path(tmp_path, monkeypatch):
    build = load_build_module()
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffprobe = tmp_path / "ffprobe.exe"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    monkeypatch.setattr(build, "ROOT", tmp_path)

    params = build.build_params(ffmpeg, ffprobe)
    assert f"--add-data={ffmpeg}{os.pathsep}." in params
    assert f"--add-data={ffprobe}{os.pathsep}." in params
    assert str(tmp_path / "media-process.py") in params
    assert "--noconsole" in params
    assert sum(param.startswith("--add-data=") for param in params) == 2


def test_find_tool(tmp_path, monkeypatch):
    build = load_build_module()
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build.shutil, "which", lambda name: None)
    assert build.find_tool(("ffmpeg.exe", "ffmpeg")) is None
    (tmp_path / "ffmpeg.exe").write_bytes(b"")
    assert build.find_tool(("ffmpeg.exe", "ffmpeg")) == (tmp_path / "ffmpeg.exe").resolve()


def test_main_missing_ffmpeg(tmp_path, monkeypatch, capsys):
    build = load_build_module()
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build.shutil, "which", lambda name: None)
    assert build.main([]) == 1
    output = capsys.readouterr().out
    assert "未找到 ffmpeg.exe" in output


def test_version_is_exposed():
    assert __version__.count(".") == 2