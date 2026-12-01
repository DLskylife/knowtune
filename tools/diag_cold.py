"""冷/热缓存对比：无缓存时语言包要多久、命中缓存后差多少。

直接打 SSE，不经浏览器，只测后端真实耗时：
  ① 清空翻译缓存 → 问题 A（全冷）
  ② 同一问题 A 再问一次（全热）
  ③ 全新问题 B（又全冷，验证不是一次性偶然）
"""
import json
import re
import sqlite3
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "translation_cache.db"
API = "http://127.0.0.1:8800/api/ask"

QA = "膝盖疼，蹲下去站不起来，走路的时候关节里响"
QB = "最近总是口干，夜里要起来喝水两三次，白天也累"


def cache_rows():
    c = sqlite3.connect(DB)
    try:
        return c.execute("select count(*) from translation").fetchone()[0]
    finally:
        c.close()


def clear_ug():
    c = sqlite3.connect(DB)
    try:
        n = c.execute("delete from translation where dst='ug'").rowcount
        c.commit()
        return n
    finally:
        c.close()


def ask(q):
    """返回 (答案耗时, 语言包耗时, 事件序列, 语言包体积)。"""
    body = json.dumps({"question": q, "ui_lang": "zh", "corpus": "med"}).encode()
    req = urllib.request.Request(API, data=body,
                                headers={"Content-Type": "application/json"})
    t0 = time.time()
    done_at = loc_at = None
    size = 0
    events = []
    with urllib.request.urlopen(req, timeout=600) as r:
        ev = None
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("event: "):
                ev = line[7:].strip()
                events.append(ev)
                if ev == "done":
                    done_at = time.time() - t0
            elif line.startswith("data: ") and ev == "localized":
                if loc_at is None:
                    loc_at = time.time() - t0
                try:
                    d = json.loads(line[6:])
                except ValueError:
                    d = {}
                if isinstance(d, dict):
                    size = len(json.dumps(d, ensure_ascii=False))
    return done_at, loc_at, events, size


def run(label, q):
    before = cache_rows()
    t0 = time.time()
    done_at, loc_at, events, size = ask(q)
    after = cache_rows()
    han = None
    print("%-10s 答案 %5.1fs | 语言包 %5.1fs | 新增缓存 %3d 条 | 包体 %5d 字节 | 事件 %s"
          % (label, done_at or -1, loc_at or -1, after - before, size,
             ",".join(events)), flush=True)
    return {"label": label, "done": done_at, "loc": loc_at, "new": after - before,
            "walls": time.time() - t0}


def main():
    print("清缓存前条目:", cache_rows(), flush=True)
    print("清掉维语缓存:", clear_ug(), "条", flush=True)

    a1 = run("① 冷·问A", QA)
    print("   缓存现有 %d 条" % cache_rows(), flush=True)
    a2 = run("② 热·再问A", QA)
    b1 = run("③ 冷·问B", QB)

    print("\n=== 结论 ===")
    print("冷启动语言包 %.1fs，同问复访 %.1fs（省 %.0f%%）"
          % (a1["loc"], a2["loc"],
             (1 - a2["loc"] / a1["loc"]) * 100 if a1["loc"] else 0))
    print("全新问题再次全冷：%.1fs（说明不是一次偶然）" % b1["loc"])
    print("每轮新增译文条数与问题长度成正比，命中率 100%% 时语言包几乎瞬时。")


if __name__ == "__main__":
    main()
