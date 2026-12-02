"""复现：预问诊小结生成完整流程 + 刷新后会话是否保留。"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

SITE = "http://127.0.0.1:8800/"


def cn(pg) -> None:
    for label in ("中文", "汉语", "ZH"):
        loc = pg.get_by_text(label, exact=True)
        if loc.count():
            loc.first.click()
            pg.wait_for_timeout(500)
            break


def snapshot(pg, tag: str) -> None:
    st = pg.evaluate(
        """() => ({
          view: document.body.dataset.view,
          msgs: document.querySelectorAll('#pvMsgs .msg').length,
          sumHidden: document.getElementById('pvSum')?.hidden,
          sumBody: document.getElementById('pvSumBody')?.innerText.slice(0,90) || '',
          ls: Object.keys(localStorage).filter(k=>/pv|session|view/i.test(k)),
          pvSid: window.__pvDebug ? window.__pvDebug() : null,
        })"""
    )
    print(tag, st)


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, args=["--disable-gpu"])
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    errs: list[str] = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto(SITE, wait_until="networkidle")
    cn(pg)
    pg.locator('[data-view="pv"]').first.click()
    pg.wait_for_timeout(700)

    # 两轮对话
    for text in ("肚子疼", "上腹，十天了，有点恶心"):
        pg.locator("#q").fill(text)
        pg.locator("#q").press("Enter")
        pg.wait_for_timeout(10000)
    snapshot(pg, "对话后")

    # 小结：等它出结果
    pg.locator("#btnPvSum").click()
    for i in range(1, 8):
        pg.wait_for_timeout(5000)
        body = pg.locator("#pvSumBody").inner_text()[:100]
        hidden = pg.locator("#pvSum").get_attribute("hidden")
        print(f"小结 {i*5}s: hidden={hidden}, body={body!r}")
        if "生成中" not in body and body:
            break

    # 关掉再开
    pg.locator("#pvSumClose").click()
    pg.wait_for_timeout(300)
    snapshot(pg, "关闭后")
    pg.locator("#btnPvSum").click()
    pg.wait_for_timeout(1500)
    snapshot(pg, "再开后")

    # 刷新页面
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    snapshot(pg, "刷新后")

    for e in errs[:10]:
        print("console:", e[:200])
    b.close()
print("done")
