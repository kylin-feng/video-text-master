"""兼容入口：``python media-agent.py [txt ...]`` 批量润色文本。"""

import sys

from video_text_master.polish_cli import main

if __name__ == "__main__":
    sys.exit(main())