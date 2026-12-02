"""截一张真实古籍问答结果：切到古籍板块 → 提问 → 等答案出现 → 截整页。"""

from playwright.sync_api import sync_playwright

SITE = "http://127.0.0.1:8800/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    pg.on("console", lambda m: print("console:", m.type, m.text[:240]) if m.type in ("error", "warning") else None)
    pg.on("response", lambda r: print("http:", r.status, r.url[:180]) if r.status >= 400 else None)
    pg.goto(SITE, wait_until="networkidle")
    # 汇报用中文界面：记住语言偏好后重载，避免维语界面下的阿拉伯字母影响可读性。
    pg.evaluate("() => localStorage.setItem('knowtune.uiLang', 'zh')")
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)

    nav = pg.locator('[data-view="classic"]')
    print("classic nav count:", nav.count())
    nav.first.click()
    pg.wait_for_timeout(1500)
    print("view:", pg.evaluate("() => location.href"))

    box = pg.locator("#q, #question, textarea").first
    box.fill("古籍里头疼怎么治？")
    box.press("Enter")

    for i in range(60):
        pg.wait_for_timeout(2000)
        txt = pg.evaluate("() => document.body.innerText.length")
        if txt > 1200:
            break
    pg.wait_for_timeout(2500)
    print("body text len:", pg.evaluate("() => document.body.innerText.length"))
    err = pg.locator(".answer.err")
    if err.count():
        print("error title:", err.last.get_attribute("title"))
        print("error text:", err.last.inner_text()[:500])
    print(
        "answer snippet:",
        pg.evaluate("() => document.body.innerText.slice(-500)"),
    )
    pg.screenshot(path="_shot/ppt-classic-answer.png", full_page=False)
    print("saved _shot/ppt-classic-answer.png")
    b.close()
