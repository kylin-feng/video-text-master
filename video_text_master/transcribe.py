"""Whisper 转写封装：延迟导入、CPU 回退、模型缓存。"""

from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Callable

from .core import (
    DEFAULT_MODEL,
    atomic_write_text,
    ensure_ffmpeg_on_path,
    fp16_for_device,
    select_device,
)

ModelLoader = Callable[[str, str], object]

_MODEL_CACHE: dict[tuple[str, str], object] = {}
_CACHE_LOCK = threading.Lock()


def cuda_available() -> bool:
    """延迟导入 torch 检测 CUDA；未安装 torch 时视为不可用。"""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def describe_cuda() -> str:
    """返回一行 CUDA 环境摘要，供界面日志使用。"""
    try:
        import torch

        if torch.cuda.is_available():
            return (
                f"PyTorch {torch.__version__}，CUDA {torch.version.cuda}，"
                f"GPU: {torch.cuda.get_device_name(0)}"
            )
        return f"PyTorch {torch.__version__}，CUDA 不可用，使用 CPU 转写"
    except Exception as exc:
        return f"未安装可用的 PyTorch（{type(exc).__name__}），使用 CPU 转写"


def clear_model_cache() -> None:
    with _CACHE_LOCK:
        _MODEL_CACHE.clear()


def _default_loader(model_name: str, device: str):
    import whisper

    return whisper.load_model(model_name, device=device)


def get_model(model_name: str, device: str, loader: ModelLoader | None = None):
    """按 (模型名, 设备) 缓存，批量处理时只加载一次。"""
    if loader is not None:
        return loader(model_name, device)
    key = (model_name, device)
    with _CACHE_LOCK:
        model = _MODEL_CACHE.get(key)
        if model is None:
            model = _default_loader(model_name, device)
            _MODEL_CACHE[key] = model
        return model


def transcribe_media(
    media_path: str | Path,
    text_path: str | Path,
    model_name: str = DEFAULT_MODEL,
    device: str = "auto",
    log_func: Callable[[str], None] = print,
    loader: ModelLoader | None = None,
    model=None,
    cuda_available_func: Callable[[], bool] | None = None,
) -> bool:
    """转写音频/视频并写入文本；失败或结果为空时返回 False 且不写文件。"""
    media = Path(media_path)
    if not media.is_file():
        log_func(f"错误：音频文件不存在: {media}")
        return False

    ffmpeg_path = ensure_ffmpeg_on_path()
    if ffmpeg_path:
        log_func(f"使用 ffmpeg: {ffmpeg_path}")
    else:
        log_func("未找到 ffmpeg，Whisper 解码音频时可能失败。")

    requested = (device or "auto").strip().lower()
    check_cuda = cuda_available_func or cuda_available
    if requested == "auto":
        device = select_device("auto", check_cuda())
    elif requested == "cuda" and not check_cuda():
        log_func("未检测到可用的 CUDA 设备，自动回退到 CPU。")
        device = "cpu"
    elif requested not in ("cuda", "cpu"):
        log_func(f"未知设备 {requested!r}，按自动选择处理。")
        device = select_device("auto", check_cuda())

    log_func(f"使用设备: {device}")
    log_func(f"使用 Whisper 模型: {model_name}（fp16={fp16_for_device(device)}）")

    if model is None:
        try:
            model = get_model(model_name, device, loader=loader)
        except Exception as exc:
            log_func(f"加载 Whisper 模型失败: {type(exc).__name__}: {exc}")
            log_func(traceback.format_exc())
            return False
    log_func("开始转写...")
    try:
        result = model.transcribe(
            str(media),
            fp16=fp16_for_device(device),
            verbose=False,
        )
    except Exception as exc:
        log_func(f"语音识别失败: {type(exc).__name__}: {exc}")
        log_func(traceback.format_exc())
        return False

    text = ""
    if isinstance(result, dict):
        text = str(result.get("text") or "")
    elif result is not None:
        text = str(result)
    text = text.strip()
    if not text:
        log_func("语音识别完成，但没有得到任何文本，未写入输出文件。")
        return False

    try:
        atomic_write_text(text_path, text)
    except OSError as exc:
        log_func(f"保存转写文本失败: {type(exc).__name__}: {exc}")
        return False
    log_func(f"语音识别完成，结果保存至: {text_path}")
    return True