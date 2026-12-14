"""``down.py`` 的命令行实现。"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .download import (
    default_credentials_path,
    download_all,
    fetch_collection_archives,
    load_credentials,
    login_with_browser,
    parse_collection_url,
    save_credentials,
    to_credential,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-text-master-download",
        description="下载 B 站 UP 主合集中的全部视频（需要 ffmpeg 与 Chrome）。",
    )
    parser.add_argument(
        "url",
        nargs="?",
        help="合集页 URL，例如 https://space.bilibili.com/<mid>/channel/collectiondetail?sid=<sid>",
    )
    parser.add_argument("--url", dest="url_option", help="同上，便于脚本显式传参")
    parser.add_argument("-o", "--output", default="downloads", help="下载目录（默认 downloads）")
    parser.add_argument(
        "--quality",
        default="best",
        help="视频流画质：best 或接口返回的画质 id（默认 best）",
    )
    parser.add_argument("--page-size", type=int, default=20, help="分页大小（默认 20）")
    parser.add_argument("--login-timeout", type=float, default=120, help="等待扫码登录的秒数")
    parser.add_argument("--fresh-login", action="store_true", help="忽略已保存凭证，重新登录")
    parser.add_argument(
        "--credentials",
        help="凭证文件路径（默认用户配置目录下的 bilibili_credentials.txt）",
    )
    return parser


def _resolve_credentials(args, log_func=print) -> dict[str, str]:
    path = Path(args.credentials).expanduser() if args.credentials else default_credentials_path()
    if not args.fresh_login and path.exists():
        try:
            values = load_credentials(path)
            log_func(f"使用已保存的凭证: {path}")
            return values
        except (OSError, ValueError) as exc:
            log_func(f"已保存凭证不可用（{type(exc).__name__}），需要重新登录。")
    values = login_with_browser(timeout=args.login_timeout, log_func=log_func)
    try:
        save_credentials(path, values)
        log_func(f"凭证已保存到: {path}（仅当前用户可读）")
    except OSError as exc:
        log_func(f"警告：无法保存凭证（{type(exc).__name__}: {exc}），本次仍继续。")
    return values


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    url = args.url_option or args.url
    if not url:
        parser.error("必须提供合集 URL")

    try:
        mid, season_id = parse_collection_url(url)
    except ValueError as exc:
        print(f"URL 解析失败: {exc}")
        return 2

    try:
        values = _resolve_credentials(args)
    except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
        print(f"获取登录凭证失败: {exc}")
        return 1
    try:
        credential = to_credential(values)
    except ImportError:
        print("缺少依赖：请先执行 pip install -r requirements-download.txt")
        return 1

    try:
        videos = asyncio.run(
            fetch_collection_archives(credential, mid, season_id, page_size=args.page_size)
        )
    except Exception as exc:
        print(f"获取合集列表失败: {type(exc).__name__}: {exc}")
        return 1

    try:
        succeeded, failures = asyncio.run(
            download_all(
                videos,
                credential=credential,
                output_dir=args.output,
                quality=args.quality,
            )
        )
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130

    print(f"\n完成：成功 {succeeded} 个，失败 {len(failures)} 个。")
    for bvid, reason in failures:
        print(f"  - {bvid}: {reason}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())