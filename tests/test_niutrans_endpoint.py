"""小牛翻译作为「外部模型端点」接入后的集成约定。

`test_niutrans.py` 守的是协议本身（语种代码、方向、错误码）。这里守的是它
接进模型注册表之后的那几条边界——每一条错了都会表现成"翻译时好时坏"，很难查：

1. 它是纯翻译端点，**不能**出现在任何"生成/推理"下拉里；
2. 没填密钥时探测要报"缺密钥"，不能报"连不上"；
3. 主链路（检索翻译）打到它时，必须走它自己的协议，不能拼 /chat/completions；
4. 它的请求正文里只放原句——把提示词模板一起发过去，模板会被当成正文译掉。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knowtune import lang as lang_mod  # noqa: E402
from knowtune import modelcfg, services, translate_external  # noqa: E402
from knowtune.config import load_config  # noqa: E402
from knowtune.generate import llm as llm_mod  # noqa: E402


def _cfg():
    return load_config()


def test_endpoint_is_registered_and_translate_only():
    cfg = _cfg()
    prov = cfg.generation.providers.get("niutrans")
    assert prov is not None, "config/models.yaml 里应内置 niutrans 端点"
    assert (prov.kind or "").lower() == "niutrans"
    assert modelcfg.is_translate_only(prov)
    # 生成下拉靠这个列表，翻译端点混进去就会被选成"回答模型"
    assert "niutrans" not in modelcfg.chat_providers(cfg)


def test_probe_without_key_says_missing_key_not_unreachable():
    cfg = _cfg()
    prov = cfg.generation.providers["niutrans"].model_copy(deep=True)
    prov.set_inline_key("")          # 清掉可能存在的临时密钥
    hit = services.probe_one("niutrans", prov)
    assert hit["status"] == "auth"
    assert "密钥" in hit["message"]
    assert hit["ok"] is False


def test_llm_client_routes_to_external_protocol(monkeypatch):
    cfg = _cfg()
    called: dict = {}

    def fake_complete(name, prov, messages, **kw):
        called.update(name=name, text=messages[-1]["content"])
        return "تىز ئاغرىقى"

    monkeypatch.setattr(translate_external, "complete", fake_complete)
    out = llm_mod.LLMClient(cfg).complete(
        [{"role": "user", "content": "膝盖疼"}], provider="niutrans")
    assert called["name"] == "niutrans"
    assert out.text == "تىز ئاغرىقى"
    # 模型名取端点配置里的那一个，而不是让界面显示成空
    assert out.model == (cfg.generation.providers["niutrans"].model or "zh-uy")


def test_translate_query_sends_raw_sentence_to_plain_endpoint(monkeypatch):
    """纯翻译端点的请求正文只能是原句。

    走提示词模板的话，`把维语翻译成中文，只输出译文` 这段指令本身也会被翻成
    中文交回来——检索拿它去查库，召回等于随机，而界面只显示"答案不相关"。
    """
    cfg = _cfg()
    sent: dict = {}

    class FakeLLM:
        def __init__(self):
            self.cfg = cfg

        def complete(self, msgs, **kw):
            sent["user"] = msgs[-1]["content"]
            sent["provider"] = kw.get("provider")

            class R:
                text = "膝盖疼痛"
                model = "zh-uy"
            return R()

    out, err = lang_mod.translate_query(
        FakeLLM(), "تىز ئاغرىقى", src="ug", dst="zh", provider="niutrans")
    assert err is None
    assert out == "膝盖疼痛"
    assert sent["user"] == "تىز ئاغرىقى", "提示词模板不能混进纯翻译端点的正文"


def test_translate_only_endpoint_absent_from_catalog():
    cfg = _cfg()
    data = modelcfg.listing(cfg)
    rows = [c for c in data["catalog"] if c["provider"] == "niutrans"]
    assert rows and all(c["translate_only"] for c in rows)
