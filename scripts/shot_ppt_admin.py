"""重截后台「模型服务」「站点」两页，保证与当前配置一致（5 个后端、单实例 8800）。"""

from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1500, "height": 940}, device_scale_factor=2)
    for view, out in (("models", "_shot/ppt-models.png"), ("site", "_shot/ppt-site.png")):
        pg.goto(ADMIN, wait_until="networkidle")
        pg.wait_for_timeout(1000)
        pg.click(f'[data-view="{view}"]')
        pg.wait_for_timeout(2600)
        pg.screenshot(path=out, full_page=False)
        print("saved", out)
    b.close()
