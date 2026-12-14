"""兼容入口：``python media-process.py`` 启动图形界面。

实际实现位于 ``video_text_master`` 包，便于测试与复用。
"""

from video_text_master.cli import main

if __name__ == "__main__":
    raise SystemExit(main())