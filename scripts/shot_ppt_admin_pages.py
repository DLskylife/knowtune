"""补汇报用后台截图：首页（系统总览）、对话（调试问答）两页。

只浏览页面、不发问答请求，不写库。输出到 _shot/ 再人工挑选。
"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"


def shot(pg, view: str, name: str) -> None:
    pg.locator(f'[data-view="{view}"]').first.click()
    pg.wait_for_timeout(2200)
    pg.screenshot(path=f"_shot/ppt-admin-{name}.png", full_page=False)
    # 主内容区单截，便于 PPT 里放大
    main = pg.locator(".main")
    if main.count():
        main.first.screenshot(path=f"_shot/ppt-admin-{name}-main.png")
    print(view, "body len:", pg.evaluate("() => document.body.innerText.length"))


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
    errs: list[str] = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1500)
    shot(pg, "home", "home")
    shot(pg, "chat", "chat")
    for e in errs[:5]:
        print("console:", e[:160])
    b.close()
print("done")
