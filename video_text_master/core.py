"""与界面、网络无关的纯逻辑，方便离线测试。

本模块只依赖标准库，导入时不会加载 torch / whisper / ffmpeg 等重依赖。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterable, Sequence

VIDEO_EXTENSIONS = (
    ".mp4",
    ".avi",
    ".mkv",
    ".mov",
    ".flv",
    ".webm",
    ".m4v",
    ".ts",
)
AUDIO_EXTENSIONS = (
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".aac",
    ".ogg",
    ".wma",
    ".opus",
)
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS + AUDIO_EXTENSIONS

WHISPER_MODELS = ("tiny", "base", "small", "medium", "large")
DEFAULT_MODEL = "medium"
DEFAULT_CHUNK_CHARS = 2000
DEFAULT_MAX_TOKENS = 4096

FFMPEG_NAMES = ("ffmpeg.exe", "ffmpeg")
FFPROBE_NAMES = ("ffprobe.exe", "ffprobe")

# 只拦截明显的占位符，不猜测真实 Key 的格式。
PLACEHOLDER_KEY_PREFIXES = ("sk-xxxx", "sk-your", "your-api-key", "your_api_key", "<")


class VideoTextError(RuntimeError):
    """项目内可预期的错误基类。"""


class FFmpegNotFoundError(VideoTextError):
    """本机与安装包内都找不到 ffmpeg。"""


class CancelledError(VideoTextError):
    """用户取消任务。"""


class PolishError(VideoTextError):
    """润色链路失败（网络、接口返回异常、输出被截断等）。"""


def media_kind(path: str | os.PathLike[str]) -> str | None:
    """返回 ``"video"`` / ``"audio"``；不支持的扩展名返回 None。"""
    suffix = Path(path).suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    return None


def is_supported_media(path: str | os.PathLike[str]) -> bool:
    return media_kind(path) is not None


def file_dialog_types() -> list[tuple[str, str]]:
    """Tk 文件对话框的类型过滤器，界面与测试共用。"""
    video = " ".join(f"*{ext}" for ext in VIDEO_EXTENSIONS)
    audio = " ".join(f"*{ext}" for ext in AUDIO_EXTENSIONS)
    return [
        ("音视频文件", f"{video} {audio}"),
        ("视频文件", video),
        ("音频文件", audio),
        ("文本文件", "*.txt"),
        ("所有文件", "*.*"),
    ]


def collect_media_files(folder: str | os.PathLike[str], recursive: bool = False) -> list[str]:
    """收集目录下受支持的音视频文件，按路径排序；不存在的目录返回空列表。"""
    root = Path(folder)
    if not root.is_dir():
        return []
    iterator: Iterable[Path] = root.rglob("*") if recursive else root.glob("*")
    files = [str(p) for p in iterator if p.is_file() and is_supported_media(p)]
    return sorted(files)


def output_paths(
    media_path: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
    audio_suffix: str = ".asr.wav",
) -> tuple[Path, Path]:
    """返回 (中间音频路径, 转写文本路径)。

    中间音频使用应用专属的 ``.asr.wav`` 后缀，绝不会占用用户自己的
    ``<stem>.wav``。未指定输出目录时文件名附带源扩展名，避免同目录下
    ``lecture.mp4`` / ``lecture.mkv`` / ``lecture.mp3`` 互相覆盖；指定
    输出目录时改用源路径短哈希，区分不同目录的同名文件。
    """
    media = Path(media_path)
    source_ext = media.suffix.lower().lstrip(".")
    if output_dir:
        directory = Path(output_dir)
        stem = f"{media.stem}_{short_path_hash(media)}"
    else:
        directory = media.parent
        stem = f"{media.stem}_{source_ext}" if source_ext else media.stem
    return directory / f"{stem}{audio_suffix}", directory / f"{stem}.txt"


def _avoid_output_conflict(
    path: Path,
    reserved_inputs: set[str],
    used_outputs: set[str],
) -> Path:
    candidate = Path(path)
    while True:
        key = os.path.normcase(str(candidate.resolve()))
        if key not in reserved_inputs and key not in used_outputs:
            used_outputs.add(key)
            return candidate
        if candidate.name.endswith(".asr.wav"):
            root = candidate.name[: -len(".asr.wav")]
            new_name = f"{root}_{short_path_hash(path)}.asr.wav"
        else:
            new_name = f"{candidate.stem}_{short_path_hash(path)}{candidate.suffix}"
        candidate = candidate.with_name(new_name)


def plan_output_paths(
    media_paths: Iterable[str | os.PathLike[str]],
    output_dir: str | os.PathLike[str] | None = None,
) -> list[tuple[Path, Path, Path]]:
    """为一批输入规划 (源文件, 中间音频, 文本) 路径。

    任何生成目标如果与批次中的输入文件重合，会追加源路径短哈希，保证
    批量任务不会删除/覆盖作为输入的文件。
    """
    sources = [Path(path) for path in media_paths]
    reserved_inputs = {
        os.path.normcase(str(source.resolve())) for source in sources
    }
    used_outputs: set[str] = set()
    plan: list[tuple[Path, Path, Path]] = []
    for source in sources:
        audio_path, text_path = output_paths(source, output_dir)
        audio_path = _avoid_output_conflict(audio_path, reserved_inputs, used_outputs)
        text_path = _avoid_output_conflict(text_path, reserved_inputs, used_outputs)
        plan.append((source, audio_path, text_path))
    return plan


def select_device(requested: str = "auto", cuda_available: bool = False) -> str:
    """选择推理设备；没有 CUDA 时回退 CPU，绝不因缺少显卡而拒绝运行。"""
    requested = (requested or "auto").strip().lower()
    if requested == "cpu":
        return "cpu"
    if requested == "cuda":
        return "cuda" if cuda_available else "cpu"
    return "cuda" if cuda_available else "cpu"


def fp16_for_device(device: str) -> bool:
    """fp16 只在 CUDA 上开启，CPU 上使用 fp32。"""
    return device == "cuda"


def is_valid_api_key(api_key: str | None) -> bool:
    key = (api_key or "").strip()
    if not key:
        return False
    lowered = key.lower()
    return not any(lowered.startswith(prefix) for prefix in PLACEHOLDER_KEY_PREFIXES)


def render_prompt(template: str, text: str) -> str:
    """把用户模板中的 ``{text}`` 替换成正文。

    使用字符串替换而不是 ``str.format``，模板里出现 JSON 示例等花括号时
    不会再抛 KeyError；模板没有占位符时把正文追加到末尾。
    """
    if "{text}" in template:
        return template.replace("{text}", text)
    return template.rstrip() + "\n\n" + text


def durations_match(
    reference: float | None,
    candidate: float | None,
    tolerance: float = 2.0,
) -> bool:
    """比较两个时长；任一侧未知时视为匹配。

    允许 2 秒或 1% 的误差，覆盖容器时长与音轨时长之间的正常差异。
    """
    if reference is None or candidate is None:
        return True
    if reference <= 0 or candidate <= 0:
        return False
    allowed = max(float(tolerance), 0.01 * max(reference, candidate))
    return abs(reference - candidate) <= allowed


def chunk_text(text: str, max_chars: int = DEFAULT_CHUNK_CHARS) -> list[str]:
    """按段落/句子切块，保证每块不超过 ``max_chars`` 且不丢内容。"""
    if max_chars <= 0:
        raise ValueError("max_chars 必须为正整数")
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    units: list[str] = []
    for line in re.split(r"\n+", text):
        line = line.strip()
        if not line:
            continue
        if len(line) <= max_chars:
            units.append(line)
            continue
        pieces = [
            piece.strip()
            for piece in re.split(r"(?<=[。！？!?；;])(?=[^。！？!?；;])", line)
            if piece.strip()
        ]
        if not pieces:
            pieces = [line]
        for piece in pieces:
            if len(piece) <= max_chars:
                units.append(piece)
            else:
                units.extend(
                    piece[i : i + max_chars] for i in range(0, len(piece), max_chars)
                )

    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n{unit}" if current else unit
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = unit
    if current:
        chunks.append(current)
    return chunks


def atomic_write_text(path: str | os.PathLike[str], text: str) -> Path:
    """先写同目录临时文件再原子替换，避免留下半截输出。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
        return target
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_text(path: str | os.PathLike[str]) -> str:
    return Path(path).read_text(encoding="utf-8")


def part_path_for(path: str | os.PathLike[str]) -> Path:
    """临时文件名保留原扩展名，避免 ffmpeg 因 ``.part`` 后缀无法推断封装格式。"""
    target = Path(path)
    return target.with_name(f"{target.stem}.part{target.suffix}")


def unique_path(path: str | os.PathLike[str]) -> Path:
    """文件已存在时追加序号，避免静默覆盖。"""
    target = Path(path)
    if not target.exists():
        return target
    for index in range(1, 10000):
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"无法为 {target} 生成唯一文件名")


def short_path_hash(path: str | os.PathLike[str], length: int = 8) -> str:
    resolved = str(Path(path).resolve())
    return hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:length]


def polish_output_path(
    txt_path: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """润色结果路径。

    - 未指定输出目录：写在源文本旁边，``<stem>_polished.txt``。
    - 指定输出目录：文件名追加源路径短哈希，避免不同目录的同名视频互相覆盖。
    """
    source = Path(txt_path)
    if output_dir:
        name = f"{source.stem}_{short_path_hash(source)}_polished.txt"
        return Path(output_dir) / name
    return source.parent / f"{source.stem}_polished.txt"


def parse_timestamp(value: str) -> float | None:
    """解析 ffmpeg 的 ``HH:MM:SS.sss``；N/A 等无效值返回 None。"""
    value = value.strip()
    if not value or value == "N/A":
        return None
    parts = value.split(":")
    if len(parts) != 3:
        return None
    try:
        hours, minutes, seconds = (float(part) for part in parts)
    except ValueError:
        return None
    if hours < 0 or minutes < 0 or seconds < 0:
        return None
    return hours * 3600 + minutes * 60 + seconds


def parse_progress_seconds(line: str) -> float | None:
    """解析 ffmpeg ``-progress`` 输出中的时间（秒）。"""
    line = line.strip()
    if line.startswith("out_time_ms=") or line.startswith("out_time_us="):
        raw = line.partition("=")[2]
        try:
            return int(raw) / 1_000_000
        except ValueError:
            return None
    if line.startswith("out_time="):
        return parse_timestamp(line.partition("=")[2])
    return None


def parse_duration_seconds(output: str) -> float | None:
    """解析 ffprobe ``format=duration`` 的单行输出。"""
    for line in output.splitlines():
        line = line.strip()
        if not line or line == "N/A":
            continue
        try:
            value = float(line)
        except ValueError:
            continue
        if value >= 0:
            return value
    return None


def progress_percent(seconds: float, duration: float) -> int:
    """把已处理秒数映射为 0-100 的整数进度；时长未知时返回 0。"""
    if duration <= 0:
        return 0
    return max(0, min(100, int(seconds / duration * 100)))


def sanitize_filename(title: str, fallback: str = "untitled", max_length: int = 120) -> str:
    """过滤文件名非法字符，去除首尾点号，并规避 Windows 保留名。"""
    cleaned = "".join(c for c in title if c.isalnum() or c in " -_()[]")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    cleaned = cleaned[:max_length].strip(" .")
    if not cleaned:
        cleaned = fallback
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if cleaned.upper() in reserved:
        cleaned = f"_{cleaned}"
    return cleaned


def resolve_ffmpeg_executable(
    base_dirs: Sequence[str | os.PathLike[str]] | None = None,
    which=shutil.which,
) -> str | None:
    """定位 ffmpeg：优先随包目录（PyInstaller 的 _internal），其次 PATH。

    PyInstaller 6 的 onedir 产物会把 ``--add-data`` 放到 ``_internal``，
    ``sys._MEIPASS`` 正指向该目录；同时兼容旧版本直接放在 exe 旁边。
    """
    if base_dirs is None:
        candidates: list[Path] = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass))
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent)
        candidates.append(Path(__file__).resolve().parent.parent)
        candidates.append(Path.cwd())
        base_dirs = candidates

    for base in base_dirs:
        directory = Path(base)
        for name in FFMPEG_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return which("ffmpeg")


def resolve_ffprobe_executable(
    base_dirs: Sequence[str | os.PathLike[str]] | None = None,
    which=shutil.which,
) -> str | None:
    """定位 ffprobe；它是可选依赖，找不到时只跳过时长校验。"""
    if base_dirs is None:
        candidates: list[Path] = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass))
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent)
        candidates.append(Path(__file__).resolve().parent.parent)
        candidates.append(Path.cwd())
        base_dirs = candidates

    for base in base_dirs:
        directory = Path(base)
        for name in FFPROBE_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return which("ffprobe")


def require_ffmpeg(ffmpeg: str | None = None) -> str:
    path = ffmpeg or resolve_ffmpeg_executable()
    if not path:
        raise FFmpegNotFoundError(
            "未找到 ffmpeg。请安装 ffmpeg 并加入 PATH，"
            "或把 ffmpeg.exe 放到项目根目录（打包版放到程序目录）。"
        )
    return path


def ensure_ffmpeg_on_path(ffmpeg: str | None = None) -> str | None:
    """把 ffmpeg 所在目录加入 PATH。

    Whisper 的 ``load_audio`` 内部会直接调用 ``ffmpeg``，打包版把 ffmpeg
    放在 ``_internal`` 时也需要这一步才能被找到。
    """
    path = ffmpeg or resolve_ffmpeg_executable()
    if not path:
        return None
    directory = str(Path(path).resolve().parent)
    current = os.environ.get("PATH", "")
    entries = current.split(os.pathsep) if current else []
    normalized = {os.path.normcase(entry) for entry in entries if entry}
    if os.path.normcase(directory) not in normalized:
        os.environ["PATH"] = directory + (os.pathsep + current if current else "")
    return str(Path(path).resolve())


def build_extract_audio_args(
    ffmpeg: str,
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
) -> list[str]:
    """抽取 16kHz 单声道 PCM WAV，Whisper 无需二次重采样。"""
    return [
        str(ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def build_probe_duration_args(ffprobe: str, path: str | os.PathLike[str]) -> list[str]:
    return [
        str(ffprobe),
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]