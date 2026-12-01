"""输入区美化前后对照：截预问诊栏空态与有字态两块输入卡（2x DPR）。"""
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8800"


def shoot(pg, path, pad=16):
    box = pg.query_selector(".composer .box")
    r = box.bounding_box()
    pg.screenshot(path=path, clip={
        "x": max(0, r["x"] - pad), "y": max(0, r["y"] - pad),
        "width": r["width"] + pad * 2, "height": r["height"] + pad * 2,
    })


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg = ctx.new_page()
        pg.goto(BASE, wait_until="networkidle")
        pg.evaluate("() => localStorage.clear()")
        pg.reload(wait_until="networkidle")
        pg.click('#langSwitch button[data-lang="zh"]')
        pg.wait_for_timeout(300)
        pg.click('#nav button[data-view="pv"]')
        pg.wait_for_timeout(900)
        shoot(pg, "_shot/composer_pv_empty.png")

        # 有字态：按钮应该被点亮成绿色实心圆
        pg.fill("#q", "肚子疼了两天，吃凉的更明显，没有发烧。")
        pg.wait_for_timeout(400)
        shoot(pg, "_shot/composer_pv_typed.png")
        print("disabled=", pg.eval_on_selector("#btnSend", "b => b.disabled"), flush=True)

        # focus 态：一圈绿光 + 金线
        pg.focus("#q")
        pg.wait_for_timeout(300)
        shoot(pg, "_shot/composer_pv_focus.png")

        # 多行：输入框该跟着长高，不被 min-height 卡住
        pg.fill("#q", "第一天开始肚子疼，吃凉的更明显。\n"
                      "没有发烧，也没有呕吐，就是胀。\n"
                      "晚上躺下会更难受一些。")
        pg.wait_for_timeout(300)
        shoot(pg, "_shot/composer_pv_multiline.png")
        print("multiline h=", pg.eval_on_selector("#q", "e => e.offsetHeight"), flush=True)

        # 维医栏：两颗胶囊都该在，不能因为 pv 的 display:none 残留而少一颗
        pg.fill("#q", "")
        pg.click('#nav button[data-view="med"]')
        pg.wait_for_timeout(700)
        chips = pg.evaluate("""() => [...document.querySelectorAll('.box-foot .tool, .box-foot .kb-btn')]
          .map(e => ({ text: e.textContent.trim(), display: getComputedStyle(e).display }))""")
        print("med chips=", chips, flush=True)
        assert len(chips) == 2 and all(c["display"] != "none" for c in chips), "维医栏胶囊不全"
        shoot(pg, "_shot/composer_med.png")
        print("done", flush=True)
        b.close()


if __name__ == "__main__":
    main()
