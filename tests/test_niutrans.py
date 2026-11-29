"""小牛翻译适配器的回归测试。

守住四条最容易改坏的约定：
1. 维语代码是 `uy` 不是 `ug`（写错会被服务端 13007 拒掉）；
2. 方向按"文本里有没有汉字"判，中→维 and 维→中 的 from/to 不能反；
3. 服务端 error_code 必须变成异常，不能被当成"空译文"静默吞掉；
4. 翻译链在第一个客户端报错时能落到下一个（额度用尽时退回 DeepSeek）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from previsit.llm import LLMError, NiuTransLLM, TranslatorChain  # noqa: E402


class FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status_code = status
        self.text = str(payload)

    def json(self) -> dict:
        return self._payload


def _call(client: NiuTransLLM, text: str) -> tuple[str, dict]:
    captured: dict = {}

    def fake_post(url, data=None, timeout=None, **kw):
        captured.update(data or {})
        return FakeResp({"tgt_text": "نەتىجە", "from": data.get("from"),
                         "to": data.get("to")})

    with patch("previsit.llm.httpx.post", fake_post):
        out = client.complete([{"role": "user", "content": text}])
    captured["_out"] = out
    return out, captured


def test_zh_to_uy_uses_correct_language_code():
    out, sent = _call(NiuTransLLM("k"), "高血压患者应限制钠盐摄入")
    assert out == "نەتىجە"
    assert (sent["from"], sent["to"]) == ("zh", "uy")


def test_uy_to_zh_direction_is_reversed():
    out, sent = _call(NiuTransLLM("k"), "ئۇيغۇر تېبابىتىدە ئاق پەسىلنى قانداق داۋالايدۇ")
    assert out == "نەتىجە"
    assert (sent["from"], sent["to"]) == ("uy", "zh")


def test_server_error_code_raises():
    def fake_post(url, data=None, timeout=None, **kw):
        return FakeResp({"error_code": "13007", "error_msg": "语言不支持"})

    with patch("previsit.llm.httpx.post", fake_post):
        try:
            NiuTransLLM("k").complete([{"role": "user", "content": "测试"}])
        except LLMError as exc:
            assert "13007" in str(exc)
        else:  # pragma: no cover - 失败路径必须触发
            raise AssertionError("error_code 没有变成异常")


def test_empty_translation_raises():
    def fake_post(url, data=None, timeout=None, **kw):
        return FakeResp({"tgt_text": "   "})

    with patch("previsit.llm.httpx.post", fake_post):
        try:
            NiuTransLLM("k").complete([{"role": "user", "content": "测试"}])
        except LLMError:
            pass
        else:  # pragma: no cover
            raise AssertionError("空译文没有报错")


def test_chain_falls_back_to_second_client():
    class Bad:
        def complete(self, msgs, **kw):
            raise LLMError("额度用尽")

    class Good:
        def complete(self, msgs, **kw):
            return "fallback-ok"

    out = TranslatorChain([Bad(), Good()]).complete(
        [{"role": "user", "content": "测试"}])
    assert out == "fallback-ok"