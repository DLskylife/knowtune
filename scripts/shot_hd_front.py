"""前台三张高清截图：维医 / 古籍 / 预问诊。

与 shot_hd.py 的差别只在这三页的交互：
- 体质自测弹窗会自己冒出来，拍之前先关掉（不然盖住答案）
- 答案出来后把滚动位置拉回提问气泡那一行，让「问句 + 前几段带编号的答案」同框
"""

from __future__ import annotations

import sys

from PIL import Image
from playwright.sync_api import sync_playwright

SITE = "http://127.0.0.1:8800/"
W, H = 1120, 784


def close_reader(pg) -> None:
    """体质自测弹窗会在答完题后自己冒出来，直接置 hidden，别和它抢点击。"""
    pg.evaluate(
        """() => {
          document.querySelectorAll('#reader, .reader, #toBottom, .to-bottom').forEach(r => {
            r.hidden = true;
            r.style.setProperty('display','none','important');
          });
        }"""
    )
    pg.wait_for_timeout(400)


def ask(pg, q: str, wait_len: int = 1500) -> None:
    box = pg.locator("#q, #question, textarea").first
    box.fill(q)
    box.press("Enter")
    for _ in range(40):
        pg.wait_for_timeout(1500)
        if pg.evaluate("() => document.body.innerText.length") > wait_len:
            break
    pg.wait_for_timeout(2500)


def top_of_answer(pg, top: int = 0) -> None:
    pg.evaluate(
        """(top) => { const c=document.querySelector('main.chat'); if (c) c.scrollTop = top; }""",
        top,
    )
    pg.wait_for_timeout(400)


def main() -> None:
    kind = sys.argv[1]
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=3)
        pg.goto(SITE, wait_until="networkidle")
        pg.evaluate("() => localStorage.setItem('knowtune.uiLang','zh')")
        pg.reload(wait_until="networkidle")
        pg.wait_for_timeout(1200)

        view = {"med": "med", "classic": "classic", "pv": "pv"}[kind]
        pg.locator(f'[data-view="{view}"]').first.click()
        pg.wait_for_timeout(1500)
        if kind != "pv":  # 预问诊的小结也开在 #reader 里，别提前把它按死
            close_reader(pg)

        if kind == "med":
            ask(pg, "高血压患者平时要注意什么")
        elif kind == "classic":
            ask(pg, "古籍里头疼怎么治？")
        else:
            for msg in ("肚子疼", "有十天了，还觉得有点恶心"):
                box = pg.locator("#q, #question, textarea").first
                box.fill(msg)
                box.press("Enter")
                for _ in range(25):
                    pg.wait_for_timeout(1200)
                    if pg.locator(".bubble").count() >= 2:
                        break
                pg.wait_for_timeout(2500)
            btn = pg.locator("#btnPvSum")
            print("sum btn:", btn.count(), btn.is_visible() if btn.count() else None)
            if btn.count():
                btn.first.click()
                # 本机 7B 出一份小结要几十秒，等「生成中」消失再拍
                for _ in range(60):
                    pg.wait_for_timeout(2000)
                    body = pg.evaluate("() => document.body.innerText")
                    if "生成中" not in body and "主诉" in body:
                        break
                print("summary ready:", "主诉" in pg.evaluate("() => document.body.innerText"))

        if kind != "pv":
            close_reader(pg)
        top_of_answer(pg, 0)
        pg.wait_for_timeout(800)
        raw = f"_shot/hd_{kind}_raw.png"
        pg.screenshot(path=raw, full_page=False)
        Image.open(raw).convert("RGB").resize((1680, 1176), Image.LANCZOS).save(
            f"_shot/hd_{kind}.png", optimize=True
        )
        print("saved", kind)
        b.close()


if __name__ == "__main__":
    main()
