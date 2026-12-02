"""一次性重抓汇报用全部 9 张真实界面截图，替换 assets/ 里的旧图。

后台 5 张：首页 / 对话（真实问答）/ 知识库（维医库参数）/ 模型 / 站点
前台 4 张：维医问答 / 古籍问答 / 预问诊小结 / 体质自测

每张单独 try，失败不影响其他张。先写 _shot/，人工核对后拷入 assets/。
"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"
SITE = "http://127.0.0.1:8800/"


def cn(pg) -> None:
    pg.evaluate("() => localStorage.setItem('knowtune.uiLang', 'zh')")


def wait_text(pg, needle: str, timeout_ms: int = 45000) -> bool:
    for _ in range(timeout_ms // 1500):
        pg.wait_for_timeout(1500)
        if needle in pg.evaluate("() => document.body.innerText"):
            return True
    return False


def shot_admin(pg) -> None:
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1500)
    for view, name in (("home", "home"), ("models", "models"), ("site", "site")):
        pg.locator(f'[data-view="{view}"]').first.click()
        pg.wait_for_timeout(2200)
        pg.screenshot(path=f"_shot/new_admin_{name}.png", full_page=False)
        print("saved", name)

    # 知识库：切到维医库参数页
    pg.locator('[data-view="kb"]').first.click()
    pg.wait_for_timeout(1800)
    item = pg.get_by_text("维医知识库", exact=True)
    if item.count():
        item.first.click()
        pg.wait_for_timeout(1500)
    tab = pg.locator('[data-kbtab="params"]')
    if tab.count():
        tab.first.click()
        pg.wait_for_timeout(1200)
    pg.screenshot(path="_shot/new_admin_kb.png", full_page=False)
    print("saved kb")

    # 对话：发一次真实问答
    pg.locator('[data-view="chat"]').first.click()
    pg.wait_for_timeout(900)
    box = pg.locator("textarea").first
    box.fill("高血压患者平时要注意什么")
    pg.wait_for_timeout(300)
    sent = False
    for sel in ('button:has-text("发送")', "#sendBtn", ".send-btn", 'button[type="submit"]'):
        btn = pg.locator(sel)
        if btn.count() and btn.first.is_visible():
            btn.first.click()
            sent = True
            break
    if not sent:
        box.press("Enter")
    pg.wait_for_timeout(22000)
    pg.screenshot(path="_shot/new_admin_chat.png", full_page=False)
    print("saved chat", "len", pg.evaluate("() => document.body.innerText.length"))


def shot_site_qa(pg, view: str, question: str, name: str, needle: str) -> None:
    pg.goto(SITE, wait_until="networkidle")
    cn(pg)
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.locator(f'[data-view="{view}"]').first.click()
    pg.wait_for_timeout(1200)
    box = pg.locator("#q, #question, textarea").first
    box.fill(question)
    box.press("Enter")
    ok = wait_text(pg, needle)
    pg.wait_for_timeout(2500)
    pg.screenshot(path=f"_shot/new_{name}.png", full_page=False)
    print("saved", name, "needle", ok, "len", pg.evaluate("() => document.body.innerText.length"))


def shot_pv(pg) -> None:
    pg.goto(SITE, wait_until="networkidle")
    cn(pg)
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.locator('[data-view="pv"]').first.click()
    pg.wait_for_timeout(800)
    for text in ("肚子疼", "上腹，十天了，有点恶心"):
        pg.locator("#q").fill(text)
        pg.locator("#q").press("Enter")
        pg.wait_for_timeout(9000)
    pg.locator("#btnPvSum").click()
    for _ in range(8):
        pg.wait_for_timeout(4000)
        body = pg.locator("#pvSumBody").inner_text()[:80]
        if body and "生成中" not in body:
            break
    pg.wait_for_timeout(600)
    pg.screenshot(path="_shot/new_pv.png", full_page=False)
    print("saved pv", "sum:", body)


def shot_quiz(pg) -> None:
    pg.goto(SITE, wait_until="networkidle")
    cn(pg)
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1400)
    btn = pg.get_by_text("体质自测", exact=True)
    if not btn.count():
        for label in ("中文", "汉语", "ZH"):
            sw = pg.get_by_text(label, exact=True)
            if sw.count():
                sw.first.click()
                pg.wait_for_timeout(900)
                break
        btn = pg.get_by_text("体质自测", exact=True)
    print("quiz btn", btn.count())
    btn.first.click()
    pg.wait_for_timeout(1300)
    start = pg.locator("#quizMain")
    if start.count() and start.is_visible():
        start.click()
        pg.wait_for_timeout(1000)
    pg.evaluate(
        """() => {
            const rs = [...document.querySelectorAll('.quiz-opt input[type="radio"]')];
            rs.forEach((r, i) => { if (i % 4 === 0) { r.checked = true; r.dispatchEvent(new Event('change')); } });
            const b = document.getElementById('quizBody'); if (b) b.scrollTop = 0;
            const p = document.querySelector('.quiz-panel'); if (p) p.scrollTop = 0;
            window.scrollTo(0, 0);
        }"""
    )
    pg.wait_for_timeout(700)
    pg.screenshot(path="_shot/new_quiz.png", full_page=False)
    print("saved quiz")


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])

    pg = b.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
    for fn, tag in ((shot_admin, "admin"),):
        try:
            fn(pg)
        except Exception as e:
            print(tag, "FAILED:", e)
    pg.close()

    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    for fn, tag in (
        (lambda p: shot_site_qa(p, "med", "高血压患者平时要注意什么", "med", "依据"), "med"),
        (lambda p: shot_site_qa(p, "classic", "古籍里头疼怎么治？", "classic", "依据"), "classic"),
        (shot_pv, "pv"),
        (shot_quiz, "quiz"),
    ):
        try:
            fn(pg)
        except Exception as e:
            print(tag, "FAILED:", e)
    pg.close()
    b.close()
print("ALL DONE")
