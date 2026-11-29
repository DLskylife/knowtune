"""预问诊自带的最小 LLM 客户端（OpenAI 兼容 chat/completions）。

为什么不用主项目的 LLMClient：那是隔离的一部分。这个包一旦 import
knowtune.generate.llm，就会连带拖进主项目的配置加载、密钥体系、重试策略——
"预问诊能独立部署"就变成了空话。这里只做一件事：往一个 OpenAI 兼容端点
发 chat 请求，超时/报错抛 LLMError，由引擎熔断降级。

配置全部来自环境变量（部署时最不需要解释的东西）：

    PREVISIT_LLM_BASE_URL   例：https://api.deepseek.com/v1（显式直连，优先级最高）
    PREVISIT_LLM_GATEWAY    主服务固定入口，默认 http://127.0.0.1:8000/v1
    KNOWTUNE_GATEWAY        同上；主服务启动时自动写进环境，子进程也能读到
    PREVISIT_LLM_API_KEY    密钥（端点不需要鉴权时可省）
    PREVISIT_LLM_MODEL      模型名（默认取 base_url 同厂常见名，最好显式给）
    PREVISIT_LLM_TIMEOUT    单次请求超时秒数（默认 20，与引擎 timeout_s 独立）

2026-11-04 起默认链路是 **主服务的 /v1 网关**：模型页换端点、换模型，预问诊
不用再改一次自己的配置。网关没起 / 上游模型没加载时，自动退回原来的直连
客户端（挂在主服务里就是主项目的 LLMClient），不会把问诊卡死。
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import httpx

DEFAULT_TIMEOUT_S = 20.0
DEFAULT_GATEWAY = "http://127.0.0.1:8000/v1"
_GATEWAY_ENVS = ("PREVISIT_LLM_GATEWAY", "KNOWTUNE_GATEWAY")

_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


def _proxy_kw(url: str) -> dict[str, Any]:
    """回环地址不要走系统代理。

    机器上开了代理（Clash 之类）时 httpx 默认读 HTTP_PROXY，连
    `http://127.0.0.1:8097` 也会被送进代理绕一圈。实测一次 300 token 的
    调用 5.6s → 2.0s：一轮问诊两次调用，白等三秒半，而且看起来像"本地模型
    就是慢"。云端后端该走代理照走，这里只针对本机。
    """
    host = ""
    try:
        host = (httpx.URL(url).host or "").strip().lower()
    except Exception:                      # 地址解析不了就按默认行为来
        return {}
    return {"trust_env": False} if host in _LOOPBACK else {}


class LLMError(Exception):
    """模型调用失败。引擎捕获后熔断降级，不会把问诊卡死。"""


class OpenAICompatLLM:
    """引擎只依赖一个方法：`complete(msgs, *, temperature, max_tokens) -> str`。

    返回纯文本；失败抛 LLMError。没有配 base_url 时 `from_env` 返回 None，
    引擎拿到 llm=None 就直接走规则——这比"配一个必然失败的客户端"诚实。
    """

    def __init__(self, base_url: str, api_key: str = "",
                 model: str = "", timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model or "default"
        self.timeout_s = float(timeout_s)

    @classmethod
    def from_env(cls) -> "OpenAICompatLLM | None":
        base = os.environ.get("PREVISIT_LLM_BASE_URL", "").strip()
        if not base:
            return None
        return cls(
            base,
            api_key=os.environ.get("PREVISIT_LLM_API_KEY", "").strip(),
            model=os.environ.get("PREVISIT_LLM_MODEL", "").strip(),
            timeout_s=float(os.environ.get("PREVISIT_LLM_TIMEOUT") or DEFAULT_TIMEOUT_S),
        )

    @classmethod
    def from_config(cls, pv: dict[str, Any] | None = None) -> "OpenAICompatLLM | None":
        """按预问诊配置建客户端（独立部署用）。

        优先顺序：环境变量里的 base_url > 配置里的 `llm_base_url` >
        按 `provider` 名字去 models.yaml 里找同名后端。最后这条是给独立部署
        留的路：没有主项目的模型注册表，但可以手写一份 models.yaml 放在旁边。

        密钥只从环境变量取：models.yaml 是可以进 git 的文件，往里写密钥等于
        把密钥提交上去。主项目那边有密钥体系（knowtune.secrets），走的是
        KnowtuneLLMAdapter，不经过这里。
        """
        pv = pv or {}
        base = os.environ.get("PREVISIT_LLM_BASE_URL", "").strip()
        model = os.environ.get("PREVISIT_LLM_MODEL", "").strip()
        provider = str(pv.get("provider") or "").strip()
        if not base:
            base = str(pv.get("llm_base_url") or "").strip()
        if not model:
            model = str(pv.get("model") or "").strip()
        if not base and provider:
            try:
                from .settings import catalog_from_file

                for p in catalog_from_file().get("providers") or []:
                    if p.get("name") == provider:
                        base = str(p.get("base_url") or "")
                        model = model or str(p.get("model") or "")
                        break
            except Exception:            # 目录读不出来就退回"没有模型"
                base = ""
        if not base:
            return None
        return cls(
            base,
            api_key=os.environ.get("PREVISIT_LLM_API_KEY", "").strip(),
            model=model,
            timeout_s=float(os.environ.get("PREVISIT_LLM_TIMEOUT") or DEFAULT_TIMEOUT_S),
        )

    def retune(self, provider: str | None = None, model: str | None = None) -> None:
        """换模型/后端。独立部署的客户端只认模型名，后端在构造时就定死了，
        所以这里只改 model；地址变了要重新 from_config 换对象。"""
        self.model = (model or "").strip() or self.model

    @property
    def provider(self) -> str:
        return f"openai-compatible:{self.base_url}"

    def complete(self, msgs: list[dict[str, str]], *, temperature: float = 0.2,
                 max_tokens: int = 320, reasoning: str | None = None,
                 **_: Any) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": msgs,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if reasoning:
            # 翻译是确定性任务，推理模型的思考只会烧 token 与时间：
            # 实测同一段话 deepseek 默认 5.1s（490 思考 token），
            # reasoning_effort=none 后 1.7s。翻译链一律传 none。
            payload["reasoning_effort"] = reasoning
        try:
            resp = httpx.post(f"{self.base_url}/chat/completions",
                              json=payload, headers=headers,
                              timeout=self.timeout_s, **_proxy_kw(self.base_url))
        except httpx.HTTPError as exc:
            raise LLMError(f"请求失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"端点返回 {resp.status_code}：{resp.text[:200]}")
        try:
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"响应格式不对：{exc}") from exc


# ------------------------------------------------------------- 固定入口 /v1


def gateway_url(pv: dict[str, Any] | None = None) -> str:
    """主服务的固定 OpenAI 兼容入口。

    环境变量优先于配置文件：`knowtune serve` 启动时把实际端口写进
    KNOWTUNE_GATEWAY，子进程（预问诊独立部署、打分台）不用猜端口。
    """
    pv = pv or {}
    for key in _GATEWAY_ENVS:
        got = (os.environ.get(key) or "").strip()
        if got:
            return got.rstrip("/")
    got = str(pv.get("llm_gateway") or "").strip()
    if got and got.lower() not in _OFF_WORDS:
        return got.rstrip("/")
    return DEFAULT_GATEWAY


_OFF_WORDS = {"off", "false", "0", "no", "direct", "禁用", "关闭"}


class GatewayLLM:
    """优先把请求打到主服务 /v1，不通时退回备用客户端。

    为什么要包一层而不是直接把 base_url 改成网关：独立部署时主服务可能压根
    没起，挂在主服务里时又是启动早期（app 在 import 阶段装配，那时候端口
    还没监听）。探活放在第一次 complete() 里做，失败后 `retry_after` 秒内
    不再试，避免每一轮问诊都白等一次超时。

    `source` 给界面上报「现在到底走哪条路」，别让配置写着网关、实际在跑
    直连这种事藏着。
    """

    def __init__(self, base_url: str, fallback: Any = None, *,
                 provider: str = "", model: str = "", api_key: str = "",
                 timeout_s: float = DEFAULT_TIMEOUT_S,
                 retry_after: float = 20.0) -> None:
        self.base_url = (base_url or DEFAULT_GATEWAY).rstrip("/")
        self.fallback = fallback
        self.api_key = (api_key or "").strip()
        self._provider = (provider or "").strip()
        self._model = (model or "").strip()
        self.timeout_s = float(timeout_s)
        self.retry_after = float(retry_after)
        self.source = "gateway"
        self.last_error = ""
        self._down_until = 0.0
        self._model_cache: tuple[str, float] = ("", 0.0)

    @classmethod
    def wrap(cls, pv: dict[str, Any] | None, fallback: Any = None) -> Any:
        """按配置构造。`llm_gateway: false/direct` 时完全不接网关。"""
        pv = pv or {}
        raw = pv.get("llm_gateway")
        # `False or ""` 会变成空串，显式关不掉网关——布尔值得单独认。
        pref = ("false" if raw is False else str(raw or "")).strip().lower()
        if pref in _OFF_WORDS:
            return fallback
        return cls(
            gateway_url(pv), fallback,
            provider=str(pv.get("provider") or "").strip(),
            model=str(pv.get("model") or "").strip(),
            api_key=(os.environ.get("PREVISIT_LLM_API_KEY") or "").strip(),
            timeout_s=float(pv.get("timeout_s") or DEFAULT_TIMEOUT_S),
        )

    @property
    def provider(self) -> str:
        if self.source == "gateway":
            return f"gateway:{self.base_url}"
        return str(getattr(self.fallback, "provider", "") or "direct")

    def retune(self, provider: str | None = None, model: str | None = None) -> None:
        """参数面板保存后调。换模型就立刻重试网关，别让用户等 20 秒。"""
        self._provider = (provider or "").strip()
        self._model = (model or "").strip()
        self._model_cache = ("", 0.0)
        self._down_until = 0.0
        if self.fallback is not None and callable(getattr(self.fallback, "retune", None)):
            self.fallback.retune(provider, model)

    def reconfigure(self, pv: dict[str, Any]) -> None:
        """覆盖层变了：地址/超时/密钥都要跟着变，对象本身留着（熔断状态在上面）。"""
        self.timeout_s = float(pv.get("timeout_s") or DEFAULT_TIMEOUT_S)
        self._down_until = 0.0
        self._model_cache = ("", 0.0)
        self.retune(pv.get("provider") or None, pv.get("model") or None)

    def _default_model(self) -> str:
        """没显式指定模型时，问网关要当前在用的那个。

        /v1/models 在上游没起时会兜底返回配置清单，所以这里拿到的仍然是
        「模型页上选中的那个」，不是随便一个名字。缓存 30 秒，避免每轮
        问诊多一次往返。
        """
        cached, ts = self._model_cache
        if cached and time.monotonic() - ts < 30:
            return cached
        try:
            r = httpx.get(self.base_url + "/models",
                          timeout=min(2.0, self.timeout_s),
                          **_proxy_kw(self.base_url))
            ids = [str(m.get("id")) for m in (r.json().get("data") or [])
                   if isinstance(m, dict) and m.get("id")]
            if ids:
                self._model_cache = (ids[0], time.monotonic())
                return ids[0]
        except Exception:                     # 探不通就让 complete 去走降级
            pass
        return ""

    def complete(self, msgs: list[dict[str, str]], *, temperature: float = 0.2,
                 max_tokens: int = 320, reasoning: str | None = None,
                 **_: Any) -> str:
        now = time.monotonic()
        if now >= self._down_until:
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            # 参数面板里钉了某个端点时，用网关的 provider 路由头带过去；
            # 不把「端点::模型」拼进 model 里，那个语法是网关内部的事。
            if self._provider and self._provider != "gateway":
                headers["X-KnowTune-Provider"] = self._provider
            payload = {
                "model": self._model or self._default_model() or "default",
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if reasoning:
                # 网关是纯转发：这个字段会原样落到上游（百炼认 reasoning_effort）。
                payload["reasoning_effort"] = reasoning
            try:
                resp = httpx.post(self.base_url + "/chat/completions",
                                  json=payload, headers=headers,
                                  timeout=self.timeout_s,
                                  **_proxy_kw(self.base_url))
                if (resp.status_code == 400 and self._provider
                        and "X-KnowTune-Provider" in headers):
                    # 参数面板里还钉着一个已经删掉的端点名。别让整场问诊为
                    # 这一行旧配置一直走规则：去掉路由头按当前默认端点再试一次，
                    # 并记住这个名不能用，后续不再发。
                    headers.pop("X-KnowTune-Provider")
                    self._provider = ""
                    resp = httpx.post(self.base_url + "/chat/completions",
                                      json=payload, headers=headers,
                                      timeout=self.timeout_s,
                                      **_proxy_kw(self.base_url))
                if resp.status_code >= 400:
                    raise LLMError(f"网关返回 {resp.status_code}：{resp.text[:180]}")
                text = str(resp.json()["choices"][0]["message"]["content"] or "").strip()
                self.source = "gateway"
                self.last_error = ""
                return text
            except (httpx.HTTPError, LLMError, KeyError, IndexError, ValueError) as exc:
                self.last_error = str(exc)
                self._down_until = now + self.retry_after
        self.source = "fallback"
        if self.fallback is not None:
            return self.fallback.complete(msgs, temperature=temperature,
                                          max_tokens=max_tokens)
        raise LLMError(f"网关不可用：{self.last_error or '没有可用的备用模型'}")


class TranslatorChain:
    """维语翻译的客户端链。

    为什么不是"一个客户端 + 重试"：翻译失败的常见形态不是连接断了，而是模型
    这次换了脾气——回中文、半翻、加解释。同一个模型原地重试两次多半还是那副
    样子，换一个模型/换一条路由才有用。所以这里按顺序摆几个客户端，谁先给出
    合格译文就用谁。

    客户端由 `previsit.app.build_translator()` 装配（显式模型 + 网关默认模型）。
    """

    def __init__(self, clients: list[Any]) -> None:
        self.clients = [c for c in clients if c is not None]

    def __bool__(self) -> bool:
        return bool(self.clients)

    @property
    def base_url(self) -> str:
        return getattr(self.clients[0], "base_url", "") if self.clients else ""

    @property
    def model(self) -> str:
        return (getattr(self.clients[0], "_model", "") or "") if self.clients else ""

    def models(self) -> list[str]:
        out = []
        for c in self.clients:
            m = getattr(c, "_model", "") or "(网关默认)"
            out.append(str(m))
        return out

    def complete(self, msgs: list[dict[str, str]], *, temperature: float = 0.2,
                 max_tokens: int = 320, reasoning: str | None = None,
                 **_: Any) -> str:
        last: Exception | None = None
        for client in self.clients:
            try:
                out = client.complete(msgs, temperature=temperature,
                                      max_tokens=max_tokens, reasoning=reasoning)
            except Exception as exc:          # 一条路不通，换下一条
                last = exc
                continue
            if (out or "").strip():
                return out
        if last is not None:
            raise last
        raise LLMError("翻译链上没有一个客户端给出内容")


class NiuTransLLM:
    """小牛翻译文本 API 客户端（中↔维）。

    OpenAI 兼容客户端只认 chat 消息，小牛只接受"一段文本 + 源/目标语种"。这里从
    消息里取最后一条 user 内容，按"文本里有没有汉字"判方向（本项目只做中↔维），
    整段一次请求。

    语种代码是 `zh` 和 `uy`——**不是** `ug`：`ug` 会返回 13007（语言不支持），
    这是实测踩出来的。

    免费档 QPS 是 5：这里用信号量限在飞请求 ≤5、并把发起间隔压到 ≥0.22 秒，
    否则并发补译会直接撞 10001（QPS 超限）。限速在本地排队，比被服务端拒绝快。
    """

    def __init__(self, api_key: str, *,
                 base_url: str = "http://api.niutrans.com/NiuTransServer/translation",
                 timeout_s: float = 20.0, max_qps: int = 5) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_s = timeout_s
        self._sem = threading.Semaphore(max(1, max_qps))
        self._lock = threading.Lock()
        self._last = 0.0
        self._min_interval = 1.0 / max(1.0, max_qps)

    @staticmethod
    def _text(msgs: list[dict[str, str]]) -> str:
        for m in reversed(msgs):
            if m.get("role") == "user":
                return str(m.get("content") or "").strip()
        return ""

    def complete(self, msgs: list[dict[str, str]], *, temperature: float = 0.2,
                 max_tokens: int = 320, reasoning: str | None = None,
                 **_: Any) -> str:
        text = self._text(msgs)
        if not text:
            raise LLMError("NiuTrans：没有可翻译的文本")
        to_ug = any("\u4e00" <= ch <= "\u9fff" for ch in text)
        payload = {
            "from": "zh" if to_ug else "uy",
            "to": "uy" if to_ug else "zh",
            "apikey": self.api_key,
            "src_text": text,
        }
        try:
            with self._sem:
                with self._lock:
                    wait = self._min_interval - (time.monotonic() - self._last)
                    if wait > 0:
                        time.sleep(wait)
                    self._last = time.monotonic()
                resp = httpx.post(self.base_url, data=payload, timeout=self.timeout_s)
        except httpx.HTTPError as exc:
            raise LLMError(f"NiuTrans 请求失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"NiuTrans 返回 {resp.status_code}：{resp.text[:200]}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise LLMError(f"NiuTrans 响应不是 JSON：{exc}") from exc
        code = str(data.get("error_code") or "").strip()
        if code not in ("", "0", "000000"):
            raise LLMError(f"NiuTrans {code}: {data.get('error_msg') or ''}")
        out = str(data.get("tgt_text") or "").strip()
        if not out:
            raise LLMError("NiuTrans 返回空译文")
        return out


def build_llm(pv: dict[str, Any] | None, fallback: Any = None) -> Any:
    """统一构造入口：网关优先，退回 fallback；显式关闭网关时直接用 fallback。"""
    return GatewayLLM.wrap(pv, fallback)
