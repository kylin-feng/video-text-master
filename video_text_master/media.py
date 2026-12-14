"""ffmpeg 音频抽取与时长探测。

所有外部命令都通过参数列表调用，不经过 shell；测试通过 ``runner`` 注入
伪造的进程结果，不需要安装 ffmpeg。
"""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Callable, NamedTuple

from .core import (
    FFmpegNotFoundError,
    build_extract_audio_args,
    build_probe_duration_args,
    durations_match,
    media_kind,
    output_paths,
    parse_duration_seconds,
    part_path_for,
    require_ffmpeg,
    resolve_ffprobe_executable,
)


class ProcessResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str]], ProcessResult]


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _run_ffmpeg(args: list[str], cancel_event: threading.Event | None = None) -> ProcessResult:
    """运行 ffmpeg 并支持取消；输出按 UTF-8 宽松解码。"""
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise FFmpegNotFoundError(f"无法启动 ffmpeg: {args[0]}") from exc

    while True:
        try:
            stdout, stderr = proc.communicate(timeout=0.5)
            return ProcessResult(proc.returncode, stdout or "", stderr or "")
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    stdout, stderr = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    stdout, stderr = proc.communicate()
                return ProcessResult(-1, stdout or "", (stderr or "") + "\n已取消")


def _log_tail(text: str, limit: int = 2000) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def probe_duration(
    path: str | os.PathLike[str],
    ffprobe: str | None = None,
    runner: Runner | None = None,
    log_func: Callable[[str], None] = print,
) -> float | None:
    """用 ffprobe 读取时长；ffprobe 缺失或失败时返回 None（调用方降级处理）。"""
    probe_path = ffprobe or resolve_ffprobe_executable()
    if not probe_path:
        return None
    args = build_probe_duration_args(probe_path, path)
    run = runner or _run_ffmpeg
    try:
        result = run(args)
    except Exception as exc:
        log_func(f"ffprobe 调用失败: {type(exc).__name__}: {exc}")
        return None
    if result.returncode != 0:
        log_func(f"ffprobe 校验失败（退出码 {result.returncode}）: {_log_tail(result.stderr, 500)}")
        return None
    return parse_duration_seconds(result.stdout)


def extract_audio(
    media_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    log_func: Callable[[str], None] = print,
    cancel_event: threading.Event | None = None,
    runner: Runner | None = None,
) -> bool:
    """把音轨抽取为 16kHz 单声道 WAV。

    先写 ``.part`` 临时文件，成功并通过 ffprobe 校验后再原子替换，失败会清理
    临时文件，避免半截文件在下次运行被当作已完成。
    """
    source = Path(media_path)
    target = Path(output_path)
    if not source.is_file():
        log_func(f"错误：输入文件不存在: {source}")
        return False

    try:
        ffmpeg_path = require_ffmpeg(ffmpeg)
    except FFmpegNotFoundError as exc:
        log_func(str(exc))
        return False

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log_func(f"创建输出目录失败: {type(exc).__name__}: {exc}")
        return False
    part = part_path_for(target)
    args = build_extract_audio_args(ffmpeg_path, source, part)
    log_func(f"执行命令: {subprocess.list2cmdline(args)}")

    run = runner or (lambda command: _run_ffmpeg(command, cancel_event))
    try:
        result = run(args)
    except FFmpegNotFoundError as exc:
        log_func(str(exc))
        return False
    except Exception as exc:
        log_func(f"音频提取失败: {type(exc).__name__}: {exc}")
        return False

    if cancel_event is not None and cancel_event.is_set():
        _unlink(part)
        log_func("音频提取已取消")
        return False
    if result.returncode != 0:
        _unlink(part)
        log_func(f"音频提取失败（ffmpeg 退出码 {result.returncode}）")
        log_func(f"FFmpeg 错误输出: {_log_tail(result.stderr)}")
        return False
    if not part.is_file() or part.stat().st_size == 0:
        _unlink(part)
        log_func("音频提取失败：ffmpeg 未生成有效文件")
        return False

    if ffprobe is None:
        ffprobe = resolve_ffprobe_executable()
    if ffprobe:
        duration = probe_duration(part, ffprobe=ffprobe, runner=runner, log_func=log_func)
        if duration is not None and duration <= 0:
            _unlink(part)
            log_func("音频提取失败：ffprobe 校验时长为 0")
            return False
        if duration is None:
            log_func("警告：ffprobe 无法读取时长，已按 ffmpeg 退出码接受输出。")

    try:
        os.replace(part, target)
    except OSError as exc:
        _unlink(part)
        log_func(f"保存音频失败: {type(exc).__name__}: {exc}")
        return False
    log_func(f"音频提取成功: {target}")
    return True


def prepare_audio(
    media_path: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
    audio_path: str | os.PathLike[str] | None = None,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    log_func: Callable[[str], None] = print,
    cancel_event: threading.Event | None = None,
    runner: Runner | None = None,
) -> Path | None:
    """返回可交给 Whisper 的音频路径。

    - 输入本身是音频：直接使用，不再转码。
    - 输入是视频：复用/生成应用专属的 ``*.asr.wav``（可用 ``audio_path``
      指定批次预检后的安全路径）。
    """
    media = Path(media_path)
    if not media.is_file():
        log_func(f"错误：文件不存在: {media}")
        return None
    kind = media_kind(media)
    if kind == "audio":
        log_func(f"输入为音频文件，直接转写: {media}")
        return media
    if kind != "video":
        log_func(f"不支持的文件类型: {media.suffix or '(无扩展名)'}")
        return None

    if audio_path is None:
        audio_path, _ = output_paths(media, output_dir)
    audio_path = Path(audio_path)
    if audio_path.is_file() and audio_path.stat().st_size > 0:
        probe_path = ffprobe or resolve_ffprobe_executable()
        if not probe_path:
            log_func(f"未找到 ffprobe，按文件大小复用已有音频: {audio_path}")
            return audio_path
        audio_duration = probe_duration(
            audio_path, ffprobe=probe_path, runner=runner, log_func=log_func
        )
        if audio_duration is not None and audio_duration > 0:
            source_duration = probe_duration(
                media, ffprobe=probe_path, runner=runner, log_func=log_func
            )
            if durations_match(source_duration, audio_duration):
                log_func(f"音频文件已存在，跳过提取: {audio_path}")
                return audio_path
            log_func(
                f"已有音频时长 {audio_duration:.2f}s 与源视频 {source_duration:.2f}s 不一致，重新提取"
            )
        else:
            log_func("已有音频校验失败，重新提取")
        _unlink(audio_path)

    if extract_audio(
        media,
        audio_path,
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        log_func=log_func,
        cancel_event=cancel_event,
        runner=runner,
    ):
        return audio_path
    return None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass