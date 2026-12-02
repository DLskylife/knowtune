"""高分辨率重抓汇报用 5 张界面截图（后台 2 + 前台 3）。

要点：
- viewport 1120x784（10:7，与幻灯片里 560x392 的图框同比例，不裁边）
- device_scale_factor=3，落地 3360x2352，再降采样到 1680x1176
  幻灯片里图框 560 逻辑像素，源图 1680 = 3 倍密度，放大看也不糊

用法：python scripts/shot_hd.py kb|models|med|classic|pv
"""

from __future__ import annotations

import sys

from PIL import Image
from playwright.sync_api import sync_playwright

ADMIN = "http://127.0.0.1:8013/"
SITE = "http://127.0.0.1:8800/"
W, H = 1120, 784
DSF = 3


def finish(pg, name: str) -> None:
    raw = f"_shot/hd_{name}_raw.png"
    pg.screenshot(path=raw, full_page=False)
    im = Image.open(raw).convert("RGB")
    im = im.resize((1680, 1176), Image.LANCZOS)
    out = f"_shot/hd_{name}.png"
    im.save(out, optimize=True)
    print("saved", out, im.size)


def admin(pg, kind: str) -> None:
    pg.goto(ADMIN, wait_until="networkidle")
    pg.wait_for_timeout(1500)
    if kind == "kb":
        pg.click('[data-view="kb"]')
        pg.wait_for_timeout(1600)
        item = pg.get_by_text("维医知识库", exact=True)
        if item.count():
            item.first.click()
            pg.wait_for_timeout(1400)
        tab = pg.locator('[data-kbtab="params"]')
        if tab.count():
            tab.first.click()
            pg.wait_for_timeout(1200)
    else:
        pg.click('[data-view="models"]')
        pg.wait_for_timeout(3200)
    print("body:", pg.evaluate("() => document.body.innerText.slice(0,160)"))
    finish(pg, kind)


def front(pg, kind: str) -> None:
    pg.goto(SITE, wait_until="networkidle")
    pg.evaluate("() => localStorage.setItem('knowtune.uiLang', 'zh')")
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)

    view = {"med": "med", "classic": "classic", "pv": "previsit"}[kind]
    pg.locator(f'[data-view="{view}"]').first.click()
    pg.wait_for_timeout(1600)

    box = pg.locator("#q, #question, textarea").first

    if kind in ("med", "classic"):
        qs = {
            "med": "高血压患者平时要注意什么",
            "classic": "古籍里头疼怎么治？",
        }
        box.fill(qs[kind])
        box.press("Enter")
        for _ in range(40):
            pg.wait_for_timeout(1500)
            if pg.evaluate("() => document.body.innerText.length") > 1500:
                break
        pg.wait_for_timeout(2500)
    else:
        for msg in ("肚子疼", "有十天了，还觉得有点恶心"):
            box.fill(msg)
            box.press("Enter")
            for _ in range(20):
                pg.wait_for_timeout(1200)
                if pg.locator(".bubble.assistant, .msg.assistant").count() >= 2:
                    break
            pg.wait_for_timeout(2500)
        btn = pg.get_by_role("button", name="就诊小结")
        if btn.count():
            btn.first.click()
            pg.wait_for_timeout(6000)
            print("summary modal:", pg.locator("[class*=modal], dialog").count())

    print("len:", pg.evaluate("() => document.body.innerText.length"))
    finish(pg, kind)


def main() -> None:
    kind = sys.argv[1]
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu", "--force-device-scale-factor=3"])
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=DSF)
        pg.on("pageerror", lambda e: print("pageerror:", str(e)[:200]))
        if kind in ("kb", "models"):
            admin(pg, kind)
        else:
            front(pg, kind)
        b.close()


if __name__ == "__main__":
    main()
