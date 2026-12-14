"""界面与 CLI 共用的任务编排，不依赖 tkinter，可离线测试。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .core import (
    DEFAULT_MODEL,
    is_supported_media,
    is_valid_api_key,
    output_paths,
    plan_output_paths,
    polish_output_path,
)
from .media import prepare_audio
from .polish import DEFAULT_POLISH_MODEL, DEFAULT_POLISH_TEMPLATE, polish_file
from .transcribe import transcribe_media


@dataclass(frozen=True)
class JobConfig:
    files: tuple[Path, ...]
    mode: str = "transcribe"  # transcribe | polish
    model_name: str = DEFAULT_MODEL
    output_dir: str = ""
    api_key: str = ""
    polish_model: str = DEFAULT_POLISH_MODEL
    prompt_template: str = DEFAULT_POLISH_TEMPLATE
    enable_polish: bool = False


@dataclass
class JobStats:
    total: int
    succeeded: int = 0
    failed: int = 0
    polished: int = 0
    polish_failed: int = 0
    cancelled: bool = False

    def summary(self) -> str:
        if self.cancelled:
            return (
                f"已取消：成功 {self.succeeded} 个，失败 {self.failed} 个，"
                f"润色 {self.polished} 个。"
            )
        parts = [f"处理完成：成功 {self.succeeded} 个，失败 {self.failed} 个"]
        if self.polished or self.polish_failed:
            parts.append(f"润色成功 {self.polished} 个，润色失败 {self.polish_failed} 个")
        return "；".join(parts) + "。"


def text_path_for(file_path: str | Path, output_dir: str | None = None) -> Path:
    """润色输入路径：直接选 txt 时用该文件，否则按同名规则推导。"""
    source = Path(file_path)
    if source.suffix.lower() == ".txt":
        return source
    return output_paths(source, output_dir)[1]


def _polish_one(
    text_path: Path,
    config: JobConfig,
    output_dir: str | None,
    stats: JobStats,
    log_func: Callable[[str], None],
    polish_func,
    key_validator,
) -> None:
    if not key_validator(config.api_key):
        log_func("未配置有效的 API Key，跳过 AI 润色（转写结果已保留）。")
        stats.polish_failed += 1
        if config.mode == "polish":
            stats.failed += 1
        return
    output_path = polish_output_path(text_path, output_dir)
    log_func(f"开始 AI 润色: {text_path.name}")
    try:
        polish_func(
            text_path,
            output_path,
            api_key=config.api_key,
            model=config.polish_model,
            template=config.prompt_template,
            log_func=log_func,
        )
    except Exception as exc:
        stats.polish_failed += 1
        if config.mode == "polish":
            stats.failed += 1
        log_func(
            f"AI 润色失败: {type(exc).__name__}: {exc}；"
            f"原文保留在 {text_path}"
        )
        return
    stats.polished += 1
    if config.mode == "polish":
        stats.succeeded += 1
    log_func(f"AI 润色完成: {output_path}")


def run_job(
    config: JobConfig,
    log_func: Callable[[str], None] = print,
    cancel_event=None,
    progress_func: Callable[[float], None] | None = None,
    prepare_audio_func=prepare_audio,
    transcribe_func=transcribe_media,
    polish_func=polish_file,
    key_validator=is_valid_api_key,
) -> JobStats:
    """执行一批文件；单个文件失败只计数并继续，取消时尽快退出。"""
    total = len(config.files)
    stats = JobStats(total=total)
    output_dir = config.output_dir.strip() or None

    def is_cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    def report_progress(percent: float) -> None:
        if progress_func is not None:
            progress_func(max(0.0, min(100.0, float(percent))))

    if total == 0:
        log_func("没有需要处理的文件。")
        return stats

    supported_sources = [Path(path) for path in config.files if is_supported_media(path)]
    planned_by_key: dict[str, tuple[Path, Path]] = {}
    if supported_sources:
        for source, planned_audio, planned_text in plan_output_paths(
            supported_sources, output_dir
        ):
            key = os.path.normcase(str(source.resolve()))
            planned_by_key[key] = (planned_audio, planned_text)

    for index, raw_path in enumerate(config.files, 1):
        if is_cancelled():
            stats.cancelled = True
            break
        source = Path(raw_path)
        report_progress((index - 1) / total * 100)

        if config.mode == "polish":
            text_path = text_path_for(source, output_dir)
            if not text_path.is_file():
                log_func(f"跳过 {source.name}: 未找到对应的文本文件 {text_path}")
                stats.failed += 1
                continue
            _polish_one(text_path, config, output_dir, stats, log_func, polish_func, key_validator)
            continue

        if not is_supported_media(source):
            log_func(f"跳过不支持的文件: {source.name}")
            stats.failed += 1
            continue

        log_func(f"\n正在处理: {source.name} ({index}/{total})")
        key = os.path.normcase(str(source.resolve()))
        planned_audio, text_path = planned_by_key.get(
            key, output_paths(source, output_dir)
        )
        audio_path = prepare_audio_func(
            source,
            output_dir,
            audio_path=planned_audio,
            log_func=log_func,
            cancel_event=cancel_event,
        )
        if is_cancelled():
            stats.cancelled = True
            break
        if audio_path is None:
            stats.failed += 1
            log_func(f"文件处理失败: {source.name}")
            continue

        if not transcribe_func(
            audio_path,
            text_path,
            model_name=config.model_name,
            device="auto",
            log_func=log_func,
        ):
            stats.failed += 1
            log_func(f"文件处理失败: {source.name}")
            continue

        stats.succeeded += 1
        log_func(f"转写成功: {source.name}")

        if config.enable_polish:
            if is_cancelled():
                stats.cancelled = True
                break
            _polish_one(text_path, config, output_dir, stats, log_func, polish_func, key_validator)

    if is_cancelled():
        stats.cancelled = True
    if not stats.cancelled:
        report_progress(100)
    return stats