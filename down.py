"""兼容入口：``python down.py <合集URL>`` 下载 B 站合集视频。"""

import sys

from video_text_master.download_cli import main

if __name__ == "__main__":
    sys.exit(main())