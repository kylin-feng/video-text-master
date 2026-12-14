"""SiliconFlow（OpenAI 兼容）润色客户端。

- 输入按段落分块，避免长文本被 max_tokens 截断；
- 检查 ``finish_reason``，发现截断直接报错而不是写入半截文本；
- 请求带超时与有限次退避重试，测试可注入 ``post`` / ``sleep``。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from .core import (
    DEFAULT_CHUNK_CHARS,
    DEFAULT_MAX_TOKENS,
    PolishError,
    chunk_text,
    is_valid_api_key,
    read_text,
    atomic_write_text,
    render_prompt,
)

SILICONFLOW_URL = "https://api.siliconflow.cn/v1/chat/completions"
DEFAULT_POLISH_MODEL = "Qwen/Qwen2.5-72B-Instruct-128K"
DEFAULT_POLISH_TEMPLATE = """请将以下文本进行口语化润色，使其更加自然流畅，易于理解，
但保持原有的主要意思不变。请直接返回润色后的文本，不需要其他解释：

{text}"""

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def build_payload(model: str, prompt: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> dict:
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "max_tokens": max_tokens,
        "temperature": 0.7,
        "top_p": 0.7,
    }


def _default_post(url: str, **kwargs):
    import requests

    return requests.post(url, **kwargs)


def _response_detail(response) -> str:
    try:
        text = response.text
    except Exception:
        return ""
    return str(text or "").strip()


def _response_json(response):
    try:
        return response.json()
    except Exception as exc:
        raise PolishError(f"接口返回不是合法 JSON: {type(exc).__name__}") from exc


def extract_content(data) -> str:
    """从 OpenAI 兼容响应中取正文，截断/空内容一律视为失败。"""
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise PolishError("接口未返回 choices")
    choice = choices[0] or {}
    finish_reason = choice.get("finish_reason")
    if finish_reason == "length":
        raise PolishError(
            "模型输出被 max_tokens 截断，已放弃写入；请调小分块大小或调大 max_tokens。"
        )
    message = choice.get("message") or {}
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise PolishError("接口返回了空内容")
    return content.strip()


def _request_json(
    post,
    url: str,
    payload: dict,
    headers: dict,
    timeout,
    retries: int,
    sleep,
    log_func,
    chunk_index: int,
    chunk_total: int,
):
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = post(url, json=payload, headers=headers, timeout=timeout)
        except Exception as exc:  # 网络异常、超时
            last_error = exc
            if attempt >= retries:
                break
            delay = min(2**attempt, 8)
            log_func(
                f"第 {chunk_index}/{chunk_total} 块请求失败（{type(exc).__name__}），"
                f"{delay}s 后重试..."
            )
            sleep(delay)
            continue

        status = int(getattr(response, "status_code", 200) or 200)
        if status in RETRYABLE_STATUS:
            if attempt < retries:
                delay = min(2**attempt, 8)
                log_func(
                    f"第 {chunk_index}/{chunk_total} 块收到 HTTP {status}，{delay}s 后重试..."
                )
                sleep(delay)
                continue
            raise PolishError(f"接口持续返回 HTTP {status}，已重试 {retries} 次")
        if status >= 400:
            detail = _response_detail(response)
            raise PolishError(f"接口返回 HTTP {status}: {detail[:200]}")
        return _response_json(response)

    raise PolishError(
        f"接口请求失败（已重试 {retries} 次）：{type(last_error).__name__}: {last_error}"
    )


def polish_text(
    text: str,
    api_key: str,
    model: str = DEFAULT_POLISH_MODEL,
    template: str = DEFAULT_POLISH_TEMPLATE,
    log_func: Callable[[str], None] = print,
    post: Callable[..., object] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    timeout=(10, 120),
    retries: int = 2,
    max_chars: int = DEFAULT_CHUNK_CHARS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> str:
    """润色整段文本；任何一块失败都会抛 :class:`PolishError`，不产生部分结果。"""
    if not is_valid_api_key(api_key):
        raise PolishError("API Key 未配置或仍是占位符")
    text = (text or "").strip()
    if not text:
        raise PolishError("没有可润色的文本")
    if not model.strip():
        raise PolishError("模型名称不能为空")
    if not template.strip():
        raise PolishError("提示词模板不能为空")
    try:
        max_chars = int(max_chars)
        max_tokens = int(max_tokens)
        retries = int(retries)
    except (TypeError, ValueError) as exc:
        raise PolishError("max_chars/max_tokens/retries 必须是整数") from exc
    if max_chars <= 0:
        raise PolishError("max_chars 必须为正整数")
    if max_tokens <= 0:
        raise PolishError("max_tokens 必须为正整数")
    if retries < 0:
        raise PolishError("retries 不能为负数")

    chunks = chunk_text(text, max_chars=max_chars)
    if not chunks:
        raise PolishError("文本无法分块，已放弃润色")
    post = post or _default_post
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    if len(chunks) > 1:
        log_func(f"文本较长，将分 {len(chunks)} 块调用润色接口。")

    outputs: list[str] = []
    for index, chunk in enumerate(chunks, 1):
        prompt = render_prompt(template, chunk)
        payload = build_payload(model.strip(), prompt, max_tokens=max_tokens)
        data = _request_json(
            post,
            SILICONFLOW_URL,
            payload,
            headers,
            timeout,
            retries,
            sleep,
            log_func,
            index,
            len(chunks),
        )
        outputs.append(extract_content(data))
    return "\n\n".join(outputs).strip()


def polish_file(
    input_path: str | Path,
    output_path: str | Path,
    api_key: str,
    model: str = DEFAULT_POLISH_MODEL,
    template: str = DEFAULT_POLISH_TEMPLATE,
    log_func: Callable[[str], None] = print,
    **kwargs,
) -> str:
    """读取 txt、润色并原子写入；空输入或失败时抛 PolishError。"""
    source = Path(input_path)
    original = read_text(source).strip()
    if not original:
        raise PolishError(f"输入文本为空: {source}")
    polished = polish_text(
        original,
        api_key=api_key,
        model=model,
        template=template,
        log_func=log_func,
        **kwargs,
    )
    if not polished.strip():
        raise PolishError("润色结果为空，未写入输出文件")
    atomic_write_text(output_path, polished)
    return polished