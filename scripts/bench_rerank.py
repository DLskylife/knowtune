"""对比检索开/关精排的实际耗时。同一批问题，各跑 12 次，交替顺序避免冷热偏差。"""

from __future__ import annotations

import statistics
import time

import httpx

ADMIN = "http://127.0.0.1:8013"
QUESTIONS = [
    "高血压患者平时要注意什么",
    "古籍里头疼怎么治？",
    "糖尿病的饮食控制原则",
    "古籍里咳嗽用什么药？",
    "失眠应该如何调理",
    "古籍里发热怎么处理？",
]


def one(question: str, kb_id: int, rerank: bool) -> tuple[float, int]:
    started = time.perf_counter()
    r = httpx.post(
        f"{ADMIN}/api/search/debug",
        json={"question": question, "kb_id": kb_id, "rerank": rerank, "top_k": 8},
        timeout=60.0,
    )
    wall = (time.perf_counter() - started) * 1000
    d = r.json()
    return wall, len(d.get("final") or [])


def main() -> None:
    for q, kb in zip(QUESTIONS[:2], [2, 4]):
        one(q, kb, True)
        one(q, kb, False)

    on: list[float] = []
    off: list[float] = []
    for i in range(12):
        q = QUESTIONS[i % len(QUESTIONS)]
        kb = 2 if i % 2 == 0 else 4
        w, _ = one(q, kb, True)
        on.append(w)
        w, _ = one(q, kb, False)
        off.append(w)

    def summary(name: str, xs: list[float]) -> str:
        return (f"{name}: 平均 {statistics.mean(xs):.0f} ms, "
                f"中位 {statistics.median(xs):.0f} ms, "
                f"最快 {min(xs):.0f} ms, 最慢 {max(xs):.0f} ms")

    print(summary("开精排", on))
    print(summary("关精排", off))
    print(f"平均快了 {statistics.mean(on) - statistics.mean(off):.0f} ms "
          f"({(1 - statistics.mean(off) / statistics.mean(on)) * 100:.0f}%)")


if __name__ == "__main__":
    main()
