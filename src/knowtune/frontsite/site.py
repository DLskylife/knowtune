"""前台问答站点（2026-10-28）。

这是给终端用户看的那一层：一个知识库 + 一个端口 + 一套语言，界面上只有提问框
和答案，没有知识库管理、没有参数面板、没有检索调试。它和后台**不共享任何静态
资源**，样式与文案都是另一套（维吾尔语 RTL）。

但它在**同一进程里**跑，直接复用后台已经加载好的检索器、嵌入模型和 LLM 客户端。
这不是偷懒：嵌入模型加载一次要好几十秒、占着几百 MB 显存/内存，前台若另起进程
就得再付一遍，而且两个进程各有一份向量缓存，答案还可能不一致。

问答流程与后台 `/api/ask` 同构但刻意不共用代码：后台那一版带会话预算、调试面板、
反馈 id、审计日志，前台只需要"检索 → 装填 → 流式 → 引用"。把两者强行合成一个
函数，任何一边的改动都会牵动另一边，那才是真正的冗杂。
"""

from __future__ import annotations

import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import answer_localize as answer_localize_mod
from .. import chatctx
from .. import lang as lang_mod
from .. import logbus
from ..db import ensure_session, save_message as _save, utcnow as _utcnow
from ..sse import sse as _sse
from ..generate import cite as cite_mod
from ..generate import evidence
from ..generate.prompt import build_context
from ..ingest.chunker import estimate_tokens
from ..roles import plan as role_plan
from . import instcfg
from .answer import tidy_answer
from .copytext import content_lang, fill_copy
from .routing import provider_for
from .instcfg import default_copy

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _ground_citations(answer: str, draft: str, cits: list,
                      cited_ids: list[int]) -> tuple[str, str, list]:
    """只留下答案真正引用到的来源，编号压实成 1..k。

    原来下发的是 `bundle.citations`——"喂给模型的候选"被当成了"答案的来源"。
    后果是：问"你是谁"这种一句资料都没用的回答，来源面板照样列 8 条（维医综述、
    白癜风指南、焦虑障碍），用户看到的结论是"它引用了知识库"，而正文里一个
    编号都没有。裁剪后点某枚小牌一定能落到列表里。

    编号为什么必须重排：保留原槽位（如只剩 [6]）时，来源面板显示"6"而列表
    只有一行，读者会以为还有 1–5 没展开；正文与列表也不再是同一套编号。
    """
    cited = set(cited_ids or ())
    # 按**正文首次出现**的顺序排，不按原槽位。否则一条先引 [6]、后引 [3] 的答案
    # 压实后会是 [1][2]，但来源面板第一行对应的是原来的第 6 条——读者按编号
    # 顺着找，第一次看到的却是"3"，像中间漏了两条。
    order: list[int] = []
    for m in cite_mod.CITE_RE.finditer(answer or ""):
        n = int(m.group(1))
        if n in cited and n not in order:
            order.append(n)
    kept = [c for n in order for c in cits if c.n == n]
    if not kept:
        return answer, draft, []
    remap = {c.n: i for i, c in enumerate(kept, start=1)}
    if any(old != new for old, new in remap.items()):
        answer = cite_mod.remap_cites(answer, remap)
        # 两段式回退时前端显示的是草稿，编号也得跟着压实。
        if draft:
            draft = cite_mod.remap_cites(draft, remap)
        kept = [replace(c, n=remap[c.n]) for c in kept]
    return answer, draft, kept


def _build_localized_pack(answer: str, draft: str, question: str,
                          citations: list[dict]) -> dict | None:
    """把这一轮屏幕上会出现中文的每一处，一次过翻译模型，产出结构化译文包。

    架构：翻译发生在**提问收尾**，不是在用户切语言那一刻。前端拿到答案时
    译文已经备好落盘，之后切语言只是从本地记录里换文本渲染——零网络、零
    等待、零状态机。旧架构是切语言时才现翻，撞上网关抖动就永远翻不完，
    用户看到的就是"按钮亮着维语、内容还是中文"。

    返回 None 表示这一轮没有中文要翻（本来就是维语答案）。字段与前端
    paintAnswer / questionText / titleText / citText 的取值一一对应：
      ug  → rec.ug（正文）        dug → 中文草稿的译文（见下）
      qu  → rec.qu（用户问题）    tu  → chat.tu（会话标题）
      cit[i].{doc_title,heading_path,preview}
    """
    try:
        is_zh = lambda x: bool(
            x and str(x).strip() and lang_mod.detect(str(x)) == "zh")
        title = re.sub(r"\s+", " ", question).strip()[:40]

        # 预览和前端 citText 一样截到 600 字，保证译文盖住显示的全部内容。
        slots: list[tuple[str, str, str]] = []   # (分组, 键, 原文)
        if is_zh(answer):
            slots.append(("main", "ug", answer))
        # 两段式翻译失败时，前端 done 分支会把屏幕上显示的正文退回中文草稿。
        # 这时 rec.ug 必须对应草稿而不是 answer，否则切到维语拿到的是另一段
        # 文字的译文，用户看到"切了语言但内容对不上"。草稿和正文一起翻，
        # 缓存去重后几乎不增加成本。
        if draft and draft.strip() and draft != answer and is_zh(draft):
            slots.append(("main", "dug", draft))
        if is_zh(question):
            slots.append(("main", "qu", question.strip()))
        if is_zh(title):
            slots.append(("main", "tu", title))
        # 引用的 doc_title / heading_path / preview 全部随语言包一次翻完。
        # 预览确实是整包字数的七成，会拖长语言包（实测 6s → 20s 级），但
        # "切了语言还有中文残留"的代价比多等十几秒更重：用户展开来源看到的
        # 必须是维语。预译失败时前端 `ensureCitPreview` 仍会在展开时兜底补译。
        for i, c in enumerate(citations):
            for f in ("doc_title", "heading_path", "preview"):
                v = c.get(f)
                if not v:
                    continue
                s = str(v)[:600] if f == "preview" else str(v)
                if is_zh(s):
                    slots.append((f"cit{i}", f, s))
        if not slots:
            return None

        uniq = list(dict.fromkeys(s for _, _, s in slots))
        res = answer_localize_mod.localize_texts(uniq)
        trans = dict(zip(uniq, res.get("translations") or []))
        pack: dict = {"ug": "", "dug": "", "qu": "", "tu": "", "cit": {}}
        for group, key, src in slots:
            out = trans.get(src) or ""
            if not out:
                continue
            if group == "main":
                pack[key] = out
            else:
                pack["cit"].setdefault(group, {})[key] = out
        # 没有任何一条翻成就别推空包——前端收到空包会误以为"翻过了"。
        if not (pack["ug"] or pack["dug"] or pack["qu"] or pack["tu"]
                or pack["cit"]):
            return None
        return pack
    except Exception:
        return None

# 维吾尔语回答时，模型偶尔会偷懒吐中文（资料是中文的）。这句兜底指令放在
# 用户问题后面再压一次，比只在系统提示里说一次的服从率高得多。
_LANG_TAIL = {
    "ug": "\n\n(جاۋابنى چوقۇم ئۇيغۇر تىلىدا يېزىڭ.)",
    "zh": "\n\n（回答必须用中文。）",
    "en": "\n\n(Answer in English.)",
}

# assistant 位置的续写起点。见 _stream_answer 里的说明。
_PREFILL = {"ug": "جاۋاب: "}


class SiteAsk(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    history: list[dict] | None = None
    # 当前界面语言（右上角高亮的那颗）。答案语言跟着它走，不跟提问语言走：
    # 高亮维语却在下面看到一整段中文，是最难解释的一种不一致——用户会以为
    # 翻译坏了，其实是我们把"用哪种语言回答"交给了模型对提问的语种猜测。
    ui_lang: str = ""
    # 左侧板块：med = 维医问答，classic = 古籍问答。留空 = 整库检索。
    corpus: str = ""


class SiteFeedback(BaseModel):
    """前台「有用／无用」。字段与后台 /api/feedback 对齐。

    前台一直往 message 表写问答，却没有收集入口：数据攒了一堆，一条都标注
    不上。而这些恰恰是最真实的用户反馈——终端用户不会跑去后台点按钮。
    """

    message_id: int
    verdict: str = "up"
    comment: str = ""


def _draft_messages(bundle, question: str, history: list[dict] | None,
                    draft_lang: str) -> list[dict]:
    """两段式里"先用资料语言写草稿"的消息。"""
    msgs = bundle.messages(question, history or [])
    tail = _LANG_TAIL.get(draft_lang, "")
    if tail and msgs:
        msgs[-1] = {**msgs[-1], "content": msgs[-1]["content"] + tail}
    return msgs


def _split_for_translate(text: str, limit: int = 300) -> list[str]:
    """按段落/句末标点把草稿切成小段，给"整段翻不动"时的分段重试用。

    整段一次要译文时，模型容易在最开始就把预算烧在思考上（实测一份 168 字
    的草稿能烧掉 2197 个 reasoning token）。切小之后每段单独计费、单独失败，
    坏一段不会连累整篇。
    """
    out: list[str] = []
    for para in (text or "").split("\n"):
        para = para.strip()
        if not para:
            continue
        if len(para) <= limit:
            out.append(para)
            continue
        buf = ""
        for ch in para:
            buf += ch
            if len(buf) >= limit and ch in "。！？；.!?;":
                out.append(buf)
                buf = ""
        if buf.strip():
            out.append(buf)
    return [p for p in out if p.strip()]


def _pack_for_parallel(text: str, limit: int = 240) -> list[str]:
    """把草稿切成"每段不超过 limit 字"的若干段，尽量少切。

    `_split_for_translate` 是给串行兜底用的，它按换行先切，一段 80 字的
    小段落也单独成段——并发时这直接把段数抬到 6 个以上，4 路要跑两轮，
    等于白等一轮。这里改成先按句末标点拆散、再贪心填满：700 字的草稿
    得到 3 段而不是 6 段，一轮并发就翻完。

    段内必须**保留换行**。早先这里用 `buf += p` 直接拼，把 `### 小标题`、
    `- 要点` 和上一句粘成一行：模型收到的原文已经没有结构，译文自然也
    没有结构，界面上就是"### 四类特点- 干热气质：……"糊成一整段。
    现在按行成单元、段内用换行连接；只有同一行里被句末标点切开的碎片
    才直接相连（那是同一句话的续写）。
    """
    units: list[str] = []
    for line in (text or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        if len(line) <= limit:
            units.append(line)
            continue
        buf = ""
        for ch in line:
            buf += ch
            if len(buf) >= limit and ch in "。！？；.!?;":
                units.append(buf)
                buf = ""
        if buf.strip():
            units.append(buf)

    segs: list[str] = []
    buf = ""
    for unit in units:
        cand = unit if not buf else buf + "\n" + unit
        if buf and len(cand) > limit:
            segs.append(buf)
            buf = unit
        else:
            buf = cand
    if buf.strip():
        segs.append(buf)
    return segs


def _translate_parallel(llm: Any, sys_msg: dict, segs: list[str], provider: str,
                        workers: int = 6) -> list[str]:
    """分段并发翻译，按原文顺序返回；某段没译出就退回该段原文。

    为什么不再整段流式：整段发出去时，译文要等模型把整篇都吐完才算完，
    而"吐完"的耗时随字数线性增长——siliconflow 的 MT 模型翻 400 字实测
    52 秒。切成 240 字一段、开 4 路并发，同一篇 17 秒就翻完（2026-11-22
    实测，各段 9.4/15.9/16.7s）。分段之间互不相干，没有跨段指代需要
    统一，切开的代价只是每段开头少一点上下文，比 52 秒的等待划算得多。

    仍然按顺序取结果（`futs` 按 segs 原序排列），所以拼接顺序永远正确；
    只是第一段没回来之前不会有字，这一点和串行一样。
    """
    if not segs:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(segs))) as ex:
        futs = [
            ex.submit(
                lambda s=seg: (llm.complete(
                    [sys_msg, {"role": "user", "content": s}],
                    provider=provider, temperature=0.2,
                    max_tokens=min(4096, max(1200, len(s) * 12)),
                    reasoning="none",
                ).text or "").strip()
            )
            for seg in segs
        ]
        out: list[str] = []
        for seg, fut in zip(segs, futs):
            try:
                txt = fut.result()
            except Exception:
                txt = ""
            # 判"译出来了"用语言检测而不是"非空"：模型完全可能把中文原样
            # 吐回来，那也是非空的。与串行兜底同一口径。
            out.append(txt if txt and lang_mod.detect(txt) != "zh" else seg)
        return out


def build_site(spec, state: Any) -> FastAPI:
    """spec: `instcfg.InstanceSpec`；state: 后台的 `AppState`。

    这里的 `spec` 只是**启动那一刻的快照**，请求期一律走 `_cur()` 现读。

    以前整个 app 闭包捕获这一份快照：后台改个标题、换个翻译模型，都得把站点
    停掉再起一次才生效，于是「保存」按钮背后藏了一次 3 秒的断服。那些字段
    没有一个碰 socket，没有任何理由为它们重启；真正非重启不可的只有端口和
    监听地址（uvicorn 启动时就把绑定关系定死了）。
    """
    app = FastAPI(title=spec.title or spec.name, docs_url=None, redoc_url=None)

    name = spec.name
    _warned = False

    def _cur():
        """请求期现读配置。读坏了就退回启动时的快照，绝不能让一个写到一半的
        配置把整个站点打成 500。

        但**第一次失败必须留痕**：第一版这里光写了 `except Exception: return spec`，
        又忘了 `import instcfg`，于是每次请求都抛 NameError、每次都被吞掉、
        每次都安静地返回启动快照——表现是"保存成功、界面不变"，查了半天配置
        文件和进程，因为没有任何一处报错。
        """
        nonlocal _warned
        try:
            latest = instcfg.get(name)
        except Exception as exc:
            if not _warned:
                _warned = True
                logbus.note(f"站点 {name} 读配置失败，退回启动快照："
                            f"{type(exc).__name__}: {exc}", level="ERROR", source="sites")
            return spec
        return latest or spec

    def _section_on(key: str) -> bool:
        """这个站点当前开没开某个板块。读配置失败按"开"处理——
        一次读盘抖动不该让患者的问诊入口消失。"""
        try:
            return bool(_cur().section(key)["enabled"])
        except Exception:
            return True

    class _SectionGate:
        """按站点配置决定 /previsit 存不存在。

        只在导航里藏掉入口是不够的：地址还能直接打开，那就是"关了但没关干净"。
        这里每次请求现读配置，所以后台一保存（不用重启）入口就真的没了。
        """

        def __init__(self, inner) -> None:
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope.get("type") == "http" and not _section_on("pv"):
                resp = JSONResponse(
                    {"detail": "这个站点没有开放预问诊"}, status_code=404,
                )
                await resp(scope, receive, send)
                return
            await self.inner(scope, receive, send)

    # 预问诊挂在同一个站点下（/previsit/api/...），前端把它画成第三个板块，
    # 不是另开一页：终端用户不用换端口、不用记第二个地址。
    # 挂载失败只影响这一个入口，绝不能把整个问答站点带崩——所以吞异常
    # 但要留痕：静默吞掉的话，现象就是"入口点进去 404"，而日志里什么都没有。
    try:
        from ..previsit.app import create_app as _previsit_app

        # 桥接层的 create_app() 内部走 build_engine：它会把 DPAPI 里的翻译密钥
        # 交给预问诊那一层。不要在这里自己传引擎（那个签名是无参的）。
        app.mount("/previsit", _SectionGate(_previsit_app()))
    except Exception as exc:
        logbus.note(f"预问诊挂载失败，站点其余功能不受影响："
                    f"{type(exc).__name__}: {exc}", level="ERROR", source="sites")

    def _langs(s) -> tuple[str, str]:
        lg = s.lang if s.lang in {"ug", "zh", "en"} else "ug"
        # 知识库内容的语言。与回答语言不同就必须先翻译问题再检索——中文嵌入模型
        # 编码不出维吾尔语的语义。导入了维吾尔语语料时把实例的 kb_lang 改成 ug，
        # 翻译这一步会自动跳过。
        kl = (getattr(s, "kb_lang", "") or "zh").lower()
        return lg, kl

    def _static(name_: str) -> Path:
        # 只放行固定几个文件名：目录穿越在这里没有任何收益
        return STATIC_DIR / name_

    # 和后台同一个教训：FileResponse 不带 Cache-Control，WebView 会启发式缓存
    # index.html/app.js，改版后用户拿到的还是旧界面。前台页面总共三个小文件，
    # 一律 no-cache（协商缓存命中就 304），正确性没有任何理由向零开销妥协。
    @app.middleware("http")
    async def no_stale_static(request: Request, call_next):
        resp = await call_next(request)
        # no-store，不是 no-cache：这轮用户就是拿旧页面在问"按钮在哪"。
        # 三个文件加起来不到 20KB、还都在本机，为省这点字节冒"改了没生效"的
        # 风险不划算。
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _provider(role: str, kb_cfg: Any, s=None, section_roles=None) -> str:
        """按角色挑后端：板块 roles → 站点 roles → 系统 roles → 站点 provider → 当前默认。

        每一级都可能指向一个已经改名或删掉的后端，roles.resolve 会逐层退让，
        最坏情况是退化成"不分工"，绝不会让站点 500。
        `s` 是本次请求读到的配置：换了翻译模型不该等重启才生效。
        `section_roles` 是当前板块的覆盖（med/classic 各自可钉后端）。
        """
        return provider_for(role, spec=s or _cur(), kb_cfg=kb_cfg, cfg=state.cfg,
                            section_roles=section_roles or {})

    def _classic_kb_id(conn, s) -> int:
        """古籍板块真正绑的是哪个库。0 = 没独立库，退回按标题分。

        库被删了、或者库里一篇 ready 文档都没有，都当作"还没分库"：
        这样先改配置后搬数据（或者反过来搬完又撤销）的窗口里，板块不会
        突然变成一片空白，问答也不会拿维医指南冒充古籍。

        另一个坑：`classic_kb_id` 写错号也不会报错，只会"安静地用错库"。
        2026-11-28 它漂成 3，而 #3 被换成「临床药理」的 OCR 全量导入，
        古籍栏于是只剩一篇 clinical_pharmacology_ocr.md——书目全对、内容全错。
        `config/instances.yaml` 里那段注释会被 instcfg 整份重写抹掉，所以
        这里再记一份。
        """
        cid = max(0, int(getattr(s, "classic_kb_id", 0) or 0))
        if not cid or cid == int(s.kb_id):
            return 0
        if conn.execute("SELECT 1 FROM kb WHERE id=?", (cid,)).fetchone() is None:
            return 0
        if conn.execute(
            "SELECT 1 FROM document WHERE kb_id=? AND status='ready' LIMIT 1", (cid,)
        ).fetchone() is None:
            return 0
        return cid

    def _scope_kb(conn, s, scope: str) -> int:
        """检索时该传哪个 kb_id。判据必须和 _corpora 完全一致。"""
        return _classic_kb_id(conn, s) if scope == "classic" else int(s.kb_id)

    def _info_kb_ids(conn, s) -> list[int]:
        """界面上"这个站点有多少资料"要数上所有板块库。"""
        ids = [int(s.kb_id)]
        cid = _classic_kb_id(conn, s)
        if cid:
            ids.append(cid)
        return ids

    def _corpora(conn, s) -> dict[str, list[int]]:
        """把资料分成「维医」与「古籍」两拨，返回各自的 doc_id。

        为什么要分：库里同时躺着《黄帝内经》《本草纲目》和维吾尔医诊疗
        指南。混着检索时，"肚子疼"会命中《本草纲目》的"腹中虚冷"，模型再
        把它当维医方案讲出来——用户看到的是一段有引用、有剂量、但根本
        不是维医的答案。分板块之后，各自只在自己的语料里检索。

        两种模式：
        * classic_kb_id 指向一个装了资料的库 → 古籍就是那个库的全部文档，
          主库剩下的归维医。归属落在数据上，不靠标题字符串。
        * 没配（或独立库是空的）→ 沿用老办法，在主库里按标题含
          classic_keywords 分。这条兜底让配置文件和数据迁移不必同秒生效。
        """
        keys = [str(k) for k in (getattr(s, "classic_keywords", None) or []) if str(k)]
        rows = conn.execute(
            "SELECT id, title FROM document WHERE kb_id=? AND status='ready'",
            (s.kb_id,),
        ).fetchall()
        out: dict[str, list[int]] = {"med": [], "classic": []}
        cid = _classic_kb_id(conn, s)
        if cid:
            out["classic"] = [
                int(r["id"]) for r in conn.execute(
                    "SELECT id FROM document WHERE kb_id=? AND status='ready'", (cid,))
            ]
            # 独立库接管之后主库剩下的都算维医；但标题还带"古籍"的残留
            # 仍然排除，免得搬到一半时古籍串进维医答案。
            for r in rows:
                title = str(r["title"] or "")
                if keys and any(k in title for k in keys):
                    continue
                out["med"].append(int(r["id"]))
            return out
        for r in rows:
            title = str(r["title"] or "")
            if keys and any(k in title for k in keys):
                out["classic"].append(int(r["id"]))
            else:
                out["med"].append(int(r["id"]))
        return out


    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(_static("index.html"))

    @app.get("/app.js")
    def js() -> FileResponse:
        return FileResponse(_static("app.js"), media_type="application/javascript")

    @app.get("/style.css")
    def css() -> FileResponse:
        return FileResponse(_static("style.css"), media_type="text/css")

    @app.get("/quiz.json")
    def quiz_json() -> FileResponse:
        """体质自测题库（中文 + 维吾尔语）。前端按界面语言取一份。"""
        return FileResponse(_static("quiz.json"), media_type="application/json")

    @app.get("/api/info")
    def info() -> dict:
        s = _cur()
        lang_, kb_lang_ = _langs(s)
        conn = state.db.conn()
        kb = conn.execute("SELECT id, name, description FROM kb WHERE id=?", (s.kb_id,)).fetchone()
        if kb is None:
            raise HTTPException(404, "实例绑定的知识库已不存在")
        # 分库之后"31 篇文档"要数上古籍库，否则用户搬完资料会以为少了 5 篇。
        kb_ids = _info_kb_ids(conn, s)
        marks = ",".join("?" for _ in kb_ids)
        docs = conn.execute(
            f"SELECT COUNT(*) c FROM document WHERE kb_id IN ({marks}) AND status='ready'",
            kb_ids,
        ).fetchone()["c"]
        chunks = conn.execute(
            "SELECT COUNT(*) c FROM chunk c JOIN document d ON d.id=c.doc_id"
            f" WHERE d.kb_id IN ({marks}) AND c.generation=d.active_gen", kb_ids,
        ).fetchone()["c"]
        corp = _corpora(conn, s)
        cid = _classic_kb_id(conn, s)
        classic_name = ""
        if cid:
            row = conn.execute("SELECT name FROM kb WHERE id=?", (cid,)).fetchone()
            classic_name = str(row["name"] or "") if row else ""
        # 每个板块各自的片段数。侧栏顶部那行"多少篇文档 · 多少片段"必须和
        # 紧挨着的库名说同一件事：以前只有全站合计，切到古籍板块会出现
        # 「古籍知识库 · 31 篇文档 · 1442 个片段」，而那个库实际只有 5 篇。
        chunk_by_doc = {
            int(r["doc_id"]): int(r["n"]) for r in conn.execute(
                "SELECT d.id AS doc_id, COUNT(*) AS n FROM chunk c"
                " JOIN document d ON d.id=c.doc_id"
                f" WHERE d.kb_id IN ({marks}) AND c.generation=d.active_gen"
                " GROUP BY d.id", kb_ids)
        }

        def corpus_stat(ids: list[int]) -> dict:
            return {
                "docs": len(ids),
                "chunks": sum(chunk_by_doc.get(i, 0) for i in ids),
                "available": bool(ids),
            }
        main_copy_raw = {
            "title": s.title, "subtitle": s.subtitle, "welcome": s.welcome,
            "samples": s.samples, "disclaimer": s.disclaimer,
        }
        alt_raw = {k: v for k, v in (s.alt or {}).items() if k != "lang"}
        # 界面文案是前台固定内置值：实例字段若有人写过就沿用，空的由 fill_copy
        # 按语言用 instcfg.default_copy 补齐。提示词配置不再管文案。
        # 语言标签由内容决定，不由配置里的 lang 决定。详见 _content_lang：
        # 配置和文案都靠人手填，一旦填反，界面上就会出现"高亮中文、正文维语"，
        # 而且点切换只换内容不换高亮——用户完全没有办法自己纠正。
        main_lang = content_lang(
            [main_copy_raw.get("title"), main_copy_raw.get("welcome"),
             main_copy_raw.get("subtitle")], fallback=lang_)
        alt_lang = content_lang([alt_raw.get("title"), alt_raw.get("welcome")],
                                 fallback=str((s.alt or {}).get("lang") or "").lower())
        # 两套内容判成同一种语言 = 这颗切换按钮点下去什么都不会变。此时把
        # 没填全的那边用内置文案补齐（_fill_copy），保证"点一下就真的换语言"。
        if not alt_lang or alt_lang == main_lang:
            alt_lang = "zh" if main_lang != "zh" else "ug"
        main_copy = fill_copy(main_copy_raw, main_lang)
        alt_copy = fill_copy(alt_raw, alt_lang)
        # 知识库显示名也是界面文字。库里存的是中文名，切到维语界面还挂着
        # 四个汉字，比按钮文字没翻更显眼——这套名字允许站点单独配。
        main_name = str(getattr(s, "kb_name", "") or "").strip() or kb["name"]
        alt_name = str(alt_raw.get("kb_name") or "").strip() or kb["name"]
        return {
            "name": s.name,
            # 让别的进程能认出"这个端口上是知谱的前台站点"。两个后台同时开着时，
            # 后者靠这两个字段判断该不该重复启动，而不是笼统报"端口被占用"。
            "app": instcfg.SITE_APP_TAG,
            "pid": os.getpid(),
            "port": s.port,
            "lang": main_lang,
            "dir": "rtl" if main_lang == "ug" else "ltr",
            # 配置里声明的那个值：只在排查"为什么判定和填写不一样"时有意义。
            "site_lang": lang_,
            "alt": {"lang": alt_lang, "dir": "rtl" if alt_lang == "ug" else "ltr",
                    "kb_name": alt_name, **alt_copy},
            "kb_id": s.kb_id,
            "kb_ids": kb_ids,
            "kb_name": main_name,
            "kb_name_raw": kb["name"],
            "kb_desc": kb["description"] or "",
            "docs": int(docs),
            "chunks": int(chunks),
            "answer_lang": main_lang,
            "query_lang": main_lang,
            "kb_lang": kb_lang_,
            "answer_mode": getattr(s, "answer_mode", "direct"),
            "cross_lingual": main_lang != kb_lang_,
            # 左侧那三个板块里，前两个是检索范围不同的同一套问答；预问诊是
            # 另一个引擎（/previsit/api/... 已挂在同一个站点下）。docs 给界面
            # 显示"这个板块有多少资料"，也是"古籍版块为不为空"的唯一依据——
            # 空板块的入口应该说明原因，而不是让用户点进去问一个永远没有
            # 引用的答案。
            #
            # enabled / name 来自实例配置的 sections：入口开不开、叫什么，都是
            # 这个站点自己的事，不该写死在 i18n 里。预问诊也放进 corpora，
            # 前端一个循环就能把三个板块画完，不必为它单开一条特殊路径。
            "corpora": {
                "med": {**corpus_stat(corp["med"]),
                        "kb_id": int(s.kb_id),
                        "kb_name": main_name,
                        **s.section("med")},
                "classic": {**corpus_stat(corp["classic"]),
                            "kb_id": cid or int(s.kb_id),
                            # 切到古籍板块时侧栏该显示哪个库的名字
                            "kb_name": classic_name or kb["name"],
                            **s.section("classic")},
                "pv": {"docs": 0, "chunks": 0,
                       "available": bool(s.section("pv")["enabled"]),
                       "kb_id": 0, "kb_name": main_name,
                       **s.section("pv")},
            },
            "previsit": {"available": bool(s.section("pv")["enabled"]),
                         "name": s.section("pv")["name"],
                         "mount": "previsit"},
            "roles": role_plan(
                instance_roles=getattr(s, "roles", {}) or {},
                instance_provider=s.provider or "",
                known=getattr(state.cfg.generation, "providers", {}) or {},
            ),
            # 每个检索型板块（med/classic）各自解析出的实际后端。板块钉了覆盖
            # 就反映在这里，前端切板块时能显示"这个板块实际用谁"。
            "section_roles": {
                key: role_plan(
                    instance_roles=getattr(s, "roles", {}) or {},
                    instance_provider=s.provider or "",
                    known=getattr(state.cfg.generation, "providers", {}) or {},
                    section_roles=s.section(key)["roles"],
                )
                for key in ("med", "classic")
            },
            **main_copy,
        }

    @app.get("/api/cite/{chunk_id}")
    def cite(chunk_id: int) -> dict:
        """引用溯源：按片段 id 取原文，并给出同文档内的上一段 / 下一段。

        只放行站点绑定库（维医 + 古籍）里的片段——这是公开站点，不能拿它当
        任意库的读取口。
        """
        s = _cur()
        conn = state.db.conn()
        allowed = {int(x) for x in _info_kb_ids(conn, s)}
        row = conn.execute(
            "SELECT c.id, c.doc_id, c.seq, c.text, c.heading_path, c.page_no,"
            " d.title, d.kb_id, d.active_gen"
            " FROM chunk c JOIN document d ON d.id=c.doc_id"
            " WHERE c.id=? AND c.generation=d.active_gen",
            (chunk_id,),
        ).fetchone()
        if row is None or int(row["kb_id"]) not in allowed:
            raise HTTPException(404, "片段不存在或不属于本站点")
        gen = int(row["active_gen"] or 0)
        prev = conn.execute(
            "SELECT id FROM chunk WHERE doc_id=? AND generation=? AND seq<?"
            " ORDER BY seq DESC LIMIT 1",
            (row["doc_id"], gen, row["seq"]),
        ).fetchone()
        nxt = conn.execute(
            "SELECT id FROM chunk WHERE doc_id=? AND generation=? AND seq>?"
            " ORDER BY seq ASC LIMIT 1",
            (row["doc_id"], gen, row["seq"]),
        ).fetchone()
        return {
            "id": int(row["id"]),
            "doc_id": int(row["doc_id"]),
            "seq": int(row["seq"]),
            "text": row["text"],
            "heading_path": row["heading_path"] or "",
            "page_no": row["page_no"],
            "title": row["title"],
            "prev": int(prev["id"]) if prev else None,
            "next": int(nxt["id"]) if nxt else None,
        }

    @app.get("/api/classic/docs")
    def classic_docs() -> list[dict]:
        """古籍书目：卷名 + 片段数 + 首段 id，前端阅读器按这个列目录。"""
        s = _cur()
        conn = state.db.conn()
        cid = _classic_kb_id(conn, s)
        if not cid:
            return []
        rows = conn.execute(
            "SELECT d.id, d.title,"
            " (SELECT COUNT(*) FROM chunk c WHERE c.doc_id=d.id"
            "  AND c.generation=d.active_gen) AS chunks,"
            " (SELECT c.id FROM chunk c WHERE c.doc_id=d.id"
            "  AND c.generation=d.active_gen ORDER BY c.seq LIMIT 1) AS first_chunk"
            " FROM document d WHERE d.kb_id=? AND d.status='ready'"
            # 阅读器先给《回回药方》目录，再其余卷，最后才是背景参考：
            # 按标题排序会把「参考·…」排到最前面，打开先看到维基条目。
            " ORDER BY CASE WHEN d.title LIKE '回回藥方目錄%' THEN 0"
            "               WHEN d.title LIKE '回回藥方%' THEN 1 ELSE 2 END,"
            "          d.title",
            (cid,),
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "title": r["title"],
                "chunks": int(r["chunks"]),
                "first_chunk": int(r["first_chunk"]) if r["first_chunk"] is not None else None,
            }
            for r in rows
        ]

    @app.get("/api/classic/doc/{doc_id}")
    def classic_doc(doc_id: int, start: int = 0, count: int = 30) -> dict:
        """整本古籍的一窗正文。

        阅读器原来是「一段一弹窗」：1120 段的库要点上千次"下一段"，一屏只有
        几行字。改成按窗取（默认 30 段），前端连续渲染、往下读续下一窗。
        不做"整本一次取回"：整本 JSON 是 475~912 KB（OCR 文本里塞满空格），
        手机端光下载就要几秒，只为了读第 3 页。

        `start` 是 chunk.seq（不是数组下标）——引用跳转要知道"从第几段开始"，
        而这个号是库里现成的。
        """
        s = _cur()
        conn = state.db.conn()
        cid = _classic_kb_id(conn, s)
        if not cid:
            raise HTTPException(404, "古籍库未配置")
        doc = conn.execute(
            "SELECT id, title, active_gen FROM document"
            " WHERE id=? AND kb_id=? AND status='ready'",
            (doc_id, cid),
        ).fetchone()
        if doc is None:
            raise HTTPException(404, "这本书不存在")
        gen = int(doc["active_gen"] or 0)
        n = max(1, min(int(count), 60))
        first = max(0, int(start))
        rows = conn.execute(
            "SELECT id, seq, page_no, text FROM chunk"
            " WHERE doc_id=? AND generation=? AND seq>=?"
            " ORDER BY seq ASC LIMIT ?",
            (doc_id, gen, first, n),
        ).fetchall()
        total = conn.execute(
            "SELECT COUNT(*) FROM chunk WHERE doc_id=? AND generation=?",
            (doc_id, gen),
        ).fetchone()[0]
        return {
            "id": int(doc["id"]),
            "title": doc["title"],
            "total": int(total),
            "start": first,
            "chunks": [
                {
                    "id": int(r["id"]),
                    "seq": int(r["seq"]),
                    "page_no": r["page_no"],
                    "text": r["text"],
                }
                for r in rows
            ],
        }

    @app.post("/api/ask")
    def ask(req: SiteAsk) -> StreamingResponse:
        trace_id = str(uuid.uuid4())
        s = _cur()
        conn0 = state.db.conn()
        # 板块决定这次检索落在哪个知识库：维医问答用主库，古籍问答用
        # classic_kb_id。配置和生成参数也必须跟着这个库走，不能拿主库的
        # 覆盖值去答古籍题（分库之后两边的参数可以各自调）。
        scope = str(getattr(req, "corpus", "") or "").strip().lower()
        if scope not in ("med", "classic") or not s.section(scope)["enabled"]:
            # 板块被关掉后，带着旧 corpus 值发过来的请求（浏览器缓存的老页面、
            # 二次封装的客户端）按整库检索处理，而不是继续在被关掉的板块库里找。
            scope = ""
        scope_kb_id = _scope_kb(conn0, s, scope)
        lang, kb_lang = _langs(s)
        kb_cfg = state.effective_cfg(scope_kb_id)
        # 板块级角色覆盖：med/classic 各自可钉一个与站点不同的后端。scope 为
        # 空（整库检索）时不套板块覆盖，回到站点级。
        section_roles = s.section(scope)["roles"] if scope in ("med", "classic") else {}
        # 同一个后端干所有活儿是默认值，不是原则：翻译和输出可以用不同的模型。
        # 这里各取一次，/api/info 里能看到实际用了谁。
        gen_provider = _provider("generate", kb_cfg, s, section_roles)
        tr_provider = _provider("translate", kb_cfg, s, section_roles)
        q_lang = lang_mod.detect(req.question)
        # 答案语言跟**界面**语言，不跟提问语言。
        # 以前是"中文问就中文答"，理由是省一次翻译；代价是界面明明高亮着
        # 维语，答案却是一整段中文——翻译一旦失败，用户连"是不是没翻"都
        # 判断不了。现在右上角是什么语言，答案就是什么语言，这是一条对用户
        # 可见的承诺，不该为了省几秒让位。
        ui_lang = (req.ui_lang or "").strip().lower()
        site_lang = content_lang([s.title, s.welcome, s.subtitle], fallback=lang)
        if ui_lang in ("ug", "zh", "en"):
            answer_lang = ui_lang
        elif q_lang in ("ug", "zh", "en"):
            answer_lang = q_lang
        else:
            answer_lang = site_lang or lang

        session_id = req.session_id
        ensure_session(conn0, session_id, scope_kb_id, req.question)

        def stream() -> Iterator[str]:
            try:
                yield from _impl()
            except Exception as exc:
                # HTTP 200 已经发出去了，不兜住前端只会一直转圈
                yield _sse("error", {"message": f"{type(exc).__name__}: {exc}",
                                     "trace_id": trace_id})

        def _impl() -> Iterator[str]:
            conn = state.db.conn()
            two_stage = (
                getattr(s, "answer_mode", "direct") == "translate"
                and answer_lang != kb_lang
            )
            dst_label = {"ug": "维吾尔语", "zh": "中文", "en": "English"}.get(
                answer_lang, answer_lang)
            if not state.embedder.is_loaded:
                w = state.warm
                if w["state"] in ("pending", "loading"):
                    msg = "بىلىم ئامبىرى تېخى تەييار ئەمەس، بىردەم ساقلاڭ." \
                        if lang == "ug" else "知识库索引还在加载，请稍候再试。"
                else:
                    msg = (w.get("error") or state.embedder.error or "未知原因")
                yield _sse("error", {"message": msg, "trace_id": trace_id})
                return

            timings: dict[str, int] = {}
            # ① 跨语言检索：维语问题先译成中文再检索（嵌入模型是中文的）
            query, terr = lang_mod.translate_query(
                state.llm, req.question, src=q_lang, dst=kb_lang, provider=tr_provider
            )
            yield _sse("query", {"original": req.question, "used": query,
                                 "translated": query != req.question,
                                 # 排查用：谁翻的、从哪种语言翻到哪种。"没翻译"
                                 # 有三种截然不同的原因（不需要翻、模型报错、
                                # 译文被判废），以前它们在这里长得一模一样。
                                 "src": q_lang, "dst": kb_lang,
                                 "provider": tr_provider,
                                 "error": terr})

            # 板块范围：维医问答 / 古籍问答 是同一套问答、不同的检索范围
            # （现在还是不同的知识库）。不传或传了不认识的值 = 整库检索，
            # 老前端、直接打 /api/ask 的脚本因此不会因为新增字段而变形。
            doc_ids = None
            if scope in ("med", "classic"):
                doc_ids = _corpora(conn, s).get(scope) or []
                if not doc_ids:
                    # 空板块要说清楚是"这一栏还没有资料"，不能让它去整库检索——
                    # 那样用户点"古籍问答"问一句，拿到的却是临床指南的引用，
                    # 板块就形同虚设，而且错得很隐蔽。
                    yield _sse("error", {"message": (
                        "这个板块还没有资料，请先在后台导入。"
                        if lang != "ug" else
                        "بۇ بۆلەكتە تېخى ماتېرىيال يوق."), "trace_id": trace_id})
                    return

            # 跨语言检索 + CPU 精排是同步的，期间前端一个事件都收不到。
            # 检索前 / 后各推一条 progress，前端按 UI 语言显示 searching / thinking。
            yield _sse("progress", {"stage": "retrieving", "label": "正在检索与精排…"})
            result = state.engine.search(
                conn, query, kb_id=scope_kb_id, doc_ids=doc_ids, cfg=kb_cfg,
            )
            timings.update(result.timings)
            yield _sse("progress", {"stage": "generating", "label": "检索完成，正在生成答案…"})

            # ② 检索证据分档：把"这批资料有多可信"显式告诉模型。
            # 命中硬 → 严格照资料答；命中差 → 允许用自身知识，但必须标明哪句是资料。
            ref = result.refusal
            top_score = getattr(ref, "top_score", None) if ref else None
            # 会话历史由前端带过来，两道闸都由 chat.* 配置管：轮数上限
            # history_turns + 字符预算 history_token_budget。前端 slice(-6)
            # 只是少传点，真正上限在这里——调配置立刻生效，不用改前端。
            hist = chatctx.trim_history(
                list(req.history or []),
                turns=int(kb_cfg.chat.history_turns),
                budget=int(kb_cfg.chat.history_token_budget),
            )
            grade = evidence.grade_of(
                top_score,
                min_score=kb_cfg.refusal.min_score,
                mid_ratio=kb_cfg.evidence.mid_ratio,
            )
            soft_refused = bool(ref and ref.refused)

            # 这里刻意不做硬拒答。用户要的是答案，不是一句"资料里没有"——
            # 召回不够就交给模型自己的知识去答，但必须把"哪句是资料、哪句是通用知识"
            # 摆在明面上（档位指令在下面 guidance 里下发，界面上也有徽标）。
            # 硬拒答只保留在后台 /api/ask 和评测里：标定 min_score 需要一个能
            # 明确说"不"的通道，而面向用户的前台不该有。

            bundle = build_context(
                result.candidates,
                question=req.question,
                token_budget=kb_cfg.generation.context_token_budget,
                min_context_chars=kb_cfg.generation.min_context_chars,
                prompt_version=state.cfg.prompt_version,
                history_text_tokens=sum(
                    estimate_tokens(h.get("content", "")) for h in hist
                ),
                # 两段式时草稿用资料语言写，系统提示也得是那一版的——
                # 拿维语提示去要中文草稿只会两头不靠。
                # 档位要进系统提示：光写在用户消息里，压不过"禁止外部知识"那条硬约束
                answer_lang=(kb_lang if two_stage else answer_lang),
                evidence=grade,
                # 提示词按"这个角色实际会用到的后端"取：站点的 generate 角色可能
                # 绑在云端、系统默认却是本地 7B，两套提示词不能混用。
                provider=gen_provider,
                # 板块维度：古籍板块和维医板块即使共用后端，也可各自一套提示词。
                scope=scope,
            )
            guide = evidence.guidance(grade, lang=(kb_lang if two_stage else answer_lang))

            def with_guide(msgs: list[dict]) -> list[dict]:
                if not guide or not msgs:
                    return msgs
                last = msgs[-1]
                return [*msgs[:-1],
                        {**last, "content": f"{last['content']}\n\n{guide}"}]

            yield _sse("meta", {
                "trace_id": trace_id, "mode": "answer",
                "citations": [asdict(c) for c in bundle.citations],
                "context_used": bundle.used, "context_dropped": bundle.dropped,
                "timings_ms": timings, "degraded": result.degraded,
                "query_lang": q_lang, "answer_lang": answer_lang,
                "answer_mode": getattr(s, "answer_mode", "direct"),
                "two_stage": two_stage,
                "corpus": scope,
                "kb_id": scope_kb_id,
                "evidence": grade,
                "evidence_top": top_score,
                "evidence_min": kb_cfg.refusal.min_score,
                # refused=True 表示检索确实没达标（不再是拒答信号，只是"这批资料不够硬"）
                "soft_refused": soft_refused,
                "refusal_reason": (getattr(ref, "reason", None) if soft_refused else None),
            })
            if two_stage:
                # 先写草稿再翻译，中间有十几秒没有任何字出来，不说一句就是卡死
                yield _sse("stage", {"stage": "drafting"})

            # ② 生成
            acc: list[str] = []
            draft = ""
            error: str | None = None
            looped = False
            # 答案没翻成目标语言 = 用户最终看到的是一段看不懂的中文。
            # 这个标记以前不存在，所以"翻译失败、退回中文草稿"这条路上
            # 前端完全不知情，用户只能自己猜为什么满屏汉字。
            tr_failed = False
            gen_started = time.perf_counter()

            if two_stage:
                # 先按资料语言（中文）组织答案，再整段译成维吾尔语。
                # 小模型"读中文资料写维吾尔语"会跑偏甚至把指令也吐出来，
                # 而"翻译一段已经写好的中文"是它更擅长的事——代价是多一轮生成。
                draft_msgs = with_guide(
                    _draft_messages(bundle, req.question, hist, kb_lang))
                # 空返回要重试：云端后端偶尔给一个"正常、但一个字都没有"的
                # 响应（不是异常），complete 的内部重试根本不触发。此时如果
                # 直接往下走，两段式会被整个跳过，用户拿到一个空气泡，
                # 而 done 事件里还写着 answer_translated=true——"成功"得离谱。
                for _try in range(2):
                    try:
                        draft = state.llm.complete(
                            # 温度取自站点主库配置（后台「站点 → 回答行为」改的
                            # 就是它）。以前这里写死 0.35，后台那个「温度」旋钮
                            # 从来没作用到用户真正提问的前台站点上——典型的主次
                            # 错位：配置摆在测试台，主体网站却用常量。现在网站
                            # 跟着配置走，默认值（0.3）也是配置里那份，改了即生效。
                            draft_msgs, provider=gen_provider,
                            temperature=float(kb_cfg.generation.temperature)
                        ).text or ""
                    except Exception as exc:
                        draft = ""
                        error = f"{type(exc).__name__}: {exc}"
                    if draft.strip():
                        error = None
                        break
                if not draft.strip() and not error:
                    error = "生成返回空内容（已重试一次）"
                if draft.strip():
                    # 中文草稿随事件下发：前端在中文界面下可以立刻显示它，
                    # 不用盯着一段维吾尔语译文干等（翻译要再花十几秒）。
                    yield _sse("stage", {"stage": "translating", "draft_chars": len(draft),
                                         "draft": draft})
                    tr_msgs = [
                        {"role": "system", "content": (
                            f"你是翻译器。把中文答案翻译成{dst_label}。"
                            "要求：只输出译文；保留 [1]、[2] 这类来源编号原样不动；"
                            "保留原文的换行、「### 」小标题和「- 」列表符号，一行对一行，"
                            "不要把小标题和相邻段落合成一段；"
                            "不要复述问题，不要添加原文没有的内容，不要解释。"),
                         },
                        {"role": "user", "content": draft},
                    ]
                    # 翻译预算按"思考 + 译文"给，而且思考那部分非常贵：
                    # 实测 168 个汉字的草稿，deepseek-flash 内部推理烧掉 2197
                    # 个 token（≈ 字数 ×13）。2048 的预算下正文被截成 301 字，
                    # 4096 才拿到完整 658 字译文。给不够时思考先把额度吃光，
                    # 流里一个 content 都不会来——不报错、不抛异常，前端只能
                    # 拿到中文草稿。所以这里是 12 倍 + 兜底 4096，上限 8192。
                    tr_budget = min(8192, max(4096, len(draft) * 12))
                    # 长草稿走分段并发，短草稿仍走下面的整段流式——两三句的
                    # 文本开线程池不值，而且整段流式的首字更早。
                    # 阈值 350 字：低于它的草稿整段翻完通常在 20 秒内，拆开反而
                    # 让每段都从零开始、失去跨句的语气连贯。
                    if len(draft) > 350:
                        segs = _pack_for_parallel(draft, 180)
                        got_segs = _translate_parallel(
                            state.llm, tr_msgs[0], segs, tr_provider)
                        same = sum(1 for g, s in zip(got_segs, segs) if g == s)
                        joined = "\n\n".join(got_segs)
                        if joined.strip() and same < len(segs):
                            # 有一段是原文就说明部分没译出，done 里要如实报，
                            # 别让界面在"部分中文"的答案上写"已翻译"。
                            if same:
                                error = error or "部分段落未译出"
                            acc = [joined]
                            yield _sse("delta", {"text": joined})
                        # 全段都失败时 acc 留空，下面的整段路径会再赌一次。
                    # 翻译整段也可能失败（网络抖动、SSL、限流），而它一旦失败，
                    # 用户拿到的就是一整段中文。一个字都没出时重试一次成本很低；
                    # 已经出了字就不能重来，否则答案会被接成两遍。
                    for attempt in (0, 1):
                        if acc:
                            break
                        try:
                            for i, piece in enumerate(
                                    state.llm.stream(tr_msgs, provider=tr_provider,
                                                     max_tokens=tr_budget,
                                                     reasoning="none")):
                                acc.append(piece)
                                yield _sse("delta", {"text": piece})
                                if i % 8 == 7 and lang_mod.repeating("".join(acc)):
                                    looped = True
                                    break
                            # 空流不算成功：云端后端偶尔回一个"200、零 token"
                            # 的响应，不抛异常。以前这里无条件 break，于是
                            # 一次空流就把中文草稿交给了维语用户。
                            if acc:
                                break
                        except Exception as exc:
                            error = f"{type(exc).__name__}: {exc}"
                            if acc:
                                # 已经吐出的是译文，只是可能不完整。保留它，
                                # 别标成"未翻译"——那会让提示语说反话。
                                break
                            if attempt == 1:
                                tr_failed = True
                                break
                    if not "".join(acc).strip() and draft.strip():
                        # 流式两次都没出字，最后换非流式再赌一次：走的是另一条
                        # 代码路径（整包返回而不是 SSE），空流/半截的情况常常
                        # 在这里就过去了。整段一次到，晚十几秒，但至少是译文。
                        try:
                            one = state.llm.complete(
                                tr_msgs, provider=tr_provider, temperature=0.2,
                                max_tokens=tr_budget, reasoning="none",
                            ).text or ""
                        except Exception as exc:
                            one = ""
                            error = f"{type(exc).__name__}: {exc}"
                        if one.strip():
                            acc = [one]
                            yield _sse("delta", {"text": one})
                    if not "".join(acc).strip() and draft.strip():
                        # 第四招：整段翻不动就切段翻。整段一次要译文时，模型
                        # 容易在最开始把预算烧在思考上；切成三百字一段，每段
                        # 单独计费、单独失败，坏一段不连累整篇。走到这里说明
                        # 已经不是偶发空响应，而是这一整段的体量压垮了预算。
                        segs = _split_for_translate(draft)
                        got_segs: list[str] = []
                        ok_segs = 0
                        for seg in segs:
                            seg_msgs = [tr_msgs[0], {"role": "user", "content": seg}]
                            try:
                                out = state.llm.complete(
                                    seg_msgs, provider=tr_provider, temperature=0.2,
                                    max_tokens=min(4096, max(1200, len(seg) * 12)),
                                    reasoning="none",
                                ).text or ""
                            except Exception as exc:
                                out = ""
                                error = f"{type(exc).__name__}: {exc}"
                            out = out.strip()
                            # 判"译出来了"用语言检测，不用"非空"：模型完全
                            # 可能把中文原样吐回来，那也是非空的。
                            if out and lang_mod.detect(out) != kb_lang:
                                ok_segs += 1
                                got_segs.append(out)
                            else:
                                got_segs.append(seg)      # 这段没成，留原文
                        if ok_segs:
                            one = "\n\n".join(got_segs)
                            acc = [one]
                            yield _sse("delta", {"text": one})
                            if ok_segs < len(segs):
                                error = error or "部分段落未译出"
                                # 有段落仍是中文，整条就不是"已译成目标语言"。
                                # 不标出来，前端会把它当成功、照 meta 里的
                                # answer_lang 记成维语，补译链也跳过这条——
                                # 用户看到的就是半中半维还挂着「维语作答」。
                                tr_failed = True
                        if not "".join(acc).strip():
                            # 四招全落空，才把中文草稿交给用户：语言不对，
                            # 也比"什么都没答"强，何况来源还挂在下面。
                            # tr_failed 让前端把话说清楚（"以下是原文"），
                            # 而不是让人对着一屏汉字猜是不是翻译坏了。
                            acc = [draft]
                            tr_failed = True
                            yield _sse("delta", {"text": draft})
            else:
                msgs = bundle.messages(req.question, hist)
                if answer_lang:
                    tail = _LANG_TAIL.get(answer_lang, "")
                    if tail and msgs:
                        msgs[-1] = {**msgs[-1],
                                    "content": msgs[-1]["content"] + tail}
                # 语言尾巴加在**档位指令之前**：【编号】必须是模型张嘴前读到的
                # 最后一行。以前反过来，最后一句是「回答必须用中文」，编号要求
                # 被压到倒数第二，实测整篇一个 [n] 都不挂。
                messages = with_guide(msgs)
                try:
                    for i, piece in enumerate(
                            _stream_answer(messages, gen_provider, answer_lang)):
                        acc.append(piece)
                        yield _sse("delta", {"text": piece})
                        # 本地小模型答维吾尔语时很容易滑进"同一句反复输出"，
                        # 直到撞上 max_tokens。转圈几十秒最后拿到一段复读机
                        # 产物，比截在重复处更糟——这里检测到复读就停并标注。
                        if i % 8 == 7 and lang_mod.repeating("".join(acc)):
                            looped = True
                            break
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
            timings["gen_ms"] = int((time.perf_counter() - gen_started) * 1000)

            answer = tidy_answer("".join(acc))
            # [n1] → [1]：写坏的引用记号先还原，页面上的小牌才点得亮。
            answer = cite_mod.normalize_cites(answer)
            # 模型还会把提示词里的占位符「[n]」原样吐出来。它既不是编号、也点不亮，
            # 但句子本身往往真是资料里的——按句回填，对不上才删。
            answer = cite_mod.resolve_placeholders(
                answer, bundle.used_texts, [c.n for c in bundle.citations])
            if error and not answer:
                yield _sse("error", {"message": error, "trace_id": trace_id})
                return

            report = cite_mod.verify(answer, len(bundle.citations))
            # 下发的来源**只留答案真正引用到的那些**（见 _ground_citations）。
            answer, draft, kept = _ground_citations(
                answer, draft, bundle.citations, report.cited_ids)
            if len(kept) != len(bundle.citations):
                # 编号被压实 / 条目被裁掉，覆盖率和越界判定都按新条数重算
                # （不重算的话 [6]→[1] 之后 n_context 还是 8，越界永远查不出）。
                report = cite_mod.verify(answer, len(kept)) if kept else report
            citations = [asdict(c) for c in kept]
            # 一条都没引用 = 这答案是模型自己的知识，界面上不能挂"依据资料"。
            # 检索分只说明"召回硬不硬"，不说明"答案用没用"——这两件事以前
            # 被混成一个 evidence 字段，于是自我介绍类回答顶着"依据资料"。
            shown_ev = grade if report.cited_ids else "none"

            # 译文不再在这里后台预热：改由 done 之后的 localized 事件同步产出
            # 并一次性推给前端（见下方）。预热与切语言请求撞车抢网关，是
            # "切了语言却一直翻不完"的老病根，整条路径已退役。
            msg_id = None
            if session_id:
                msg_id = _save(conn, session_id, req.question, answer, trace_id, citations)
            yield _sse("done", {
                "trace_id": trace_id, "refused": False,
                "citations": citations, "answer": answer,
                "cite_coverage": report.coverage,
                "cite_blanket": report.blanket,
                "message_id": msg_id,
                "invalid_ids": report.invalid_ids,
                "loop_truncated": looped,
                "evidence": shown_ev,
                # 保留下来、并且真的被正文引用到的槽位（已压实成 1..k）。
                "cited_ids": report.cited_ids,
                # 两段式下答案是否真的译成了目标语言。False = 下面这段是中文
                # 原稿（翻译没成），前端据此提示"以下是原文，翻译未完成"。
                # 草稿本身为空时整段两段式都没发生，这里必须是 None 而不是
                # True——否则就是"答案是空的，但报告说翻译很成功"。
                "answer_translated": (not tr_failed) if (two_stage and draft.strip()) else None,
                # 两段式时的中文原稿：答案看不懂时，它是唯一能判断
                # "检索错了"还是"翻译错了"的依据。
                "draft": draft if two_stage else None,
                "degraded": result.degraded + ([f"llm_error:{error}"] if error else [])
                + (["generation_loop"] if looped else []),
                "timings_ms": timings,
            })

            # 答案已经上屏（done 已发出），趁 SSE 流还开着，把所有中文一次
            # 翻好随 localized 推给前端。前端收到即写进本地会话记录，之后
            # 切语言纯渲染、不再发任何请求。翻译结果同时落服务端缓存，别的
            # 设备 / 刷新页面也能命中。失败静默：前端见到缺译文仍会按需补。
            if answer_lang == "ug" or lang_mod.detect(answer) == "zh":
                _pack = _build_localized_pack(
                    answer, draft, req.question, citations)
                if _pack:
                    yield _sse("localized", _pack)

        def _stream_answer(msgs: list[dict], prov: str, want_lang: str):
            """维吾尔语回答时，用 assistant 前缀把模型往维语上"拽"一把。

            资料是中文的，7B 级模型看着满屏中文几乎必然吐中文——只在系统提示
            里说"用维吾尔语"不够，它读到的是几百个汉字。在 assistant 位置预填
            一句维语开头，等于把续写的起点钉在维语上，服从率明显更高。

            不是所有服务端都认末尾的 assistant 消息（OpenAI 官方会忽略，
            个别实现直接 400），所以失败且一个字都还没出时就退回普通调用。

            温度同样取自站点主库配置，和两段式草稿走同一个旋钮——否则用户
            在「回答行为」里调了温度，切一下产出方式就又失效了。
            """
            gen_temp = float(kb_cfg.generation.temperature)
            prefill = _PREFILL.get(want_lang)
            if not prefill:
                yield from state.llm.stream(msgs, provider=prov, temperature=gen_temp)
                return
            got: list[str] = []
            for attempt in (msgs + [{"role": "assistant", "content": prefill}], msgs):
                try:
                    for piece in state.llm.stream(attempt, provider=prov,
                                                  temperature=gen_temp):
                        got.append(piece)
                        yield piece
                    return
                except Exception:
                    if got:      # 已经出字了再重试只会把答案接成两遍
                        raise
                    continue     # 一次都没出 = 服务端不认 prefill，退回
            return

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Trace-Id": trace_id,
                     "X-Accel-Buffering": "no"},
        )

    @app.post("/api/answer/localize")
    async def answer_localize(req: Request) -> JSONResponse:
        """切语言时给问答答案补译维语版本。同一句话换文本，不重问模型。

        `localize_texts` 是同步阻塞的（线程池 map 后等云端返回），绝不能在
        事件循环里直接调：一调就把整个站点卡住，连首页都打不开。之前的
        "服务假死、117 线程、HTTP 连不上"全是因为这里。丢进线程池，事件
        循环继续服务其他请求。
        """
        try:
            body = await req.json()
        except Exception:
            raise HTTPException(400, "请求体不是合法 JSON")
        texts = body.get("texts") if isinstance(body, dict) else None
        if not isinstance(texts, list):
            raise HTTPException(400, "texts 必须是数组")
        result = await run_in_threadpool(answer_localize_mod.localize_texts, texts)
        return JSONResponse(result)

    @app.post("/api/feedback")
    def feedback(req: SiteFeedback) -> dict:
        """记一条反馈。

        `INSERT OR REPLACE` 与后台同语义：同一条消息改主意（先点无用又点有用）
        应该覆盖而不是堆两条，否则统计里一条回答会被算两次。
        """
        conn = state.db.conn()
        # 先确认这条消息还在：前端的历史是 localStorage 里的一份副本，库里
        # 的 message 可能已经被后台清会话删掉了。不校验的话外键约束会抛出
        # 裸 500，用户那边只会看到"网络连接中断"，而真正的原因是"这条早没了"。
        if not conn.execute(
            "SELECT 1 FROM message WHERE id=?", (req.message_id,)
        ).fetchone():
            raise HTTPException(404, "这条回答已不存在（会话可能被清理），反馈未记录")
        conn.execute(
            "INSERT OR REPLACE INTO feedback (message_id, verdict, comment, created_at)"
            " VALUES (?,?,?,?)",
            (req.message_id, req.verdict, req.comment, _utcnow()),
        )
        return {"ok": True}

    return app
