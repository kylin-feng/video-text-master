"""B 站合集下载逻辑。

- 凭证保存到用户配置目录（不再写入当前工作目录），尽力收紧权限；
- 下载命令使用参数列表调用 ffmpeg，不经过 shell；
- 先写 ``.part`` 文件，ffprobe 校验通过后再原子改名；
- 单个视频失败不会中断批次，最终按失败数返回退出码。
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from .core import (
    CancelledError,
    atomic_write_text,
    parse_progress_seconds,
    part_path_for,
    progress_percent,
    read_text,
    require_ffmpeg,
    resolve_ffprobe_executable,
    sanitize_filename,
)
from .media import probe_duration

SEASON_ARCHIVES_API = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
BILIBILI_REFERER = "https://www.bilibili.com/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 video-text-master"
)
REQUIRED_CREDENTIAL_KEYS = ("sessdata", "bili_jct")

_URL_RE = re.compile(r"(https?)://([^/\s?]+)([^\s?]*)(\?[^\s]*)?")


def parse_collection_url(url: str) -> tuple[int, int]:
    """从合集页 URL 解析出 (UP 主 mid, 合集 sid)。

    支持 ``https://space.bilibili.com/<mid>/channel/collectiondetail?sid=<sid>``。
    """
    if not url or not str(url).strip():
        raise ValueError("合集 URL 不能为空")
    url = str(url).strip()
    match = re.search(r"space\.bilibili\.com/(\d+)", url)
    if not match:
        raise ValueError("URL 中未找到 UP 主 mid（应形如 space.bilibili.com/<mid>/...）")
    sid = parse_qs(urlparse(url).query).get("sid", [None])[0]
    if not sid:
        fallback = re.search(r"[?&]sid=(\d+)", url)
        sid = fallback.group(1) if fallback else None
    if not sid or not str(sid).isdigit():
        raise ValueError("URL 中未找到合集 sid（应包含 ?sid=<数字>）")
    return int(match.group(1)), int(sid)


def default_credentials_path(
    env: dict | None = None,
    platform: str | None = None,
    home: str | os.PathLike[str] | None = None,
) -> Path:
    """凭证文件默认位置：用户配置目录，而不是当前工作目录。"""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home_path = Path(home) if home else Path.home()

    override = env.get("VIDEO_TEXT_MASTER_CONFIG_DIR")
    if override:
        return Path(override) / "bilibili_credentials.txt"
    if platform.startswith("win"):
        base = Path(env.get("APPDATA") or (home_path / "AppData" / "Roaming"))
    elif platform == "darwin":
        base = home_path / "Library" / "Application Support"
    else:
        base = Path(env.get("XDG_CONFIG_HOME") or (home_path / ".config"))
    return base / "video-text-master" / "bilibili_credentials.txt"


def parse_credentials_text(text: str) -> dict[str, str]:
    """解析 ``key=value`` 格式；值中可以包含 ``=``，跳过空行与注释。"""
    values: dict[str, str] = {}
    for lineno, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip().lower()
        if not separator or not key:
            raise ValueError(f"凭证文件第 {lineno} 行格式错误，应为 key=value")
        values[key] = value.strip()
    return values


def validate_credentials(values: dict[str, str]) -> dict[str, str]:
    missing = [key for key in REQUIRED_CREDENTIAL_KEYS if not (values or {}).get(key)]
    if missing:
        raise ValueError(f"凭证缺少必填字段: {', '.join(missing)}")
    return values


def load_credentials(path: str | os.PathLike[str]) -> dict[str, str]:
    return validate_credentials(parse_credentials_text(read_text(path)))


def _is_default_credentials_dir(directory: Path) -> bool:
    try:
        return directory.resolve() == default_credentials_path().parent.resolve()
    except (OSError, RuntimeError):
        return False


def save_credentials(path: str | os.PathLike[str], values: dict[str, str]) -> Path:
    """原子写入凭证，并尽力设置为仅当前用户可读。

    只对本次新建的目录或应用默认配置目录收紧目录权限；``--credentials``
    传入的已有父目录（如 ``/tmp``、home 或当前目录）保持原样，避免影响
    其他进程。
    """
    values = validate_credentials(values)
    keys = list(REQUIRED_CREDENTIAL_KEYS)
    keys += [key for key in values if key not in keys]
    payload = "\n".join(f"{key}={values[key]}" for key in keys if values.get(key)) + "\n"
    parent_existed = Path(path).parent.exists()
    target = atomic_write_text(path, payload)
    restrict_parent = (not parent_existed) or (
        target.parent.name == "video-text-master" and _is_default_credentials_dir(target.parent)
    )
    if restrict_parent:
        try:
            os.chmod(target.parent, 0o700)
        except OSError:
            pass
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


COOKIE_NAMES = {
    "sessdata": "SESSDATA",
    "bili_jct": "bili_jct",
    "buvid3": "buvid3",
}


def cookies_from_credential(credential) -> dict[str, str]:
    """转换成 HTTP Cookie 名称（B 站的 SESSDATA 区分大小写）。"""
    cookies: dict[str, str] = {}
    for key, cookie_name in COOKIE_NAMES.items():
        value = credential.get(key) if isinstance(credential, dict) else getattr(credential, key, None)
        if value:
            cookies[cookie_name] = str(value)
    return cookies


def to_credential(values: dict[str, str]):
    from bilibili_api import Credential

    return Credential(
        sessdata=values.get("sessdata") or None,
        bili_jct=values.get("bili_jct") or None,
        buvid3=values.get("buvid3") or None,
    )


def login_with_browser(
    timeout: float = 120,
    poll_interval: float = 2,
    log_func: Callable[[str], None] = print,
    driver_factory: Callable[[], object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, str]:
    """打开 Chrome 让用户登录，轮询 Cookie 直到 SESSDATA/bili_jct 出现。"""
    if driver_factory is None:

        def driver_factory():
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options

            return webdriver.Chrome(options=Options())

    try:
        driver = driver_factory()
    except Exception as exc:
        raise RuntimeError(
            "无法启动 Chrome/ChromeDriver，请先安装 Chrome 和匹配版本的驱动，"
            "或手动把凭证写入配置文件。"
        ) from exc

    try:
        log_func("已打开浏览器，请在页面中登录 B 站（最多等待 %s 秒）..." % int(timeout))
        driver.get("https://www.bilibili.com")
        deadline = clock() + timeout
        while clock() < deadline:
            cookies = {cookie["name"]: cookie["value"] for cookie in driver.get_cookies()}
            if cookies.get("SESSDATA") and cookies.get("bili_jct"):
                values = {
                    "sessdata": cookies["SESSDATA"],
                    "bili_jct": cookies["bili_jct"],
                    "buvid3": cookies.get("buvid3", ""),
                }
                log_func("已获取登录 Cookie。")
                return values
            sleep(poll_interval)
        raise TimeoutError("等待 B 站登录超时，未获取到有效的 SESSDATA/bili_jct")
    except TimeoutError:
        raise
    except Exception as exc:
        raise RuntimeError(f"登录过程失败: {type(exc).__name__}: {exc}") from exc
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def pages_needed(total: int, page_size: int = 20) -> int:
    if page_size <= 0:
        raise ValueError("page_size 必须为正整数")
    total = max(0, int(total))
    return max(1, (total + page_size - 1) // page_size)


def build_season_archives_params(
    mid: int, season_id: int, page_num: int, page_size: int = 20
) -> dict[str, str]:
    return {
        "mid": str(mid),
        "season_id": str(season_id),
        "sort_reverse": "false",
        "page_num": str(page_num),
        "page_size": str(page_size),
    }


def normalize_archive(item: dict) -> dict[str, str] | None:
    bvid = str((item or {}).get("bvid") or "").strip()
    if not bvid:
        return None
    title = str(item.get("title") or bvid).strip() or bvid
    return {"bvid": bvid, "title": title}


def parse_archives_payload(payload: dict) -> list[dict[str, str]]:
    data = (payload or {}).get("data") or {}
    archives = data.get("archives") or []
    result = []
    for item in archives:
        normalized = normalize_archive(item)
        if normalized:
            result.append(normalized)
    return result


def merge_archives(
    existing: list[dict[str, str]], incoming: list[dict[str, str]]
) -> list[dict[str, str]]:
    """按 bvid 去重合并，保持首次出现的顺序。"""
    seen = {item["bvid"] for item in existing}
    merged = list(existing)
    for item in incoming:
        if item["bvid"] not in seen:
            seen.add(item["bvid"])
            merged.append(item)
    return merged


def fetch_season_archives(
    mid: int,
    season_id: int,
    page_num: int,
    page_size: int = 20,
    cookies: dict[str, str] | None = None,
    get: Callable[..., object] | None = None,
    log_func: Callable[[str], None] = print,
) -> list[dict[str, str]]:
    if get is None:
        import requests

        get = requests.get
    response = get(
        SEASON_ARCHIVES_API,
        params=build_season_archives_params(mid, season_id, page_num, page_size),
        cookies=cookies or {},
        timeout=(10, 30),
        headers={
            "User-Agent": USER_AGENT,
            "Referer": f"https://space.bilibili.com/{mid}",
        },
    )
    response.raise_for_status()
    payload = response.json()
    code = payload.get("code", 0)
    if code != 0:
        raise RuntimeError(f"获取合集分页失败（code={code}）: {payload.get('message', '')}")
    return parse_archives_payload(payload)


async def fetch_collection_archives(
    credential,
    mid: int,
    season_id: int,
    page_size: int = 20,
    log_func: Callable[[str], None] = print,
    get: Callable[..., object] | None = None,
) -> list[dict[str, str]]:
    """获取合集全部视频；首页不足时按 total/page_size 补拉分页。"""
    if page_size <= 0:
        raise ValueError("page_size 必须为正整数")
    from bilibili_api import user

    client = user.User(uid=mid, credential=credential)
    channel = await client.get_channel_list()
    items_lists = (channel or {}).get("items_lists") or {}
    seasons = items_lists.get("seasons_list") or []

    matched = None
    for season in seasons:
        meta = season.get("meta") or {}
        if str(meta.get("season_id", "")) == str(season_id):
            matched = season
            break
    if matched is None:
        available = [
            str((season.get("meta") or {}).get("season_id"))
            for season in seasons
            if (season.get("meta") or {}).get("season_id")
        ]
        hint = f"（该 UP 主可见合集: {', '.join(available)}）" if available else ""
        raise RuntimeError(f"未找到合集 sid={season_id}{hint}")

    meta = matched.get("meta") or {}
    try:
        total = int(meta.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    log_func(f"找到合集「{meta.get('name', season_id)}」，共 {total} 个视频")

    archives: list[dict[str, str]] = []
    for item in matched.get("archives") or []:
        normalized = normalize_archive(item)
        if normalized:
            archives = merge_archives(archives, [normalized])

    if total > len(archives) or total <= 0:
        cookies = cookies_from_credential(credential)
        max_pages = pages_needed(total, page_size) if total > 0 else 200
        for page in range(1, max_pages + 1):
            try:
                page_items = await asyncio.to_thread(
                    fetch_season_archives,
                    mid,
                    season_id,
                    page,
                    page_size,
                    cookies,
                    get,
                    log_func,
                )
            except Exception as exc:
                log_func(
                    f"警告：获取合集第 {page} 页失败（{type(exc).__name__}），"
                    f"仅使用已获取的 {len(archives)} 个视频。"
                )
                break
            before = len(archives)
            archives = merge_archives(archives, page_items)
            if page > 1 and len(archives) == before:
                log_func(f"警告：合集第 {page} 页没有新增视频，停止分页。")
                break
            if not page_items:
                break
            if total > 0 and len(archives) >= total:
                break
            if total <= 0 and len(page_items) < page_size:
                break

    if total and len(archives) < total:
        log_func(
            f"警告：合集标记 {total} 个视频，实际只获取到 {len(archives)} 个，"
            "可能是接口权限或分页变化。"
        )
    if not archives:
        raise RuntimeError(f"合集 sid={season_id} 中没有可下载的视频")
    return archives


def _stream_bandwidth(item: dict) -> int:
    try:
        return int(item.get("bandwidth") or 0)
    except (TypeError, ValueError):
        return 0


def _stream_id(item: dict) -> int:
    try:
        return int(item.get("id", -1))
    except (TypeError, ValueError):
        return -1


def select_video_stream(videos: list[dict], quality: str = "best") -> dict:
    if not videos:
        raise RuntimeError("接口没有返回可用的视频流")
    quality = str(quality or "best").strip().lower()
    if quality in ("best", "highest"):
        return max(videos, key=_stream_bandwidth)
    try:
        target = int(quality)
    except ValueError as exc:
        raise ValueError(f"未知画质 {quality!r}，可用值为 best 或接口返回的画质 id") from exc
    candidates = [item for item in videos if _stream_id(item) == target]
    if not candidates:
        ids = sorted({str(item.get("id")) for item in videos if item.get("id") is not None})
        raise ValueError(f"没有画质 id={target} 的视频流，可用: {', '.join(ids)}")
    return max(candidates, key=_stream_bandwidth)


def select_audio_stream(audios: list[dict]) -> dict:
    if not audios:
        raise RuntimeError("接口没有返回可用的音频流")
    return max(audios, key=_stream_bandwidth)


def extract_duration(info: dict) -> float | None:
    dash = (info or {}).get("dash") or {}
    for key in ("duration",):
        try:
            value = float(dash.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    try:
        timelength = float((info or {}).get("timelength") or 0) / 1000
    except (TypeError, ValueError):
        timelength = 0
    return timelength if timelength > 0 else None


def build_merge_args(
    ffmpeg: str,
    video_url: str,
    audio_url: str,
    output_path: str | os.PathLike[str],
    referer: str = BILIBILI_REFERER,
) -> list[str]:
    """构造 ffmpeg 参数列表；URL 中的 ``&`` 等字符不会被 shell 解释。"""
    return [
        str(ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-progress",
        "pipe:1",
        "-nostats",
        "-user_agent",
        USER_AGENT,
        "-referer",
        referer,
        "-i",
        video_url,
        "-user_agent",
        USER_AGENT,
        "-referer",
        referer,
        "-i",
        audio_url,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def redact_url(text: str) -> str:
    """日志脱敏：去掉 URL 的查询参数（DASH 地址带签名）。"""

    def repl(match: re.Match) -> str:
        return f"{match.group(1)}://{match.group(2)}{match.group(3)}"

    return _URL_RE.sub(repl, str(text))


async def _probe_async(path: Path, ffprobe: str | None, probe) -> float | None:
    if probe is not None:
        return await asyncio.to_thread(probe, path)
    ffprobe_path = ffprobe or resolve_ffprobe_executable()
    if not ffprobe_path:
        return None
    return await asyncio.to_thread(probe_duration, path, ffprobe_path)


async def _is_valid_media(path: Path, ffprobe: str | None, probe) -> bool:
    if not path.is_file() or path.stat().st_size <= 0:
        return False
    ffprobe_path = ffprobe or resolve_ffprobe_executable()
    if probe is None and not ffprobe_path:
        return True
    duration = await _probe_async(path, ffprobe_path, probe)
    return duration is not None and duration > 0


async def download_video(
    video_info: dict,
    credential=None,
    output_dir: str | os.PathLike[str] = "downloads",
    quality: str = "best",
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    log_func: Callable[[str], None] = print,
    cancel_event=None,
    probe: Callable[[Path], float | None] | None = None,
) -> Path:
    bvid = video_info["bvid"]
    title = video_info.get("title") or bvid

    from bilibili_api import video as bilibili_video

    client = bilibili_video.Video(bvid=bvid, credential=credential)
    info = await client.get_download_url(0)
    dash = (info or {}).get("dash") or {}
    video_stream = select_video_stream(dash.get("video") or [], quality)
    audio_stream = select_audio_stream(dash.get("audio") or [])
    video_url = video_stream.get("baseUrl") or video_stream.get("base_url")
    audio_url = audio_stream.get("baseUrl") or audio_stream.get("base_url")
    if not video_url or not audio_url:
        raise RuntimeError(f"{bvid} 未返回完整的 DASH 地址")

    ffmpeg_path = require_ffmpeg(ffmpeg)
    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_title = sanitize_filename(title, fallback=bvid)
    safe_bvid = sanitize_filename(bvid, fallback="video")
    final_path = target_dir / f"{safe_title}_{safe_bvid}.mp4"

    if final_path.exists():
        if await _is_valid_media(final_path, ffprobe, probe):
            log_func(f"文件已存在且校验通过，跳过: {final_path.name}")
            return final_path
        log_func(f"已有文件校验失败，重新下载: {final_path.name}")
        try:
            final_path.unlink()
        except OSError:
            pass

    part_path = part_path_for(final_path)
    args = build_merge_args(ffmpeg_path, video_url, audio_url, part_path)
    duration = extract_duration(info)
    if duration:
        log_func(f"预计时长 {duration:.1f}s，开始下载: {final_path.name}")
    else:
        log_func(f"开始下载: {final_path.name}")

    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("下载已取消")

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stderr_task = asyncio.create_task(proc.stderr.read())
    read_task = asyncio.create_task(proc.stdout.readline())
    last_percent = -1
    try:
        while True:
            done, _ = await asyncio.wait({read_task}, timeout=1.0)
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                await proc.wait()
                raise CancelledError("下载已取消")
            if not done:
                continue
            line = read_task.result()
            if not line:
                break
            read_task = asyncio.create_task(proc.stdout.readline())
            seconds = parse_progress_seconds(line.decode("utf-8", errors="replace"))
            if seconds is not None and duration:
                percent = progress_percent(seconds, duration)
                if percent >= last_percent + 5:
                    last_percent = percent
                    log_func(f"下载进度 {percent}%")
        await proc.wait()
        stderr = await stderr_task
    except BaseException:
        read_task.cancel()
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        stderr_task.cancel()
        _unlink(part_path)
        raise

    if proc.returncode != 0:
        _unlink(part_path)
        detail = (stderr or b"").decode("utf-8", errors="replace")[-1000:]
        raise RuntimeError(f"ffmpeg 合并失败（退出码 {proc.returncode}）: {redact_url(detail)}")
    if not part_path.is_file() or part_path.stat().st_size == 0:
        _unlink(part_path)
        raise RuntimeError("ffmpeg 未生成有效文件")
    if not await _is_valid_media(part_path, ffprobe, probe):
        _unlink(part_path)
        raise RuntimeError("下载文件未通过时长校验，已删除")

    os.replace(part_path, final_path)
    log_func(f"下载完成: {final_path}（{final_path.stat().st_size / 1024 / 1024:.1f} MB）")
    return final_path


async def download_all(
    videos: list[dict],
    credential=None,
    output_dir: str | os.PathLike[str] = "downloads",
    quality: str = "best",
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    log_func: Callable[[str], None] = print,
    cancel_event=None,
    probe: Callable[[Path], float | None] | None = None,
) -> tuple[int, list[tuple[str, str]]]:
    """逐个下载，失败只记录并继续；返回 (成功数, [(bvid, 原因)])。"""
    succeeded = 0
    failures: list[tuple[str, str]] = []
    total = len(videos)
    for index, video_info in enumerate(videos, 1):
        bvid = video_info.get("bvid", "?")
        if cancel_event is not None and cancel_event.is_set():
            break
        log_func(f"[{index}/{total}] {video_info.get('title') or bvid} ({bvid})")
        try:
            await download_video(
                video_info,
                credential=credential,
                output_dir=output_dir,
                quality=quality,
                ffmpeg=ffmpeg,
                ffprobe=ffprobe,
                log_func=log_func,
                cancel_event=cancel_event,
                probe=probe,
            )
            succeeded += 1
        except CancelledError:
            log_func("下载已取消")
            break
        except Exception as exc:
            reason = redact_url(f"{type(exc).__name__}: {exc}")
            failures.append((bvid, reason))
            log_func(f"下载失败 {bvid}: {reason}")
    return succeeded, failures


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass