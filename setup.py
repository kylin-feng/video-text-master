import PyInstaller.__main__
import sys
import os

# 获取 Python 安装目录
python_path = os.path.dirname(sys.executable)

# 确定应用程序图标路径
# icon_path = os.path.abspath("icon.ico")  # 如果你有图标的话，取消这行注释

# 设置打包参数
params = [
    'media-process.py',  # 主程序文件
    '--name=视频文本转换大师',  # 生成的exe名称
    '--noconsole',  # 不显示控制台窗口
    '--onedir',  # 生成单文件夹
    # f'--icon={icon_path}',  # 如果有图标文件，取消这行注释
    '--clean',  # 清理临时文件
    '--add-data=ffmpeg.exe;.',  # 添加ffmpeg可执行文件
    f'--paths={python_path}',  # 添加Python路径
    f'--paths={os.path.join(python_path, "Lib", "site-packages")}',  # 添加site-packages路径
    '--hidden-import=torch',
    '--hidden-import=whisper',
    '--hidden-import=ffmpeg',
    '--hidden-import=tkinter',
    '--hidden-import=requests',
    '--collect-all=torch',
    '--collect-all=whisper',
    '--collect-all=ffmpeg',
    '--collect-data=torch',
    '--collect-data=whisper',
    '--copy-metadata=torch',
    '--copy-metadata=whisper',
    '--copy-metadata=tqdm',
    '--copy-metadata=regex',
    '--copy-metadata=requests',
    '--copy-metadata=packaging',
    '--copy-metadata=filelock',
    '--copy-metadata=numpy',
    '--copy-metadata=tokenizers',
]

# 执行打包命令
PyInstaller.__main__.run(params) 