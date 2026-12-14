"""``media-agent.py`` 的命令行实现：批量润色已有 txt。"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .core import PolishError, is_valid_api_key, polish_output_path
from .polish import DEFAULT_CHUNK_CHARS, DEFAULT_MAX_TOKENS, DEFAULT_POLISH_MODEL, polish_file


def collect_text_files(paths, recursive: bool = False) -> list[Path]:
    """展开文件/目录参数，返回去重后的 txt 列表。"""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            iterator = path.rglob("*.txt") if recursive else path.glob("*.txt")
            found.extend(item for item in iterator if item.is_file())
        elif path.is_file() and path.suffix.lower() == ".txt":
            found.append(path)
        else:
            raise FileNotFoundError(f"不是 txt 文件或目录: {path}")
    unique: dict[str, Path] = {}
    for item in found:
        unique.setdefault(os.path.normcase(str(item.resolve())), item)
    return sorted(unique.values(), key=lambda p: str(p))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-text-master-polish",
        description="调用 SiliconFlow 接口批量润色转写文本。",
    )
    parser.add_argument(
        "inputs",
        nargs="*",
        help="txt 文件或目录；省略时使用 ./sucai（若存在）",
    )
    parser.add_argument("-o", "--output", help="输出目录；省略时写在源 txt 同目录")
    parser.add_argument("--recursive", action="store_true", help="递归处理子目录中的 txt")
    parser.add_argument("--model", default=DEFAULT_POLISH_MODEL, help="润色模型名称")
    parser.add_argument("--api-key", help="SiliconFlow API Key；也可用 SILICONFLOW_API_KEY")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_CHUNK_CHARS, help="每块最大字符数")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, help="单次输出上限")
    parser.add_argument("--retries", type=int, default=2, help="网络失败重试次数")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    inputs = list(args.inputs)
    if not inputs:
        default_dir = Path("./sucai")
        if default_dir.is_dir():
            inputs = [str(default_dir)]
        else:
            parser.error("请提供至少一个 txt 文件或目录")

    try:
        files = collect_text_files(inputs, recursive=args.recursive)
    except FileNotFoundError as exc:
        print(f"输入错误: {exc}")
        return 2
    if not files:
        print("没有找到需要处理的 txt 文件。")
        return 1

    api_key = (args.api_key or os.getenv("SILICONFLOW_API_KEY", "")).strip()
    if not is_valid_api_key(api_key):
        print("未配置有效的 API Key：请设置 SILICONFLOW_API_KEY 或传 --api-key。")
        return 2

    output_dir = Path(args.output) if args.output else None
    failures = 0
    for index, source in enumerate(files, 1):
        target = polish_output_path(source, output_dir)
        print(f"[{index}/{len(files)}] 润色 {source} -> {target}")
        try:
            polish_file(
                source,
                target,
                api_key=api_key,
                model=args.model,
                max_chars=args.max_chars,
                max_tokens=args.max_tokens,
                retries=args.retries,
            )
        except (PolishError, OSError) as exc:
            failures += 1
            print(f"失败: {type(exc).__name__}: {exc}")
        except Exception as exc:  # 避免单个文件异常中断整批
            failures += 1
            print(f"失败: {type(exc).__name__}: {exc}")

    print(f"完成：成功 {len(files) - failures} 个，失败 {failures} 个。")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())