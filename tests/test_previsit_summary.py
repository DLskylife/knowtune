"""就诊小结的解析与字段约束测试。

不打网络：给 ChatEngine 一个假的 llm，只验证"模型输出 → 结构化字段"这一段。
这是最容易在以后改提示词时悄悄坏掉的部分。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from previsit.chat import ChatEngine, ChatError, _extract_json  # noqa: E402


class FakeLLM:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def complete(self, msgs, **kw):
        self.calls += 1
        return self.text


def _engine(text: str) -> ChatEngine:
    return ChatEngine({"prompts": {}}, store=None, llm=FakeLLM(text))


SESS = {"id": "s1", "lang": "zh", "turns": [
    {"role": "user", "content": "最近头晕"},
    {"role": "assistant", "content": "多久了？有没有心慌？"},
    {"role": "user", "content": "两周，偶尔心慌"},
]}


def test_summary_fields_are_coerced():
    eng = _engine('{"chief":"头晕两周","duration":"两周","accompanying":["心慌"],'
                  '"history":"未提供","red_flags":[],"dept":"神经内科",'
                  '"urgency":"24h","advice":"监测血压"}')
    out = eng.summarize(SESS)
    assert out["chief"] == "头晕两周"
    assert out["accompanying"] == ["心慌"]
    assert out["urgency"] == "24h"
    assert out["red_flags"] == []


def test_summary_tolerates_code_fence_and_noise():
    eng = _engine('说明：\n```json\n{"chief":"头晕","urgency":"emergency"}\n```\n以上。')
    out = eng.summarize(SESS)
    assert out["chief"] == "头晕"
    assert out["urgency"] == "emergency"
    # 缺的字段回落成空/默认值，不影响前端渲染
    assert out["duration"] == ""
    assert out["accompanying"] == []


def test_summary_rejects_non_json():
    eng = _engine("我觉得可能是高血压，建议就医。")
    try:
        eng.summarize(SESS)
    except ChatError:
        pass
    else:  # pragma: no cover
        raise AssertionError("非 JSON 没有被拒绝")


def test_summary_requires_turns():
    eng = _engine("{}")
    try:
        eng.summarize({"id": "s2", "turns": []})
    except ChatError:
        pass
    else:  # pragma: no cover
        raise AssertionError("空会话没有被拒绝")


def test_extract_json_handles_plain_object():
    assert _extract_json('{"a": 1}') == {"a": 1}