"""Tkinter 桌面界面。

线程模型：工作线程只处理业务并通过 ``queue.Queue`` 投递日志/进度，
所有控件读写都在主线程的 ``after`` 轮询里完成。
"""

from __future__ import annotations

import os
import queue
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import __version__
from .core import (
    DEFAULT_MODEL,
    WHISPER_MODELS,
    collect_media_files,
    file_dialog_types,
    is_supported_media,
    is_valid_api_key,
)
from .pipeline import JobConfig, JobStats, run_job, text_path_for
from .polish import DEFAULT_POLISH_MODEL, DEFAULT_POLISH_TEMPLATE
from .transcribe import describe_cuda


class VideoTranscriptionGUI:
    poll_interval_ms = 100

    def __init__(self, root: tk.Tk, environ=None, start_poller: bool = True):
        self.root = root
        self.environ = os.environ if environ is None else environ
        self.selected_files: list[str] = []
        self._selected_keys: set[str] = set()
        self._queue: queue.Queue = queue.Queue()
        self._cancel_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._busy = False
        self._closing = False
        self._closed = False

        root.title(f"视频文本转换大师 V{__version__}")
        root.geometry("860x940")
        root.minsize(780, 760)

        self.api_key_var = tk.StringVar(value=self.environ.get("SILICONFLOW_API_KEY", "").strip())
        self.model_var = tk.StringVar(value=DEFAULT_MODEL)
        self.polish_model_var = tk.StringVar(value=DEFAULT_POLISH_MODEL)
        self.output_dir_var = tk.StringVar(value="")
        self.enable_polish_var = tk.BooleanVar(value=False)

        self.main_frame = ttk.Frame(root, padding="10")
        self.main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.main_frame.columnconfigure(0, weight=1)
        self.main_frame.rowconfigure(5, weight=1)

        self._build_ui()
        self._set_busy(False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if start_poller:
            root.after(self.poll_interval_ms, self._poll_queue)

    # ---------- 界面搭建 ----------

    def _build_ui(self) -> None:
        config_frame = ttk.LabelFrame(self.main_frame, text="AI 润色配置（可选）", padding="10")
        config_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=5, pady=5)
        config_frame.columnconfigure(1, weight=1)

        self.enable_polish_check = ttk.Checkbutton(
            config_frame,
            text="转写完成后启用 AI 润色（会把转写文本发送到 SiliconFlow）",
            variable=self.enable_polish_var,
        )
        self.enable_polish_check.grid(row=0, column=0, columnspan=2, padx=5, pady=(0, 5), sticky=tk.W)

        ttk.Label(config_frame, text="API 密钥:").grid(row=1, column=0, padx=5, pady=3, sticky=tk.W)
        self.api_key_entry = ttk.Entry(config_frame, textvariable=self.api_key_var, show="*")
        self.api_key_entry.grid(row=1, column=1, padx=5, pady=3, sticky=(tk.W, tk.E))

        ttk.Label(config_frame, text="润色模型:").grid(row=2, column=0, padx=5, pady=3, sticky=tk.W)
        self.polish_model_entry = ttk.Entry(config_frame, textvariable=self.polish_model_var)
        self.polish_model_entry.grid(row=2, column=1, padx=5, pady=3, sticky=(tk.W, tk.E))

        ttk.Label(config_frame, text="提示词模板:").grid(row=3, column=0, padx=5, pady=3, sticky=tk.NW)
        self.prompt_text = tk.Text(config_frame, height=4, width=60, wrap=tk.WORD)
        self.prompt_text.grid(row=3, column=1, padx=5, pady=3, sticky=(tk.W, tk.E))
        self.prompt_text.insert("1.0", DEFAULT_POLISH_TEMPLATE)

        self.polish_btn = ttk.Button(
            config_frame, text="仅润色已选文件的文本", command=self.polish_selected_files
        )
        self.polish_btn.grid(row=4, column=0, columnspan=2, pady=(8, 0))

        file_frame = ttk.LabelFrame(self.main_frame, text="文件列表", padding="10")
        file_frame.grid(row=1, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        file_frame.columnconfigure(0, weight=1)
        file_frame.rowconfigure(0, weight=1)

        self.file_list = tk.Listbox(file_frame, height=5, selectmode=tk.EXTENDED)
        scrollbar = ttk.Scrollbar(file_frame, orient="vertical", command=self.file_list.yview)
        self.file_list.configure(yscrollcommand=scrollbar.set)
        self.file_list.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))

        options_frame = ttk.LabelFrame(self.main_frame, text="输出设置", padding="10")
        options_frame.grid(row=2, column=0, sticky=(tk.W, tk.E), padx=5, pady=5)
        options_frame.columnconfigure(1, weight=1)

        ttk.Label(options_frame, text="Whisper 模型:").grid(row=0, column=0, padx=5, pady=3, sticky=tk.W)
        self.model_combo = ttk.Combobox(
            options_frame,
            textvariable=self.model_var,
            values=list(WHISPER_MODELS),
            state="readonly",
            width=12,
        )
        self.model_combo.grid(row=0, column=1, padx=5, pady=3, sticky=tk.W)

        ttk.Label(options_frame, text="输出目录:").grid(row=0, column=2, padx=5, pady=3, sticky=tk.W)
        self.output_entry = ttk.Entry(options_frame, textvariable=self.output_dir_var, width=40)
        self.output_entry.grid(row=0, column=3, padx=5, pady=3, sticky=(tk.W, tk.E))
        self.browse_btn = ttk.Button(options_frame, text="浏览...", command=self.choose_output_dir)
        self.browse_btn.grid(row=0, column=4, padx=5, pady=3)
        ttk.Label(
            options_frame,
            text="留空表示与源文件同目录；中间音频为 16kHz 单声道 WAV。",
            foreground="#666666",
        ).grid(row=1, column=0, columnspan=5, padx=5, pady=(2, 0), sticky=tk.W)

        btn_frame = ttk.Frame(self.main_frame)
        btn_frame.grid(row=3, column=0, pady=8)
        button_style = {"width": 14, "padding": 4}
        self.select_btn = ttk.Button(btn_frame, text="选择文件", command=self.select_files, **button_style)
        self.select_btn.pack(side=tk.LEFT, padx=4)
        self.folder_btn = ttk.Button(btn_frame, text="选择文件夹", command=self.select_folder, **button_style)
        self.folder_btn.pack(side=tk.LEFT, padx=4)
        self.clear_btn = ttk.Button(btn_frame, text="清空列表", command=self.clear_files, **button_style)
        self.clear_btn.pack(side=tk.LEFT, padx=4)
        self.process_btn = ttk.Button(btn_frame, text="开始处理", command=self.start_processing, **button_style)
        self.process_btn.pack(side=tk.LEFT, padx=4)
        self.cancel_btn = ttk.Button(btn_frame, text="取消", command=self.cancel_processing, **button_style)
        self.cancel_btn.pack(side=tk.LEFT, padx=4)

        progress_frame = ttk.LabelFrame(self.main_frame, text="处理进度", padding="10")
        progress_frame.grid(row=4, column=0, sticky=(tk.W, tk.E), padx=5, pady=5)
        progress_frame.columnconfigure(0, weight=1)
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_bar = ttk.Progressbar(
            progress_frame, variable=self.progress_var, maximum=100
        )
        self.progress_bar.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=5, pady=3)

        log_frame = ttk.LabelFrame(self.main_frame, text="处理日志", padding="10")
        log_frame.grid(row=5, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = scrolledtext.ScrolledText(log_frame, height=16, wrap=tk.WORD)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

    # ---------- 主线程操作 ----------

    def log(self, message: str) -> None:
        if self._closed:
            return
        self.log_text.insert(tk.END, str(message) + "\n")
        self.log_text.see(tk.END)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        readonly_state = "disabled" if busy else "readonly"
        for widget in (self.select_btn, self.folder_btn, self.clear_btn, self.browse_btn):
            widget.configure(state=state)
        self.process_btn.configure(state=state)
        self.polish_btn.configure(state=state)
        self.api_key_entry.configure(state=state)
        self.polish_model_entry.configure(state=state)
        self.enable_polish_check.configure(state=state)
        self.output_entry.configure(state=state)
        self.prompt_text.configure(state=state)
        self.model_combo.configure(state=readonly_state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def add_files(self, files) -> None:
        for raw in files:
            path = Path(raw)
            if not (is_supported_media(path) or path.suffix.lower() == ".txt"):
                continue
            try:
                key = os.path.normcase(str(path.resolve()))
            except OSError:
                key = os.path.normcase(str(path))
            if key in self._selected_keys:
                continue
            self._selected_keys.add(key)
            self.selected_files.append(str(path))
            self.file_list.insert(tk.END, path.name)

    def select_files(self) -> None:
        try:
            files = filedialog.askopenfilenames(
                title="选择音视频或文本文件",
                filetypes=file_dialog_types(),
            )
        except Exception as exc:
            self.log(f"打开文件对话框失败: {type(exc).__name__}: {exc}")
            return
        self.add_files(files)

    def select_folder(self) -> None:
        try:
            folder = filedialog.askdirectory(title="选择包含音视频的文件夹")
        except Exception as exc:
            self.log(f"打开文件夹对话框失败: {type(exc).__name__}: {exc}")
            return
        if not folder:
            return
        try:
            files = collect_media_files(folder)
        except OSError as exc:
            self.log(f"读取文件夹失败: {type(exc).__name__}: {exc}")
            return
        if not files:
            self.log("该文件夹中没有受支持的音视频文件。")
        self.add_files(files)

    def choose_output_dir(self) -> None:
        try:
            folder = filedialog.askdirectory(title="选择输出目录")
        except Exception as exc:
            self.log(f"打开文件夹对话框失败: {type(exc).__name__}: {exc}")
            return
        if folder:
            self.output_dir_var.set(folder)

    def clear_files(self) -> None:
        if self._busy:
            return
        self.selected_files.clear()
        self._selected_keys.clear()
        self.file_list.delete(0, tk.END)

    # ---------- 任务控制 ----------

    def _post(self, kind: str, payload) -> None:
        self._queue.put((kind, payload))

    def _post_log(self, message: str) -> None:
        self._post("log", message)

    def _post_progress(self, percent: float) -> None:
        self._post("progress", percent)

    def _poll_queue(self) -> None:
        if self._closed:
            return
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "progress":
                    self.progress_var.set(float(payload))
                elif kind == "done":
                    self._on_job_done(payload)
        except queue.Empty:
            pass
        if not self._closed:
            self.root.after(self.poll_interval_ms, self._poll_queue)

    def _snapshot_config(self, files: list[str], mode: str) -> JobConfig:
        return JobConfig(
            files=tuple(Path(f) for f in files),
            mode=mode,
            model_name=self.model_var.get().strip() or DEFAULT_MODEL,
            output_dir=os.path.expanduser(self.output_dir_var.get().strip()),
            api_key=self.api_key_var.get().strip(),
            polish_model=self.polish_model_var.get().strip() or DEFAULT_POLISH_MODEL,
            prompt_template=self.prompt_text.get("1.0", "end-1c"),
            enable_polish=(mode == "polish") or bool(self.enable_polish_var.get()),
        )

    def _begin_job(self, files: list[str], mode: str, title: str) -> None:
        if self._busy:
            self.log("已有任务正在进行，请等待完成或先取消。")
            return
        if not files:
            self.log("没有可处理的文件。")
            return
        config = self._snapshot_config(files, mode)
        self._cancel_event.clear()
        self.progress_var.set(0)
        self._set_busy(True)
        self.log(f"\n=== {title}，共 {len(files)} 个文件 ===")
        self._worker = threading.Thread(
            target=self._worker_main,
            args=(config,),
            name="video-text-master-worker",
            daemon=True,
        )
        self._worker.start()

    def start_processing(self) -> None:
        if self._busy:
            self.log("已有任务正在进行，请等待完成或先取消。")
            return
        files = [f for f in self.selected_files if is_supported_media(f)]
        skipped = len(self.selected_files) - len(files)
        if skipped:
            self.log(f"已跳过 {skipped} 个非音视频文件。")
        if not files:
            self.log("请先选择要处理的音视频文件！")
            return
        if self.enable_polish_var.get() and not is_valid_api_key(self.api_key_var.get()):
            if not messagebox.askyesno(
                "AI 润色",
                "当前 API Key 未配置或仍是占位符，本次只会进行本地转写。\n是否继续？",
            ):
                return
        self._begin_job(files, "transcribe", "开始转写")

    def polish_selected_files(self) -> None:
        if self._busy:
            self.log("已有任务正在进行，请等待完成或先取消。")
            return
        if not is_valid_api_key(self.api_key_var.get()):
            self.log("请先配置有效的 API 密钥（也可用 SILICONFLOW_API_KEY 环境变量）。")
            return
        output_dir = os.path.expanduser(self.output_dir_var.get().strip()) or None
        files = []
        for item in self.selected_files:
            if text_path_for(item, output_dir).is_file():
                files.append(item)
        missing = len(self.selected_files) - len(files)
        if missing:
            self.log(f"有 {missing} 个文件未找到对应文本，已跳过。")
        if not files:
            self.log("没有找到可润色的文本文件。请先完成转写，或直接选择 .txt 文件。")
            return
        self._begin_job(files, "polish", "开始 AI 润色")

    def cancel_processing(self) -> None:
        if self._busy:
            self._cancel_event.set()
            self.log("正在取消，等待当前步骤结束...")

    def _worker_main(self, config: JobConfig) -> None:
        stats = JobStats(total=len(config.files))
        try:
            self._post("log", describe_cuda())
            stats = run_job(
                config,
                log_func=self._post_log,
                cancel_event=self._cancel_event,
                progress_func=self._post_progress,
            )
        except Exception:
            self._post("log", "任务异常：\n" + traceback.format_exc())
        finally:
            self._post("done", stats)

    def _on_job_done(self, stats: JobStats) -> None:
        self._worker = None
        self._set_busy(False)
        if not stats.cancelled:
            self.progress_var.set(100)
        self.log("\n" + stats.summary())
        self._cancel_event.clear()

    def on_close(self) -> None:
        if self._busy and self._worker is not None and self._worker.is_alive():
            if not messagebox.askyesno("退出", "任务仍在进行，确定取消并退出吗？"):
                return
            self._closing = True
            self._cancel_event.set()
            self.log("正在取消任务并退出...")
            self.root.after(200, self._wait_and_destroy)
            return
        self._destroy()

    def _wait_and_destroy(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            self.root.after(200, self._wait_and_destroy)
            return
        self._destroy()

    def _destroy(self) -> None:
        self._closed = True
        try:
            self.root.destroy()
        except tk.TclError:
            pass