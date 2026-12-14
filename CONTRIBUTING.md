# 贡献指南

感谢你愿意改进视频文本转换大师。提交前请先阅读本文件，尽量让改动可测试、可回滚。

## 开发环境

```bash
git clone https://github.com/kylin-feng/video-text-master.git
cd video-text-master
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

只有需要实际转写时才要求 ffmpeg 与 Whisper 权重；单元测试不需要 torch、whisper、ffmpeg、GPU 或网络。

## 运行测试

```bash
python -m pytest -q tests
```

从工作区根目录：

```bash
python -m pytest -q repos/video-text-master/tests
```

提交前还建议做一次语法检查：

```bash
python -m compileall -q video_text_master build_exe.py media-process.py media-agent.py down.py
```

## 代码约定

- 纯逻辑放 `video_text_master/core.py`、`pipeline.py`，不要在模块顶层导入 torch / whisper / selenium；重依赖在函数内延迟导入。
- 外部命令一律使用参数列表（`subprocess` / `asyncio.create_subprocess_exec`），禁止拼接 shell 字符串。
- 输出文件先写同目录临时文件再 `os.replace`，失败要清理临时文件。
- GUI 工作线程不得直接操作 Tk 控件；通过 `queue.Queue` 投递，主线程 `after` 消费。
- 网络请求必须带超时；重试要有限次并退避。
- 不要把密钥、Cookie、带签名的 URL 写进日志或仓库。
- 新增文件类型时同时更新 `core.py`、README 和测试。

## 分支与提交

- 从 `main` 新建分支：`fix/...`、`feat/...`、`docs/...`。
- 一个提交只做一件事，提交信息用中文或英文均可，建议采用 Conventional Commits：
  - `fix: 修复 ffmpeg 缺失时的错误提示`
  - `feat: 支持选择输出目录`
  - `test: 补充润色分块测试`
  - `docs: 更新安装说明`
- 不要提交 `dist/`、`build/`、`downloads/`、`polish/`、模型权重、ffmpeg 二进制或任何凭证。

## PR 检查清单

- [ ] `python -m pytest -q tests` 通过
- [ ] `python -m compileall -q ...` 通过
- [ ] 新增/修改的行为有对应测试
- [ ] README / docstring / 帮助文本与实际行为一致
- [ ] 没有新增密钥、Cookie、个人信息或大体积二进制
- [ ] 如果改了打包参数，说明是否在干净环境验证过

## 报告问题

请提供：

- 操作系统与 Python 版本
- 是否安装了 CUDA 版 torch，`torch.cuda.is_available()` 的结果
- ffmpeg 版本（`ffmpeg -version`）
- 完整错误日志（请先去掉 URL 查询参数、API Key、Cookie）