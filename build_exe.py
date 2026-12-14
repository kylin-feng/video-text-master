"""用 PyInstaller 打包 Windows 文件夹版应用。

用法::

    python build_exe.py

需要先安装 ``requirements.txt`` 与 ``requirements-build.txt``，并在项目根目录
放置 ``ffmpeg.exe``（或让 ffmpeg/ffprobe 出现在 PATH 中）。
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "视频文本转换大师"
METADATA_NAMES = (
    "openai-whisper",
    "torch",
    "tqdm",
    "regex",
    "requests",
    "packaging",
    "filelock",
    "numpy",
)


def find_tool(names: tuple[str, ...]) -> Path | None:
    for name in names:
        candidate = ROOT / name
        if candidate.is_file():
            return candidate.resolve()
    found = shutil.which(names[0].replace(".exe", ""))
    return Path(found).resolve() if found else None


def metadata_args(
    names=METADATA_NAMES,
    distribution=metadata.distribution,
) -> list[str]:
    """只对已安装的发行名生成 ``--copy-metadata``，避免构建时报错。"""
    args: list[str] = []
    for name in names:
        try:
            distribution(name)
        except metadata.PackageNotFoundError:
            continue
        args.append(f"--copy-metadata={name}")
    return args


def build_params(ffmpeg: Path, ffprobe: Path | None = None) -> list[str]:
    data_sep = os.pathsep
    params = [
        str(ROOT / "media-process.py"),
        f"--name={APP_NAME}",
        "--noconsole",
        "--onedir",
        "--clean",
        "--noconfirm",
        f"--add-data={ffmpeg}{data_sep}.",
        f"--distpath={ROOT / 'dist'}",
        f"--workpath={ROOT / 'build'}",
        f"--specpath={ROOT / 'build'}",
        f"--paths={ROOT}",
        "--hidden-import=video_text_master",
        "--hidden-import=video_text_master.gui",
        "--hidden-import=video_text_master.pipeline",
        "--hidden-import=video_text_master.transcribe",
        "--hidden-import=video_text_master.media",
        "--hidden-import=video_text_master.polish",
        "--hidden-import=video_text_master.download",
        "--hidden-import=torch",
        "--hidden-import=whisper",
        "--hidden-import=tkinter",
        "--hidden-import=requests",
        "--collect-all=torch",
        "--collect-all=whisper",
    ]
    if ffprobe is not None:
        params.append(f"--add-data={ffprobe}{data_sep}.")
    params.extend(metadata_args())
    return params


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="打包视频文本转换大师（Windows）。")
    parser.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径（默认项目根目录或 PATH）")
    parser.add_argument("--ffprobe", help="ffprobe 可执行文件路径（可选）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.ffmpeg:
        ffmpeg = Path(args.ffmpeg).expanduser().resolve()
    else:
        ffmpeg = find_tool(("ffmpeg.exe", "ffmpeg"))
    if ffmpeg is None or not ffmpeg.is_file():
        print("ERROR: 未找到 ffmpeg.exe。")
        print("请从 https://ffmpeg.org/download.html 下载 Windows 构建，放到项目根目录，")
        print("或使用 --ffmpeg 指定路径；也可以把 ffmpeg 加入 PATH。")
        return 1
    if args.ffprobe:
        ffprobe = Path(args.ffprobe).expanduser().resolve()
    else:
        ffprobe = find_tool(("ffprobe.exe", "ffprobe"))
    if ffprobe is not None and not ffprobe.is_file():
        print(f"WARNING: 指定的 ffprobe 不存在: {ffprobe}，将跳过时长校验。")
        ffprobe = None

    try:
        import PyInstaller.__main__
    except ImportError:
        print("ERROR: 未安装 PyInstaller，请先执行 pip install -r requirements-build.txt")
        return 1

    print(f"使用 ffmpeg: {ffmpeg}")
    if ffprobe:
        print(f"使用 ffprobe: {ffprobe}")
    PyInstaller.__main__.run(build_params(ffmpeg, ffprobe))
    print(f"打包完成：{ROOT / 'dist' / APP_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())