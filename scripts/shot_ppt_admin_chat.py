"""后台「对话」页：发一次真实问答再截，展示检索与引用调试面板。"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
    errs: list[str] = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.locator('[data-view="chat"]').first.click()
    pg.wait_for_timeout(800)

    # 输入框：后台对话页的 textarea
    box = pg.locator("textarea").first
    print("textarea count:", pg.locator("textarea").count())
    box.fill("高血压患者平时要注意什么")
    pg.wait_for_timeout(300)
    # 发送
    sent = False
    for sel in ('button:has-text("发送")', '#sendBtn', '.send-btn', 'button[type="submit"]'):
        btn = pg.locator(sel)
        if btn.count() and btn.first.is_visible():
            btn.first.click()
            sent = True
            print("sent via", sel)
            break
    if not sent:
        box.press("Enter")
        print("sent via Enter")
    pg.wait_for_timeout(20000)
    pg.screenshot(path="_shot/ppt-admin-chat-live.png", full_page=False)
    main = pg.locator(".main")
    if main.count():
        main.first.screenshot(path="_shot/ppt-admin-chat-live-main.png")
    print("body len:", pg.evaluate("() => document.body.innerText.length"))
    for e in errs[:5]:
        print("console:", e[:160])
    b.close()
print("done")
