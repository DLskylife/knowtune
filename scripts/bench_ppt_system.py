"""为汇报 P16 采集系统运行指标：可用性、检索延迟、问答延迟、并发吞吐、资源占用。

只调用本地服务，不改配置、不写库。结果输出到 _shot/ppt_system_bench.json。
"""

from __future__ import annotations

import concurrent.futures
import json
import statistics
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
import psutil

ADMIN = "http://127.0.0.1:8013"
SITE = "http://127.0.0.1:8800"
OUT = Path("_shot/ppt_system_bench.json")

MED_Q = [
    "高血压患者平时要注意什么",
    "糖尿病的饮食控制原则",
    "失眠应该如何调理",
    "感冒发热用什么药",
    "胃痛的常见诱因有哪些",
    "日常如何保护心血管",
]
CLASSIC_Q = [
    "古籍里头疼怎么治？",
    "古籍里发热怎么处理？",
    "古籍里咳嗽用什么药？",
    "古籍里腹中虚冷怎么讲？",
    "古籍里失眠怎么治？",
    "古籍里胃痛怎么治？",
]


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def find_pid(port: int) -> int | None:
    for c in psutil.net_connections(kind="tcp"):
        if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
            return int(c.pid)
    return None


class Sampler:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.stop = threading.Event()
        self.rss: list[int] = []
        self.cpu: list[float] = []
        self.proc = psutil.Process(pid)
        self.proc.cpu_percent(None)

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                self.rss.append(int(self.proc.memory_info().rss))
                self.cpu.append(float(self.proc.cpu_percent(None)))
            except psutil.Error:
                break
            self.stop.wait(0.08)

    def finish(self) -> dict:
        self.stop.set()
        return {
            "peak_rss_mb": round(max(self.rss, default=0) / 1024 / 1024, 1),
            "avg_rss_mb": round(statistics.mean(self.rss) / 1024 / 1024, 1) if self.rss else 0,
            "avg_cpu_pct": round(statistics.mean(self.cpu), 1) if self.cpu else 0,
            "samples": len(self.rss),
        }


def one_search(question: str, kb_id: int) -> dict:
    started = time.perf_counter()
    try:
        r = httpx.post(
            f"{ADMIN}/api/search/debug",
            json={"question": question, "kb_id": kb_id, "rerank": True, "top_k": 8},
            timeout=60.0,
        )
        wall = (time.perf_counter() - started) * 1000
        d = r.json()
        return {
            "ok": r.status_code == 200 and len(d.get("final") or []) > 0,
            "wall_ms": round(wall, 1),
            "total_ms": round(float(d.get("timings_ms", {}).get("total_ms", 0)), 1),
            "hits": len(d.get("final") or []),
        }
    except Exception as exc:
        return {"ok": False, "wall_ms": round((time.perf_counter() - started) * 1000, 1),
                "error": str(exc)[:120]}


def one_ask(question: str, corpus: str, session: str) -> dict:
    started = time.perf_counter()
    ttft = None
    done = None
    events: dict[str, int] = {}
    error = ""
    with httpx.stream(
        "POST",
        f"{SITE}/api/ask",
        json={"question": question, "corpus": corpus,
              "ui_lang": "zh", "session_id": session},
        timeout=180.0,
    ) as r:
        event = ""
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:].strip()
                events[event] = events.get(event, 0) + 1
            elif line.startswith("data: "):
                if event == "delta" and ttft is None:
                    ttft = time.perf_counter() - started
                if event == "done":
                    done = json.loads(line[6:])
                if event == "error":
                    error = line[6:200]
    total = time.perf_counter() - started
    return {
        "corpus": corpus,
        "question": question,
        "status": r.status_code,
        "ok": r.status_code == 200 and done is not None and not error,
        "ttft_s": round(ttft or total, 2),
        "total_s": round(total, 2),
        "retrieve_ms": int((done or {}).get("timings_ms", {}).get("retrieve_ms", 0)),
        "gen_ms": int((done or {}).get("timings_ms", {}).get("gen_ms", 0)),
        "citations": len((done or {}).get("citations") or []),
        "events": events,
        "error": error,
    }


def main() -> None:
    result: dict = {"measured_at": datetime.now().isoformat(timespec="seconds")}
    pid = find_pid(8013)
    sampler = Sampler(pid) if pid else None
    if sampler:
        threading.Thread(target=sampler.run, daemon=True).start()

    # 预热：把精排模型与向量矩阵加载完，冷启动不计入正式指标。
    one_search(MED_Q[0], 2)
    one_search(CLASSIC_Q[0], 4)

    # ① 服务可用性：前台信息接口 + 后台 OpenAPI，各 30 次。
    avail = {"site_total": 0, "site_ok": 0, "admin_total": 0, "admin_ok": 0}
    for _ in range(30):
        avail["site_total"] += 1
        try:
            avail["site_ok"] += httpx.get(f"{SITE}/api/info", timeout=5.0).status_code == 200
        except Exception:
            pass
        avail["admin_total"] += 1
        try:
            avail["admin_ok"] += httpx.get(f"{ADMIN}/openapi.json", timeout=5.0).status_code == 200
        except Exception:
            pass
    avail["requests"] = avail["site_total"] + avail["admin_total"]
    avail["ok"] = avail["site_ok"] + avail["admin_ok"]
    avail["rate"] = round(avail["ok"] / avail["requests"] * 100, 1)
    result["availability"] = avail

    # ② 接口面与语料规模。
    spec = httpx.get(f"{ADMIN}/openapi.json", timeout=10.0).json()
    ops = sum(len([m for m in methods if m in {"get", "post", "put", "patch", "delete"}])
              for methods in spec.get("paths", {}).values())
    info = httpx.get(f"{SITE}/api/info", timeout=10.0).json()
    result["surface"] = {
        "api_operations": ops,
        "api_paths": len(spec.get("paths", {})),
        "knowledge_bases": sum(1 for c in info.get("corpora", {}).values() if c.get("docs", 0) > 0),
        "docs": sum(c.get("docs", 0) for c in info.get("corpora", {}).values()),
        "chunks": sum(c.get("chunks", 0) for c in info.get("corpora", {}).values()),
    }

    # ③ 检索延迟：维医库、古籍库各 10 次。
    searches = [one_search(MED_Q[i % len(MED_Q)], 2) for i in range(10)]
    searches += [one_search(CLASSIC_Q[i % len(CLASSIC_Q)], 4) for i in range(10)]
    ok_ms = [x["total_ms"] for x in searches if x["ok"]]
    result["retrieval"] = {
        "samples": len(searches),
        "success": len(ok_ms),
        "p50_ms": round(pct(ok_ms, 0.50), 1),
        "p95_ms": round(pct(ok_ms, 0.95), 1),
        "avg_ms": round(statistics.mean(ok_ms), 1) if ok_ms else 0,
        "max_ms": round(max(ok_ms, default=0), 1),
    }

    # ④ 并发吞吐：8 个检索请求同时打，量的是系统吞吐而不是单次延迟。
    c_started = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        burst = list(ex.map(lambda i: one_search(MED_Q[i % len(MED_Q)], 2), range(8)))
    c_wall = time.perf_counter() - c_started
    result["concurrency"] = {
        "requests": len(burst),
        "success": sum(1 for x in burst if x["ok"]),
        "wall_s": round(c_wall, 2),
        "qps": round(len(burst) / c_wall, 2),
        "p95_ms": round(pct([x["wall_ms"] for x in burst if x["ok"]], 0.95), 1),
    }

    # ⑤ 问答端到端：两个板块各 2 次，记录首字与完成耗时。
    asks = [
        one_ask(MED_Q[0], "med", "bench-med-1"),
        one_ask(CLASSIC_Q[0], "classic", "bench-cls-1"),
        one_ask(MED_Q[2], "med", "bench-med-2"),
        one_ask(CLASSIC_Q[2], "classic", "bench-cls-2"),
    ]
    ask_ms = [x["total_s"] for x in asks if x["ok"]]
    ttfts = [x["ttft_s"] for x in asks if x["ok"]]
    result["ask"] = {
        "samples": len(asks),
        "success": len(ask_ms),
        "p50_total_s": round(pct(ask_ms, 0.50), 2),
        "p95_total_s": round(pct(ask_ms, 0.95), 2),
        "p50_ttft_s": round(pct(ttfts, 0.50), 2),
        "p95_ttft_s": round(pct(ttfts, 0.95), 2),
        "records": asks,
    }

    result["resources"] = sampler.finish() if sampler else {}
    result["resources"]["pid"] = pid
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "availability": result["availability"],
        "surface": result["surface"],
        "retrieval": result["retrieval"],
        "concurrency": result["concurrency"],
        "ask": {k: v for k, v in result["ask"].items() if k != "records"},
        "resources": result["resources"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
