![Video Text Master](docs/hero.png)

# Video Text Master · 视频文本转换大师

> 本地把音视频转成文字：ffmpeg 抽音轨，Whisper 转写，可选大模型润色。默认全程本地，只有启用 AI 润色时才会把转写文本发送到 SiliconFlow。

[![Python](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Whisper](https://img.shields.io/badge/ASR-OpenAI%20Whisper-412991)](https://github.com/openai/whisper)
[![ffmpeg](https://img.shields.io/badge/Media-ffmpeg-007808?logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![CI](https://github.com/kylin-feng/video-text-master/actions/workflows/ci.yml/badge.svg)](https://github.com/kylin-feng/video-text-master/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-MIT-orange.svg)](LICENSE)

![工作流程](docs/flow.svg)

做课程、访谈、会议记录时，素材是音视频，真正要用的却是文字。这个工具把「音视频 → 文字」做成一个本地桌面应用：选文件、选模型、点开始，抽音轨、转写、导出 txt 自动完成，需要时再调用大模型润色。

![界面截图](docs/preview.png)

## 目录

- [功能](#功能)
- [环境要求](#环境要求)
- [安装](#安装)
- [使用](#使用)
- [可选：AI 润色](#可选ai-润色)
- [可选：下载 B 站合集](#可选下载-b-站合集)
- [打包成 Windows 应用](#打包成-windows-应用)
- [测试](#测试)
- [项目结构](#项目结构)
- [隐私说明](#隐私说明)
- [已知限制](#已知限制)

## 功能

- **音视频输入**：视频 `.mp4/.avi/.mkv/.mov/.flv/.webm/.m4v/.ts`，音频 `.mp3/.wav/.m4a/.flac/.aac/.ogg/.wma/.opus`。
- **可选的 Whisper 模型**：tiny / base / small / medium / large，界面下拉选择，默认 medium。
- **CPU / GPU 自适应**：有 CUDA 时用 GPU 和 fp16；没有 CUDA 自动回退 CPU，不会拒绝启动。
- **模型只加载一次**：同一模型和设备在批量任务中复用缓存。
- **输出目录可选**：留空时结果与源文件同目录；视频输入生成应用专属的 `<stem>_<ext>.asr.wav`，音频输入直接转写、不生成 WAV。
- **批量处理**：单个文件失败会记录并继续，结束时汇总成功/失败数量。
- **AI 润色（可选）**：接 SiliconFlow 的 OpenAI 兼容接口，按段落分块、带超时与重试；输出被截断时直接报错并保留原文。
- **B 站合集下载（可选）**：命令行脚本，支持任意合集 URL、画质选择、分页获取和失败统计。
- **Windows 打包**：PyInstaller onedir，可把 ffmpeg/ffprobe 一起打进程序目录。

## 环境要求

| 依赖 | 说明 |
| --- | --- |
| Python 3.10–3.12 | 3.13 未验证 |
| ffmpeg | 必须；ffprobe 可选，但建议一起安装以校验音频/下载文件 |
| tkinter | Windows/macOS 官方 Python 自带；Linux 需 `python3-tk` |
| NVIDIA CUDA | 可选。CPU 可以正常转写，只是慢一些 |
| Chrome | 仅 `down.py` 需要 |

首次转写会下载对应的 Whisper 权重（medium 约 1.5 GB），默认缓存在 `~/.cache/whisper`（Windows 为 `C:\Users\<用户名>\.cache\whisper`）。请预留磁盘空间，并保证首次下载时能访问外网。

## 安装

```bash
git clone https://github.com/kylin-feng/video-text-master.git
cd video-text-master
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 1. 安装 ffmpeg

Windows 任选一种：

```powershell
winget install Gyan.FFmpeg
```

或从 <https://ffmpeg.org/download.html> 下载 Windows 构建，把 `ffmpeg.exe`（和可选的 `ffprobe.exe`）放到项目根目录，或加入 PATH。

macOS：

```bash
brew install ffmpeg
```

Ubuntu / Debian：

```bash
sudo apt update
sudo apt install ffmpeg python3-tk
```

macOS 如果使用 Homebrew 等非官方 Python 且 `import tkinter` 失败，请安装与 Python 版本对应的 `python-tk`。

### 2. 可选：安装 CUDA 版 PyTorch

`pip install torch` 默认通常得到 CPU 版。要用 GPU，先确认 `nvidia-smi` 正常，再按 <https://pytorch.org/get-started/locally/> 选择 CUDA 版本安装，例如：

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu124
```

验证：

```bash
python -c "import torch; print(torch.cuda.is_available())"
```

### 3. 启动

```bash
python media-process.py
```

也可以安装为命令（会按 `pyproject.toml` 安装依赖）：

```bash
pip install -e .
video-text-master
```

## 使用

1. 点「选择文件」或「选择文件夹」加入音视频；支持多选和混合音频/视频。
2. 在「Whisper 模型」下拉框选择模型；显存/内存不足时先用 small 或 base。
3. 「输出目录」留空表示与源文件同目录；也可以点「浏览...」指定。
4. 点「开始处理」。日志区会显示设备、模型、ffmpeg 校验和每个文件的结果。
5. 任务可点「取消」，关闭窗口也会先取消并等待工作线程退出。

输出文件：

```text
# 未指定输出目录：与源文件同目录，文件名附带源扩展名
lecture.mp4  ->  lecture_mp4.asr.wav + lecture_mp4.txt
lecture.mp3  ->  lecture_mp3.txt（音频输入不生成 WAV）
lecture.mkv  ->  lecture_mkv.asr.wav + lecture_mkv.txt

# 指定输出目录：文件名改用源路径短哈希；音频输入只生成 txt，不生成 WAV
lecture.mp4  ->  out/lecture_<源路径短哈希>.asr.wav
                  out/lecture_<源路径短哈希>.txt
lecture.mp3  ->  out/lecture_<源路径短哈希>.txt
```

中间音频使用应用专属的 `.asr.wav` 后缀，绝不会复用、删除或覆盖用户自己的 `lecture.wav`；同一目录下同名的 `.mp4` / `.mkv` / `.mp3` 也不会互相覆盖。批量开始前还会检查生成目标是否与本次输入文件重合，冲突时追加短哈希。ffprobe 可用时，复用已有 `.asr.wav` 前会比较它与源视频的时长，超出容差会重新提取。文本写入使用临时文件 + 原子替换，不会留下半截结果。

## 可选：AI 润色

默认不启用。启用后，**只有转写文本**会发送到 `https://api.siliconflow.cn/v1/chat/completions`，音视频不会上传。

设置 Key（二选一）：

```bash
# macOS / Linux
export SILICONFLOW_API_KEY=sk-xxxx
# Windows PowerShell
setx SILICONFLOW_API_KEY "sk-xxxx"
```

或在界面「API 密钥」输入框里填写（输入内容以 `*` 隐藏）。环境变量会在启动时作为默认值填入。

- 勾选「转写完成后启用 AI 润色」即可在转写后自动润色；
- 「仅润色已选文件的文本」用于处理已有 txt（也可以直接在文件对话框里选 `.txt`）；
- 提示词模板里的 `{text}` 会被替换为正文，模板中出现 JSON 花括号不会报错；
- 文本按 2000 字左右分块，单次 `max_tokens=4096`，网络超时 `(10, 120)` 秒，429/500/502/503/504 最多重试 2 次；
- 任一块失败或 `finish_reason=length` 时不会写入残缺结果，未润色的 txt 保留。

润色结果：

- 未指定输出目录：源 txt 同目录的 `<源文本名>_polished.txt`，例如 `lecture_mp4_polished.txt`；
- 指定输出目录：`<源文本名>_<文本路径短哈希>_polished.txt`，避免不同目录的同名文件互相覆盖。如果源 txt 本身来自“指定输出目录”的转写结果（文件名已含源路径哈希），会再追加一层文本路径哈希，例如 `lecture_47f201d4_5655b112_polished.txt`。

### 命令行批量润色

```bash
python media-agent.py 某目录 -o 润色输出 --recursive
# 或
video-text-master-polish 某目录/a.txt --output 润色输出
```

Key 同样读取 `SILICONFLOW_API_KEY`，也可以用 `--api-key`。返回码：0 全部成功，1 有失败，2 参数/Key 错误。

## 可选：下载 B 站合集

依赖与本机 Chrome：

```bash
pip install -r requirements-download.txt
```

用法：

```bash
python down.py "https://space.bilibili.com/<mid>/channel/collectiondetail?sid=<合集id>" -o downloads
# 或安装后
video-text-master-download "https://space.bilibili.com/<mid>/channel/collectiondetail?sid=<合集id>"
```

可选参数：`--quality best|<画质id>`、`--page-size`、`--login-timeout`、`--fresh-login`、`--credentials`。

行为说明：

- 从 URL 解析 UP 主 mid 和合集 sid，不再写死任何账号或合集；
- 首次运行会打开 Chrome 等待登录，轮询 Cookie 直到拿到 `SESSDATA/bili_jct`（默认最多 120 秒）；
- 凭证保存在用户配置目录，而不是当前目录：
  - Windows：`%APPDATA%\video-text-master\bilibili_credentials.txt`
  - macOS：`~/Library/Application Support/video-text-master/bilibili_credentials.txt`
  - Linux：`$XDG_CONFIG_HOME`（默认 `~/.config`）`/video-text-master/bilibili_credentials.txt`
  - 写入使用原子替换；默认配置目录（或本次新建的目录）会尽力收紧为 `0700`，文件为 `0600`，`--credentials` 指向的已有父目录不会被改动（Windows 上 `chmod` 的权限语义有限，如需更强保护请配合系统加密或凭据管理器）；
- 下载用 `asyncio.create_subprocess_exec` 传参数列表，不经过 shell，URL 中的 `&` 等字符不会被解释；
- 先写 `.part.mp4`，ffmpeg 返回码为 0 且 ffprobe 可用时通过时长校验后再原子改名；没有 ffprobe 时退化为检查文件大小；
- 文件名为 `<清洗后的标题>_<bvid>.mp4`，同一合集里标题相同或清洗后相同的不同视频不会互相覆盖；
- 已存在的文件会先校验，损坏则重新下载；
- 单个视频失败会继续后面的视频，最后汇总；有失败时退出码为 1；
- 日志会去掉 URL 查询参数，避免泄露带签名的下载地址。

请只下载你有权保存和使用的视频，并遵守 B 站的服务条款。

## 打包成 Windows 应用

```bash
pip install -r requirements.txt -r requirements-build.txt
python build_exe.py
```

- 打包前把 `ffmpeg.exe`（建议同时放 `ffprobe.exe`）放到项目根目录，或让它们在 PATH 中；脚本找不到时会给出提示并退出；
- 输出在 `dist/视频文本转换大师/`，PyInstaller 6 会把随包文件放进 `_internal/`，运行时会自动在该目录查找 ffmpeg；
- `--copy-metadata` 只对已安装的发行名生成；缺少某个元数据项不会单独导致构建失败；
- 当前脚本面向 Windows；macOS/Linux 需自行确认 PyInstaller 的窗口/图标等参数（`--add-data` 分隔符已按平台自动选择）。

### ffmpeg 许可证

仓库不包含 ffmpeg 二进制。请从 <https://ffmpeg.org/download.html> 获取构建，并遵守其许可证：优先选择 LGPL 构建；如果分发 GPL 构建，需要同时满足 GPL 的源码提供等义务。README 与发布页应注明所用 ffmpeg 的版本、许可证和源码地址。

## 测试

测试只覆盖可离线的纯逻辑，不需要 torch、whisper、ffmpeg、GPU 或网络：

```bash
pip install -r requirements-dev.txt
python -m pytest -q tests
```

从工作区根目录运行同样可以（测试会自动把仓库目录加入 `sys.path`）：

```bash
python -m pytest -q repos/video-text-master/tests
```

覆盖内容包括：扩展名/路径与输出目录哈希、分块与模板替换（含纯标点输入）、原子写入、ffmpeg 参数与失败清理、CPU/CUDA 选择、模型缓存、润色分块/重试/截断保护/空分块、任务编排与失败统计、B 站 URL/凭证/分页/画质选择、下载子进程成功/非零退出/校验失败/取消/原子改名、打包参数等。CI 配置见 `.github/workflows/ci.yml`（Python 3.10 与 3.12）。

## 项目结构

```
video_text_master/
  core.py           纯函数：路径、分块、原子写入、ffmpeg 参数
  media.py          ffmpeg 抽音轨、ffprobe 时长校验
  transcribe.py     Whisper 延迟导入、CPU 回退、模型缓存
  polish.py         SiliconFlow 客户端：分块、超时、重试
  pipeline.py       与界面无关的批量任务编排
  gui.py            Tkinter 界面（工作线程只投递队列）
  cli.py            图形界面入口
  polish_cli.py     批量润色命令行
  download.py       B 站下载逻辑
  download_cli.py   下载命令行
media-process.py    兼容入口：GUI
media-agent.py      兼容入口：批量润色
down.py             兼容入口：B 站下载
build_exe.py        PyInstaller 打包脚本（唯一打包配置）
pyproject.toml      包元数据与 console scripts
requirements*.txt   运行 / 下载 / 打包 / 测试依赖
tests/              pytest 离线测试
.github/workflows/  CI
docs/               流程图与真实界面截图
index.html          静态介绍页
```

## 隐私说明

- 默认转写全程本地，音视频不上传；
- 只有启用 AI 润色时，转写文本才会发送到你配置的 SiliconFlow 接口；
- API Key 由环境变量或界面输入提供，程序不会把它写入仓库或配置文件；
- B 站 Cookie 属于账号登录凭证，只保存在当前用户的配置目录，请勿分享或提交；
- 仓库不包含任何密钥。

## 已知限制

- 只导出纯文本，不生成 SRT/时间戳，也不做说话人分离；
- 转写质量取决于音质、语言和模型大小；
- 打包脚本目前只针对 Windows。

## 贡献与变更

见 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CHANGELOG.md](CHANGELOG.md)。

## License

[MIT](LICENSE) © 2026 kylin-feng

---

如果它帮你把一段视频快速变成了文字，点个 Star 支持一下。

[![Star](https://img.shields.io/github/stars/kylin-feng/video-text-master?style=social)](https://github.com/kylin-feng/video-text-master)

ffmpeg 及其构建产物遵循其自身许可证，不在此 MIT 授权范围内。