"""启动 Tkinter 图形界面。"""

from __future__ import annotations

import argparse
import sys

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-text-master",
        description="本地音视频转文字桌面工具（Whisper + ffmpeg）。",
    )
    parser.add_argument("--version", action="store_true", help="打印版本号后退出")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.version:
        print(f"video-text-master {__version__}")
        return 0

    try:
        import tkinter as tk

        from .gui import VideoTranscriptionGUI
    except Exception as exc:
        print(f"无法加载图形界面（{type(exc).__name__}: {exc}）。")
        print("Linux 请先安装 python3-tk；无图形环境时请使用其它入口。")
        return 1

    try:
        root = tk.Tk()
    except Exception as exc:
        print(f"无法创建窗口（{type(exc).__name__}: {exc}）。请在有图形界面的环境中运行。")
        return 1
    VideoTranscriptionGUI(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())