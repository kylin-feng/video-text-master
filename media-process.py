import ffmpeg
import whisper
import os
from pathlib import Path
import torch
import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext
import threading
import sys
import requests


def check_cuda_availability(log_func=print):
    """
    检查 CUDA 环境
    """
    log_func("\n=== CUDA 环境检查 ===")
    try:
        log_func(f"PyTorch 版本: {torch.__version__}")
        log_func(f"CUDA 是否可用: {torch.cuda.is_available()}")
        if torch.cuda.is_available():
            log_func(f"当前 CUDA 版本: {torch.version.cuda}")
            log_func(f"当前使用的 GPU: {torch.cuda.get_device_name(0)}")
            log_func(f"GPU 数量: {torch.cuda.device_count()}")
            log_func(f"当前显存使用情况: {torch.cuda.memory_allocated(0)/1024**2:.2f}MB")
            log_func(f"显存总量: {torch.cuda.get_device_properties(0).total_memory/1024**2:.2f}MB")
            log_func("CUDA 环境检查通过！")
            return True
        else:
            log_func("\nCUDA 不可用，对于 RTX 4060 Ti 的配置建议：")
            log_func("1. 确保已安装最新的 NVIDIA 驱动")
            log_func("2. 安装 CUDA 12.x 版本")
            log_func("3. 使用以下命令安装对应的 PyTorch：")
            log_func("   pip3 install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121")
            log_func("\n验证步骤：")
            log_func("1. 运行 'nvidia-smi' 检查 GPU 状态和驱动版本")
            log_func("2. 运行 'nvcc --version' 检查 CUDA 版本")
            log_func("3. 在 Python 中运行:")
            log_func("   import torch")
            log_func("   print(torch.cuda.is_available())")
            log_func("   print(torch.cuda.get_device_name(0))")
            return False
    except Exception as e:
        log_func(f"检查 CUDA 环境时发生错误: {str(e)}")
        return False


def extract_audio(video_path, output_path, log_func=print):
    """
    使用 ffmpeg 从视频中提取音频
    Args:
        video_path: 输入视频路径
        output_path: 输出音频路径
    """
    # 确保输入文件存在
    if not os.path.exists(video_path):
        log_func(f"错误：输入文件不存在: {video_path}")
        return False

    try:
        # 使用绝对路径
        video_path = os.path.abspath(video_path)
        output_path = os.path.abspath(output_path)

        log_func(f"处理文件: {video_path}")
        log_func(f"输出到: {output_path}")

        stream = ffmpeg.input(video_path)
        stream = ffmpeg.output(stream, output_path, acodec='aac', ab='192k')

        # 添加详细日志
        log_func("开始提取音频...")
        ffmpeg.run(stream, overwrite_output=True, capture_stderr=True)
        log_func(f"音频提取成功: {output_path}")
        return True
    except ffmpeg.Error as e:
        log_func(f"音频提取失败: {str(e)}")
        if e.stderr:
            log_func(f"FFmpeg 错误输出: {e.stderr.decode()}")
        return False
    except Exception as e:
        log_func(f"发生未知错误: {str(e)}")
        return False


def transcribe_audio(audio_path, output_path, log_func=print):
    """
    使用 whisper 进行语音识别，强制使用GPU
    Args:
        audio_path: 输入音频路径
        output_path: 输出文本路径
    """
    if not os.path.exists(audio_path):
        log_func(f"错误：音频文件不存在: {audio_path}")
        return False

    try:
        log_func("检查 CUDA 是否可用...")
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("未检测到可用的 CUDA 设备，请确保已安装 CUDA 并且有可用的 GPU")
        
        device = "cuda"  # 强制使用 CUDA
        log_func(f"使用设备: {device}")

        log_func("加载 Whisper 模型...")
        model = whisper.load_model("medium", device=device)

        log_func("开始转录音频...")
        result = model.transcribe(audio_path, fp16=True)  # 强制使用 FP16

        # 确保输出目录存在
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(result["text"])

        log_func(f"语音识别完成，结果保存至: {output_path}")
        return True
    except Exception as e:
        log_func(f"语音识别失败: {str(e)}")
        return False


def process_video(video_path, log_func=print):
    """
    处理视频的主函数
    Args:
        video_path: 输入视频路径
    """
    try:
        # 转换为 Path 对象并规范化路径
        video_path = Path(video_path).resolve()
        log_func(f"视频完整路径: {video_path}")

        if not video_path.exists():
            log_func(f"错误：视频文件不存在: {video_path}")
            return False

        # 创建输出目录
        video_dir = video_path.parent
        video_name = video_path.stem

        # 修改音频输出格式为 .m4a
        audio_path = video_dir / f"{video_name}.m4a"
        text_path = video_dir / f"{video_name}.txt"

        log_func("\n=== 开始处理视频 ===")
        log_func(f"输入文件: {video_path}")
        log_func(f"音频输出: {audio_path}")
        log_func(f"文本输出: {text_path}\n")

        # 1. 检查并提取音频
        if audio_path.exists():
            log_func(f"音频文件已存在，跳过提取步骤: {audio_path}")
        else:
            if not extract_audio(str(video_path), str(audio_path), log_func):
                return False

        # 2. 语音识别
        if not transcribe_audio(str(audio_path), str(text_path), log_func):
            return False

        log_func("\n=== 处理完成！===")
        return True

    except Exception as e:
        log_func(f"处理过程中发生错误: {str(e)}")
        return False


def process_videos(video_paths, log_func=print):
    """
    批量处理视频的函数
    Args:
        video_paths: 视频路径列表
    """
    log_func(f"\n=== 开始批量处理，共 {len(video_paths)} 个文件 ===")
    
    for index, video_path in enumerate(video_paths, 1):
        log_func(f"\n处理第 {index}/{len(video_paths)} 个文件")
        process_video(video_path, log_func)


class VideoTranscriptionGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("视频文本转换大师 V1.0")
        self.root.geometry("750x900")
        
        # 添加配置变量
        self.api_key = tk.StringVar(value="sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
        self.model_name = tk.StringVar(value="Qwen/Qwen2.5-72B-Instruct-128K")
        self.prompt_template = tk.StringVar(value="""请将以下文本进行口语化润色，使其更加自然流畅，易于理解，
但保持原有的主要意思不变。请直接返回润色后的文本，不需要其他解释：

{text}""")
        self.enable_polish = tk.BooleanVar(value=False)  # 添加AI润色开关
        
        # 创建主框架
        self.main_frame = ttk.Frame(root, padding="10")
        self.main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 创建控件
        self.setup_ui()
        
        # 初始化变量
        self.processing = False
        self.selected_files = []
        
    def setup_ui(self):
        # 配置区域
        config_frame = ttk.LabelFrame(self.main_frame, text="AI配置", padding="10")
        config_frame.grid(row=0, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        config_frame.columnconfigure(1, weight=1)  # 让第二列自动扩展
        
        # AI润色开关 - 独立行
        ttk.Checkbutton(config_frame, text="启用AI润色", variable=self.enable_polish).grid(
            row=0, column=0, columnspan=2, padx=5, pady=5, sticky=tk.W
        )
        
        # API密钥输入框
        ttk.Label(config_frame, text="API密钥:").grid(row=1, column=0, padx=5, pady=5, sticky=tk.W)
        ttk.Entry(config_frame, textvariable=self.api_key).grid(
            row=1, column=1, padx=5, pady=5, sticky=(tk.W, tk.E)
        )
        
        # 模型名称输入框
        ttk.Label(config_frame, text="模型名称:").grid(row=2, column=0, padx=5, pady=5, sticky=tk.W)
        ttk.Entry(config_frame, textvariable=self.model_name).grid(
            row=2, column=1, padx=5, pady=5, sticky=(tk.W, tk.E)
        )
        
        # 提示词模板
        ttk.Label(config_frame, text="提示词模板:").grid(row=3, column=0, padx=5, pady=5, sticky=tk.W)
        prompt_text = tk.Text(config_frame, height=4, width=50)
        prompt_text.grid(row=3, column=1, padx=5, pady=5, sticky=(tk.W, tk.E))
        prompt_text.insert('1.0', self.prompt_template.get())
        
        # AI润色按钮
        ttk.Button(config_frame, text="单独进行AI润色", command=self.polish_selected_files).grid(
            row=4, column=0, columnspan=2, pady=10
        )
        
        # 文件选择区域
        file_frame = ttk.LabelFrame(self.main_frame, text="文件选择", padding="10")
        file_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        file_frame.columnconfigure(0, weight=1)
        file_frame.rowconfigure(0, weight=1)
        
        # 添加带滚动条的文件列表
        file_list_frame = ttk.Frame(file_frame)
        file_list_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        file_list_frame.columnconfigure(0, weight=1)
        file_list_frame.rowconfigure(0, weight=1)
        
        self.file_list = tk.Listbox(file_list_frame, height=6)
        scrollbar = ttk.Scrollbar(file_list_frame, orient="vertical", command=self.file_list.yview)
        self.file_list.configure(yscrollcommand=scrollbar.set)
        
        self.file_list.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        
        # 按钮区域
        btn_frame = ttk.Frame(self.main_frame)
        btn_frame.grid(row=2, column=0, columnspan=2, pady=10)
        
        button_style = {'width': 15, 'padding': 5}
        ttk.Button(btn_frame, text="选择文件", command=self.select_files, **button_style).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="选择文件夹", command=self.select_folder, **button_style).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="清空列表", command=self.clear_files, **button_style).pack(side=tk.LEFT, padx=5)
        self.process_btn = ttk.Button(btn_frame, text="开始处理", command=self.start_processing, **button_style)
        self.process_btn.pack(side=tk.LEFT, padx=5)
        
        # 进度显示区域
        progress_frame = ttk.LabelFrame(self.main_frame, text="处理进度", padding="10")
        progress_frame.grid(row=3, column=0, columnspan=2, sticky=(tk.W, tk.E), padx=5, pady=5)
        progress_frame.columnconfigure(0, weight=1)
        
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=5, pady=5)
        
        # 日志显示区域
        log_frame = ttk.LabelFrame(self.main_frame, text="处理日志", padding="10")
        log_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=15, wrap=tk.WORD)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 配置主框架的列权重
        self.main_frame.columnconfigure(0, weight=1)
        self.main_frame.rowconfigure(4, weight=1)  # 让日志区域可以垂直扩展
        
    def select_files(self):
        files = filedialog.askopenfilenames(
            title="选择视频文件",
            filetypes=[("视频文件", "*.mp4 *.avi *.mkv *.mov")]
        )
        self.add_files(files)
        
    def select_folder(self):
        folder = filedialog.askdirectory(title="选择包含视频的文件夹")
        if folder:
            video_extensions = ('.mp4', '.avi', '.mkv', '.mov')
            files = [os.path.join(folder, f) for f in os.listdir(folder)
                    if f.lower().endswith(video_extensions)]
            self.add_files(files)
            
    def add_files(self, files):
        for file in files:
            if file not in self.selected_files:
                self.selected_files.append(file)
                self.file_list.insert(tk.END, os.path.basename(file))
                
    def clear_files(self):
        self.selected_files.clear()
        self.file_list.delete(0, tk.END)
        
    def log(self, message):
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        
    def start_processing(self):
        if not self.selected_files:
            self.log("请先选择要处理的视频文件！")
            return
            
        if not check_cuda_availability(self.log):
            self.log("CUDA 环境检查未通过，无法继续处理！")
            return
            
        if not self.processing:
            self.processing = True
            self.process_btn.configure(state='disabled')
            threading.Thread(target=self.process_files, daemon=True).start()
            
    def process_files(self):
        try:
            total_files = len(self.selected_files)
            for i, video_path in enumerate(self.selected_files, 1):
                self.log(f"\n正在处理: {os.path.basename(video_path)} ({i}/{total_files})")
                self.progress_var.set((i-1) / total_files * 100)
                
                # 1. 视频转文字
                if process_video(video_path, self.log):
                    self.log(f"视频转文字成功: {os.path.basename(video_path)}")
                    
                    # 2. 如果启用了AI润色，则进行润色
                    if self.enable_polish.get():
                        txt_path = Path(video_path).parent / f"{Path(video_path).stem}.txt"
                        if txt_path.exists():
                            self.log("开始AI润色...")
                            if self.polish_text(txt_path):
                                self.log("AI润色完成")
                            else:
                                self.log("AI润色失败")
                else:
                    self.log(f"文件处理失败: {os.path.basename(video_path)}")
                    
            self.progress_var.set(100)
            self.log("\n所有文件处理完成！")
            
        except Exception as e:
            self.log(f"处理过程中发生错误: {str(e)}")
        finally:
            self.processing = False
            self.process_btn.configure(state='normal')

    def polish_selected_files(self):
        """单独处理AI润色功能"""
        if not self.selected_files:
            self.log("请先选择要处理的文件！")
            return
            
        if not self.api_key.get().strip():
            self.log("请先配置API密钥！")
            return
            
        threading.Thread(target=self.process_polish_files, daemon=True).start()

    def process_polish_files(self):
        """批量处理AI润色"""
        try:
            total_files = len(self.selected_files)
            for i, file_path in enumerate(self.selected_files, 1):
                txt_path = Path(file_path).parent / f"{Path(file_path).stem}.txt"
                if not txt_path.exists():
                    self.log(f"跳过 {os.path.basename(file_path)}: 未找到对应的文本文件")
                    continue
                    
                self.log(f"\n正在润色: {os.path.basename(txt_path)} ({i}/{total_files})")
                self.progress_var.set((i-1) / total_files * 100)
                
                if self.polish_text(txt_path):
                    self.log("润色完成")
                else:
                    self.log("润色失败")
                    
            self.progress_var.set(100)
            self.log("\n所有文件润色完成！")
            
        except Exception as e:
            self.log(f"处理过程中发生错误: {str(e)}")

    def polish_text(self, txt_path):
        """AI润色处理"""
        try:
            # 读取文本
            with open(txt_path, 'r', encoding='utf-8') as f:
                original_text = f.read().strip()

            # 准备API调用
            url = "https://api.siliconflow.cn/v1/chat/completions"
            
            prompt = self.prompt_template.get().format(text=original_text)
            
            payload = {
                "model": self.model_name.get(),
                "messages": [
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                "stream": False,
                "max_tokens": 2048,
                "temperature": 0.7,
                "top_p": 0.7,
                "top_k": 50,
                "frequency_penalty": 0.5,
                "response_format": {"type": "text"}
            }
            
            headers = {
                "Authorization": f"Bearer {self.api_key.get()}",
                "Content-Type": "application/json"
            }
            
            # 调用API
            response = requests.post(url, json=payload, headers=headers)
            response.raise_for_status()
            result = response.json()
            polished_text = result['choices'][0]['message']['content'].strip()
            
            # 保存润色后的文本到单独的目录
            polish_dir = Path("./polish")
            polish_dir.mkdir(exist_ok=True)
            output_path = polish_dir / f"{txt_path.stem}_polished.txt"
            
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(polished_text)
                
            return True
            
        except Exception as e:
            self.log(f"AI润色失败: {str(e)}")
            return False


if __name__ == "__main__":
    root = tk.Tk()
    app = VideoTranscriptionGUI(root)
    root.mainloop()