"""截一张真实问答结果：中文提问 → 等答案出现 → 截整页，用于「维医问答」页。"""

from playwright.sync_api import sync_playwright

SITE = "http://127.0.0.1:8800/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    pg.goto(SITE, wait_until="networkidle")
    pg.wait_for_timeout(1800)
    box = pg.locator("#q, #question, textarea").first
    print("input count:", pg.locator("textarea").count())
    box.fill("高血压患者平时要注意什么")
    box.press("Enter")
    # 等回答正文出现：轮询正文长度
    for i in range(45):
        pg.wait_for_timeout(2000)
        txt = pg.evaluate("() => document.body.innerText.length")
        if txt > 1200:
            break
    pg.wait_for_timeout(2500)
    print("body text len:", pg.evaluate("() => document.body.innerText.length"))
    pg.screenshot(path="_shot/ppt-med-answer.png", full_page=False)
    print("saved")
    b.close()
