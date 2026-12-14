# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

## [1.0.1] - 2026-12-14

### Added

- 新增 `video_text_master` 包：核心逻辑、界面、命令行、下载逻辑拆分，GUI 可脱离重依赖测试。
- 新增 `tests/` 离线 pytest 测试，覆盖路径/输出目录哈希/分块（含纯标点）/原子写入/ffmpeg 参数/转写/润色/下载子进程与取消/打包参数。
- 新增 `.github/workflows/ci.yml`，Python 3.10 与 3.12 运行测试。
- 新增 `pyproject.toml` 与 console scripts：`video-text-master`、`video-text-master-polish`、`video-text-master-download`。
- 新增 `CONTRIBUTING.md`、`CHANGELOG.md`、`docs/flow.svg`。
- 界面新增 Whisper 模型下拉框、输出目录选择、取消按钮。

### Changed

- 音频输入（mp3/wav/m4a/flac 等）现在可以在界面选择和文件夹扫描。
- 中间音频使用应用专属的 `<stem>_<ext>.asr.wav`（仅视频输入；音频输入直接送 Whisper），避免二次重采样、强制 AAC 转码以及占用用户同名 WAV。
- 润色文本按约 2000 字分块，`max_tokens` 提高到 4096，并检查 `finish_reason`。
- 打包脚本从 `setup.py` 改为 `build_exe.py`，成为唯一打包配置；移除重复的 `.spec`。
- `requirements.txt` 拆分出下载/打包/测试依赖；移除未使用的 `ffmpeg-python`。
- README 按实际实现重写：CPU 回退、模型选择、输出目录、音频扩展名、测试与打包步骤。

### Fixed

- 工作线程不再直接操作 Tk 控件，日志/进度经队列回到主线程。
- 切换模型不再每次转写都重新加载权重；同一模型/设备只加载一次。
- 无 CUDA 时不再拒绝启动，自动回退 CPU，fp16 仅在 CUDA 开启。
- 抽音轨和下载都改为临时文件 + 校验 + 原子替换，失败不会留下半截文件。
- ffmpeg/ffprobe 缺失、非 UTF-8 stderr、下载子进程失败都有明确提示。
- 润色接口增加 `(10, 120)` 超时、429/500/502/503/504 退避重试、空内容/截断保护；失败保留原文。
- API Key 输入框默认空、掩码显示、读取 `SILICONFLOW_API_KEY`，并拒绝占位符。
- 提示词模板读取控件实际内容，并改用字符串替换，模板含 JSON 花括号不再 KeyError。
- B 站下载不再写死 URL/UID，新增 `--url/-o/--quality`；凭证移到用户配置目录并收紧权限。
- B 站凭证解析支持值中含 `=`、空行与注释；损坏时给出明确错误。
- B 站下载使用参数列表调用 ffmpeg（不经 shell），并传入登录凭证；分页获取合集视频。
- B 站下载单个失败不中断批次，有失败时退出码为 1，日志去掉带签名的查询参数。
- 打包 `--copy-metadata` 改用真实发行名（`openai-whisper` 等），缺失的元数据自动跳过。
- 打包时自动定位 ffmpeg/ffprobe，使用绝对路径与平台分隔符。
- 输出文件命名避免覆盖用户文件：中间音频固定使用应用专属 `.asr.wav`，同 stem 多扩展名输入附带源扩展名，指定输出目录时追加源路径哈希；批量开始前检查生成目标与输入文件是否重合；B 站下载文件名追加 bvid。
- 批量处理统计成功/失败/润色失败，不再无条件报告全部完成。
- `.gitignore` 补充 `polish/`、`.pytest_cache/`、`.venv/` 等。

## [1.0.0] - 初始版本

- Tkinter 界面 + ffmpeg + Whisper 的本地视频转文字工具，可选 SiliconFlow 润色。
- 附带 B 站合集下载脚本与静态介绍页。