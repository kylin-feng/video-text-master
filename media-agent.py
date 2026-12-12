import os
from pathlib import Path
import json
import requests

def read_text_file(file_path):
    """
    读取文本文件
    Args:
        file_path: 文本文件路径
    Returns:
        文本内容
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return f.read().strip()
    except Exception as e:
        print(f"读取文件失败: {str(e)}")
        return None

def polish_text(text):
    """
    调用大模型API进行文本润色
    Args:
        text: 原始文本
    Returns:
        润色后的文本
    """
    url = "https://api.siliconflow.cn/v1/chat/completions"
    
    prompt = f"""请将以下文本进行口语化润色，使其更加自然流畅，易于理解，
但保持原有的主要意思不变。请直接返回润色后的文本，不需要其他解释：

{text}"""
    
    payload = {
        "model": "Qwen/Qwen2.5-72B-Instruct-128K",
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
        "Authorization": f"Bearer {os.getenv('SILICONFLOW_API_KEY', '')}",
        "Content-Type": "application/json"
    }
    
    try:
        response = requests.post(url, json=payload, headers=headers)
        response.raise_for_status()
        result = response.json()
        return result['choices'][0]['message']['content'].strip()
    except Exception as e:
        print(f"API调用失败: {str(e)}")
        return None

def process_text(input_path):
    """
    处理文本的主函数
    Args:
        input_path: 输入文本路径
    """
    try:
        # 转换为 Path 对象并规范化路径
        input_path = Path(input_path).resolve()
        print(f"输入文件路径: {input_path}")

        if not input_path.exists():
            print(f"错误：输入文件不存在: {input_path}")
            return

        # 创建 result 目录
        result_dir = Path("./result")
        result_dir.mkdir(exist_ok=True)
        
        # 设置输出文件路径
        output_path = result_dir / f"{input_path.stem}_polished.txt"

        print("\n=== 开始处理文本 ===")
        print(f"输入文件: {input_path}")
        print(f"输出文件: {output_path}\n")

        # 1. 读取原始文本
        original_text = read_text_file(input_path)
        if not original_text:
            return

        print("原始文本读取成功，开始调用大模型进行润色...")

        # 2. 调用API进行润色
        polished_text = polish_text(original_text)
        if not polished_text:
            return

        # 3. 保存润色后的文本
        try:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(polished_text)
            print(f"\n处理完成！润色后的文本已保存至: {output_path}")
        except Exception as e:
            print(f"保存文件失败: {str(e)}")

    except Exception as e:
        print(f"处理过程中发生错误: {str(e)}")

if __name__ == "__main__":
    # 获取上一步生成的txt文件路径
    sucai_dir = "./sucai"
    if not os.path.exists(sucai_dir):
        print("错误：sucai 目录不存在")
        exit(1)

    # 查找 .txt 文件
    txt_files = list(Path(sucai_dir).glob("*.txt"))
    if not txt_files:
        print("错误：未找到需要处理的txt文件")
        exit(1)

    # 处理找到的第一个txt文件
    input_file = txt_files[0]
    print(f"找到待处理文件: {input_file}")
    process_text(input_file)