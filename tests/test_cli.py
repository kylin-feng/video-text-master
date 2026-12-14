from pathlib import Path

import pytest

from video_text_master import cli, download_cli, polish_cli
from video_text_master.core import PolishError


def test_collect_text_files(tmp_path):
    first = tmp_path / "a.txt"
    first.write_text("x", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    second = sub / "b.txt"
    second.write_text("x", encoding="utf-8")
    (tmp_path / "c.md").write_text("x", encoding="utf-8")

    assert polish_cli.collect_text_files([tmp_path]) == [first]
    assert polish_cli.collect_text_files([tmp_path], recursive=True) == [first, second]
    assert polish_cli.collect_text_files([first]) == [first]
    assert len(polish_cli.collect_text_files([tmp_path, first])) == 1

    with pytest.raises(FileNotFoundError):
        polish_cli.collect_text_files([tmp_path / "missing"])


def test_polish_cli_invalid_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    source = tmp_path / "a.txt"
    source.write_text("x", encoding="utf-8")
    assert polish_cli.main([str(source)]) == 2
    assert "API Key" in capsys.readouterr().out


def test_polish_cli_success(tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("原文", encoding="utf-8")
    output = tmp_path / "out"
    calls = []

    def fake_polish(input_path, output_path, **kwargs):
        calls.append((Path(input_path), Path(output_path), kwargs))
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text("润色", encoding="utf-8")
        return "润色"

    monkeypatch.setattr(polish_cli, "polish_file", fake_polish)
    code = polish_cli.main(
        [str(source), "--api-key", "sk-valid", "--output", str(output), "--max-chars", "100"]
    )
    assert code == 0
    assert calls[0][1].parent == output
    assert calls[0][1].name.startswith("a_")
    assert calls[0][1].name.endswith("_polished.txt")
    assert calls[0][2]["max_chars"] == 100


def test_polish_cli_failure(tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("原文", encoding="utf-8")

    def failing(*args, **kwargs):
        raise PolishError("接口失败")

    monkeypatch.setattr(polish_cli, "polish_file", failing)
    assert polish_cli.main([str(source), "--api-key", "sk-valid"]) == 1


def test_cli_version(capsys):
    assert cli.main(["--version"]) == 0
    assert "video-text-master" in capsys.readouterr().out


def test_download_cli_invalid_url(capsys):
    assert download_cli.main(["https://www.bilibili.com/video/BV1xx"]) == 2
    assert "URL 解析失败" in capsys.readouterr().out


def test_download_parser_defaults():
    parser = download_cli.build_parser()
    args = parser.parse_args(["https://space.bilibili.com/1/channel/collectiondetail?sid=2"])
    assert args.url.startswith("https://space.bilibili.com/1")
    assert args.output == "downloads"
    assert args.quality == "best"
    assert args.page_size == 20
    assert args.fresh_login is False