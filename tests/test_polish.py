import pytest

from video_text_master import polish
from video_text_master.core import PolishError


class FakeResponse:
    def __init__(self, content="润色结果", status_code=200, finish_reason="stop", text=""):
        self.content = content
        self.status_code = status_code
        self.finish_reason = finish_reason
        self.text = text or content

    def json(self):
        if self.content is None:
            return {"choices": []}
        return {
            "choices": [
                {
                    "finish_reason": self.finish_reason,
                    "message": {"content": self.content},
                }
            ]
        }


class FakePost:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def test_polish_success_payload_and_timeout():
    post = FakePost([FakeResponse("整理后的文本")])
    result = polish.polish_text(
        "原始文本",
        api_key="sk-test-key",
        model="test-model",
        post=post,
        sleep=lambda seconds: None,
        log_func=lambda message: None,
    )
    assert result == "整理后的文本"
    url, kwargs = post.calls[0]
    assert url == polish.SILICONFLOW_URL
    assert kwargs["timeout"] == (10, 120)
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test-key"
    payload = kwargs["json"]
    assert payload["model"] == "test-model"
    assert payload["max_tokens"] == polish.DEFAULT_MAX_TOKENS
    assert "原始文本" in payload["messages"][0]["content"]


def test_polish_template_with_json_braces():
    template = '请返回 JSON：{"result": "{text}"}'
    post = FakePost([FakeResponse("ok")])
    result = polish.polish_text(
        "正文",
        api_key="sk-test-key",
        template=template,
        post=post,
        log_func=lambda message: None,
    )
    assert result == "ok"
    prompt = post.calls[0][1]["json"]["messages"][0]["content"]
    assert '{"result": "正文"}' in prompt


def test_polish_rejects_invalid_api_key():
    for key in ("", "sk-xxxxxxxxxxxx", "your-api-key"):
        with pytest.raises(PolishError, match="API Key"):
            polish.polish_text("文本", api_key=key)


def test_polish_rejects_empty_text():
    with pytest.raises(PolishError, match="没有可润色"):
        polish.polish_text("  ", api_key="sk-test-key")


def test_polish_rejects_empty_content():
    post = FakePost([FakeResponse(content="   ")])
    with pytest.raises(PolishError, match="空内容"):
        polish.polish_text("文本", api_key="sk-test-key", post=post, log_func=lambda m: None)


def test_polish_rejects_truncated_output(tmp_path):
    post = FakePost([FakeResponse("半截", finish_reason="length")])
    target = tmp_path / "out.txt"
    source = tmp_path / "in.txt"
    source.write_text("原始文本", encoding="utf-8")

    with pytest.raises(PolishError, match="截断"):
        polish.polish_file(
            source,
            target,
            api_key="sk-test-key",
            post=post,
            log_func=lambda message: None,
        )
    assert not target.exists()


def test_polish_retries_on_429_then_succeeds():
    sleeps = []
    post = FakePost([FakeResponse(status_code=429), FakeResponse("成功")])
    result = polish.polish_text(
        "文本",
        api_key="sk-test-key",
        post=post,
        sleep=sleeps.append,
        retries=2,
        log_func=lambda message: None,
    )
    assert result == "成功"
    assert sleeps == [1]
    assert len(post.calls) == 2


def test_polish_retries_exhausted_on_500():
    sleeps = []
    post = FakePost([FakeResponse(status_code=500), FakeResponse(status_code=500)])
    with pytest.raises(PolishError, match="持续返回 HTTP 500"):
        polish.polish_text(
            "文本",
            api_key="sk-test-key",
            post=post,
            sleep=sleeps.append,
            retries=1,
            log_func=lambda message: None,
        )
    assert sleeps == [1]


def test_polish_does_not_retry_on_401():
    sleeps = []
    post = FakePost([FakeResponse(status_code=401, text="unauthorized")])
    with pytest.raises(PolishError, match="HTTP 401"):
        polish.polish_text(
            "文本",
            api_key="sk-test-key",
            post=post,
            sleep=sleeps.append,
            retries=3,
            log_func=lambda message: None,
        )
    assert sleeps == []
    assert len(post.calls) == 1


def test_polish_retries_on_network_error():
    sleeps = []
    post = FakePost([ConnectionError("断网"), FakeResponse("恢复")])
    result = polish.polish_text(
        "文本",
        api_key="sk-test-key",
        post=post,
        sleep=sleeps.append,
        retries=1,
        log_func=lambda message: None,
    )
    assert result == "恢复"
    assert sleeps == [1]


def test_polish_all_network_errors():
    post = FakePost([ConnectionError("断网"), ConnectionError("仍断网")])
    with pytest.raises(PolishError, match="ConnectionError"):
        polish.polish_text(
            "文本",
            api_key="sk-test-key",
            post=post,
            sleep=lambda seconds: None,
            retries=1,
            log_func=lambda message: None,
        )


def test_polish_chunks_long_text():
    text = "甲" * 4500
    post = FakePost([FakeResponse("一"), FakeResponse("二"), FakeResponse("三")])
    result = polish.polish_text(
        text,
        api_key="sk-test-key",
        max_chars=2000,
        post=post,
        log_func=lambda message: None,
    )
    assert len(post.calls) == 3
    assert result == "一\n\n二\n\n三"
    prompts = [call[1]["json"]["messages"][0]["content"] for call in post.calls]
    assert all(len(prompt) < 4500 for prompt in prompts)


def test_polish_punctuation_only_text_is_not_lost():
    text = "。" * 2500
    post = FakePost([FakeResponse("一"), FakeResponse("二")])
    result = polish.polish_text(
        text,
        api_key="sk-test-key",
        max_chars=2000,
        post=post,
        log_func=lambda message: None,
    )
    assert len(post.calls) == 2
    assert result == "一\n\n二"


def test_polish_empty_chunks_aborts_without_writing(tmp_path, monkeypatch):
    monkeypatch.setattr(polish, "chunk_text", lambda *args, **kwargs: [])
    source = tmp_path / "in.txt"
    source.write_text("非空文本", encoding="utf-8")
    target = tmp_path / "out.txt"
    with pytest.raises(PolishError, match="无法分块"):
        polish.polish_file(source, target, api_key="sk-test-key")
    assert not target.exists()


def test_retryable_statuses_are_documented_set():
    assert polish.RETRYABLE_STATUS == {429, 500, 502, 503, 504}


def test_polish_file_success_and_empty_input(tmp_path):
    source = tmp_path / "in.txt"
    source.write_text("原文", encoding="utf-8")
    target = tmp_path / "nested" / "out.txt"
    post = FakePost([FakeResponse("润色后")])

    result = polish.polish_file(
        source,
        target,
        api_key="sk-test-key",
        post=post,
        log_func=lambda message: None,
    )
    assert result == "润色后"
    assert target.read_text(encoding="utf-8") == "润色后"

    empty = tmp_path / "empty.txt"
    empty.write_text("   ", encoding="utf-8")
    with pytest.raises(PolishError, match="输入文本为空"):
        polish.polish_file(empty, tmp_path / "x.txt", api_key="sk-test-key")


def test_extract_content_handles_unexpected_shapes():
    with pytest.raises(PolishError, match="choices"):
        polish.extract_content({})
    with pytest.raises(PolishError, match="空内容"):
        polish.extract_content({"choices": [{"message": {"content": None}}]})