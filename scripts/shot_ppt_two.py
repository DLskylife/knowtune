"""补两张汇报用截图：后台「知识库检索」有结果态、前台「体质自测」问卷态。

只读页面，不改数据：检索接口是 POST /api/search/debug，纯召回不生成；
体质自测在前端本地算分，不调模型。
"""

from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"
SITE = "http://127.0.0.1:8800/"


def shot_search(pg) -> None:
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.click('[data-view="kb"]')
    pg.wait_for_timeout(1500)
    tab = pg.locator('[data-kbtab="search"]')
    print("search tab count:", tab.count())
    tab.first.click()
    pg.wait_for_timeout(1200)
    pg.wait_for_selector("#kbQ", timeout=8000)
    q = pg.locator("#kbQ")
    q.fill("高血压患者平时要注意什么")
    pg.locator("#kbQGo").click()
    try:
        pg.wait_for_selector(".hit", timeout=45000)
    except Exception as e:
        print("hit wait failed:", e)
    pg.wait_for_timeout(1500)
    hits = pg.locator(".hit").count()
    print("hits:", hits)
    pg.screenshot(path="_shot/ppt-search-debug.png", full_page=False)
    box = pg.locator("#kbQOut")
    if box.count():
        box.first.screenshot(path="_shot/ppt-search-debug-card.png")


def shot_quiz(pg) -> None:
    pg.goto(SITE, wait_until="networkidle")
    pg.wait_for_timeout(1500)
    # 首页功能卡里的「体质自测」
    btn = pg.get_by_text("体质自测", exact=True)
    if not btn.count():
        # 语言可能不是中文，切一次
        for label in ("中文", "汉语", "ZH", "中"):
            sw = pg.get_by_text(label, exact=True)
            if sw.count():
                sw.first.click()
                pg.wait_for_timeout(1200)
                break
        btn = pg.get_by_text("体质自测", exact=True)
    print("quiz btn count:", btn.count())
    btn.first.click()
    pg.wait_for_timeout(1500)
    start = pg.locator("#quizMain")
    if start.count() and start.is_visible():
        start.click()
        pg.wait_for_timeout(1200)
    # 勾几道题、再滚回顶部，让画面从第 1 题开始
    pg.evaluate(
        """() => {
            const rs = [...document.querySelectorAll('.quiz-opt input[type="radio"]')];
            rs.forEach((r, i) => { if (i % 4 === 0) { r.checked = true; r.dispatchEvent(new Event('change')); } });
            const body = document.getElementById('quizBody');
            if (body) body.scrollTop = 0;
            const panel = document.querySelector('.quiz-panel');
            if (panel) panel.scrollTop = 0;
            window.scrollTo(0, 0);
        }"""
    )
    pg.wait_for_timeout(600)
    pg.screenshot(path="_shot/ppt-quiz.png", full_page=False)
    panel = pg.locator(".quiz-panel")
    if panel.count():
        panel.first.screenshot(path="_shot/ppt-quiz-panel.png")


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1500, "height": 1150}, device_scale_factor=2)
    errs: list[str] = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    try:
        shot_search(pg)
    except Exception as e:
        print("SEARCH FAILED:", e)
    try:
        shot_quiz(pg)
    except Exception as e:
        print("QUIZ FAILED:", e)
    for e in errs[:6]:
        print("console:", e[:160])
    b.close()
print("done", sys.argv[1:])
