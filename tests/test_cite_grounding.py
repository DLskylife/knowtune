"""引用落地：裸占位回填、来源裁剪、编号压实。

2026-12-01 用户报的现象：有些回答完全没用知识库，界面上却挂着 8 条来源。
查下来是两件事叠在一起——

1. 模型把提示词里的占位符 `[n]` 原样写进正文。它不是编号，_CITE_TYPO_RE 认不出
   （那个只认 `[n1]` / `[1n]`），前端也认不出，于是"引用"成了一串方括号字母。
2. 下发的 citations 是 `bundle.citations`，即"喂给模型的候选"，不是"答案真正
   引用的那几条"。自我介绍这种一个编号都没有的回答，来源面板照样列满。

这个文件守的就是这两条：占位能按内容回填到对的条目、对不上的删掉、没被引用
的条目不进前端、编号压实后仍能一一对应。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knowtune.generate import cite  # noqa: E402
from knowtune.frontsite.site import _ground_citations  # noqa: E402
from knowtune.models import Citation  # noqa: E402

# 两段真实语料：一段讲敷贴操作，一段讲灌肠疗程。占位挂在哪句，就该落到哪条。
FUTIE = (
    "维吾尔医敷贴疗法技术操作规范：患者仰卧体位，暴露胃区，将药膏均匀涂在"
    "敷料上，胃区敷贴每日1次，每次30分钟，7天为1个疗程。"
)
GUANCHANG = (
    "维吾尔医灌肠疗法技术操作规范：患者取左侧卧位，灌肠一次50～100 mL，"
    "保留30分钟，15天为1个疗程。"
)


def test_placeholder_backfills_per_clause():
    answer = (
        "维医外治有固定部位与疗程，如胃区敷贴每日1次、每次30分钟[n]，"
        "灌肠一次50～100 mL、15天为1个疗程[n]，但这些都针对特定疾病。"
    )
    out = cite.resolve_placeholders(answer, [FUTIE, GUANCHANG])
    assert "[n]" not in out
    # 同一句里并排的两处必须落到不同条目——按整句匹配会让两处都变成 [2]
    assert "每次30分钟[1]" in out
    assert "1个疗程[2]" in out


def test_placeholder_without_support_is_dropped():
    answer = "这是模型自己的常识，资料里没有这一段[n]。"
    out = cite.resolve_placeholders(answer, [FUTIE])
    assert "[n]" not in out
    assert "这一段。" in out          # 占位删掉，正文不动


def test_placeholder_ignored_without_sources():
    answer = "没有资料时不要瞎回填[n]。"
    assert cite.resolve_placeholders(answer, []) == answer


def _cits(*ns: int) -> list[Citation]:
    return [
        Citation(n=n, chunk_id=100 + n, doc_title=f"doc{n}",
                 page_no=None, heading_path=None, preview=f"preview {n}")
        for n in ns
    ]


def test_only_cited_sources_are_kept():
    answer = "第一句来自资料[1]。第二句来自资料[3]。"
    answer, _draft, kept = _ground_citations(answer, "", _cits(1, 2, 3, 4), [1, 3])
    assert [c.n for c in kept] == [1, 2]
    assert [c.doc_title for c in kept] == ["doc1", "doc3"]
    # 编号跟着压实：正文里的 [3] 必须变成 [2]，否则小牌点不到列表里的行
    assert answer == "第一句来自资料[1]。第二句来自资料[2]。"


def test_sources_follow_first_mention_order():
    """正文先引 [3] 再引 [1] 时，来源列表也按 3、1 排 → 压实后是 1、2，
    读者顺着编号找不会觉得中间漏了条目。"""
    answer = "先讲灌肠[3]，再讲敷贴[1]。"
    answer, _draft, kept = _ground_citations(answer, "", _cits(1, 2, 3), [1, 3])
    assert [c.doc_title for c in kept] == ["doc3", "doc1"]
    assert answer == "先讲灌肠[1]，再讲敷贴[2]。"


def test_no_citation_means_no_sources():
    answer = "我是面向普通读者的医学问答助手，会区分资料依据与通用知识。"
    _answer, _draft, kept = _ground_citations(answer, "", _cits(1, 2, 3), [])
    assert kept == []


def test_draft_numbering_follows_answer():
    """两段式回退时屏幕上显示的是草稿，草稿里的编号也得一起压实。"""
    answer = "结论来自资料[6]。"
    draft = "结论来自资料[6]。"
    answer, draft, kept = _ground_citations(answer, draft, _cits(1, 2, 6), [6])
    assert answer == "结论来自资料[1]。"
    assert draft == "结论来自资料[1]。"
    assert [c.n for c in kept] == [1]


def test_remap_leaves_unknown_ids_alone():
    """越界编号由 verify 负责剥，remap 不该顺手把它改成别的编号。"""
    assert cite.remap_cites("有据[1]，越界[9]", {1: 1, 3: 2}) == "有据[1]，越界[9]"
