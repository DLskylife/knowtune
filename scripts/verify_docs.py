"""Deterministic validation for the full docs rewrite. Read-only."""
from __future__ import annotations

import re
import sqlite3
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md"] + sorted(
    p for p in (ROOT / "docs").iterdir() if p.is_file())
MD = [p for p in DOCS if p.suffix == ".md"]
HTML = [p for p in DOCS if p.suffix == ".html"]
errors: list[str] = []
notes: list[str] = []


def headings(path: Path) -> set[str]:
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^#{2,4}\s+(\d+(?:\.\d+)*)[.、\s]", line)
        if m:
            out.add(m.group(1))
    return out


def links(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    found = re.findall(r"\[[^\]]*\]\(([^)]+)\)", text)
    found += re.findall(r'(?:href|src)="([^"#?:]+?)(?:[?#][^"]*)?"', text)
    return [x for x in found if not x.startswith(("http", "mailto:", "#", "data:"))]


# --- 1. links -------------------------------------------------------------
for p in DOCS:
    for raw in links(p):
        target = (p.parent / raw).resolve()
        if not target.exists():
            errors.append(f"[link] {p.relative_to(ROOT)} -> {raw} (missing)")

# --- 2. section references ------------------------------------------------
# A reference must resolve somewhere in the doc set. References written as an
# explicit "[doc.md](doc.md) §N" pair must additionally resolve in that doc.
head_maps = {p.name: headings(p) for p in MD}
all_heads: set[str] = set().union(*head_maps.values())
for p in MD:
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if "§" not in line:
            continue
        paired: dict[str, str] = {}
        for m in re.finditer(r"\]\(([\w./-]+\.md)\)\s*§(\d+(?:\.\d+)*)", line):
            paired[m.group(2)] = Path(m.group(1)).name
        for ref in re.findall(r"§(\d+(?:\.\d+)*)", line):
            if ref not in all_heads:
                errors.append(f"[section] {p.relative_to(ROOT)}:{i} §{ref} 全文档无此章节")
            if ref in paired:
                target = head_maps.get(paired[ref], set())
                if ref not in target and ref.split(".")[0] not in target:
                    errors.append(
                        f"[section] {p.relative_to(ROOT)}:{i} §{ref} -> "
                        f"{paired[ref]} (no such heading)"
                    )

# --- 3. stale claims ------------------------------------------------------
STALE = [
    "精排模型未下载", "精排未开启", "精排没有缓存", "当前直接降级",
    "测试 172 条全绿", "172 条全绿", "每次问答都算支撑度",
    "rerank_unavailable 写进响应", "精排可选",
]
ALLOW = ("已失效", "不得", "不写", "不能写", "不能", "不是", "旧版", "历史",
         "清掉", "禁止", "纠正", "不生效", "已不生效", "误", "未", "不用来")
for p in DOCS:
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        for s in STALE:
            if s in line and not any(a in line for a in ALLOW):
                errors.append(f"[stale] {p.relative_to(ROOT)}:{i} {s}")

# obsolete numbers must only appear in an explicitly historical line
for p in DOCS:
    section = ""
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if re.match(r"^#{2,4}\s", line):
            section = line
        in_history = any(k in section for k in ("历史", "已失效", "归档"))
        for old in ("0.692", "0.959", "61 组", "漏拒 23", "0.54 为", "172"):
            if old in line and not in_history and not any(
                a in line for a in ("已失效", "历史", "旧版", "当时", "不得", "禁止", "纠正")
            ):
                errors.append(f"[stale-number] {p.relative_to(ROOT)}:{i} {old}")

# --- 4. current facts appear ---------------------------------------------
corpus = "\n".join(p.read_text(encoding="utf-8") for p in DOCS)
for fact, label in [
    ("0.581", "现行拒答阈值"),
    ("AUC 1.0", "现行标定 AUC"),
    ("4096", "精排缓存容量"),
    ("8013", "后台端口"),
    ("8800", "前台端口"),
    ("24/4/4", "统计口径一"),
    ("25/4/3", "统计口径二"),
    ("22/4/6", "统计口径三"),
]:
    if fact not in corpus:
        errors.append(f"[missing-fact] {label} ({fact}) 未出现在任何文档")

# Build numbers are read from source, not hardcoded. Hardcoding them made the
# checker go stale on every legitimate version bump; it also could not detect
# the actual failure mode (the four constants drifting apart).
STATIC = ROOT / "src/knowtune"
for label, pkg, const, req in [
    ("前台构建号", "frontsite", "window.SITE_BUILD", "window.SITE_REQ_BUILD"),
    ("后台构建号", "api", "window.ADMIN_BUILD", "window.ADMIN_REQ_BUILD"),
]:
    js = STATIC / pkg / "static/app.js"
    html = STATIC / pkg / "static/index.html"
    m = re.search(rf'{re.escape(const)}\s*=\s*"([^"]+)"', js.read_text(encoding="utf-8"))
    if not m:
        errors.append(f"[build] {label}: 无法从 {js.name} 读取 {const}")
        continue
    version = m.group(1)
    declared = {version}
    for pat in (rf'{re.escape(req)}\s*=\s*"([^"]+)"', r"\?v=([\d.]+)"):
        declared.update(re.findall(pat, html.read_text(encoding="utf-8")))
    if declared != {version}:
        errors.append(f"[build] {label}: HTML 与 JS 构建号不一致 {sorted(declared)}")
    if version not in corpus:
        errors.append(f"[missing-fact] {label} 源码={version}，文档未同步")
    else:
        notes.append(f"{label} 源码={version}，HTML/JS 四处一致且文档已同步")

def ordered(line: str, *tokens: str) -> bool:
    """Tokens must appear in order, searching forward from the previous hit.

    A plain ``find`` on each token is wrong here: prose often mentions one
    level early ("留空跟随站点级 roles") before the ordered chain starts.
    """
    pos = 0
    for token in tokens:
        found = line.find(token, pos)
        if found < 0:
            return False
        pos = found + len(token)
    return True


for label, tokens, minimum in [
    ("提示词优先级", ("by_provider", "by_scope", "default", "内置"), 6),
    ("角色优先级", ("板块级 roles", "站点级 roles", "没有系统级"), 5),
]:
    hits = [
        p.name for p in DOCS
        if any(ordered(line, *tokens)
               for line in p.read_text(encoding="utf-8").splitlines())
    ]
    if not hits:
        errors.append(f"[missing-fact] {label} 统一写法缺失")
    elif len(hits) < minimum:
        errors.append(f"[missing-fact] {label} 仅 {len(hits)} 份文档写明：{hits}")
    else:
        notes.append(f"{label} 在 {len(hits)} 份文档中顺序一致：{', '.join(hits)}")

# --- 5. HTML balance ------------------------------------------------------
class Balance(HTMLParser):
    VOID = {"meta", "link", "br", "img", "input", "hr", "source"}

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.bad: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.bad.append(f"close </{tag}> while open {self.stack[-3:]}")
        else:
            self.stack.pop()


for p in HTML:
    b = Balance()
    b.feed(p.read_text(encoding="utf-8"))
    for x in b.bad:
        errors.append(f"[html] {p.relative_to(ROOT)} {x}")
    if b.stack:
        errors.append(f"[html] {p.relative_to(ROOT)} unclosed {b.stack[-5:]}")

# --- 6. code / config static checks --------------------------------------
py = subprocess.run(
    [sys.executable, "-c",
     "import ast,pathlib;"
     "bad=[str(p) for p in pathlib.Path('src').rglob('*.py') "
     "if not _try(p)]" if False else
     "import ast,pathlib\n"
     "bad=[]\n"
     "for p in pathlib.Path('src').rglob('*.py'):\n"
     "    try: ast.parse(p.read_text(encoding='utf-8'))\n"
     "    except Exception as e: bad.append(f'{p}: {e}')\n"
     "print(len(bad)); [print(x) for x in bad]"],
    cwd=ROOT, capture_output=True, text=True,
)
if py.stdout.strip().splitlines()[0] != "0":
    errors.append(f"[python] syntax errors: {py.stdout.strip()}")

node = subprocess.run(["node", "--check", "src/knowtune/frontsite/static/app.js"],
                      cwd=ROOT, capture_output=True, text=True)
if node.returncode:
    errors.append(f"[js] frontsite app.js: {node.stderr.strip()}")
node2 = subprocess.run(["node", "--check", "src/knowtune/api/static/app.js"],
                       cwd=ROOT, capture_output=True, text=True)
if node2.returncode:
    errors.append(f"[js] admin app.js: {node2.stderr.strip()}")

yaml_check = subprocess.run(
    [sys.executable, "-c",
     "import yaml,pathlib\n"
     "for p in pathlib.Path('config').rglob('*.yaml'): yaml.safe_load(p.read_text(encoding='utf-8'))\n"
     "print('ok')"],
    cwd=ROOT, capture_output=True, text=True,
)
if "ok" not in yaml_check.stdout:
    errors.append(f"[yaml] {yaml_check.stderr.strip()}")

sql = (ROOT / "src/knowtune/schema.sql").read_text(encoding="utf-8")
try:
    con = sqlite3.connect(":memory:")
    con.executescript(sql)
    con.close()
except Exception as e:
    errors.append(f"[sql] {e}")

# --- 6b. structure / config / install health -----------------------------
# 这一节的动机：b5efb48 把 app.py 从 4400 行拆成 274 行 + routes/ 8 模块后，
# 文档里「约 4400 行，唯一大文件」和一堆 :1271-1303 行号全部失效，而上面
# 1~6 节一条都没报；同一时期 editable 安装掉了、models.yaml 混进盘符绝对
# 路径，ALL CHECKS PASSED 照样照常打印。校验器必须能看见代码本身。
HISTORY_MARKERS = ("历史", "曾", "同日", "已失效", "当时", "旧版", "归档", "快照")

for p in MD:  # WBS.html 是交付时快照，明确豁免
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if any(k in line for k in HISTORY_MARKERS):
            continue
        if "4400" in line or "唯一大文件" in line:
            errors.append(f"[structure] {p.name}:{i} app.py 拆分后仍写 4400 行/唯一大文件")
        if re.search(r"api/app\.py:\d+", line):
            errors.append(
                f"[structure] {p.name}:{i} 已失效的 app.py 行号引用（应写模块/函数名）"
            )

# 构建号：只校验「现行陈述」，历史演进段（含 曾/同日/历史）整行豁免
build_versions: dict[str, str] = {}
for pkg, const in (("api", "window.ADMIN_BUILD"), ("frontsite", "window.SITE_BUILD")):
    js = (STATIC / pkg / "static/app.js").read_text(encoding="utf-8")
    m = re.search(rf'{re.escape(const)}\s*=\s*"([^"]+)"', js)
    if m:
        build_versions[m.group(1)] = pkg
for p in MD:
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if any(k in line for k in HISTORY_MARKERS):
            continue
        claimed = re.findall(r"(?:构建号|现行|统一)\s*`?((?:0\.9|1\.7)\.\d+)", line)
        claimed += re.findall(r"\?v=((?:0\.9|1\.7)\.\d+)", line)
        for v in claimed:
            if v not in build_versions:
                errors.append(
                    f"[build] {p.name}:{i} 构建号 {v} 不是现行源码值 {sorted(build_versions)}"
                )

# 端点装配：include_router 数量必须等于 routes/ 下的模块数，且文档写明拆分
app_src = (ROOT / "src/knowtune/api/app.py").read_text(encoding="utf-8")
route_mods = [p for p in (ROOT / "src/knowtune/api/routes").glob("*.py")
              if p.name != "__init__.py"]
n_include = len(re.findall(r"^app\.include_router\(", app_src, re.M))
if n_include != len(route_mods):
    errors.append(
        f"[structure] app.py include_router={n_include} 与 routes 模块数 "
        f"{len(route_mods)} 不等"
    )
if "api/routes/" not in corpus:
    errors.append("[structure] 文档未写明 api/routes/ 拆分")

# 干净解释器：不注入 sys.path，必须能 import knowtune 并跑 CLI
clean = subprocess.run(
    [sys.executable, "-c", "import knowtune, knowtune.cli; print(knowtune.__file__)"],
    cwd=ROOT, capture_output=True, text=True,
)
if clean.returncode or "knowtune" not in clean.stdout:
    errors.append(f"[install] 干净解释器 import knowtune 失败：{clean.stderr.strip()[-300:]}")
cli_smoke = subprocess.run(
    [sys.executable, "-m", "knowtune.cli", "--help"],
    cwd=ROOT, capture_output=True, text=True,
)
if cli_smoke.returncode or "serve" not in cli_smoke.stdout:
    errors.append(f"[install] CLI 入口不可用：{cli_smoke.stderr.strip()[-300:]}")

# 站点页内联配置台：README 写「三段常驻、不再开窗、就地保存」，代码得真接住。
# 既守新结构，也守"别把弹窗/页签/跳转摘要行加回来"。
admin_js = (STATIC / "api" / "static/app.js").read_text(encoding="utf-8")
for token, why in (
    ("function siteInlinePanels", "内联配置渲染"),
    ('class="sif-sec"', "内联分区容器"),
    ("function saveSiteInline", "页面内就地保存"),
    ("function queueSiteSave", "改动即保存的防抖排队"),
    ('data-save-state', "即时保存状态位"),
    ('class="et-table"', "入口与模型合并表"),
    ('<th>入口</th><th>翻译模型</th><th>推理模型</th>', "入口表模型列表头"),
    ('<th class="et-th-act">提示词</th>', "入口表提示词列表头"),
    ('class="et-prompt"', "入口行尾的提示词按钮"),
    ('class="et-keep" hidden', "非模型字段隐藏保活区"),
    ('class="et-links"', "表下模型自检轻链接条"),
    ('data-open-prompt="previsit"', "预问诊行提示词入口"),
    ('data-open-prompt="med"', "维医行提示词入口"),
    ('data-open-prompt="classic"', "古籍行提示词入口"),
    ('data-open-global-prompt', "站点默认行的角色提示词入口"),
    ("pv_role_translate", "预问诊翻译模型位"),
    ('class="sbk-top"', "身份头部"),
    ('class="sbk-strip', "卡内当前生效条"),
    ("i.ug_capable === false && i.ug_note", "正常态自检不渲染"),
    ("function bindSiteInlineEvents", "内联交互事件委托"),
    ("const answerPanel", "站点回答行为配置区"),
    ('abInput(vals, abKeys.refuseScore', "拒答阈值写回模块库"),
    ('data-ab="${esc(key)}"', "回答参数统一用 data-ab 标记"),
    ("function loadSiteKbConfigs", "按站点各库加载回答参数"),
    ('data-abpanel="${panel}"', "回答行为按模块分面板"),
    ('data-absrc=', "面板自带落点（kb:<id> / pv）"),
    ('PATCH", `/api/kb/${id}/config`', "回答行为写回该模块的 kb.config_json"),
):
    if token not in admin_js:
        errors.append(f"[ui] app.js 缺少站点页内联配置台的{why}：{token}")
# 0.9.108 起站点页三段：入口与模型 / 回答行为 / 运行设置。回答行为属于站点主体，
# 不能再退回调试对话页；前台网站必须真读主库温度，不能写死 0.35。
# 0.9.109 视觉重做：全局 ≤1500px 那条隐藏 .field-label 的老规则不能吃掉站点
# 回答参数的字段名；入口表必须是一行一张入口卡，不能退回撑高行的大表格。
# 0.9.111 起 01 只留模型列（0.9.115 又加回行尾的提示词按钮，用户明确要求）；
# 入口开关 / 显示名 / 检索库仍不在表里，值由 .et-keep 隐藏字段保活——后端
# sections 是整份替换，少一个 sec_*_enabled 就会把关掉的入口回落成全开、
# 把自定义名字清成空串。
admin_css = (STATIC / "api/static/style.css").read_text(encoding="utf-8")
for token, why in (
    ('.app[data-view="site"] .sif-k b', "行标签（不走 .field-label，1500px 以下不会被藏）"),
    ('.app[data-view="site"] td.et-name', "入口名单元格"),
    ('.app[data-view="site"] .et-table tbody tr {', "入口行网格布局"),
    ('.app[data-view="site"] .sif-save-msg.ok', "即时保存成功态"),
    ('.et-keep[hidden]', "隐藏保活区不可见"),
    ('.app[data-view="site"] .et-links', "模型自检与提示词链接条样式"),
):
    if token not in admin_css:
        errors.append(f"[ui] style.css 缺少{why}：{token}")
# 0.9.114 起站点页回到全站那套：段头复用 .sec-head，内容是一块平铺清单。
# 表头与表体共用 --s-et-cols 这一组列宽（写两遍就会重演 0.9.111 的对不齐）。
for token, why in (
    ("--s-et-cols:", "入口表列宽变量"),
    ("--s-row:", "站点控件高度变量"),
    ('.app[data-view="site"] .sif-flat,', "02/03 平铺清单底"),
    ('.app[data-view="site"] .sif-sec > .sec-head', "段头复用全站 .sec-head"),
    ('.app[data-view="site"] .et-table td.et-prompt', "入口行尾提示词按钮位"),
    ('.app[data-view="site"] .ab-tabs', "回答行为分模块页签"),
    ('.app[data-view="site"] .ab-panel[hidden]', "未选中的模块面板要真的不显示"),
    ('.app[data-view="site"] .sif-note', "模块面板顶上那句落点说明"),
    ('.app[data-view="site"] .sif-v .toggle {', "开关在本页只留开关本体（去掉全局那圈控件框）"),
    ('.app[data-view="site"] .sif-v input::placeholder', "空值占位样式"),
):
    if token not in admin_css:
        errors.append(f"[ui] style.css 缺少{why}：{token}")
if admin_css.count("grid-template-columns: var(--s-et-cols)") != 2:
    errors.append("[ui] 入口表表头与表体必须共用 --s-et-cols（各 1 处，共 2 处）")
# 每行参数都必须带一句说明（0.9.116）：分数阈值在未标定时曾经是空串，
# 那一行比邻行矮 8px，看着像这块没渲染完。
for token, why in (
    ("低于它判为资料不够硬", "分数阈值未标定时的说明"),
    ('placeholder="跟随默认"', "空值输入框的占位（空框和坏了长得一样）"),
):
    if token not in admin_js:
        errors.append(f"[ui] app.js 缺少{why}：{token}")
# 自造的那套（左说明栏 / 大字序号 / 入口徽章 / 三张小卡 / 两块分组）不许回来。
for gone, why in (
    ("--s-rail:", "左说明栏宽度"),
    (".sif-n {", "大字段序号"),
    ('class="et-av"', "入口徽章"),
    ('class="run-cards"', "运行三卡容器"),
    ('class="ab-grid"', "回答行为分组面板"),
    ('class="sif-desc"', "段说明段落"),
):
    if gone in admin_css or gone in admin_js:
        errors.append(f"[ui] 不该再有{why}（站点页要跟其他页同一套）：{gone}")
for gone, why in (
    ("250px repeat(3", "旧四列表头列宽"),
    ("230px repeat(2", "旧硬编码三列列宽"),
    ('.app[data-view="site"] .scfg-card.run-only .scfg-card-head', "03 段卡内说明头"),
    ('card("运行", "占哪个端口', "03 段说明被塞进内容卡"),
):
    if gone in admin_css or gone in admin_js:
        errors.append(f"[ui] 不该再有{why}：{gone}")
# 段说明只在 sif-head 里出现一次：内容区顶上不再压一段引导语。
n_scfg_lead = admin_js.count('class="scfg-lead')
if n_scfg_lead != 0:
    # 不在 f-string 表达式里写转义引号：Python 3.12 才允许，本项目仍要支持 3.11。
    errors.append(f"[ui] 站点页不应再有内容区引导语 scfg-lead，实为 {n_scfg_lead} 条")
# 段头必须是全站通用的 .sec-head：h3 + hint，不再有这一页独有的标题结构。
if '<header class="sec-head"><h3>' not in admin_js:
    errors.append("[ui] 站点页段头应由 section() 统一渲染成 .sec-head（h3 + hint）")
for token, why in (
    ('class="sif-flat"', "平铺清单容器"),
    ('class="sif-row"', "一行设置"),
    ('class="et-name"', "入口名单元格"),
):
    if token not in admin_js:
        errors.append(f"[ui] app.js 缺少{why}：{token}")
# 8 个保活字段一个都不能少：kb / classic_kb + 三个板块的 enabled / name。
for token, why in (
    ('keep("kb_id", i.kb_id || 0)', "站点主库保活"),
    ('keep("classic_kb_id", classicCur)', "古籍分库保活"),
    ('keepChk(`sec_${k}_enabled`', "板块开关保活"),
    ('keep(`sec_${k}_name`', "板块显示名保活"),
):
    if token not in admin_js:
        errors.append(f"[ui] app.js 缺少{why}：{token}")
if admin_js.count("${section(") != 3:
    errors.append(f"[ui] 内联分区应为 3 段，实为 {admin_js.count('${section(')} 段")
# 01 段已瘦身为纯模型配置：这些老控件的字面量不许再回到入口表里。
for gone, why in (
    ("入口 / 检索库", "四列表头"),
    ("et-name-input", "入口显示名输入框"),
    ("data-sec-card", "入口开关卡片锚点"),
    ("scfg-badge", "入口显示/隐藏徽标"),
    ('class="et-kb"', "检索库下拉容器"),
):
    if gone in admin_js:
        errors.append(f"[ui] app.js 的 01 段又退回非模型控件（{why}）：{gone}")
for gone, why in (
    ('data-open-prompt="med">维医板块', "提示词挤在表下链接条里"),
    ('>古籍板块</button>', "提示词挤在表下链接条里"),
    ("data-save-inline", "站点保存按钮"),
    ("修改后保存即可生效", "站点旧保存提示"),
    ("function renderAnswerBar", "对话页回答参数常驻摘要"),
    ("btnAnswerEdit", "对话页回答参数入口"),
    ("cfgAnswerSec", "对话页回答参数浮层"),
):
    if gone in admin_js or gone in (STATIC / "api/static/index.html").read_text(encoding="utf-8"):
        errors.append(f"[ui] 后台仍残留已删除的{why}：{gone}")
site_py = (STATIC / "frontsite/site.py").read_text(encoding="utf-8")
for token, why in (
    ("float(kb_cfg.generation.temperature)", "前台两段式草稿读主库温度"),
    ("temperature=gen_temp", "前台流式回答读主库温度"),
):
    if token not in site_py:
        errors.append(f"[ui] frontsite/site.py 缺少{why}：{token}")
if "temperature=0.35" in site_py:
    errors.append("[ui] frontsite/site.py 又把生成温度写死成 0.35，站点配置不会生效")
for gone, why in (
    ("function siteLivePanel", "顶部独立当前运行表"),
    ('class="site-live"', "顶部当前运行表容器"),
):
    if gone in admin_js:
        errors.append(f"[ui] app.js 仍残留已删除的{why}：{gone}")
for gone, why in (
    ("data-jumptab", "跳转型参数行"),
    ("data-scfg-tab", "弹窗页签按钮"),
    ("openSiteConfig(", "站点配置弹窗函数"),
    ("openPrevisitConfig(", "预问诊参数弹窗函数"),
    ("TAB_NAME", "弹窗页签映射"),
    ("sbk-prow", "整行可点的参数行"),
    ("sbk-params", "跳转型参数区"),
    ("sbk-pagehint", "顶部「怎么用」提示条"),
    ("sbk-grid", "左右分栏容器"),
    ("sbk-rows", "卡中卡行表"),
    ("sbk-row-go", "每行重复的「改 →」"),
    # 2026-11-13 用户要求「删掉预览」：站点页不再嵌前台 iframe。别再以任何
    # 形式加回来——要开前台就用卡上的「打开」走新标签页。
    ("frontPreviewHtml", "前台预览内联渲染"),
    ("sitePreview", "前台预览锚点/容器"),
    ("site-preview", "前台预览样式钩子"),
    ("<iframe", "内嵌页面框架"),
):
    if gone in admin_js:
        errors.append(f"[ui] app.js 仍残留已删除的{why}：{gone}")
admin_css = (STATIC / "api" / "static/style.css").read_text(encoding="utf-8")
for token, why in (
    (".sif-sec", "内联分区样式"),
    (".sif-savebar", "就地保存条样式"),
    (".sbk-top", "身份头部样式"),
):
    if token not in admin_css:
        errors.append(f"[ui] style.css 缺少{why}：{token}")
for gone in ("sbk-grid", "sbk-pagehint", "sbk-rows", ".sbk-row-go", ".sbk-prow",
             ".scfg-tab", ".site-preview"):
    if gone in admin_css:
        errors.append(f"[ui] style.css 仍残留已删除的样式：{gone}")

# 模型服务的接入卡：README 写「每个后端一颗 chip，点了就换模型与 curl；直连
# 连没启动的也列」。这里守三件事，缺一件就说明逻辑退回了「只认当前后端」。
for token, why in (
    ("function gwCurl", "按后端拼 curl 示例"),
    ("function gwPickOf", "选中后端的模型解析"),
    ('data-gwpick="${esc(x.name)}"', "接入卡的后端切换按钮"),
    ('class="gw-off"', "直连「未启动」标记"),
    ("bindGatewayChips(state.gateway)", "切换按钮的事件绑定"),
):
    if token not in admin_js:
        errors.append(f"[ui] app.js 缺少模型服务接入卡的{why}：{token}")
models_py = (STATIC / "api" / "routes" / "models.py").read_text(encoding="utf-8")
for token, why in (
    ('"providers": listed', "网关的端点清单"),
    ('"running": bool(inst)', "直连条目的运行标记"),
):
    if token not in models_py:
        errors.append(f"[ui] routes/models.py 缺少{why}：{token}")
# 旧写法：直连只取 running 的实例。回到它就等于让没启动的模型整条消失。
if 'direct = [v["api"] for v in live.values()' in models_py:
    errors.append("[ui] routes/models.py 的直连列表退回了「只列运行中实例」")

# 本地端点按模型绑端口：选了 A 就必须打到 A 的地址，没启动必须报错。
# 退回「只读 provider.base_url」= 静默用错模型（llama-server 不校验 model
# 字段，谁在听就用谁答，响应里的 model 只是把请求里的名字抄回来），
# 这是 2026-11-27 那个「换了模型没差别」的全部原因。
locals_py = (STATIC / "localmodels.py").read_text(encoding="utf-8")
for token, why in (
    ("def locate(", "按模型定位本地端口的入口"),
    ('"state": "down"', "未启动的判定"),
    ("running().get(f\"{provider_name}/{model_id}\")", "按「端点/模型」取运行实例"),
):
    if token not in locals_py:
        errors.append(f"[local] localmodels.py 缺少{why}：{token}")
llm_py = (STATIC / "generate" / "llm.py").read_text(encoding="utf-8")
for token, why in (
    ("def _bind_local(", "按模型校正本地地址"),
    ("local_mod.locate(", "复用同一份定位判定"),
    ("没有在运行（端口", "未启动时的明确报错"),
):
    if token not in llm_py:
        errors.append(f"[local] generate/llm.py 缺少{why}：{token}")
if "local_mod.locate(" not in models_py:
    errors.append("[local] /v1 网关没按模型校正本地地址，会转发给正在跑的那个")
if "· 未启动" not in admin_js:
    errors.append("[local] 站点页本地模型下拉没标「未启动」")

# 切页性能护栏：README 写了「即点即到」，代码不能退回串行重拉 + 撕卡片。
# 这条不是性能基准测试，只守结构性前提——真要测耗时用浏览器脚本量。
for token, why in (
    ("API_CACHE_TTL_MS", "只读 GET 的短 TTL 快照"),
    ("function invalidateApiCache()", "写操作后的缓存失效"),
    ("if (!box.dataset.ready)", "站点卡只在首绘给骨架"),
    ("invalidateApiCache();   // 点「刷新」", "刷新按钮强制重新取数"),
):
    if token not in admin_js:
        errors.append(f"[perf] app.js 缺少{why}：{token}")
site_fn = admin_js.split("async function renderSites()", 1)[-1].split(
    "function bindSiteActions", 1)[0]
if "Promise.all([" not in site_fn or "_siteRenderSeq" not in site_fn:
    errors.append("[perf] renderSites 退回串行请求或丢了竞态守卫")
localmodels_py = (STATIC / "localmodels.py").read_text(encoding="utf-8")
for token, why in (
    ("_RUN_CACHE_TTL_S", "实例状态快照的 TTL"),
    ("ThreadPoolExecutor(max_workers", "各实例并发探测"),
    ("invalidate_running_cache()", "状态变更后的缓存失效"),
    ("def _port_open(", "端口 TCP 预检"),
):
    if token not in localmodels_py:
        errors.append(f"[perf] localmodels.py 缺少{why}：{token}")
if "切页即点即到" not in (ROOT / "README.md").read_text(encoding="utf-8"):
    errors.append("[perf] README 缺少切页性能说明")

# --- 6c. 提示文案：一句能读完 -----------------------------------------------
# 参数说明在 .kb-desc 里是单行省略，写长了界面上只能看到半句——那等于没写。
# 这里守两件事：单条说明有字数上限；已经删掉的重复说法和写反的顺序不许回流。
desc_probe = subprocess.run(
    [sys.executable, "-c", (
        "import sys; sys.path.insert(0, 'src')\n"
        "from knowtune.settings import PARAMS, GROUPS\n"
        "from knowtune.kbconfig import PRESETS\n"
        "bad = [(p.path, len(p.desc), p.desc) for p in PARAMS if len(p.desc) > 46]\n"
        "bad += [('group:' + g[0], len(g[2]), g[2]) for g in GROUPS if len(g[2]) > 26]\n"
        "bad += [('preset:' + p['id'], len(p['desc']), p['desc'])\n"
        "        for p in PRESETS if len(p['desc']) > 40]\n"
        "for key, n, text in bad:\n"
        "    print('%s\\t%d\\t%s' % (key, n, text))\n"
    )],
    cwd=str(ROOT), capture_output=True, text=True, timeout=180,
)
if desc_probe.returncode != 0:
    errors.append(f"[hints] 参数说明体检跑不起来：{desc_probe.stderr.strip()[-300:]}")
else:
    for line in desc_probe.stdout.strip().splitlines():
        if not line.strip():
            continue
        key, n, text = line.split("\t", 2)
        errors.append(f"[hints] {key} 的说明 {n} 字，单行放不下：{text}")

# 界面上说两遍同一件事，等于把一句话拆成噪音。这些句子是具体删过的，
# 谁想"顺手补回来"会被这里挡住。
for gone, why in (
    ("检索和问答是两个环节", "无模型提示里的解释性废话"),
    ("开箱三步", "与三个按钮重复的步骤说明"),
    ("密钥只存进程内存", "与默认落盘相矛盾的旧话术"),
    ("越靠上的行越优先", "写反的优先级（板块行在下面才是高优先）"),
    ("一张表看清谁覆盖谁", "比喻式小标题"),
    ("真正生效的是上面的「默认模型」", "与「选中的这个才真正用于问答」重复"),
    ("这是<b>角色默认</b>", "与「没单独配置过的后端都用这一份」重复"),
):
    if gone in admin_js:
        errors.append(f"[hints] app.js 里回流了{why}：{gone}")
for gone, why in (
    ("保存到本机（", "与 mKeyTip 重复的密钥存储说明"),
    ("填地址 + 密钥 + 模型名即可", "表单自己就说明了的废话"),
    ("模型和端口都跟模型走", "含糊的端点归属说法"),
):
    if gone in admin_js or gone in (STATIC / "modelcfg.py").read_text(encoding="utf-8"):
        errors.append(f"[hints] 回流了{why}：{gone}")

# 标定结果必须是独立标记（it["calib"]），不许拼进 desc——拼进去就会被单行截断。
kb_route_py = (STATIC / "api" / "routes" / "kb.py").read_text(encoding="utf-8")
if 'it["desc"] = ' in kb_route_py:
    errors.append('[hints] routes/kb.py 又把标定统计拼进 desc 了，应写进 it["calib"]')
if 'it["calib"] = ' not in kb_route_py:
    errors.append('[hints] routes/kb.py 缺少标定标记 it["calib"]')

# models.yaml 不允许盘符绝对路径（项目外模型用 ../ 相对路径）
for p in (ROOT / "config").glob("*.yaml"):
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if re.search(r"^\s*path:\s*[A-Za-z]:[\\/]", line):
            errors.append(
                f"[paths] {p.name}:{i} 模型 path 写成盘符绝对路径：{line.strip()}"
            )

# --- 7. report ------------------------------------------------------------
print(f"docs={len(DOCS)} md={len(MD)} html={len(HTML)}")
print(f"headings: " + ", ".join(f"{k}={len(v)}" for k, v in head_maps.items()))
for n in notes:
    print("NOTE", n)
if errors:
    print(f"FAILED: {len(errors)} issue(s)")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("ALL CHECKS PASSED")
