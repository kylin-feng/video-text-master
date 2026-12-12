# Video Text Master · 视频文本转换大师

> 本地把视频、音频转成文字：ffmpeg 抽音轨，Whisper 转写，可选大模型润色，全程不上传云端。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Whisper](https://img.shields.io/badge/ASR-OpenAI%20Whisper-412991)](https://github.com/openai/whisper)
[![ffmpeg](https://img.shields.io/badge/Media-ffmpeg-007808?logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![License](https://img.shields.io/badge/License-MIT-orange.svg)](LICENSE)

![视频文本转换大师](docs/preview.png)

做视频、做课程、做访谈的人都有同一个麻烦：素材是音视频，但真正要用的东西是文字。这个工具把「视频 → 文字」做成一个本地桌面应用：选文件、点开始，剩下的抽音轨、转写、整理、导出都自动完成。

## 功能

- **本地转写**：音视频不出本机，适合课程、访谈、会议等不方便上传的素材。
- **Whisper 多模型**：tiny / base / small / medium / large，按显卡和精度自己选。
- **GPU 加速**：自动检测 CUDA，RTX 显卡可以跑更快的转写。
- **批量处理**：一次选多个文件，排队转写。
- **AI 润色（可选）**：接 SiliconFlow 的 Qwen 接口，把口语转写整理成通顺文本；不填 Key 也能只用本地转写。
- **导出文本**：转写结果直接保存为 txt，方便再加工。
- **视频下载（可选）**：附带 B 站视频下载脚本，凭本地登录态下载素材。

![工作流程](docs/flow.png)

## 快速开始

### 1. 安装 ffmpeg

Windows 把 `ffmpeg.exe` 放到项目根目录，或加入 PATH；macOS / Linux：

```bash
brew install ffmpeg          # macOS
sudo apt install ffmpeg      # Ubuntu
```

### 2. 安装依赖

```bash
git clone https://github.com/kylin-feng/video-text-master.git
cd video-text-master
pip install -r requirements.txt
```

> 有 NVIDIA 显卡时，建议按 CUDA 版本安装对应 PyTorch，转写速度会快很多。

### 3. 启动

```bash
python media-process.py
```

在界面里选择视频文件、Whisper 模型和输出目录，点「开始转换」。

## 可选：AI 润色

不填 Key 时只用本地 Whisper 转写。要用大模型润色，设置环境变量：

```bash
export SILICONFLOW_API_KEY=sk-xxxx     # macOS / Linux
setx SILICONFLOW_API_KEY "sk-xxxx"     # Windows
```

然后在界面里填入同一个 Key。

## 可选：下载 B 站视频

`down.py` 通过本地浏览器登录态获取 Cookie，下载视频作为转写素材。Cookie 只保存在本地 `bilibili_credentials.txt`，该文件已加入 `.gitignore`，不会提交。

```bash
python down.py
```

## 打包成 exe

```bash
python setup.py
```

使用 PyInstaller 生成 `视频文本转换大师` 文件夹版应用，`ffmpeg.exe` 会一起打进去。

## 项目结构

```
media-process.py     主程序：Tkinter 界面 + ffmpeg + Whisper
media-agent.py       可选：调用大模型润色文本
down.py              可选：B 站视频下载
index.html           产品介绍页
setup.py             PyInstaller 打包脚本
docs/                README 图片
```

## 隐私说明

- 转写在本地完成，音视频不上传。
- 只有启用 AI 润色时，转写文本才会发送到你配置的大模型接口。
- 下载 Cookie、API Key 都只存在本地，不会写进仓库。

## License

[MIT](LICENSE) © 2026 kylin-feng