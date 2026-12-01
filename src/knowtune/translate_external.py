"""外部翻译协议端点（小牛翻译）的统一接入点。

为什么单独一层：项目里能"翻一段话"的东西有两种完全不同的形态——

  * OpenAI 兼容端点：收 `messages`，回 `choices`，能对话也能翻译；
  * 小牛翻译：收 `src_text + from + to`，只回 `tgt_text`，**没有** /models、
    没有 chat/completions，连密钥都放在表单里而不是 Authorization 头。

第二类塞不进 `LLMClient` 的请求构造，但用户要在同一个地方管它（看得见、填
密钥、测通断、选成翻译后端）。这里把"它是个翻译端点"这件事收在一处，上面
（模型页探测、主链路翻译、预问诊翻译链）都只调用这里的三个函数。

客户端必须**按端点复用**：`NiuTransLLM` 自带 QPS 限速器和 0.22 秒最小间隔，
每调一次就 new 一个等于把限速扔掉，并发补译立刻撞 10001。
"""

from __future__ import annotations

import threading
from typing import Any

# 端点类型：配置里 `kind: niutrans`
KIND = "niutrans"
# 官方地址。端点里没填地址时用它，别让一个空 base_url 变成"连不上"。
DEFAULT_BASE = "http://api.niutrans.com/NiuTransServer/translation"

_LOCK = threading.Lock()
# (端点名, 密钥, 地址) -> 客户端。任一变化就重建，否则限速状态会跟着旧密钥走。
_CLIENTS: dict[tuple[str, str, str], Any] = {}


def handles(prov: Any) -> bool:
    return (str(getattr(prov, "kind", "") or "").strip().lower() == KIND)


def client(name: str, prov: Any) -> Any:
    """按端点配置拿（或建）客户端。没有密钥就抛错——交给调用方决定怎么降级。"""
    from previsit.llm import LLMError, NiuTransLLM

    key = str(prov.api_key(name) or "").strip()
    if not key:
        raise LLMError(
            "小牛翻译还没填 API Key：到「模型服务」页找到「小牛翻译」端点，"
            "把密钥填进去（会以密文存在本机）。"
        )
    base = str(getattr(prov, "base_url", "") or "").strip() or DEFAULT_BASE
    sig = (name, key, base)
    with _LOCK:
        got = _CLIENTS.get(sig)
        if got is None:
            got = NiuTransLLM(key, base_url=base)
            # 只留当前这把钥匙的客户端，旧的不再持有线程与信号量
            for old in [k for k in _CLIENTS if k[0] == name and k != sig]:
                _CLIENTS.pop(old, None)
            _CLIENTS[sig] = got
        return got


def complete(name: str, prov: Any, messages: list[dict[str, str]], *,
             temperature: float = 0.2, max_tokens: int = 320,
             reasoning: str | None = None) -> str:
    """翻译一段文本，返回纯译文。方向由文本里有没有汉字决定（本项目只做中↔维）。"""
    return client(name, prov).complete(
        messages, temperature=temperature, max_tokens=max_tokens,
        reasoning=reasoning,
    )


def probe(name: str, prov: Any, *, timeout_s: float = 12.0) -> dict[str, Any]:
    """给模型页用：拿一句真话去译，验地址与密钥。

    不译"你好"——两个字既测不出限速也测不出方向判定；这里用一句带医学词汇
    的中文，译出来还是维语才算真通。
    """
    import time

    started = time.perf_counter()
    out = {"name": name, "kind": KIND, "base_url": getattr(prov, "base_url", ""),
           "model": getattr(prov, "model", "") or "zh-uy"}
    if not str(prov.api_key(name) or "").strip():
        out.update(status="auth", ok=False, latency_ms=0,
                   message="还没填小牛翻译密钥（API Key）", models=[])
        return out
    sample = "膝关节疼痛，蹲下站起时加重，走路有响声。"
    try:
        text = client(name, prov).complete(
            [{"role": "user", "content": sample}], temperature=0.0, max_tokens=512)
    except Exception as exc:
        out.update(status="down", ok=False,
                   latency_ms=int((time.perf_counter() - started) * 1000),
                   message=f"{type(exc).__name__}: {exc}", models=[])
        return out
    ms = int((time.perf_counter() - started) * 1000)
    han = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    if not text.strip() or han:
        out.update(status="bad", ok=False, latency_ms=ms,
                   message="返回的不是维语（可能方向判定或额度有问题）", models=[])
        return out
    out.update(status="ok", ok=True, latency_ms=ms,
               message=f"翻译通道正常 · {ms} ms", models=["zh-uy"])
    return out
