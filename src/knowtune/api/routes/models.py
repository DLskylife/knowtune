"""模型服务路由：后端注册/探测、本地实例启停、OpenAI 兼容网关 /v1、密钥与活动端点。"""

from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from ... import logbus, modelcfg
from ... import roles as roles_mod
from ... import services as services_mod
from ...config import ProviderCfg
from ...frontsite import instcfg
from ..state import state

router = APIRouter()


@router.post("/api/services/probe")
def probe_services(name: str | None = None) -> dict:
    """真正去连。前端在首屏渲染完之后才调它，不让网络等待堵住首屏。"""
    if name:
        if name not in state.cfg.generation.providers:
            raise HTTPException(404, "后端不存在")
        item = services_mod.probe_one(name, state.cfg.generation.providers[name])
        services_mod.record(item)  # 写缓存并落盘，重启后仍显示这次结论
        return {"providers": {name: item}}
    result = services_mod.probe_all(state.cfg, force=True)
    ok = sum(1 for v in result.values() if v.get("ok"))
    logbus.note(f"探测 {len(result)} 个后端，{ok} 个可用", source="services")
    return {"providers": result}


@router.get("/api/models")
def list_models() -> dict:
    data = modelcfg.listing(state.cfg)
    for p in data["providers"]:
        probe = services_mod.cached(
            p["name"], provider=state.cfg.generation.providers.get(p["name"])) or {}
        p["status"] = probe.get("status", "unknown")
        p["latency_ms"] = probe.get("latency_ms")
        p["message"] = probe.get("message", "还没探测")
        p["checked_at"] = probe.get("checked_at")
        # 探测回来的模型 id 列表必须带出去。之前这里只取了 status，前端于是只
        # 能显示"4 个模型可用"却点不到任何一个——用户得自己去 LM Studio 抄名字。
        #
        # 字段名是 `probed` 而不是 `models`：`models` 现在是配置里那份带
        # path / port / 运行状态的清单，两者混用一个键会让卡片上的下拉
        # 分不清"我配的"和"服务上有的"。
        p["probed"] = probe.get("models") or []
        p["model_listed"] = probe.get("model_listed")

    # 探测到的模型并进扁平目录：那些是"服务上真实存在、只是我还没加进清单"的，
    # 恰恰是用户最想选的一批。缺了它们，下拉看着就像"少了一大截"。
    meta = {p["name"]: p for p in data["providers"]}
    seen = {(c["provider"], c["model"]) for c in data["catalog"]}
    for p in data["providers"]:
        for mid in p["probed"]:
            if (p["name"], mid) in seen:
                continue
            seen.add((p["name"], mid))
            data["catalog"].append({
                "provider": p["name"], "model": mid,
                "current": False, "ready": bool(p["ready"]),
                # 探测出来的模型同样要标"纯翻译"，否则前端刚按 kind 过滤完，
                # 这里又被追加回来一条 zh-uy。
                "translate_only": p.get("kind") == "niutrans",
            })
    for c in data["catalog"]:
        m = meta.get(c["provider"]) or {}
        c["provider_label"] = m.get("kind_label") or c["provider"]
        c["local"] = bool(m.get("local"))
    usage: dict[str, list[str]] = {name: [] for name in meta}
    for site in instcfg.load_all():
        for role, value in (site.roles or {}).items():
            provider, _ = roles_mod.split(value)
            if provider in usage:
                usage[provider].append(f"{site.name} {role}")
    for p in data["providers"]:
        p["used_by"] = usage.get(p["name"], [])
    # 外部翻译服务（不走模型网关）。小牛现在已经是 models.yaml 里的端点
    # （`kind: niutrans`），端点卡片自带密钥状态和「测试翻译」探测，这里再报
    # 一遍就是同一屏说两次同一件事。所以只列"还没注册成端点"的外部服务——
    # 将来接别家翻译、暂时不想进端点表时，这一行仍然有意义。
    try:
        from ... import secrets as secrets_mod
        _niu_ready = bool(secrets_mod.get("niutrans"))
    except Exception:                       # 密钥还没 attach / 解密失败
        _niu_ready = False
    _registered = {p["name"] for p in data["providers"]}
    data["translators"] = [] if "niutrans" in _registered else [{
        "name": "niutrans",
        "label": "小牛翻译",
        "kind": "external",
        "configured": _niu_ready,
        "note": "外部翻译服务，不经模型网关",
    }]
    # 没有"当前后端"可置顶，按本地优先、再按名字排，顺序稳定可预期。
    data["catalog"].sort(key=lambda c: (
        not c["local"], c["provider"], c["model"]))
    return data


class ProbeUrlRequest(BaseModel):
    base_url: str = ""
    # 探测用的密钥：填了就用这份，留空则退到该后端已存在内存里的密钥
    api_key: str = ""
    kind: str = "custom"
    model: str = ""
    # 正在编辑哪个后端：带上名字才能复用已存的密钥
    name: str = ""


@router.post("/api/services/probe-url")
def probe_url(req: ProbeUrlRequest) -> dict:
    """按用户刚敲进去的地址探测，保存之前就能确认对不对。

    与 `/api/services/probe` 的区别是它不读注册表、不写缓存：这是"试一下"，
    结果不该污染卡片上显示的状态。
    """
    try:
        clean = modelcfg.validate_url(req.base_url, allow_empty=req.kind == "mock") or None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    tmp = ProviderCfg(
        base_url=clean,
        model=(req.model or "").strip() or "placeholder",
        kind=req.kind,
    )
    # 弹窗里刚敲的密钥只挂在这个临时对象上，不进注册表、更不进配置文件。
    # 留空时带上后端名，探测会自动复用内存里已存的那份密钥。
    tmp.set_inline_key(req.api_key)
    hit = services_mod.probe_one(req.name.strip() or "__probe__", tmp)
    return {
        "ok": hit.get("ok"),
        "status": hit.get("status"),
        "message": hit.get("message"),
        "latency_ms": hit.get("latency_ms"),
        "models": hit.get("models") or [],
    }


class ModelUpsert(BaseModel):
    base_url: str = ""
    model: str = ""
    kind: str = "openai"
    # None = 不改动现有密钥；"" = 清空；非空 = 设为新密钥。
    # 密钥只进内存（knowtune.secrets），永远不写 models.yaml。
    api_key: str | None = None
    # 模型清单（每个模型带 path/port/context），None = 不动。
    # 旧字段名 model_list 继续接受：前端和第三方脚本可能还没跟上来。
    models: list[dict] | None = None
    model_list: list[dict] | None = None
    # 是否把密钥记到本机。None = 不动现有设置；True = 写盘；False = 删掉盘上的
    remember: bool | None = None

    def entries(self) -> list[dict] | None:
        return self.models if self.models is not None else self.model_list


@router.put("/api/models/{name}")
def upsert_model(name: str, req: ModelUpsert) -> dict:
    # 只改「用哪个模型」时不能把探测缓存清掉：缓存里存的是"这台服务上有哪些模型"，
    # 那是服务端的属性，和你选了哪一个无关。以前一律 invalidate，于是用户刚在卡片
    # 下拉里切一个模型，列表立刻消失、卡片退回"还没探测"——看起来就是"一切换就没了"。
    before = state.cfg.generation.providers.get(name)
    sig_before = (before.base_url, before.kind) if before else None
    try:
        result = modelcfg.upsert(
            state.cfg, name, base_url=req.base_url, model=req.model, kind=req.kind,
            models=req.entries(),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    after = state.cfg.generation.providers.get(name)
    sig_after = (after.base_url, after.kind) if after else None
    if sig_before != sig_after:
        services_mod.invalidate(name)

    # 密钥不写进 models.yaml：注册表里永远没有它。
    from ... import secrets as secrets_mod

    if req.api_key is not None:
        key = req.api_key.strip()
        if key:
            secrets_mod.put(name, key)
            services_mod.invalidate(name)     # 换了密钥，之前的探测结论作废
            logbus.note(f"后端 {name} 的密钥已更新", source="models")
        else:
            secrets_mod.drop(name)
            services_mod.invalidate(name)
            logbus.note(f"后端 {name} 的密钥已清空", source="models")

    if req.remember is not None:
        secrets_mod.set_autosave(bool(req.remember))

    logbus.note(
        f"后端 {name} 已保存：{req.model} @ {req.base_url or '-'}", source="models"
    )

    # 密钥一变就同步落盘（默认就是这个行为）。日志必须把"存了 / 只在内存"
    # 说清楚——否则用户只能靠重启一次去猜，而那就是他重填十遍的原因。
    # 注意这里不判 `names()` 非空：把最后一个密钥清掉时，恰恰需要写一次
    # 才能删掉盘上的旧文件（save() 在内存为空时走 forget 分支）。
    if req.api_key is not None or req.remember is not None:
        if not secrets_mod.autosave():
            logbus.note("密钥只保留在本次会话：不落盘，重启后需重填", source="models")
        elif secrets_mod.autosync():
            if secrets_mod.names():
                logbus.note(
                    f"密钥已以密文记到本机（{secrets_mod.backend_label()}）："
                    f"{state.cfg.storage.data_dir / 'secrets.json'}", source="models")
            else:
                logbus.note("已没有需要保存的密钥，本机密钥文件已清除", source="models")
        else:
            logbus.note(
                f"记住密钥失败：{secrets_mod.last_error() or '无法写入 data 目录'}",
                level="WARNING", source="models")
    return {"ok": True, **result, "listing": modelcfg.listing(state.cfg)}


@router.delete("/api/models/{name}")
def delete_model(name: str) -> dict:
    providers = state.cfg.generation.providers
    if name not in providers:
        raise HTTPException(404, "后端不存在")
    if len(providers) <= 1:
        raise HTTPException(400, "至少要留一个后端：先新增一个，再删这个")
    # 没有"当前后端"需要切换——项目里用谁由站点/请求自己指定，删一个端点
    # 只是注册表少一项。引用了它的站点角色会在解析时被 known 校验跳过，
    # 由调用方明确报错，不会静默串到另一个后端。
    try:
        result = modelcfg.remove(state.cfg, name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    services_mod.invalidate(name)
    from ... import secrets as secrets_mod

    secrets_mod.drop(name)      # 后端没了，内存里的密钥也不该留着
    # 盘上那份也得跟着走。不落这一步的话，密钥会以"孤儿"形式留在
    # data/secrets.json 里：端点都删了，重启还会被读回内存。
    secrets_mod.autosync()
    logbus.note(f"后端 {name} 已删除", level="WARNING", source="models")
    return {"ok": True, **result}


class PickDirRequest(BaseModel):
    # 上次选过的目录：窗口一打开就定位在那儿，不用每次从「此电脑」翻下来。
    initial: str = ""
    title: str = "选择放 .gguf 的目录"


@router.post("/api/models/local/pick-dir")
def pick_local_dir(req: PickDirRequest) -> dict:
    """弹系统原生的「选择文件夹」窗口，把绝对路径交回来。

    浏览器给不了绝对路径（`webkitdirectory` 只给相对路径，
    `showDirectoryPicker()` 连盘符都不给），而后端要照着路径扫盘，所以窗口
    只能由本机进程弹。这是唯一能让用户「点着选」而不是「背路径」的路径。

    阻塞式同步端点：用户点完才返回。它占一个线程池线程，但这是本地单人使用
    的界面，同一时刻不会有两个人同时在选目录。
    """
    from ... import dirpick

    try:
        path = dirpick.pick(initial=req.initial, title=req.title)
    except dirpick.PickError as exc:
        # 400 而不是 500：这不是服务出错，是"这台环境弹不出窗口"。
        # 前端据此提示"直接粘贴路径"，路没有堵死。
        raise HTTPException(400, str(exc)) from exc
    return {"path": path, "cancelled": not path}


@router.get("/api/models/local/scan")
def scan_local_models(dirs: str = "", limit: int = 300) -> dict:
    """扫 .gguf。`dirs` 用逗号分隔，必须由调用方明确给出；没有固定默认目录。"""
    from ... import localmodels as local_mod

    want = [d.strip() for d in (dirs or "").split(",") if d.strip()]
    if not want:
        return {"models": [], "dirs": [], "env": local_mod.describe_env(),
                "hint": "请先添加一个扫描目录"}
    try:
        found = local_mod.scan(want, limit=max(1, min(limit, 1000)))
    except OSError as exc:
        raise HTTPException(400, f"扫描失败：{exc}") from exc
    return {
        "models": [m.as_dict() for m in found],
        "dirs": want,
        "env": local_mod.describe_env(),
    }


class AttachRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


@router.post("/api/models/local/attach")
def attach_local_model(req: AttachRequest) -> dict:
    """把一个扫到的 `.gguf` 收进 `data/models`，返回**项目内**路径。

    扫描能看见任意目录里的模型，但清单不能写绝对路径：`config/models.yaml`
    跟着仓库走，`D:\\...` 换台机器就是死链（`test_package_health` 专门拦这条，
    也是对"clone 下来就能跑"的承诺）。所以这里用**硬链接**把文件收编：同一
    分区上零拷贝、不占额外空间，原文件删了这份仍然在；跨分区硬链接建不了，
    就明说原因让人自己搬，不偷偷复制几个 G。
    """
    from ... import paths as paths_mod

    src = paths_mod.resolve_source(req.path)
    if src.suffix.lower() != ".gguf":
        raise HTTPException(400, "只收 .gguf 文件")
    if not src.is_file():
        raise HTTPException(400, f"文件不存在：{src}")

    dest_dir = paths_mod.ROOT / "data" / "models"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        rel = f"data/models/{dest.name}"
        if dest.exists():
            # 同名同大小 = 上次已经收过，直接用，不必再链一次
            if dest.stat().st_size != src.stat().st_size:
                raise HTTPException(
                    400, f"data/models 里已经有一个同名但大小不同的 {src.name}")
            return {"path": rel, "id": dest.stem, "reused": True}
        os.link(src, dest)
    except OSError as exc:
        # Windows 上跨盘 == EXDEV/OSError 17：这不是"程序出错"，是物理限制。
        raise HTTPException(
            400,
            f"这个文件不在 data/models 所在的分区，建不了硬链接。"
            f"把它复制到 data/models 再扫一次。（{exc}）") from exc
    return {"path": rel, "id": dest.stem, "reused": False}


class LocalAction(BaseModel):
    model: str = Field(min_length=1, max_length=120)
    port: int | None = None
    ctx: int | None = None
    ngl: int | None = None
    # 127.0.0.1 = 只本机调；0.0.0.0 = 同一局域网也能调。
    host: str = "127.0.0.1"


@router.post("/api/models/{name}/start")
def start_local_model(name: str, req: LocalAction, request: Request) -> dict:
    """起这个端点下的某个本地模型，并把实例地址回写到端点配置。

    端口可能由 localmodels 自动挑（模型没配 port 时），所以起完必须把 base_url
    改回来——否则配置里写的是 8090、实际跑在 8091，下一次调用直接连不上。
    """
    from ... import localmodels as local_mod

    p = state.cfg.generation.providers.get(name)
    if p is None:
        raise HTTPException(404, "端点不存在")
    entry = p.entry(req.model)
    if entry is None:
        raise HTTPException(404, f"端点「{name}」下没有模型「{req.model}」")
    if not entry.path:
        raise HTTPException(400, f"「{entry.id}」没有本地路径（path），只能连、不能起")

    inst_name = f"{name}/{entry.id}"
    try:
        inst = local_mod.start(
            name=inst_name,
            path=entry.path,
            port=req.port or entry.port,
            ctx=req.ctx or entry.context or local_mod.DEFAULT_CTX,
            ngl=req.ngl,
            alias=entry.id,
            host=req.host,
        )
    except local_mod.LocalError as exc:
        raise HTTPException(400, str(exc)) from exc

    entry.port = inst.port
    p.base_url = inst.base_url
    p.kind = "local"
    # 起了哪个，哪个就是"当前"。界面上没有"设为当前"这颗按钮，也不需要：
    # 本机同一时刻只有一个进程占着显存，base_url 已经指向最后起的那个，model
    # 却还留在旧值上的话，对话页拿到的 id 和实际在跑的模型对不上。
    p.model = entry.id
    modelcfg.persist(state.cfg)
    services_mod.invalidate(name)
    api = local_mod.api_info(inst)
    gateway = str(request.base_url).rstrip("/") + "/v1"
    logbus.note(f"本地实例已启动：{entry.id} @ {api['base_url']}"
                f"（pid {inst.pid}）· 固定入口 {gateway}", source="models")
    return {"ok": True, "instance": inst.as_dict(), "api": api,
            "gateway": gateway, "listing": modelcfg.listing(state.cfg)}


@router.post("/api/models/{name}/stop")
def stop_local_model(name: str, req: LocalAction) -> dict:
    from ... import localmodels as local_mod

    entry = None
    p = state.cfg.generation.providers.get(name)
    if p is not None:
        entry = p.entry(req.model)
    inst_name = f"{name}/{(entry.id if entry else req.model)}"
    try:
        result = local_mod.stop(inst_name)
    except OSError as exc:
        raise HTTPException(400, f"停止失败：{exc}") from exc
    services_mod.invalidate(name)
    logbus.note(f"本地实例已停止：{inst_name}", source="models")
    return {"ok": True, **result, "listing": modelcfg.listing(state.cfg)}


@router.get("/api/models/local/status")
def local_status() -> dict:
    from ... import localmodels as local_mod

    return {"instances": local_mod.running(), "env": local_mod.describe_env()}


# ----------------------------------------------- 对外 OpenAI 兼容网关 /v1
#
# 存在的理由：本地实例「一个模型一个进程一个端口」，端口还可能因为配置的口被占
# 而变化。让别的程序（dify / ccswitch / 脚本 / 预问诊站点）去记 8090、8091、
# 8092 是不现实的。这里给一个**永远不变**的地址——主服务自己的 /v1——由它
# 转发给当前在跑的实例。换模型、换端口、重启实例，外部调用方一个字都不用改。
#
# 支持显式指定：`/v1/chat/completions?provider=local`、请求头
# `X-KnowTune-Provider: local`，或 body 里写 `model: "local::某模型"`。
# 都没写就用当前活动端点；请求里的 model 命中别的端点清单时自动路由过去。


def _gateway_target(request: Request, payload: dict, allow_empty: bool = False) -> tuple[str, ProviderCfg | None, str]:
    providers = state.cfg.generation.providers
    want = (request.query_params.get("provider")
            or request.headers.get("x-knowtune-provider") or "").strip()
    model = str(payload.get("model") or "")

    if not want and "::" in model:
        base_name, real_model = roles_mod.split(model)
        if base_name in providers:
            want, payload["model"] = base_name, real_model
            model = real_model
    if not want and model:
        for name, p in providers.items():
            if p.entry(model) or p.model == model:
                want = name
                break
    # 没有全局默认后端可退：没指定端点就是没指定，列表接口给空、其余报错。
    if not want:
        # 列表类接口（/v1/models）允许空：返回哨兵让调用方给客户端空列表，
        # 而不是 400。真正要转发的 chat/completions 不带 allow_empty，仍走 400。
        if allow_empty:
            return "", None, ""
        raise HTTPException(400, f"端点「（空）」不存在；"
                                f"可用：{', '.join(sorted(providers)) or '（还没配任何端点）'}")
    if want not in providers:
        raise HTTPException(400, f"端点「{want}」不存在；"
                                f"可用：{', '.join(sorted(providers)) or '（还没配任何端点）'}")

    p = providers[want]
    base = (p.base_url or "").rstrip("/")
    if (p.kind or "").strip().lower() == "local" and model:
        # 本地端点下不同模型各占一个端口，base_url 只是"最后一次启动的那个"。
        # 不改这一下，网关就会把 local::A 的请求转给正在跑的 B——对方不校验
        # model 字段，答得又流畅又理直气壮，只是模型不是用户选的那个。
        from ... import localmodels as local_mod

        entry = p.entry(model)
        if entry is not None:
            spot = local_mod.locate(want, entry.id, entry.port)
            if spot["state"] == "down":
                raise HTTPException(503, f"本地模型「{entry.id}」没有在运行"
                                         f"（端口 {int(entry.port)} 连不上）。"
                                         "到「模型服务」页点「启动」。")
            if spot["url"]:
                base = spot["url"]
    if not base:
        # 端点还没填地址，但它的本地模型已经跑起来了：用实例的真实地址。
        from ... import localmodels as local_mod

        for inst in local_mod.running().values():
            if inst.get("state") == "running" and str(inst.get("name", "")).startswith(want + "/"):
                base = str((inst.get("api") or {}).get("base_url") or "")
                if base:
                    break
    if not base:
        raise HTTPException(503, f"端点「{want}」没有可调用的地址："
                                "先在「模型服务」页填 base_url，或点本地模型的「启动」。")
    return want, p, base


def _upstream_headers(p: ProviderCfg, name: str) -> dict[str, str]:
    h = {"Content-Type": "application/json"}
    key = p.api_key(name)
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


def _gateway_timeout() -> float:
    t = getattr(getattr(state.cfg.generation, "timeout", None), "read", 120) or 120
    return float(t)


@router.get("/api/gateway")
def gateway_info(request: Request) -> dict:
    """给界面和文档用：现在有哪些能写死在别处的地址。

    项目没有全局固定后端，这里把**每个**端点都列出来：接入卡上的示例是按
    端点切换的。curl 示例只拿第一个端点的默认模型当占位，不代表"当前后端"。
    """
    from ... import localmodels as local_mod

    root = str(request.base_url).rstrip("/")
    v1 = root + "/v1"
    providers = state.cfg.generation.providers
    live = {k: v for k, v in local_mod.running().items()
            if v.get("state") == "running"}

    # 每个端点一份最小信息：名字、默认模型、是否本地。前端据此生成 chips 与
    # 对应的 curl 示例，切一下就能看到该用哪个 model 字段。
    listed: list[dict] = []
    # 本地实例的直连地址从配置里取：端口固定在 models.yaml，**没启动也给**。
    # 以前只列 running 的实例，3B 没起时整条地址消失，看起来像没配这个模型。
    direct: list[dict] = []
    for name, cfg_p in providers.items():
        listed.append({
            "name": name,
            "model": cfg_p.model or "",
            "local": cfg_p.kind == "local",
            "base_url": (cfg_p.base_url or "").rstrip("/"),
        })
        if cfg_p.kind != "local":
            continue
        for entry in cfg_p.model_list:
            inst = live.get(f"{name}/{entry.id}") or {}
            api = inst.get("api") or {}
            base = (api.get("base_url") or (cfg_p.base_url or "")).rstrip("/")
            if not base:
                continue
            direct.append({
                "endpoint": name,
                "model": entry.id,
                "base_url": base,
                "lan_base_url": api.get("lan_base_url") or "",
                "running": bool(inst),
            })

    # curl 示例只借第一个端点的默认模型当占位：前端接入卡的 chip 会按选中端点
    # 重写 model。这里不再有"当前后端"，provider 字段留空由前端自己挑默认项。
    sample_model = listed[0]["model"] if listed else ""
    curl = (
        f'curl {v1}/chat/completions -H "Content-Type: application/json" '
        f'-d \'{{"model": "{sample_model}", "messages": [{{"role": "user", '
        f'"content": "你好"}}]}}\''
    ) if sample_model else ""
    return {
        "base_url": v1,
        "chat_url": v1 + "/chat/completions",
        "models_url": v1 + "/models",
        "provider": "", "model": sample_model, "curl": curl,
        "providers": listed,
        "direct": direct,
        "hint": "这个地址不随本地实例端口变化；?provider=<端点名> 或 model 里写"
                " <端点名>::<模型名> 可指定后端。",
    }


@router.get("/v1/models")
async def gateway_models(request: Request):
    """OpenAI 客户端接入时第一个打的接口：告诉它有哪些模型。

    容错优先：没配端点、端点没填地址、上游暂时连不上，都返回配置清单
    （或空列表），而不是把 400/503/502 抛给客户端——符合 OpenAI 规范，
    也方便客户端在配置阶段就拿到可用的 model id。
    """
    name, p, base = _gateway_target(request, {}, allow_empty=True)
    if p is None:
        return JSONResponse({"object": "list", "data": []},
                            headers={"X-KnowTune-Upstream": ""})
    try:
        if base:
            async with httpx.AsyncClient(timeout=_gateway_timeout(), trust_env=False) as c:
                r = await c.get(base + "/models", headers=_upstream_headers(p, name))
            if r.status_code < 400:
                return Response(content=r.content, status_code=r.status_code,
                                media_type=r.headers.get("content-type", "application/json"),
                                headers={"X-KnowTune-Upstream": name})
    except httpx.HTTPError:
        pass
    # 上游没起也别让客户端拿到 502：配置清单本身就是"有哪些模型"的可靠答案。
    ids = [m.id for m in p.model_list]
    if p.model and p.model not in ids:
        ids.insert(0, p.model)
    return JSONResponse({"object": "list", "data": [
        {"id": mid, "object": "model", "owned_by": name} for mid in ids]},
        headers={"X-KnowTune-Upstream": name})


@router.post("/v1/chat/completions")
@router.post("/v1/completions")
async def gateway_chat(request: Request):
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "请求体不是合法 JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "请求体必须是 JSON 对象")

    name, p, base = _gateway_target(request, payload)
    tail = "chat/completions" if request.url.path.endswith("chat/completions") else "completions"
    url = base + "/" + tail
    headers = _upstream_headers(p, name)
    timeout = _gateway_timeout()

    if payload.get("stream"):
        async def relay():
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as c:
                async with c.stream("POST", url, json=payload, headers=headers) as r:
                    async for chunk in r.aiter_raw():
                        yield chunk
        return StreamingResponse(relay(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-KnowTune-Upstream": name})
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as c:
            r = await c.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"上游「{name}」连不上：{exc}") from exc
    return Response(content=r.content, status_code=r.status_code,
                    media_type=r.headers.get("content-type", "application/json"),
                    headers={"X-KnowTune-Upstream": name})


class KeysAutosave(BaseModel):
    on: bool = True


@router.post("/api/models/keys/autosave")
def set_keys_autosave(req: KeysAutosave) -> dict:
    """在模型页上直接切换「填了就记住」。

    之前这个开关只藏在编辑弹窗的一个勾选框里：取消一次就写下一个 `secrets.off`
    标记，从此**每次重启都要重填密钥**，而页面上没有任何一处说这件事——用户
    的体感就是"我的 key 又被删了"。现在做成页面上的一行状态 + 一颗按钮。
    """
    from ... import secrets as secrets_mod

    secrets_mod.set_autosave(bool(req.on))
    if req.on:
        ok = secrets_mod.save() if secrets_mod.names() else True
        if ok and secrets_mod.names():
            logbus.note(f"密钥改为记住到本机：{len(secrets_mod.names())} 个已加密落盘",
                        source="models")
        elif not ok:
            logbus.note(f"记住密钥失败：{secrets_mod.last_error() or '无法写入 data 目录'}",
                        level="WARNING", source="models")
    else:
        logbus.note("密钥改为只保留本次会话：盘上那份已删，重启后需重填",
                    level="WARNING", source="models")
    return {
        "ok": True,
        "key_autosave": secrets_mod.autosave(),
        "keys_persisted": secrets_mod.persisted(),
        "error": secrets_mod.last_error(),
        "listing": modelcfg.listing(state.cfg),
    }


@router.post("/api/models/keys/clear")
def clear_all_keys() -> dict:
    """清空所有内存密钥。存在的理由：密钥的唯一归宿是内存，那就得有个
    "现在就把它们全抹掉"的动作，而不是只能靠重启进程。"""
    from ... import secrets as secrets_mod

    gone = secrets_mod.names()
    secrets_mod.wipe_file()      # 连盘上的那份一起删，别留半拉子
    for n in state.cfg.generation.providers:
        services_mod.invalidate(n)
    logbus.note(f"已清空 {len(gone)} 个内存密钥：{', '.join(gone) or '-'}",
                level="WARNING", source="models")
    return {"ok": True, "cleared": gone}
