"""截「维医知识库」参数页：顶部 46 篇 / 507 块，下面是分块、召回、融合、精排、拒答、生成六组参数。"""

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1500, "height": 940}, device_scale_factor=2)
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.click('[data-view="kb"]')
    pg.wait_for_timeout(1800)
    # 左侧知识库列表里点「维医知识库」
    item = pg.get_by_text("维医知识库", exact=True)
    print("kb items:", item.count())
    item.first.click()
    pg.wait_for_timeout(1600)
    tab = pg.locator('[data-kbtab="params"]')
    if tab.count():
        tab.first.click()
        pg.wait_for_timeout(1200)
    pg.screenshot(path="_shot/ppt-kb-med.png", full_page=False)
    print("saved _shot/ppt-kb-med.png")
    b.close()
