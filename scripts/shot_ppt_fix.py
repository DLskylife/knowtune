"""修复四张不合格截图：等答案真正生成完成、关掉干扰弹窗、用正确入口。"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"
SITE = "http://127.0.0.1:8800/"


def clean(pg) -> None:
    """清掉除语言外的本地状态，关掉所有可能残留的弹层。"""
    pg.evaluate("""() => {
        for (const k of Object.keys(localStorage)) {
            if (!/lang/i.test(k)) localStorage.removeItem(k);
        }
        localStorage.setItem('knowtune.uiLang', 'zh');
        const q = document.getElementById('quiz');
        if (q) { q.hidden = true; }
        const r = document.getElementById('reader');
        if (r) { r.hidden = true; }
    }""")


def settle(pg, max_s: int = 90) -> None:
    """等流式生成结束：连续 4 次（1.5s）看不到生成中字样且文本长度稳定。"""
    stable = 0
    last = -1
    for _ in range(max_s * 2):
        pg.wait_for_timeout(1500)
        txt = pg.evaluate("() => document.body.innerText")
        busy = ("正在生成" in txt) or ("生成中" in txt)
        n = len(txt)
        if not busy and n == last:
            stable += 1
            if stable >= 3:
                return
        else:
            stable = 0
        last = n
    print("  settle timeout, len", last)


def front_qa(pg, view: str, question: str, name: str) -> None:
    pg.goto(SITE, wait_until="networkidle")
    clean(pg)
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    clean(pg)
    pg.locator(f'[data-view="{view}"]').first.click()
    pg.wait_for_timeout(900)
    clean(pg)
    box = pg.locator("#q, #question, textarea").first
    box.fill(question)
    box.press("Enter")
    settle(pg)
    clean(pg)
    pg.wait_for_timeout(400)
    pg.screenshot(path=f"_shot/new_{name}.png", full_page=False)
    print("saved", name, "len", pg.evaluate("() => document.body.innerText.length"))


def admin_chat(pg) -> None:
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1200)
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
    settle(pg)
    pg.wait_for_timeout(500)
    pg.screenshot(path="_shot/new_admin_chat.png", full_page=False)
    print("saved admin_chat len", pg.evaluate("() => document.body.innerText.length"))


def quiz(pg) -> None:
    pg.goto(SITE, wait_until="networkidle")
    clean(pg)
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    # 入口是侧栏 btnQuiz，需先切到 med 板块
    if not pg.locator("#btnQuiz").is_visible():
        pg.locator('[data-view="med"]').first.click()
        pg.wait_for_timeout(800)
    pg.locator("#btnQuiz").click()
    pg.wait_for_timeout(1400)
    start = pg.locator("#quizMain")
    print("quizMain:", start.inner_text() if start.count() else "none")
    if start.count() and start.is_visible():
        start.click()
        pg.wait_for_timeout(1000)
    pg.evaluate("""() => {
        const rs = [...document.querySelectorAll('.quiz-opt input[type="radio"]')];
        rs.forEach((r, i) => { if (i % 4 === 0) { r.checked = true; r.dispatchEvent(new Event('change')); } });
        const b = document.getElementById('quizBody'); if (b) b.scrollTop = 0;
        const p = document.querySelector('.quiz-panel'); if (p) p.scrollTop = 0;
        window.scrollTo(0, 0);
    }""")
    pg.wait_for_timeout(700)
    pg.screenshot(path="_shot/new_quiz.png", full_page=False)
    print("saved quiz")


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])

    pg = b.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
    try:
        admin_chat(pg)
    except Exception as e:
        print("admin_chat FAILED:", e)
    pg.close()

    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    for fn, tag in (
        (lambda p: front_qa(p, "med", "高血压患者平时要注意什么", "med"), "med"),
        (lambda p: front_qa(p, "classic", "古籍里头疼怎么治？", "classic"), "classic"),
        (quiz, "quiz"),
    ):
        try:
            fn(pg)
        except Exception as e:
            print(tag, "FAILED:", e)
    pg.close()
    b.close()
print("FIX DONE")
